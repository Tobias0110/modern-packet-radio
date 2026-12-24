# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Two stations on the conducted combiner bench (task 0038 item 3): station A = Lime (TX and RX streams both running), station B =
HackRF (half duplex), and a software fake of the pair. Interface of sounder.emu_radio (now / wait / rx / release / tx) so that
analysis.link_test.Link runs unchanged on a StationPair.

Station interface (all sample indices count the RX samples of that station at 226.4 kS/s on its OWN clock):
    now(), wait(n), rx(a, b), release(n)      as in sounder.emu_radio
    send(x, tag, log)    start a burst, returns at once; the station fills `log` with host timestamps (time.perf_counter, or the virtual
                         clock of the fake): t_api (call), t_first_write / t_last_write (the burst is in the TX buffer), and for the
                         HackRF t_cmd_taken, t_rx_stopped, t_tx_active, t_tx_closed, t_rx_started
    rx_ready(), wait_rx_ready()   the RX stream runs (HackRF: after a burst it restarts; samples sent while it is stopped are lost)
    rx_epoch             first index of the current uninterrupted RX run (windows must not reach below it: the HackRF index is
                         continuous over a restart but the samples around the gap are not)
    arrival_time(n)      host time at which sample n reached the host (chunk resolution)
    clock(), host_delay(s)   host time; the fake advances its virtual clock by a delay spent in the host
HackRF cycle: stop RX, TX via sounder.hackrf (VGA/AMP from the operating-point table, interpolator x13), mute, restart RX (2.0376 MS/s,
decimated by 9 with the FIR of analysis.record). Measured earlier: RX -> TX 4.2 ms, TX -> RX 69.6 ms of which 66 ms until the first samples
are delivered (one 256 kB USB transfer), see docs/test-plan.md. Found here: the first RF sample leaves 184 ms after activateStream (x13), because
the driver sends 4 zero-filled transfers first; the stream has to stay up for that long after the last write.

StationPair(a, b, data_from) routes a burst by its tag kind: data / probe go from `data_from` to the other station, ack back. The
receiver of the last tx() is the one that now / wait / rx / release refer to. Every burst gets a log dict in pair.bursts: API call time,
sender and receiver indices at the call, TX times, where the burst was found in the receiver's RX (found_index) and the impairment
figures (native / effective SNR, dropout gain).
"""
import queue
import threading
import time
from collections import deque

import numpy as np
from scipy.signal import firwin, upfirdn

from . import common as C
from . import frame_v1 as V1
from .emu_radio import LimeLoop

FS = V1.FS
REF_BW = 34e3
TX_BUFFER = 131072       # samples per HackRF USB transfer (262144 bytes of 8-bit I/Q)
MAX_BURST_S = 5.0        # safety limit for one transmitted burst
RX_ATTRS = ("now", "wait", "rx", "release")


# ---------------------------------------------------------------------------------------------------------------- noise floor
def measure_noise(station, seconds=1.0, half_bw=17e3):
    """Noise of a receiver with nothing transmitting: (white-equivalent in-band variance per sample, full-band variance per sample).
    Periodogram average (median over segments) of `seconds` of baseband samples; in-band = |f| < half_bw."""
    n0 = station.now()
    station.wait(n0 + int(seconds * FS))
    n1 = station.now()
    y = station.rx(n0, n1)
    nfft = 4096
    seg = y[: len(y) // nfft * nfft].reshape(-1, nfft)
    w = np.hanning(nfft)
    X = np.fft.fftshift(np.fft.fft(seg * w, axis=1), axes=1)
    psd = np.abs(X) ** 2 / np.sum(w ** 2)                      # = variance per sample for white noise
    f = np.fft.fftshift(np.fft.fftfreq(nfft, 1 / FS))
    band = np.abs(f) < half_bw
    inband = float(np.mean(np.median(psd[:, band], axis=0)) / np.log(2))      # median of an exponential is ln2 x mean
    station.release(n1)
    return inband, float(np.median(np.abs(y) ** 2) / np.log(2))


# ---------------------------------------------------------------------------------------------------------------- hardware
class LimeStation(LimeLoop):
    """Lime: TX stream (queue thread, silence when idle) and RX stream both active, no switch, no emulator."""

    name = "lime"
    rx_epoch = 0
    virtual = False

    def __init__(self, tx_gain, rms_dbfs, rx_gain=50.0, **kw):
        super().__init__(tx_gain, rms_dbfs, rx_gain, None, use_switch=False, **kw)
        self.tx_rms_dbfs = rms_dbfs
        self.path = {"path": "combiner bench (no switch)"}
        self.tx_marks = deque(maxlen=64)

    # TX with host time stamps of the first and last chunk of a burst
    def _queue_source(self):
        pend = None
        while not self._stop.is_set():
            if pend is None:
                try:
                    pend = self._q.get_nowait()
                except queue.Empty:
                    self.tx_pos += 4096
                    yield None, np.zeros(4096, complex)
                    continue
            log, x = pend
            n = len(x)
            for i in range(0, n, 16384):
                part = x[i:i + 16384]
                self.tx_pos += len(part)
                mark = "first" if i == 0 else ("last" if i + 16384 >= n else None)
                if i == 0 and n <= 16384:
                    mark = "both"
                yield ({"log": log, "mark": mark, "pos": self.tx_pos - len(part)} if mark else None), part
            pend = None

    def _tx_run(self, src):
        def stamp(tag, buf):
            if isinstance(tag, dict):
                t = time.perf_counter()
                if tag["mark"] in ("first", "both"):
                    tag["log"]["t_first_write"] = t
                    tag["log"]["tx_stream_index"] = tag["pos"]
                if tag["mark"] in ("last", "both"):
                    tag["log"]["t_last_write"] = t
        try:
            self.tx_stats = self.radio.transmit(src, 1e9, on_block=stamp, stop=self._stop.is_set)
        except Exception as e:  # noqa: BLE001
            self.error = e

    def send(self, x, tag, log):
        log["t_api"] = time.perf_counter()
        self._q.put((log, np.asarray(x, complex)))

    def rx_ready(self):
        return True

    def wait_rx_ready(self):
        pass

    def arrival_time(self, n):
        for c, t in self.arrivals:
            if c >= n:
                return t
        return None

    def clock(self):
        return time.perf_counter()

    def host_delay(self, s):
        pass

    def mute(self):
        """Lowest TX gain and TX port NONE (after stop(): the TX thread has ended)."""
        self.radio.mute()


class _Decimator:
    """Stateful FIR decimation by `m` (taps as analysis.record: firwin(24 m + 1, 0.8 / m)); input chunks of any length."""

    def __init__(self, m):
        self.m, self.h = m, firwin(24 * m + 1, 0.8 / m)
        self.hist = 24 * m
        self.buf = np.zeros(self.hist, complex)

    def reset(self):
        self.buf = np.zeros(self.hist, complex)

    def __call__(self, x):
        b = np.concatenate([self.buf, np.asarray(x, np.complex64)])
        n = (len(b) - self.hist) // self.m
        if n <= 0:
            self.buf = b
            return np.zeros(0, np.complex64)
        y = upfirdn(self.h, b[:self.hist + self.m * n], up=1, down=self.m)[self.hist // self.m:self.hist // self.m + n]
        self.buf = b[self.m * n:]
        return y.astype(np.complex64)


class HackRfStation:
    """HackRF One (half duplex): one worker thread owns the device. Idle: RX stream running (chunks decimated to 226.4 kS/s). A burst
    (send) stops RX, transmits, mutes, restarts RX. The RX offset tuning of the recorder (+75 kHz) keeps the DC spike out of the channel."""

    name = "hackrf"
    virtual = False

    def __init__(self, tx_vga, tx_amp, tx_rms_dbfs, rx_gains=None, freq=C.CENTER_FREQ, rx_offset=75e3, rx_factor=9, tail_s=None,
                 settle_s=0.0, tx_interp=13):
        from .hackrf import HackRfTx
        self.tx = HackRfTx()                           # lowest gain first
        self.dev, self.soapy = self.tx.dev, self.tx.soapy
        self.RX, self.TXD = self.soapy.SOAPY_SDR_RX, self.soapy.SOAPY_SDR_TX
        self.freq, self.rx_offset, self.factor, self.tx_interp = freq, rx_offset, rx_factor, tx_interp
        # after the last write the stream must stay up until the burst has left: the driver queues 4 USB transfers of 131072 samples that
        # go out first (zero-filled, nothing was written when the stream started): 178 ms at 2.94 MS/s (x13), measured 184 ms to the first RF
        # sample (task 0038 item 3). tail_s = this latency + 30 ms. The driver also sends only complete buffers: the burst is padded with zeros to a multiple of 131072 samples.
        self.tail_s = tail_s if tail_s is not None else 4 * TX_BUFFER / (FS * tx_interp) + 0.03
        self.rx_gains = rx_gains or {"LNA": 32.0, "VGA": 20.0, "AMP": 0.0}
        self.tx_vga, self.tx_amp, self.tx_rms_dbfs = tx_vga, tx_amp, tx_rms_dbfs
        self.tx.configure(FS, freq, 0.0, False, interp=tx_interp)   # TX rate / frequency / bandwidth, gain stays 0
        self.dec = _Decimator(rx_factor)
        self.settle = int(settle_s * FS)
        self._chunks, self._count, self._lock = deque(), 0, threading.Lock()
        self.arrivals = deque(maxlen=8192)
        self.rx_epoch, self._skip = 0, 0
        self._jobs, self._stop = queue.Queue(), threading.Event()
        self._started = threading.Event()              # RX stream active
        self._first = None                             # log waiting for the first samples after a restart
        self.error, self.overflows, self.rx_peak, self.restarts, self.tx_count = None, 0, 0.0, [], 0
        self.rx_stream = None
        self.thread = None

    # ---- worker
    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        if not self._started.wait(10):
            raise RuntimeError(f"HackRF RX did not start: {self.error!r}")
        warm = {}                                      # the first TX after opening is lost: one cycle with zero samples (LO leakage only)
        self.send(np.zeros(2000, complex), {"kind": "warmup"}, warm)
        self.wait_rx_ready(10)
        time.sleep(0.3)

    def _rx_start(self, log=None):
        d, RX = self.dev, self.RX
        d.setSampleRate(RX, 0, self.factor * FS)
        d.setFrequency(RX, 0, self.freq + self.rx_offset)
        d.setGainMode(RX, 0, False)
        for k, v in self.rx_gains.items():
            d.setGain(RX, 0, k, v)
        self.rx_stream = d.setupStream(RX, self.soapy.SOAPY_SDR_CF32, [0])
        self.dec.reset()
        self.mtu = d.getStreamMTU(self.rx_stream)
        self._buf = np.empty(self.mtu, np.complex64)
        with self._lock:
            self.rx_epoch = self._count
        self._skip = self.settle
        self._first = log
        d.activateStream(self.rx_stream)
        if log is not None:
            log["t_rx_started"] = time.perf_counter()
        self._started.set()

    def _rx_stop(self):
        self._started.clear()
        if self.rx_stream is not None:
            st, self.rx_stream = self.rx_stream, None
            self.dev.deactivateStream(st)
            self.dev.closeStream(st)

    def _rx_read(self):
        sr = self.dev.readStream(self.rx_stream, [self._buf], self.mtu, timeoutUs=1000)
        if sr.ret == self.soapy.SOAPY_SDR_OVERFLOW:
            self.overflows += 1
            return
        if sr.ret == self.soapy.SOAPY_SDR_TIMEOUT or sr.ret == 0:
            return
        if sr.ret < 0:
            raise RuntimeError(f"readStream: {self.soapy.errToStr(sr.ret)}")
        t = time.perf_counter()
        if self._first is not None:
            self._first["t_rx_first_samples"] = t
            self._first = None
        x = self.dec(self._buf[:sr.ret])
        if self._skip:
            k = min(len(x), self._skip)
            self._skip -= k
            x = x[k:]
        if len(x):
            self.rx_peak = max(self.rx_peak, float(np.abs(self._buf[:sr.ret]).max()))
            with self._lock:
                self._chunks.append((self._count, x))
                self._count += len(x)
                self.arrivals.append((self._count, t))

    def _run(self):
        try:
            self._rx_start()
            while not self._stop.is_set():
                try:
                    job = self._jobs.get_nowait()
                except queue.Empty:
                    self._rx_read()
                    continue
                self._do_tx(*job)
        except Exception as e:  # noqa: BLE001
            self.error = e
        finally:
            self._started.clear()
            try:
                self._rx_stop()
            except Exception:  # noqa: BLE001
                pass

    def _do_tx(self, x, log):
        pc, d, s = time.perf_counter, self.dev, self.soapy
        log["t_cmd_taken"] = pc()
        self._rx_stop()
        log["t_rx_stopped"] = pc()
        tx = self.tx
        tx.configure(FS, self.freq, 0.0, False, interp=self.tx_interp)   # rate / frequency / bandwidth of the TX direction again (the RX restart changed them)
        tx.set_gain(self.tx_vga, self.tx_amp)
        st = d.setupStream(self.TXD, s.SOAPY_SDR_CF32, [0])
        n_out = 0
        try:
            d.activateStream(st)
            log["t_tx_active"] = t0 = pc()
            fs = d.getSampleRate(self.TXD, 0)
            tx.interp.state[:] = 0
            x = np.r_[np.asarray(x, complex), np.zeros(32, complex)]
            # interpolate and write block by block: the first block is ready long before the driver's zero-filled transfers have gone out, and
            # the latency does not grow with the length of the burst
            for j in range(0, len(x), 8192):
                buf = np.ascontiguousarray(tx.interp(x[j:j + 8192]), np.complex64)
                if j == 0:
                    log["t_interp_done"] = pc()
                i = 0
                while i < len(buf):
                    sr = d.writeStream(st, [buf[i:]], len(buf) - i, timeoutUs=1_000_000)
                    if sr.ret < 0:
                        if sr.ret != s.SOAPY_SDR_TIMEOUT:
                            raise RuntimeError(f"writeStream: {s.errToStr(sr.ret)}")
                        continue
                    if n_out == 0 and i == 0:
                        log["t_first_write"] = pc()
                    i += sr.ret
                n_out += len(buf)
            # the driver sends full 131072-sample buffers only: without this padding the last partial buffer (up to 44 ms of the burst
            # at x13) never leaves the host (found with a frequency staircase, task 0038 item 3)
            pad = (-n_out) % TX_BUFFER
            if pad:
                d.writeStream(st, [np.zeros(pad, np.complex64)], pad, timeoutUs=1_000_000)
                n_out += pad
            log["t_last_write"] = pc()
            time.sleep(max(0.0, n_out / fs - (pc() - t0)) + self.tail_s)
        finally:
            d.deactivateStream(st)
            d.closeStream(st)
            tx.mute()
            log["t_tx_closed"] = pc()
        self.tx_count += 1
        self._rx_start(log)

    def send(self, x, tag, log):
        if len(x) / FS > MAX_BURST_S:
            raise ValueError(f"burst of {len(x) / FS:.1f} s exceeds the {MAX_BURST_S:g} s limit")
        if np.abs(x).max() > 0.95:
            raise ValueError("digital peak above 0.95 of full scale: refused")
        log["t_api"] = time.perf_counter()
        self._jobs.put((np.asarray(x, complex), log))

    def rx_ready(self):
        return self._started.is_set() and self._jobs.empty()

    def wait_rx_ready(self, timeout=10.0):
        t0 = time.perf_counter()
        while not self.rx_ready():
            if self.error:
                raise RuntimeError(f"HackRF thread failed: {self.error!r}")
            if time.perf_counter() - t0 > timeout:
                raise TimeoutError("HackRF RX did not restart")
            time.sleep(0.001)

    # ---- RX store (same as LimeLoop)
    def now(self):
        return self._count

    def wait(self, n, timeout=30.0):
        t0 = time.time()
        while self._count < n:
            if self.error:
                raise RuntimeError(f"HackRF thread failed: {self.error!r}")
            if time.time() - t0 > timeout:
                raise TimeoutError(f"HackRF RX stalled at {self._count} of {n} samples")
            time.sleep(0.001)

    def rx(self, a, b):
        from analysis import sync
        with self._lock:
            parts = [(s0, x) for s0, x in self._chunks if s0 + len(x) > a and s0 < b]
        if not parts or parts[0][0] > a:
            raise ValueError("samples before the release point requested")
        raw = np.concatenate([x for _, x in parts])[a - parts[0][0]:b - parts[0][0]]
        y, _ = sync.to_baseband(raw, FS, -self.rx_offset, V1.PAYLOAD_RATES[0], 8)
        return y

    def release(self, n):
        with self._lock:
            while self._chunks and self._chunks[0][0] + len(self._chunks[0][1]) <= n:
                self._chunks.popleft()

    def arrival_time(self, n):
        for c, t in self.arrivals:
            if c >= n:
                return t
        return None

    def clock(self):
        return time.perf_counter()

    def host_delay(self, s):
        pass

    def info(self):
        return {"radio": "hackrf", "tx_vga": self.tx_vga, "tx_amp": self.tx_amp, "tx_rms_dbfs": self.tx_rms_dbfs, "rx_gains": self.rx_gains,
                "rx_device_rate": self.factor * FS, "rx_offset": self.rx_offset, "rx_peak_raw": float(self.rx_peak),
                "rx_overflows": self.overflows, "tx_bursts": self.tx_count, "tail_s": self.tail_s, "tx": self.tx.info() if self.tx.dev else None}

    def stop(self):
        self._stop.set()
        if self.thread:
            self.thread.join(15)
            self.thread = None

    def mute(self):
        if self.tx.dev is not None:
            self.tx.mute()

    def close(self):
        self.stop()
        self._final = self.info() if self.tx.dev else None
        self.tx.close()                                 # mutes

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


# ---------------------------------------------------------------------------------------------------------------- fake
class FakeBus:
    """Shared virtual clock (samples at 226.4 kS/s) of the fake stations."""

    def __init__(self):
        self.T = 0
        self.stations = []

    def advance_to(self, T):
        self.T = max(self.T, int(T))


class FakeStation:
    """Software station on a FakeBus: unit path gain to every other station, AWGN of `noise_var` per sample, optional coupling of the
    own TX into the own RX (the Lime: 66 dB). Latencies are configurable (seconds, virtual time):
        tx_delay_s     API call -> first RF sample (Lime: queue / USB; HackRF: RX -> TX switch plus TX start)
        half_duplex    the RX is stopped from the call until the end of the burst + tail_s + rx_restart_s (HackRF; samples sent into the gap
                       are lost and the sample index does not advance)
        chunk_s        RX samples are delivered in chunks of this length counted from the last restart (HackRF: one 256 kB USB transfer
                       = 64 ms at 2.04 MS/s); now() only counts delivered chunks"""

    virtual = True

    def __init__(self, bus, name, noise_var=1e-6, tx_delay_s=0.01, half_duplex=False, tail_s=0.05, rx_restart_s=0.0056, chunk_s=0.0,
                 coupling_db=None, seed=1, path_gain=1.0):
        self.bus, self.name, self.noise_var, self.tx_delay = bus, name, noise_var, int(round(tx_delay_s * FS))
        self.half, self.tail, self.restart = half_duplex, int(round(tail_s * FS)), int(round(rx_restart_s * FS))
        self.chunk, self.coupling, self.seed, self.path_gain = int(round(chunk_s * FS)), coupling_db, seed, path_gain
        self.segs = []                    # (global start, samples)
        self.blind = []                   # (g0, g1) global intervals without RX
        self.rx_floor = 0
        self.arrivals = deque()
        self._noise = {}
        self.error = None
        bus.stations.append(self)

    # index <-> global time
    def _index(self, T):
        return T - sum(max(0, min(b1, T) - b0) for b0, b1 in self.blind if b0 < T)

    def _glob(self, i):
        g = int(i)
        for b0, b1 in sorted(self.blind):
            if g >= b0:
                g += b1 - b0
        return g

    @property
    def rx_epoch(self):
        T = self.bus.T
        ends = [b1 for _, b1 in self.blind if b1 <= T]
        return self._index(max(ends)) if ends else 0

    def _chunked(self, n):
        if not self.chunk:
            return n
        e = self.rx_epoch
        return e + max(0, n - e) // self.chunk * self.chunk

    def now(self):
        return self._chunked(self._index(self.bus.T))

    def wait(self, n):
        n = int(n)
        if self.chunk:
            e = self.rx_epoch
            if n > e:
                n = e + -(-(n - e) // self.chunk) * self.chunk
        if n > 0:
            self.bus.advance_to(self._glob(n - 1) + 1)

    def rx_ready(self):
        return self.bus.T >= max([b1 for _, b1 in self.blind], default=0)

    def wait_rx_ready(self):
        self.bus.advance_to(max([b1 for _, b1 in self.blind], default=0))

    def clock(self):
        return self.bus.T / FS

    def host_delay(self, s):
        self.bus.advance_to(self.bus.T + int(s * FS))

    def arrival_time(self, n):
        g = self._glob(n)
        return (g + (self.chunk or 0)) / FS

    def _add(self, g0, x):
        self.segs.append((int(g0), x))

    def send(self, x, tag, log):
        bus, x = self.bus, np.asarray(x, complex)
        T = bus.T
        Te = T + self.tx_delay
        log["t_api"] = T / FS
        log["t_first_write"], log["t_last_write"] = (T + 40) / FS, (T + 40 + 0.0) / FS
        log["tx_rf_start_virtual"], log["tx_rf_end_virtual"] = Te / FS, (Te + len(x)) / FS
        if self.half:
            b1 = Te + len(x) + self.tail + self.restart
            self.blind.append((T, b1))
            log["t_rx_started"] = b1 / FS
        for o in bus.stations:
            if o is not self:
                o._add(Te, x * o.path_gain)
        if self.coupling is not None and not self.half:
            self._add(Te, x * 10 ** (-self.coupling / 20))

    def _noise_chunk(self, g):
        k = g // 65536
        if k not in self._noise:
            r = np.random.default_rng([self.seed, 0x4E02, k])
            self._noise[k] = np.sqrt(self.noise_var / 2) * (r.standard_normal(65536) + 1j * r.standard_normal(65536))
            self._noise.pop(k - 3, None)
        return self._noise[k]

    def rx(self, a, b):
        a, b = int(a), int(b)
        y = np.zeros(b - a, complex)
        pos = a
        while pos < b:
            g = self._glob(pos)
            nxt = min([b0 for b0, _ in self.blind if b0 > g] + [10 ** 18])
            span = min(b - pos, nxt - g, 65536 - g % 65536)
            if self.noise_var:
                y[pos - a:pos - a + span] = self._noise_chunk(g)[g % 65536:g % 65536 + span]
            for s0, x in self.segs:
                lo, hi = max(g, s0), min(g + span, s0 + len(x))
                if hi > lo:
                    y[pos - a + lo - g:pos - a + hi - g] += x[lo - s0:hi - s0]
            pos += span
        return y

    def release(self, n):
        pass

    def start(self):
        pass

    def mute(self):
        pass

    def close(self):
        pass

    def info(self):
        return {"radio": "fake", "name": self.name}


# ---------------------------------------------------------------------------------------------------------------- pair
class StationPair:
    """Link-test radio made of two stations (see the module docstring). impair: sounder.rx_impair.RxImpair or None; sigma2 / floor:
    {"a": ..., "b": ...} receiver noise (measure_noise); t_proto of the burst comes from the tag (set by analysis.link_test.Link).
    build_rms: digital RMS level (dBFS) of the bursts the caller builds; a station with a tx_rms_dbfs attribute gets them scaled to that level
    (the HackRF level of the operating-point table for its VGA / AMP). wait_ready False: do not wait for the receiver's stream (turn-around test)."""

    def __init__(self, a, b, data_from="a", impair=None, sigma2=None, floor=None, build_rms=None):
        self.st = {"a": a, "b": b}
        self.data_from = data_from
        self.impair, self.sigma2, self.floor = impair, sigma2 or {}, floor or {}
        self.cur_rx = "b" if data_from == "a" else "a"
        self.build_rms = build_rms
        self.wait_ready = True
        self.rel = {"a": 0, "b": 0}
        self.bursts = []
        self.cur = None
        self.wait_ready_s = 0.0
        self.closed = False

    @property
    def R(self):
        return self.st[self.cur_rx]

    def start(self, blocks=None):
        for s in self.st.values():
            s.start()

    def route(self, kind):
        src = self.data_from if kind in ("data", "probe") else ("b" if self.data_from == "a" else "a")
        return src, ("b" if src == "a" else "a")

    def tx(self, samples, tag="tx"):
        kind = tag["kind"] if isinstance(tag, dict) else "data"
        s, r = self.route(kind)
        S, R = self.st[s], self.st[r]
        w0 = R.clock()
        if self.wait_ready and not R.rx_ready():
            R.wait_rx_ready()
        waited = R.clock() - w0
        self.cur_rx = r
        c0 = R.now()
        log = {"kind": kind, "seq": tag.get("seq") if isinstance(tag, dict) else None, "sender": S.name, "receiver": R.name,
               "t_proto": tag.get("t_proto") if isinstance(tag, dict) else None, "rx_index_call": c0, "sender_rx_index_call": S.now(),
               "wait_receiver_ready_s": waited, "n_samples": len(samples), "burst_s": len(samples) / FS}
        self.cur = log
        self.bursts.append(log)
        if self.build_rms is not None and hasattr(S, "tx_rms_dbfs"):
            samples = np.asarray(samples) * 10 ** ((S.tx_rms_dbfs - self.build_rms) / 20)
        S.send(samples, tag, log)
        return c0

    def now(self):
        return self.R.now()

    def wait(self, n, *a, **k):
        self.R.wait(n)

    def rx(self, a, b):
        R = self.R
        y = R.rx(a, b)
        if self.impair is not None and self.cur is not None:
            y, st = self.impair.apply(y, self.sigma2[self.cur_rx], (self.cur.get("t_proto") or 0.0) + 0.5 * self.cur["burst_s"], self.cur_rx,
                                      self.floor.get(self.cur_rx))
            self.cur["impair"] = st
        return y

    def release(self, n):
        self.rel[self.cur_rx] = max(self.rel[self.cur_rx], n)
        self.R.release(n)

    def release_floor(self):
        return max(self.rel[self.cur_rx], self.R.rx_epoch)

    def found(self, index):
        if self.cur is not None:
            self.cur["found_index"] = int(index)
            self.cur["latency_s"] = (index - self.cur["rx_index_call"]) / FS

    def stop(self):
        for s in self.st.values():
            if hasattr(s, "stop"):
                s.stop()

    def close(self):
        """Stop, mute and close both stations (every station is closed even if another fails; the first error is raised at the end).
        Idempotent."""
        if self.closed:
            return
        self.closed = True
        first = None
        for s in self.st.values():
            try:
                if hasattr(s, "stop"):
                    s.stop()
                if hasattr(s, "mute"):
                    s.mute()
            except BaseException as e:  # noqa: BLE001
                first = first or e
            finally:
                try:
                    s.close()
                except BaseException as e:  # noqa: BLE001
                    first = first or e
        if first is not None:
            raise first

    def info(self):
        return {"pair": {k: v.info() for k, v in self.st.items()}, "data_from": self.data_from}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Radios with the channel emulator in the TX path for tasks 0011 parts 2 and 3: the cabled Lime loopback and a software fake.

Common interface (sample indices count RX samples at 226.4 kS/s from the end of the RX settling time):
    start(blocks=None)  begin transmitting. blocks: generator of (tag, samples) (sweeps), or None for the interactive queue
                        (silence when idle, tx() queues bursts)
    tx(samples, tag)    queue a burst, returns now() (interactive mode)
    now()               RX samples received so far (hardware: real time; fake: virtual clock)
    wait(n)             block until now() >= n (fake: advance the virtual clock)
    rx(a, b)            baseband samples [a, b) near 0 Hz at 226.4 kS/s
    release(n)          samples before n are no longer needed (hardware: frees memory)
    record(blocks, duration_s)   start(blocks), the samples of duration_s seconds, stop
    stop(), close(), info()
The emulator (sounder.channel_emu.Emulator) sits between the burst source and the DAC: it sees every TX sample, silence
included, so the fading is a function of absolute TX time. The TX-to-RX pipeline latency of the hardware (tens of
milliseconds to a few hundred) is not modelled by the real class and is configurable (latency_s) in the fake.

FakeLoop: unit-gain channel + AWGN at an average SNR in 34 kHz (mean burst power over noise power in 34 kHz, the
equal-mean-power convention of frame v1: Es/N0 = SNR x 34 kHz / symbol rate). LimeLoop: the circuit of sounder.loopback
(bench switch to loopback, both streams set up before either is activated, TX 1 s before RX starts); untested here
(no hardware access when this was written).
"""
import queue
import threading
import time
from collections import deque

import numpy as np

from . import common as C
from . import frame_v1 as V1
from .channel_emu import emulate_blocks

FS = V1.FS
REF_BW = 34e3
CHUNK = 4096                    # silence block of the interactive TX source, samples
NOISE_CHUNK = 65536


def noise_var(rms_dbfs, snr34_db, fs=FS):
    """Complex noise variance per sample for a burst of mean power 10^(rms_dbfs/10) at SNR snr34_db in 34 kHz."""
    return 10 ** (rms_dbfs / 10) * (fs / REF_BW) / 10 ** (snr34_db / 10)


class FakeLoop:
    """Software loopback: TX source -> emulator -> + AWGN. Virtual time, no sleeping."""

    def __init__(self, rms_dbfs, snr34_db, emulator=None, latency_s=0.0, seed=1, fs=FS, skip_s=0.0):
        self.fs, self.emu, self.latency, self.skip_s = fs, emulator, int(round(latency_s * fs)), skip_s
        self.var = noise_var(rms_dbfs, snr34_db, fs) if snr34_db is not None else 0.0
        self.snr34_db, self.seed = snr34_db, seed
        self._sig = np.zeros(1 << 16, complex)
        self._n = 0
        self._now = 0
        self._q = deque()
        self._src = None
        self._noise = {}

    # ---- TX
    def start(self, blocks=None):
        src = blocks if blocks is not None else self._queue_source()
        self._src = emulate_blocks(src, self.emu, self.skip_s) if self.emu is not None else src

    def _queue_source(self):
        while True:
            if self._q and self._pos() >= self._q[0][0]:
                _, tag, x = self._q.popleft()
                yield tag, x
            else:
                n = CHUNK if not self._q else max(1, min(CHUNK, self._q[0][0] - self._pos()))
                yield None, np.zeros(n, complex)

    def _pos(self):
        return self._n

    def tx(self, samples, tag="tx"):
        self._q.append((self._now + self.latency, tag, np.asarray(samples, complex)))
        return self._now

    def _extend(self, n):
        if self._src is None:
            self.start()
        while self._n < n:
            _, x = next(self._src)
            m = self._n + len(x)
            if m > len(self._sig):
                self._sig = np.r_[self._sig, np.zeros(max(m, 2 * len(self._sig)) - len(self._sig), complex)]
            self._sig[self._n:m] = x
            self._n = m

    # ---- RX
    def now(self):
        return self._now

    def wait(self, n):
        self._now = max(self._now, int(n))

    def _noise_chunk(self, k):
        if k not in self._noise:
            r = np.random.default_rng([self.seed, 0x4E01, k])
            self._noise[k] = np.sqrt(self.var / 2) * (r.standard_normal(NOISE_CHUNK) + 1j * r.standard_normal(NOISE_CHUNK))
            self._noise.pop(k - 3, None)
        return self._noise[k]

    def rx(self, a, b):
        self._extend(b)
        y = self._sig[a:b].copy()
        if self.var:
            for k in range(a // NOISE_CHUNK, (b - 1) // NOISE_CHUNK + 1):
                lo, hi = max(a, k * NOISE_CHUNK), min(b, (k + 1) * NOISE_CHUNK)
                y[lo - a:hi - a] += self._noise_chunk(k)[lo - k * NOISE_CHUNK:hi - k * NOISE_CHUNK]
        return y

    def release(self, n):
        pass

    def record(self, blocks, duration_s):
        self.start(blocks)
        n = int(duration_s * self.fs)
        self.wait(n)
        return self.rx(0, n)

    def stop(self):
        pass

    def close(self):
        pass

    def info(self):
        return {"radio": "fake", "snr34_db": self.snr34_db, "latency_s": self.latency / self.fs, "tx_samples": self._n}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class LimeLoop:
    """Cabled Lime loopback with continuous TX and RX threads (hardware; interface above)."""

    def __init__(self, tx_gain, rms_dbfs, rx_gain=20.0, emulator=None, freq=C.CENTER_FREQ, rx_offset=50e3, settle_s=0.5,
                 use_switch=True, calibration="stored", rx_antenna="Auto"):
        from .lime import RX_STREAM_ARGS, LimeTx
        self.fs, self.emu, self.rx_offset, self.settle = FS, emulator, rx_offset, int(settle_s * FS)
        self.rms_dbfs, self.tx_gain, self.rx_gain = rms_dbfs, tx_gain, rx_gain
        self.sw = None
        self.path = {"path": "not switched"}
        if use_switch:  # selected before the Lime is configured in this process, so the TX is silent while the relays move
            from bench.switch import LOOPBACK_ATTENUATOR_DB, Switch, loss_db
            self.sw = Switch()
            self.path = {**self.sw.select("loopback", mute=lambda: None), "attenuator_db": LOOPBACK_ATTENUATOR_DB,
                         "switch_loss_db": loss_db("loopback", freq)}
        self.radio = LimeTx(calibration=calibration)  # TX gain at minimum from the start
        d = self.dev = self.radio.dev
        self.soapy = self.radio.soapy
        RX = self.RX = self.soapy.SOAPY_SDR_RX
        d.setSampleRate(RX, 0, FS)
        d.setFrequency(RX, 0, freq + rx_offset)
        if rx_antenna:
            d.setAntenna(RX, 0, rx_antenna)
        d.setGain(RX, 0, rx_gain)
        self.radio.configure(FS, freq, tx_gain)
        self.radio.setup_stream()  # both streams exist before either starts (see LimeTx.setup_stream)
        self.rx_stream = d.setupStream(RX, self.soapy.SOAPY_SDR_CF32, [0], RX_STREAM_ARGS)
        self._q = queue.Queue()
        self._chunks = deque()      # (start index, samples) not yet released
        self._count = 0             # RX samples after the settling time
        self._seen = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._threads = []
        self.tx_stats, self.error = {}, None
        self.overflows, self.rx_peak = 0, 0.0
        self.tx_pos = 0
        self.arrivals = deque(maxlen=8192)   # (RX count after the chunk, time.perf_counter() at its arrival)

    # ---- TX
    def _queue_source(self):
        pend = None
        while not self._stop.is_set():
            if pend is None:
                try:
                    pend = self._q.get_nowait()
                except queue.Empty:
                    self.tx_pos += CHUNK
                    yield None, np.zeros(CHUNK, complex)
                    continue
            tag, x = pend
            for i in range(0, len(x), 16384):
                self.tx_pos += len(x[i:i + 16384])
                yield (tag if i == 0 else None), x[i:i + 16384]
            pend = None

    def tx(self, samples, tag="tx"):
        self._q.put((tag, np.asarray(samples, complex)))
        return self.now()

    def start(self, blocks=None):
        src = blocks if blocks is not None else self._queue_source()
        src = emulate_blocks(src, self.emu) if self.emu is not None else src
        self._threads = [threading.Thread(target=self._tx_run, args=(src,), daemon=True)]
        self._threads[0].start()
        time.sleep(1.0)
        self._threads.append(threading.Thread(target=self._rx_run, daemon=True))
        self._threads[1].start()

    def _tx_run(self, src):
        try:
            self.tx_stats = self.radio.transmit(src, 1e9, stop=self._stop.is_set)
        except Exception as e:  # noqa: BLE001
            self.error = e

    def _rx_run(self):
        d, s, st = self.dev, self.soapy, self.rx_stream
        mtu = d.getStreamMTU(st)
        buf = np.empty(mtu, np.complex64)
        d.activateStream(st)
        try:
            while not self._stop.is_set():
                sr = d.readStream(st, [buf], mtu, timeoutUs=1_000_000)
                if sr.ret == s.SOAPY_SDR_OVERFLOW:
                    self.overflows += 1
                    continue
                if sr.ret == s.SOAPY_SDR_TIMEOUT:
                    continue
                if sr.ret < 0:
                    raise RuntimeError(f"readStream: {s.errToStr(sr.ret)}")
                x = buf[:sr.ret].copy()
                if self._seen < self.settle:      # the first ~0.25 s after the RX stream starts carry a large transient
                    skip = min(len(x), self.settle - self._seen)
                    self._seen += skip
                    x = x[skip:]
                if len(x):
                    self.rx_peak = max(self.rx_peak, float(np.abs(x).max()))
                    with self._lock:
                        self._chunks.append((self._count, x))
                        self._count += len(x)
                        self.arrivals.append((self._count, time.perf_counter()))
        except Exception as e:  # noqa: BLE001
            self.error = e
        finally:
            d.deactivateStream(st)
            d.closeStream(st)

    # ---- RX
    def now(self):
        return self._count

    def wait(self, n, timeout=60.0):
        t0 = time.time()
        while self._count < n:
            if self.error:
                raise RuntimeError(f"radio thread failed: {self.error!r}")
            if time.time() - t0 > timeout:
                raise TimeoutError(f"RX stalled at {self._count} of {n} samples")
            time.sleep(0.002)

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

    def record(self, blocks, duration_s):
        self.start(blocks)
        n = int(duration_s * FS)
        self.wait(n, timeout=duration_s + 30)
        y = self.rx(0, n)
        self.stop()
        return y

    def stop(self):
        self._stop.set()
        for t in self._threads:
            t.join(10)
        self._threads = []

    def close(self):
        self.stop()
        self._final = self.info()
        try:
            self.radio.close()
        finally:
            if self.sw:
                self.sw.close()

    def info(self):
        if getattr(self, "_final", None):
            return self._final
        d, RX = self.dev, self.RX
        return {"radio": "lime", "path": self.path, "tx_gain": self.tx_gain, "rx_gain": self.rx_gain, "rms_dbfs": self.rms_dbfs,
                "rx_peak_dbfs": float(20 * np.log10(self.rx_peak + 1e-12)), "rx_overflows": self.overflows,
                "tx_stats": self.tx_stats, "rx": {"frequency": d.getFrequency(RX, 0), "gain": d.getGain(RX, 0)},
                "tx": self.radio.info()}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

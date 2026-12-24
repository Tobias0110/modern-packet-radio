# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""ModemLink: what the KISS server needs of the modem (task 0037), and three backends.

    link.send(frame, next_hop)      queue one KISS data frame (AX.25 bytes) for transmission towards next_hop ('CALL-SSID', '' if unknown)
    link.poll() -> [(frame, meta)]  frames received since the last call, in order; meta: dict (sinr_db, mode, rate, ...)
    link.configure(access)          ChannelAccess settings of the KISS port changed (optional)
    link.set_mode(mode, rate) / set_power(dbm) / set_burst_limits(bytes, airtime_s) / set_min_ack_delay(s) / max_frame / last_rx() / close()     SETHARDWARE support, all optional

Backends
- LoopbackLink: echoes, or delivers to a peer (pair() makes two stations). Optional fixed delay. For protocol tests.
- EmulatedLink / emulated_pair: two stations over a frame-level channel derived from sounder.channel_emu (time-varying Rayleigh):
  the emulator is a sample-level model, so the adapter does not run samples: per frame it reads the complex tap gains of the emulator
  at the frame time, forms Es/N0 = snr_db + 10 log10(sum |g|^2), turns it into a codeword loss probability with a logistic curve through
  the ADR 0014 design threshold of the mode (10 % at the threshold, 1.5 per dB slope; an approximation, not the measured PER curve) and
  delays the frame by the frame v1 burst duration plus the 90 ms exchange overhead of ADR 0016. A frame is lost if any codeword is lost.
  The clock is injectable (tests), the draw is seeded.
- SampleFileLink: the real Python modem on sample files. send() builds frame v1 bursts with sounder.frame_v1 (payload = 2-byte length
  prefix + frame, so that several frames can share one burst; `aggregate` packs frames of the same next hop), poll() writes all pending
  bursts with noise (analysis.synth_v1) to a cf32 file, reads it back and runs analysis.rx_v1.receive; every burst whose codewords pass
  the CRC delivers its frames with the SINR of the payload. Slow (seconds per call), the server calls it in a worker thread.
"""
import heapq
import itertools
import random
import threading
import time
from dataclasses import dataclass

from . import hwprofile, limits


@dataclass
class ChannelAccess:
    """KISS channel-access parameters of one port, in KISS units as received, plus how the modem uses them.

    txdelay (10 ms units), persistence (0-255), slot_time (10 ms units), txtail (10 ms units), full_duplex (bool).
    Mapping (decision for the owner, docs/decisions/0020): persistence and slot time are the p-persistent CSMA of the LBT back-off
    (ADR 0020: after a busy channel wait a slot, transmit with p = (persistence + 1) / 256); TXDELAY is NOT keyed up (the SDR has no PTT
    lead): it is honoured as an extra hold-off only if `honor_txdelay`, otherwise the modem's own turn-around (about 90 ms per exchange,
    ADR 0016) applies; TXtail is ignored (the burst ramp ends the transmission); full duplex never switches LBT off by default
    (ADR 0020: only an explicit logged operator setting): it is stored and reported."""
    txdelay: int = 50
    persistence: int = 63
    slot_time: int = 10
    txtail: int = 1
    full_duplex: bool = False
    honor_txdelay: bool = False
    allow_lbt_off: bool = False

    @property
    def p(self):
        return (self.persistence + 1) / 256.0

    @property
    def slot_s(self):
        return self.slot_time * 0.01

    @property
    def extra_lead_s(self):
        return self.txdelay * 0.01 if self.honor_txdelay else 0.0

    @property
    def lbt(self):
        return not (self.full_duplex and self.allow_lbt_off)


class ModemLink:
    """Interface and shared helpers; subclasses override send / poll."""
    max_burst_bytes = limits.DEFAULT_MAX_BURST_BYTES              # user settings of task 0044 (tnc.limits); instance values after set_burst_limits
    max_burst_airtime_s = limits.DEFAULT_MAX_BURST_AIRTIME_S
    min_ack_delay_s = limits.DEFAULT_MIN_ACK_DELAY_S              # task 0047: set it on both stations of a link

    @property
    def max_frame(self):
        """Bytes of one KISS data frame the link accepts: what fits one burst of `max_burst_bytes` (these simple links have no air-time
        model; RadioLink adds the air-time limit)."""
        return limits.frame_limit_bytes(self.max_burst_bytes)

    def set_burst_limits(self, max_burst_bytes=None, max_burst_airtime_s=None):
        """Set one or both burst limits; False (nothing changed) when outside the ranges of tnc.limits."""
        try:
            b = limits.check_bytes(self.max_burst_bytes if max_burst_bytes is None else max_burst_bytes)
            a = limits.check_airtime(self.max_burst_airtime_s if max_burst_airtime_s is None else max_burst_airtime_s)
        except ValueError:
            return False
        self.max_burst_bytes, self.max_burst_airtime_s = b, a
        return True

    def set_min_ack_delay(self, delay_s):
        """Minimum time from the end of a received data burst to the start of our ACK; False (nothing changed) outside the range."""
        try:
            self.min_ack_delay_s = limits.check_ack_delay(delay_s)
        except ValueError:
            return False
        return True

    hw = hwprofile.PROTOCOL                                       # task 0053 item 3: timing profile of the radio chain (tnc.hwprofile)

    def set_hw_profile(self, hw):
        """Select the hardware timing profile (name, file path or HwProfile) and take its minimum ACK delay as the setting; ValueError if unknown."""
        self.hw = hwprofile.load(hw)
        self.min_ack_delay_s = limits.check_ack_delay(self.hw.min_ack_delay_s)
        return True

    profile = None                                                # task 0048 item 6(g): None (no rate book), else 'fixed' / 'mobile' / 'auto' / 'legacy' (tnc.ratestart, task 0051)

    def set_profile(self, name):
        """Station profile ('fixed' / 'mobile' / 'auto' / 'legacy'; None = legacy); False when unknown."""
        if name not in (None, "fixed", "mobile", "auto", "legacy"):
            return False
        self.profile = name
        return True

    def set_peer_profile(self, peer, name):
        """Per-peer override of the effective profile of the link to `peer` (callsign text); links without a rate book refuse."""
        return False

    def peer_profile(self, peer):
        """(effective profile, source 'local' / 'override' / 'detector', age of the estimate in s or None) or None (no rate book)."""
        return None

    def __init__(self):
        self._last_rx = None
        self.mode, self.rate, self.power_dbm = None, None, None   # None: automatic (rate controller) / unchanged
        self.access = ChannelAccess()

    def send(self, frame, next_hop):
        raise NotImplementedError

    def poll(self):
        raise NotImplementedError

    def configure(self, access):
        self.access = access

    def set_mode(self, mode, rate):
        """mode: ladder index or None (auto); rate: symbol-rate index or None (auto). Returns True if accepted."""
        self.mode, self.rate = mode, rate
        return True

    def set_power(self, dbm):
        self.power_dbm = dbm
        return True

    def last_rx(self):
        """meta dict of the last received frame (sinr_db, mode, rate, seq) or None."""
        return self._last_rx

    def close(self):
        pass

    def _note(self, meta):
        self._last_rx = dict(meta)


class LoopbackLink(ModemLink):
    """Frames sent are received again by `peer` (default: itself = echo) after `delay_s`. Thread-safe."""

    def __init__(self, peer=None, delay_s=0.0, clock=time.monotonic, sinr_db=30.0):
        super().__init__()
        self.peer, self.delay_s, self.clock, self.sinr_db = peer or self, delay_s, clock, sinr_db
        self.sent = []                      # (frame, next_hop) log
        self._q, self._seq, self._lock = [], itertools.count(), threading.Lock()

    @classmethod
    def pair(cls, **kw):
        a, b = cls(**kw), cls(**kw)
        a.peer, b.peer = b, a
        return a, b

    def send(self, frame, next_hop):
        self.sent.append((bytes(frame), next_hop))
        with self.peer._lock:
            heapq.heappush(self.peer._q, (self.clock() + self.delay_s, next(self.peer._seq), bytes(frame)))

    def poll(self):
        out, now = [], self.clock()
        with self._lock:
            while self._q and self._q[0][0] <= now:
                _, i, f = heapq.heappop(self._q)
                meta = {"sinr_db": self.sinr_db, "mode": self.mode, "rate": self.rate, "seq": i & 0xFFFF}
                self._note(meta)
                out.append((f, meta))
        return out


def burst_airtime_s(n_user, mode="QPSK 1/2", rate=0):
    """Duration of a frame v1 burst with n_user user bytes in `mode` (name or ladder id) at payload rate index `rate`: `airtime.burst_s`, the exact
    burst (preamble, header with its pilots, training, payload with pilots, both tails; task 0088 A.2: until then this function left out the header
    pilots and the tails)."""
    from modem import fec

    from . import airtime          # lazy: numpy (the KISS server imports this module without it)
    return airtime.burst_s(n_user, fec.mode(mode)["id"], rate)


EXCHANGE_OVERHEAD_S = hwprofile.PROTOCOL.exchange_overhead_s          # alias of the protocol preset: ta_s + ack_s per exchange on top of the exact burst (task 0088)


class EmulatedLink(LoopbackLink):
    """One end of a frame-level emulated channel (see emulated_pair)."""

    def __init__(self, emu, snr_db, mode="QPSK 1/2", rate=0, seed=1, clock=time.monotonic, t0=None, fading_time_scale=1.0):
        super().__init__(clock=clock)
        from modem import olla
        self.emu, self.snr_db, self.mode_name, self.rate_idx = emu, snr_db, mode, rate
        self.thr = olla.DESIGN_DB[mode]
        self.rng, self.t0, self.scale = random.Random(seed), clock() if t0 is None else t0, fading_time_scale
        self.stats = {"sent": 0, "lost": 0}

    def loss_probability(self, n_bytes, t):
        """Probability that a frame of n_bytes sent at time t (s since t0) is lost."""
        import numpy as np
        from sounder import frame_v1 as F
        g = self.emu.gain_at([t * self.scale])[0]
        es = self.snr_db + 10 * np.log10(max(float(np.sum(np.abs(g) ** 2)), 1e-9))
        p = 1.0 / (1.0 + np.exp(1.5 * (es - self.thr) + np.log(9.0)))
        n_cw = len(F.codeword_sizes(F.payload_length(n_bytes + 2)))
        return float(1.0 - (1.0 - p) ** n_cw)

    def send(self, frame, next_hop):
        self.sent.append((bytes(frame), next_hop))
        self.stats["sent"] += 1
        now = self.clock()
        if self.rng.random() < self.loss_probability(len(frame), now - self.t0):
            self.stats["lost"] += 1
            return
        delay = burst_airtime_s(len(frame) + 2, self.mode_name, self.rate_idx) + self.hw.exchange_overhead_s     # latency: exact burst + TA + ACK
        with self.peer._lock:
            heapq.heappush(self.peer._q, (now + delay, next(self.peer._seq), bytes(frame)))

    def poll(self):
        from modem import fec
        out = super().poll()
        for _, m in out:
            m["sinr_db"] = self.snr_db
            m["mode"], m["rate"] = fec.mode(self.mode_name)["id"], self.rate_idx
        if out:
            self._note(out[-1][1])
        return out


def emulated_pair(snr_db=20.0, fd_hz=5.0, profile=None, seed=1, mode="QPSK 1/2", rate=0, clock=time.monotonic, fading_time_scale=1.0):
    """Two EmulatedLink stations over independent fading emulators (one per direction). fading_time_scale > 1 runs the fading faster than real time."""
    from sounder.channel_emu import Emulator
    t0 = clock()
    mk = lambda s: EmulatedLink(Emulator(226_400.0, fd_hz, s, profile), snr_db, mode, rate, s, clock, t0, fading_time_scale)  # noqa: E731
    a, b = mk(seed), mk(seed + 1000)
    a.peer, b.peer = b, a
    return a, b


class SampleFileLink(ModemLink):
    """The Python modem on sample files, see the module docstring. Both directions go through the same object (a station talking to
    itself through the channel): use two instances with a shared directory only if frames are copied by the test."""
    max_frame = 496 - 2             # one codeword; more would need several codewords (frame v1 allows 7936 user bytes per burst)

    def __init__(self, workdir, callsign="OE3TEC", mode="QPSK 1/2", symbol_rate=28300, esn0_db=20.0, aggregate=False, seed=1):
        super().__init__()
        from pathlib import Path
        self.dir, self.call, self.mode_name, self.symbol_rate, self.esn0, self.aggregate = Path(workdir), callsign, mode, symbol_rate, esn0_db, aggregate
        self.dir.mkdir(parents=True, exist_ok=True)
        self.seed, self.seq, self.nfile = seed, 0, 0
        self._pending, self._lock = [], threading.Lock()
        self.files = []

    def send(self, frame, next_hop):
        if len(frame) > self.max_frame:
            raise ValueError("frame longer than one codeword")
        with self._lock:
            self._pending.append((bytes(frame), next_hop))

    def _groups(self, pending):
        if not self.aggregate:
            return [[p] for p in pending]
        groups = []
        for p in pending:                   # same next hop as the previous frame and room in 16 codewords: share the burst; order kept
            if groups and groups[-1][-1][1] == p[1] and sum(len(f) + 2 for f, _ in groups[-1]) + len(p[0]) + 2 <= 7000:
                groups[-1].append(p)
            else:
                groups.append([p])
        return groups

    def poll(self):
        import numpy as np
        from analysis import rx_v1, synth_v1
        from sounder import frame_v1 as F
        with self._lock:
            pending, self._pending = self._pending, []
        if not pending:
            return []
        bursts = []
        for g in self._groups(pending):
            user = b"".join(len(f).to_bytes(2, "big") + f for f, _ in g)
            h = F.Header(source=self.call, dest=F.callsign_hash(g[0][1]) if g[0][1] else F.BROADCAST, seq=self.seq)
            self.seq = (self.seq + 1) & 0xFFFF
            bursts.append(F.build_burst(h, user, self.mode if self.mode is not None else self.mode_name,
                                        F.PAYLOAD_RATES[self.rate] if self.rate is not None else self.symbol_rate))
        y, _ = synth_v1.recording(bursts, self.esn0, seed=self.seed + self.nfile)
        path = self.dir / f"tnc_{self.nfile:05d}.cf32"
        self.nfile += 1
        np.asarray(y, np.complex64).tofile(path)
        self.files.append(path)
        got = rx_v1.receive(np.fromfile(path, np.complex64).astype(complex), test_payload=False)
        out = []
        for b in sorted((b for b in got if b["hdr_ok"] and b.get("pay_ok")), key=lambda b: b["start"]):
            user, i = b["payload"], 0
            meta = {"sinr_db": b.get("sinr_pay_db"), "mode": b["header"].mode, "rate": b["header"].rate, "seq": b["header"].seq,
                    "source": b["header"].source}
            while i + 2 <= len(user):
                n = int.from_bytes(user[i:i + 2], "big")
                if i + 2 + n > len(user):
                    break
                out.append((user[i + 2:i + 2 + n], dict(meta)))
                i += 2 + n
        if out:
            self._note(out[-1][1])
        return out

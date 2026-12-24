# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Burst aggregation study for the KISS TNC (task 0037 item 4).  Python 3, NumPy; sweeps through modem.parallel (--jobs).

    python3 -m sim.tnc_aggregate [--jobs N] [--out analysis/results/tnc_aggregate_20261030] [--seeds 24] [--quick]

What is modelled (assumptions are repeated in the result markdown and in docs/tnc-design.md)
  Airtime   frame v1 layout functions (sounder.frame_v1): preamble + header at 7.075 ksym/s, training + payload at the payload rate,
            codewords of at most 496 user bytes + CRC-32 (equal split), pilots every 16 symbols; header-only ACK burst = 39 ms.
            Per exchange: data burst + TA (14.2 ms, all turn-arounds) + ACK burst (tnc.airtime; task 0088: one definition, the
            former "90 ms overhead" only set TA here).  Half duplex, one shared medium, ideal channel access.
  Loss      per codeword p = 1 / (1 + exp(1.5 (EsN0 - thr) + ln 9)): 10 % at the ADR 0014 design threshold of the mode, 1.5 per dB
            (same curve as tnc.links.EmulatedLink; an approximation, not the measured PER curve).  EsN0 = snr34 + 10 log10(34 kHz / Rs)
            (olla convention, constant SNR, no fading).  Header / ACK bursts use the same curve with QPSK 1/2 at 7.075 ksym/s.
  TNC TX    queue per station; a burst takes the frames of ONE next hop (broadcast frames: group B, base mode, never mixed), in order,
            up to max_bytes / max_air_s; policy 'single' sends one frame per burst.  No waiting for more frames.  Hop choice: oldest
            queued frame, or (prio) the hop that has an urgent S / U frame.  Packing: 'straddle' (2-byte length prefix per frame, frames may
            cross codewords) or 'nostraddle' (first fit, frames never cross; codewords padded to equal size).  Delivery rule on loss:
            'all' (burst atomic, no partial delivery), 'part' (frames wholly in good codewords are delivered: needs nostraddle, or straddle
            with a 2-byte first-frame offset per codeword).  Radio ACK (rack): header-only ACK with codeword bitmap after every burst, failed
            codewords repeated at once (retry_max), whole burst repeated when header or ACK is lost, timeout = turn-around + ACK airtime.
  Rate      modem.olla.Olla (real controller; margin 1 dB start) with feedback only when rack is on; otherwise a fixed option.
  AX.25     one connected transfer A -> B: window k, paclen, go-back-N, REJ, T1 = clamp(2 SRT, t1_min, t1_max) (SRT initial 2.5 s,
            7/8 filter, Karn), doubling on timeout, T2 delayed acknowledgement, P bit on the last frame of a window optional.
  Replay    trace driven: only the 'tx' events of a synthetic trace enter the TNC queue at their recorded times (the 9600-baud pacing of
            the trace stays; received frames do not occupy the channel here); lossless.
"""
import argparse
import heapq
import itertools
import json
import math
import os
import random
import sys
from dataclasses import dataclass, field, replace
from functools import lru_cache

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from modem import olla                                    # noqa: E402
from modem.parallel import add_jobs_argument, pmap, spawn_seeds   # noqa: E402
from sounder import frame_v1 as F                         # noqa: E402
from tnc import trace as tnctrace                         # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# One exchange definition (task 0088 A.1): the timing constants come from tnc.airtime (exact burst + TA + ACK; this study always counted it so,
# its former 90 ms only fixed TA). Until task 0088 its own copies were 90 ms and a 2.3 ms tail.
from tnc import airtime as _airtime                       # noqa: E402
EXCHANGE_OVERHEAD_S = _airtime.EXCHANGE_OVERHEAD_S        # TA + ACK (53.2 ms)
SLOPE_PER_DB = 1.5
CW_USER = F.MAX_CW_BYTES - F.CRC_BYTES      # 496
HDR_SYMS = len(F.insert_pilots(np.zeros(F.HEADER_SYMBOLS), 2))   # 196 with pilots
BASE = [o for o in olla.design_options() if o.mode == 0][-1]      # QPSK 1/2 at 7.075 ksym/s (last rate in the list)
DESIGN = olla.design_options()
BCAST = "*broadcast"


# ------------------------------------------------------------------ airtime
@lru_cache(maxsize=None)
def burst_s(n_user, mode, rate):
    """Air time of a frame v1 data burst with n_user user bytes in ladder mode id `mode` at symbol-rate index `rate`."""
    md = F.fec.mode(mode)
    n_data = F.payload_layout(F.payload_length(n_user), md)["n_data"]
    n_pay = len(F.pilot_mask(n_data))
    return (F.PREAMBLE_LEN + HDR_SYMS) / F.BASE_RATE + (F.TRAIN_LEN + n_pay) / F.PAYLOAD_RATES[rate] + _airtime.tail_s(rate)


ACK_S = _airtime.ACK_S               # header-only burst (39.01 ms)
TA_S = _airtime.TA_S                 # all turn-arounds of one exchange (14.20 ms)


def codeword_user_sizes(n_user):
    return [s - F.CRC_BYTES for s in F.codeword_sizes(F.payload_length(n_user))]


# ------------------------------------------------------------------ loss model
def esn0(snr34, symbol_rate):
    return snr34 + 10 * math.log10(olla.REF_BW / symbol_rate)


def cw_per(thr_db, es_db):
    return 1.0 / (1.0 + math.exp(SLOPE_PER_DB * (es_db - thr_db) + math.log(9.0)))


def option_for(snr34, margin=3.0):
    """Fixed option the controller would pick for a known SNR and margin (Olla.choose with a given estimate)."""
    o = olla.Olla(DESIGN, margin=margin)
    o.est = snr34
    return o.choose()


def margin_for_cw_per(p):
    """dB above the threshold at which the codeword PER is p."""
    return (math.log(1.0 / p - 1.0) - math.log(9.0)) / SLOPE_PER_DB


# ------------------------------------------------------------------ frames, packing
@dataclass
class QF:
    t: float                 # time written by the host
    n: int                   # AX.25 frame length
    hop: str                 # next hop key
    kind: str = "I"          # I, RR, REJ, SABM, UA, DISC, UI ...
    meta: object = None
    seq: int = 0

    @property
    def urgent(self):
        return self.kind not in ("I", "UI")

    @property
    def bcast(self):
        return self.kind == "UI"


def layout(lens, pack):
    """(n_user, spans) for frames of the given lengths (AX.25 bytes). spans[i] = tuple of codeword indices frame i touches.
    pack: 'straddle' (2-byte length prefix per frame, frames run on across codewords), 'offset' (the same plus a 2-byte offset of the
    first frame start at the head of every codeword), 'nostraddle' (first fit, frames never cross a codeword, codewords padded to
    equal size; falls back to 'straddle' if a frame does not fit one codeword)."""
    if pack == "nostraddle" and all(n + 2 <= CW_USER for n in lens):
        bins, cur = [[]], 0
        for i, n in enumerate(lens):
            if cur + n + 2 > CW_USER:
                bins.append([])
                cur = 0
            bins[-1].append(i)
            cur += n + 2
        k = len(bins)
        s = max(sum(lens[i] + 2 for i in b) for b in bins)
        while len(codeword_user_sizes(k * s)) != k:
            s += 1
        spans = [None] * len(lens)
        for ci, b in enumerate(bins):
            for i in b:
                spans[i] = (ci,)
        return k * s, spans
    off = 2 if pack == "offset" else 0
    body = sum(n + 2 for n in lens)
    n_user = body
    for _ in range(6):                       # the offset fields add bytes and may add a codeword
        total = body + off * len(codeword_user_sizes(n_user))
        if total == n_user:
            break
        n_user = total
    sizes = codeword_user_sizes(n_user)
    bounds = np.cumsum([0] + [s - off for s in sizes])      # frame bytes held by each codeword
    spans, pos = [], 0
    for n in lens:
        a, b = pos, pos + n + 2
        first = int(np.searchsorted(bounds, a, side="right") - 1)
        last = int(np.searchsorted(bounds, b - 1, side="right") - 1)
        spans.append(tuple(range(first, min(last, len(sizes) - 1) + 1)))
        pos = b
    return n_user, spans


def survivors(spans, ok_cws, delivery, n_cw):
    """Indices of frames delivered, in order, given the set of codewords received correctly."""
    if delivery == "all":
        return list(range(len(spans))) if len(ok_cws) == n_cw else []
    return [i for i, sp in enumerate(spans) if all(c in ok_cws for c in sp)]


# ------------------------------------------------------------------ parameters
@dataclass
class P:
    agg: bool = True
    max_bytes: int = 2048
    max_air_s: float = 3.0
    pack: str = "straddle"            # straddle | offset | nostraddle
    delivery: str = "all"            # all | part
    prio: bool = True
    rack: bool = False
    retry_max: int = 3
    rate_ctrl: str = "fixed"         # fixed | olla
    snr34: float = 24.0
    margin: float = 3.0
    rx_latency_s: float = 0.05       # end of burst -> KISS port of the receiver (requirement, not measured)
    access_delay_s: float = 0.0
    prep_s: float = 0.01             # TNC hold-off between the first queued frame and the start of the burst (LBT sensing, burst build)
    # AX.25
    paclen: int = 256
    window: int = 4
    t1_min: float = 3.0
    t1_max: float = 30.0
    t2: float = 1.5
    poll_last: bool = False
    total_bytes: int = 16384
    snr_steps: tuple = ()             # ((t_s, snr34), ...): SNR changes
    hop_snr: dict = field(default_factory=dict)
    force: tuple = None               # (mode, rate) fixed option
    lossless: bool = False
    bcast_base: bool = True           # broadcast frames: own group, base mode
    max_time_s: float = 1800.0


# ------------------------------------------------------------------ simulator
class Station:
    def __init__(self, name):
        self.name, self.queue, self.host = name, [], None
        self.olla = {}                 # hop -> Olla


class Sim:
    def __init__(self, p, seed=1, stations=("A", "B")):
        self.p, self.rng = p, random.Random(seed)
        self.now, self.ev, self.cnt = 0.0, [], itertools.count()
        self.st = {n: Station(n) for n in stations}
        self.busy_until, self.kick_at = 0.0, None
        self.stats = dict(bursts=0, ack_bursts=0, retries=0, frames=0, air_s=0.0, frames_per_burst=[], lat=[], lat_urgent=[],
                          lat_hop={}, cw_sent=0, cw_lost=0, gave_up=0, mode_changes=0, mixed_hop_bursts=0, bytes_air=0)
        self.last_opt = {}
        self.log = []

    def at(self, t, fn, *a):
        heapq.heappush(self.ev, (t, next(self.cnt), fn, a))

    def snr(self, hop):
        s = self.p.hop_snr.get(hop, self.p.snr34)
        for t, v in self.p.snr_steps:
            if self.now >= t:
                s = v
        return s

    def option(self, stn, key):
        if key == BCAST and self.p.bcast_base:
            return BASE
        if self.p.force is not None:
            return [o for o in DESIGN if (o.mode, o.rate) == tuple(self.p.force)][0]
        if self.p.rate_ctrl == "fixed":
            return option_for(self.p.hop_snr.get(key, self.p.snr34), self.p.margin)      # chosen once, no feedback
        o = stn.olla.get(key)
        if o is None:
            o = stn.olla[key] = olla.Olla(DESIGN, margin=1.0)
            o.est = self.snr(key)
        return o.choose()

    # -- host -> TNC
    def host_tx(self, name, qf):
        qf.t = self.now
        self.st[name].queue.append(qf)
        self.kick()

    def kick(self):
        if self.now < self.busy_until:
            if self.kick_at != self.busy_until:
                self.kick_at = self.busy_until
                self.at(self.busy_until, self._kick_fire)
            return
        ready = [s for s in self.st.values() if s.queue]
        if not ready:
            return
        stn = min(ready, key=lambda s: s.queue[0].t)
        start = stn.queue[0].t + self.p.prep_s
        if start > self.now + 1e-12:
            if self.kick_at is None or start < self.kick_at:
                self.kick_at = start
                self.at(start, self._kick_fire)
            return
        self._exchange(stn)

    def _kick_fire(self):
        self.kick_at = None
        self.kick()

    def _select(self, stn):
        p, q = self.p, stn.queue
        head = q[0]
        if p.prio:
            for f in q:
                if f.urgent:
                    head = f
                    break
        gk = (lambda f: BCAST if (f.bcast and p.bcast_base) else f.hop)
        key = gk(head)
        members = [f for f in q if gk(f) == key]
        if not p.agg:
            return key, [members[0]]
        opt = self.option(stn, key)
        take, tot = [], 0
        for f in members:
            if take and (tot + f.n + 2 > p.max_bytes or burst_s(tot + f.n + 2, opt.mode, opt.rate) > p.max_air_s):
                break
            take.append(f)
            tot += f.n + 2
        return key, take

    def _exchange(self, stn):
        p, rng, S = self.p, self.rng, self.stats
        key, frames = self._select(stn)
        for f in frames:
            stn.queue.remove(f)
        opt = self.option(stn, key)
        prev = self.last_opt.get((stn.name, key))
        if prev is not None and prev != (opt.mode, opt.rate):
            S["mode_changes"] += 1
        self.last_opt[(stn.name, key)] = (opt.mode, opt.rate)
        lens = [f.n for f in frames]
        n_user, spans = layout(lens, p.pack)
        n_cw = len(codeword_user_sizes(n_user))
        sizes = codeword_user_sizes(n_user)
        snr = self.snr(key) if key != BCAST else p.snr34
        pcw = 0.0 if p.lossless else cw_per(opt.threshold_db, esn0(snr, opt.symbol_rate))
        phdr = 0.0 if p.lossless else cw_per(BASE.threshold_db, esn0(snr, BASE.symbol_rate))
        peer = [s for s in self.st.values() if s is not stn][0]
        t = self.now + p.access_delay_s
        S["frames"] += len(frames)
        S["frames_per_burst"].append(len(frames))
        got, pending, attempts = set(), set(range(n_cw)), 0
        t_full = t_last = None
        while True:
            attempt_user = n_user if len(pending) == n_cw else max(1, sum(sizes[c] for c in pending))
            d = burst_s(attempt_user, opt.mode, opt.rate)
            S["bursts"] += 1
            S["air_s"] += d
            S["bytes_air"] += attempt_user
            S["retries"] += attempts > 0
            cws = sorted(pending)
            S["cw_sent"] += len(cws)
            hdr_ok = rng.random() >= phdr
            cw_ok = {c: rng.random() >= pcw for c in cws}
            S["cw_lost"] += sum(not v for v in cw_ok.values())
            t += d
            t_last = t
            if hdr_ok:
                got |= {c for c, v in cw_ok.items() if v}
                if len(got) == n_cw and t_full is None:
                    t_full = t
            if not p.rack:
                break
            ack_ok = hdr_ok and rng.random() >= phdr
            if ack_ok:
                S["bursts"] += 1
                S["ack_bursts"] += 1
                S["air_s"] += ACK_S
                t += TA_S + ACK_S
            else:
                t += TA_S + ACK_S + 0.005          # time-out: the ACK slot passed without an ACK
            if p.rate_ctrl == "olla" and key != BCAST:
                stn.olla[key].update(ack_ok, [cw_ok[c] for c in cws] if ack_ok else (),
                                     snr34_db=self.snr(key) + rng.gauss(0, 1.0) if ack_ok else None)
            if ack_ok:
                pending = {c for c, v in cw_ok.items() if not v}
                if not pending:
                    break
            attempts += 1
            if attempts > p.retry_max:
                S["gave_up"] += 1
                break
        self.busy_until = t if p.rack else t + TA_S / 2
        at = (t_full if t_full is not None else t_last) + p.rx_latency_s
        for i in survivors(spans, got, p.delivery, n_cw):
            f = frames[i]
            self.at(at, self._deliver, peer, f)
            S["lat"].append(at - f.t)
            if f.urgent:
                S["lat_urgent"].append(at - f.t)
            S["lat_hop"].setdefault(f.hop, []).append(at - f.t)
        self.at(self.busy_until, self._kick_fire)

    def _deliver(self, peer, f):
        if peer.host is not None:
            peer.host.on_frame(f)

    def run(self, until=None, done=lambda: False):
        until = self.p.max_time_s if until is None else until
        while self.ev and not done():
            t, _, fn, a = heapq.heappop(self.ev)
            if t > until:
                break
            self.now = max(self.now, t)
            fn(*a)


# ------------------------------------------------------------------ AX.25 endpoints (one-way transfer A -> B)
class Sender:
    """AX.25 sender as in the 2.2 SDL (and as Tinybox's link layer, read 2026-10-30): no poll bit on I frames; T1 expiry -> enquiry
    (RR, P=1), the answer (RR, F=1) triggers go-back-N from its N(R); REJ -> go-back-N; T1 = clamp(2 SRT) with back-off x2 per retry
    (Tinybox: SRT x 4, x 8, x 8 ...; here doubling to t1_max)."""

    def __init__(self, sim, name, peer, p):
        self.sim, self.name, self.peer, self.p = sim, name, peer, p
        self.nframes = -(-p.total_bytes // p.paclen)
        self.vs = self.va = 0
        self.sent_t, self.retx = {}, set()
        self.srt, self.t1_tok, self.t1_run, self.recovery = 2.5, 0, False, False
        self.t1_cur = self._t1()
        self.t_start = self.t_end = None
        self.sim.st[name].host = self
        self.s_frames = self.s_retx_frames = self.s_t1 = self.s_rej = 0

    def _t1(self):
        return min(self.p.t1_max, max(self.p.t1_min, 2 * self.srt))

    def pump(self):
        p = self.p
        if self.recovery:
            return
        while self.vs < self.nframes and self.vs - self.va < p.window:
            last_of_window = (self.vs + 1 - self.va == p.window) or self.vs == self.nframes - 1
            self._send(self.vs, poll=p.poll_last and last_of_window)
            self.vs += 1
        if self.vs > self.va and not self.t1_run:
            self._start_t1()

    def _send(self, ns, poll=False, retx=False):
        n = self.p.paclen + 16 if ns < self.nframes - 1 or self.p.total_bytes % self.p.paclen == 0 else self.p.total_bytes % self.p.paclen + 16
        if self.t_start is None:
            self.t_start = self.sim.now
        if retx:
            self.retx.add(ns)
            self.s_retx_frames += 1
        else:
            self.sent_t[ns] = self.sim.now
        self.s_frames += 1
        self.sim.host_tx(self.name, QF(0, n, self.peer, "I", meta=(ns, poll)))

    def _start_t1(self):
        self.t1_run = True
        self.t1_tok += 1
        self.sim.at(self.sim.now + self.t1_cur, self._t1_fire, self.t1_tok)

    def _stop_t1(self):
        self.t1_run = False
        self.t1_tok += 1

    def _t1_fire(self, tok):
        if tok != self.t1_tok or self.va >= self.nframes:
            return
        self.s_t1 += 1
        self.t1_cur = min(self.p.t1_max, self.t1_cur * 2)
        self.recovery = True
        self.sim.host_tx(self.name, QF(0, 15, self.peer, "RR", meta=("poll", 0)))        # enquiry, P = 1
        self._start_t1()

    def _go_back(self, nr):
        for ns in range(nr, self.vs):
            self._send(ns, retx=True)

    def on_frame(self, f):
        kind, nr = f.kind, f.meta
        if kind not in ("RR", "REJ"):
            return
        now = self.sim.now
        final = self.recovery and kind == "RR"
        if nr > self.va:
            if (nr - 1) not in self.retx and (nr - 1) in self.sent_t:
                self.srt = 0.875 * self.srt + 0.125 * (now - self.sent_t[nr - 1])
            self.va = nr
            self.t1_cur = self._t1()
            self._stop_t1()
            if self.va >= self.nframes:
                self.t_end = now
                return
            if self.vs > self.va:
                self._start_t1()
        if kind == "REJ" or final:
            if kind == "REJ":
                self.s_rej += 1
            self.recovery = False
            self._go_back(self.va)
            self._stop_t1()
            if self.vs > self.va:
                self._start_t1()
        self.pump()


class Receiver:
    """Acknowledgement after T2 of quiet (Tinybox: the timer restarts with every received I frame), at once on a poll."""

    def __init__(self, sim, name, peer, p):
        self.sim, self.name, self.peer, self.p = sim, name, peer, p
        self.vr, self.t2_tok, self.rej_sent = 0, 0, None
        self.sim.st[name].host = self
        self.s_rr = self.s_rej = 0

    def _ack(self, kind="RR"):
        self.s_rr += kind == "RR"
        self.s_rej += kind == "REJ"
        self.sim.host_tx(self.name, QF(0, 15, self.peer, kind, meta=self.vr))

    def _arm_t2(self):
        self.t2_tok += 1
        self.sim.at(self.sim.now + self.p.t2, self._t2, self.t2_tok)

    def on_frame(self, f):
        if f.kind == "RR" and isinstance(f.meta, tuple):                 # enquiry
            self.t2_tok += 1
            self._ack()
            return
        if f.kind != "I":
            return
        ns, poll = f.meta
        if ns == self.vr:
            self.vr += 1
            self.rej_sent = None
            if poll:
                self.t2_tok += 1
                self._ack()
            else:
                self._arm_t2()
        elif ns > self.vr:
            if self.rej_sent != self.vr:
                self.rej_sent = self.vr
                self.t2_tok += 1
                self._ack("REJ")
        else:                                        # duplicate: acknowledge after T2
            self._arm_t2()

    def _t2(self, tok):
        if tok == self.t2_tok:
            self._ack()


def transfer(p, seed=1):
    sim = Sim(p, seed)
    snd, rcv = Sender(sim, "A", "B", p), Receiver(sim, "B", "A", p)
    sim.at(0.0, snd.pump)
    sim.run(done=lambda: snd.t_end is not None)
    S = sim.stats
    ok = snd.t_end is not None
    dur = (snd.t_end if ok else p.max_time_s) - (snd.t_start or 0.0)
    acked = min(snd.va * p.paclen, p.total_bytes)
    kb = max(acked, 1) / 1000.0
    return dict(done=ok, duration_s=dur, goodput_bps=8 * acked / dur if dur > 0 else 0.0, bursts=S["bursts"], ack_bursts=S["ack_bursts"],
                bursts_per_kB=S["bursts"] / kb, ax25_rr_per_kB=rcv.s_rr / kb, acks_per_kB=(rcv.s_rr + S["ack_bursts"]) / kb,
                air_s=S["air_s"], air_util=S["air_s"] / dur if dur > 0 else 0.0, t1_timeouts=snd.s_t1, rej=snd.s_rej,
                retx_frames=snd.s_retx_frames, frames_sent=snd.s_frames, retries=S["retries"], gave_up=S["gave_up"],
                mean_frames_per_burst=float(np.mean(S["frames_per_burst"])) if S["frames_per_burst"] else 0.0,
                cw_loss=S["cw_lost"] / max(1, S["cw_sent"]), mode_changes=S["mode_changes"])


# ------------------------------------------------------------------ trace replay
def _pct(v, q):
    return float(np.percentile(v, q)) if len(v) else 0.0


def replay(events, p, seed=1):
    """Feed the 'tx' events of a trace to the TNC of station A; lossless; returns burst and latency statistics."""
    sim = Sim(replace(p), seed)
    qfs = []
    for e in events:
        if e["dir"] != "tx" or e["type"] in ("K", "X"):
            continue
        kind = {"I": "I", "UI": "UI", "S": e["sub"] or "RR", "U": e["sub"] or "U"}[e["type"]]
        qfs.append((e["t_s"], QF(0, e["len"], e["hop"] or e["peer"], kind)))
    for t, qf in qfs:
        sim.at(t, sim.host_tx, "A", qf)
    sim.run(until=1e9)
    S, n = sim.stats, len(qfs)
    kbytes = sum(q.n for _, q in qfs) / 1000.0
    dur = (qfs[-1][0] - qfs[0][0]) if n > 1 else 1.0
    out = dict(frames=n, kbytes=kbytes, bursts=S["bursts"], bursts_per_kB=S["bursts"] / max(kbytes, 1e-9), air_s=S["air_s"],
               air_util=S["air_s"] / max(dur, 1e-9), frames_per_burst_mean=float(np.mean(S["frames_per_burst"])),
               frames_per_burst_max=int(max(S["frames_per_burst"])), lat_mean_s=float(np.mean(S["lat"])), lat_p50_s=_pct(S["lat"], 50),
               lat_p95_s=_pct(S["lat"], 95), lat_max_s=max(S["lat"]),
               lat_urgent_p95_s=_pct(S["lat_urgent"], 95), lat_urgent_max_s=max(S["lat_urgent"], default=0.0),
               mode_changes=S["mode_changes"])
    out["lat_hop"] = {h: dict(n=len(v), mean_s=float(np.mean(v)), p95_s=_pct(v, 95)) for h, v in S["lat_hop"].items()}
    return out


# ------------------------------------------------------------------ cells for the sweeps
def run_cell(cell):
    kind, params, seed = cell["kind"], P(**cell["p"]), cell["seed"]
    if kind == "transfer":
        return {**cell["tag"], **transfer(params, seed)}
    ev = tnctrace.read_trace(cell["trace"])
    return {**cell["tag"], **replay(ev, params, seed)}


VARIANTS = {                       # name -> P overrides
    "single": dict(agg=False),
    "single+rack": dict(agg=False, rack=True),
    "agg": dict(agg=True, pack="straddle", delivery="all"),
    "agg_nostraddle_part": dict(agg=True, pack="nostraddle", delivery="part"),
    "agg_offset_part": dict(agg=True, pack="offset", delivery="part"),
    "agg+rack": dict(agg=True, rack=True),
}


def mean_rows(rows, keys, metrics):
    """Mean of `metrics` over the rows that agree on `keys` (the seeds)."""
    groups = {}
    for r in rows:
        groups.setdefault(tuple(r[k] for k in keys), []).append(r)
    out = []
    for g, rs in groups.items():
        d = dict(zip(keys, g))
        for m in metrics:
            d[m] = float(np.mean([r[m] for r in rs]))
        d["n"] = len(rs)
        out.append(d)
    return out


TM = ("goodput_bps", "duration_s", "bursts", "ack_bursts", "bursts_per_kB", "acks_per_kB", "air_util", "t1_timeouts", "retries",
      "gave_up", "mean_frames_per_burst", "cw_loss", "retx_frames", "mode_changes", "done")


def opt_by(mode, rate):
    return [o for o in DESIGN if (o.mode, o.rate) == (mode, rate)][0]


def snr_for_cw_per(opt, p):
    """snr34 at which the codeword PER of option opt is p (None: lossless)."""
    return esn0_to_snr34(opt.threshold_db + margin_for_cw_per(p), opt.symbol_rate)


def esn0_to_snr34(es, symbol_rate):
    return es - 10 * math.log10(olla.REF_BW / symbol_rate)


def isolated_latency():
    """One frame on an idle channel: no waiting, so single and aggregating TNC are identical."""
    out = []
    for snr in (28.0, 12.0):
        for n in (15, 128, 272):
            for agg in (False, True):
                r = replay([dict(t_s=0.0, dir="tx", type="I", sub="", len=n, hop="h", peer="h")],
                           P(agg=agg, snr34=snr, lossless=True))
                out.append(dict(snr34=snr, frame_bytes=n, agg=agg, latency_s=r["lat_mean_s"]))
    return out


def hol_microbench():
    """Eight 272-byte frames queue for a slow hop (QPSK 1/2 @ 7.08k, 4.5 s of air time) at t=0; one RR for a fast hop arrives at 0.05 s."""
    out = []
    ev = [dict(t_s=0.0 + 0.001 * i, dir="tx", type="I", sub="", len=272, hop="slow", peer="slow") for i in range(8)]
    ev.append(dict(t_s=0.05, dir="tx", type="S", sub="RR", len=15, hop="fast", peer="fast"))
    for name, kw in (("single, FIFO", dict(agg=False, prio=False)), ("single, urgent hop first", dict(agg=False, prio=True)),
                     ("agg 2048 B, FIFO", dict(agg=True, prio=False)), ("agg 2048 B, urgent hop first", dict(agg=True, prio=True)),
                     ("agg cap 1 s, urgent hop first", dict(agg=True, prio=True, max_air_s=1.0)),
                     ("agg cap 0.5 s, urgent hop first", dict(agg=True, prio=True, max_air_s=0.5))):
        r = replay(ev, P(hop_snr={"slow": 2.0, "fast": 28.0}, lossless=True, **kw))
        out.append(dict(policy=name, rr_fast_hop_latency_s=r["lat_hop"]["fast"]["mean_s"], slow_hop_mean_s=r["lat_hop"]["slow"]["mean_s"],
                        slow_hop_bursts=r["bursts"] - 1))
    return out


def md_table(rows, cols, fmt=None):
    fmt = fmt or {}
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        lines.append("| " + " | ".join((fmt.get(c, lambda x: f"{x:.3g}" if isinstance(x, float) else str(x)))(r[c]) for c in cols) + " |")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    add_jobs_argument(ap)
    ap.add_argument("--out", default=os.path.join(REPO, "analysis/results/tnc_aggregate_20261030"))
    ap.add_argument("--traces", default=os.path.join(REPO, "analysis/results/kiss_synth_20261030"))
    ap.add_argument("--seeds", type=int, default=24)
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    nseed = 3 if a.quick else a.seeds
    R = {"constants": dict(ack_burst_s=ACK_S, turnaround_s=TA_S, exchange_overhead_s=EXCHANGE_OVERHEAD_S, header_symbols=HDR_SYMS,
                           header_burst_s=(F.PREAMBLE_LEN + HDR_SYMS) / F.BASE_RATE, per_slope_per_db=SLOPE_PER_DB,
                           per_at_threshold=0.1, rx_latency_s=P().rx_latency_s, prep_s=P().prep_s, frame_272B_air_s={
                               "QPSK 1/2 @28.3k": burst_s(274, 0, 0), "16-QAM 3/4 @28.3k": burst_s(274, 6, 0), "64-QAM 5/6 @28.3k": burst_s(274, 10, 0)},
                           window4_1096B_air_s={"QPSK 1/2 @28.3k": burst_s(1096, 0, 0), "64-QAM 5/6 @28.3k": burst_s(1096, 10, 0)})}
    MD = ["# TNC aggregation study (generated by sim/tnc_aggregate.py)\n"]

    def sweep(cells):
        for c, s in zip(cells, spawn_seeds(20261030, len(cells))):
            c["seed"] = s
        return pmap(run_cell, cells, jobs=a.jobs)

    def tcell(tag, **pk):
        return dict(kind="transfer", tag=tag, p=pk, seed=0)

    # ---- E1: lossless goodput
    cells = []
    for snr in (28.0, 12.0):
        for w in (1, 2, 4, 7):
            for pl in (128, 256):
                for t2 in (1.5, 0.5, 0.1, 0.02):
                    for v in ("single", "agg", "single+rack", "agg+rack"):
                        cells.append(tcell(dict(variant=v, snr34=snr, window=w, paclen=pl, t2=t2), snr34=snr, window=w, paclen=pl, t2=t2,
                                           lossless=True, **VARIANTS[v]))
    rows = sweep(cells)
    E1 = mean_rows(rows, ["variant", "snr34", "window", "paclen", "t2"], TM)
    R["E1_lossless_transfer"] = E1
    sel = [r for r in E1 if r["paclen"] == 256 and r["t2"] in (1.5, 0.1)]
    MD += ["## E1 lossless connected transfer (16 kB, paclen 256), goodput kbit/s\n",
           md_table([dict(snr34=r["snr34"], window=r["window"], t2=r["t2"], variant=r["variant"], goodput_kbps=r["goodput_bps"] / 1e3,
                          bursts_per_kB=r["bursts_per_kB"], acks_per_kB=r["acks_per_kB"], frames_per_burst=r["mean_frames_per_burst"])
                    for r in sorted(sel, key=lambda r: (r["snr34"], r["window"], r["t2"], r["variant"]))],
                   ["snr34", "window", "t2", "variant", "goodput_kbps", "bursts_per_kB", "acks_per_kB", "frames_per_burst"]), ""]

    # ---- E2: loss, T1 only versus radio ACK + retry
    o = opt_by(6, 0)                                  # 16-QAM 3/4 at 28.3 ksym/s
    cells = []
    variants = ("single", "agg", "agg_nostraddle_part", "agg_offset_part", "single+rack", "agg+rack")
    for p in (0.0, 0.02, 0.05, 0.10, 0.20):
        snr = snr_for_cw_per(o, p) if p else 30.0
        for t1 in (0.3, 1.0, 3.0):
            for w in (4, 7):
                for v in variants:
                    for k in range(nseed):
                        cells.append(tcell(dict(variant=v, cw_per=p, t1_min=t1, window=w), snr34=snr, force=(6, 0), lossless=(p == 0.0), t1_min=t1,
                                           window=w, t2=0.1, total_bytes=16384, **VARIANTS[v]))
    rows = sweep(cells)
    E2 = mean_rows(rows, ["variant", "cw_per", "t1_min", "window"], TM + ("retx_frames",))
    R["E2_loss"] = E2
    sel = [r for r in E2 if r["window"] == 4 and r["t1_min"] in (0.3, 3.0) and r["cw_per"] in (0.02, 0.1, 0.2)]
    MD += ["## E2 burst loss (16-QAM 3/4 at 28.3 ksym/s, window 4, paclen 256, T2 0.1 s), goodput kbit/s\n",
           md_table([dict(cw_per=r["cw_per"], t1_min=r["t1_min"], variant=r["variant"], goodput_kbps=r["goodput_bps"] / 1e3,
                          t1_timeouts=r["t1_timeouts"], retx_frames=r["retx_frames"], bursts_per_kB=r["bursts_per_kB"], air_util=r["air_util"])
                    for r in sorted(sel, key=lambda r: (r["cw_per"], r["t1_min"], r["variant"]))],
                   ["cw_per", "t1_min", "variant", "goodput_kbps", "t1_timeouts", "retx_frames", "bursts_per_kB", "air_util"]), ""]

    # ---- E7: poll bit on the last frame of a window (immediate RR instead of waiting for T2)
    cells = []
    for w in (4, 7):
        for t2 in (1.5, 0.1):
            for pl in (True, False):
                for v in ("single", "agg"):
                    cells.append(tcell(dict(variant=v, window=w, t2=t2, poll_last=pl), snr34=28.0, window=w, t2=t2, poll_last=pl, lossless=True,
                                       **VARIANTS[v]))
    E7 = mean_rows(sweep(cells), ["variant", "window", "t2", "poll_last"], TM)
    R["E7_poll_last"] = E7
    MD += ["## E7 poll bit on the last I frame of a window (lossless, 64-QAM 5/6, paclen 256)\n",
           md_table([dict(variant=r["variant"], window=r["window"], t2=r["t2"], poll_last=r["poll_last"], goodput_kbps=r["goodput_bps"] / 1e3,
                          acks_per_kB=r["acks_per_kB"]) for r in sorted(E7, key=lambda r: (r["window"], r["t2"], r["poll_last"], r["variant"]))],
                   ["variant", "window", "t2", "poll_last", "goodput_kbps", "acks_per_kB"]), ""]

    # ---- E5: rate controller interaction (SNR steps), real Olla with feedback when rack is on
    steps = ((15.0, 14.0), (45.0, 26.0))
    cells = []
    for v, kw in (("single, fixed mode (stale)", dict(agg=False)), ("agg, fixed mode (stale)", dict(agg=True)),
                  ("single+rack, OLLA", dict(agg=False, rack=True, rate_ctrl="olla")), ("agg+rack, OLLA", dict(agg=True, rack=True, rate_ctrl="olla")),
                  ("agg+rack nostraddle part, OLLA", dict(agg=True, rack=True, rate_ctrl="olla", pack="nostraddle", delivery="part"))):
        for k in range(nseed):
            cells.append(tcell(dict(variant=v), snr34=26.0, snr_steps=steps, total_bytes=65536, t2=0.1, window=7, t1_min=1.0, max_time_s=900.0, **kw))
    rows = sweep(cells)
    E5 = mean_rows(rows, ["variant"], TM)
    R["E5_rate_controller"] = E5
    MD += ["## E5 rate controller (SNR 26 dB, 14 dB from 15 s to 45 s, 64 kB, window 7)\n",
           md_table([dict(variant=r["variant"], done=r["done"], goodput_kbps=r["goodput_bps"] / 1e3, duration_s=r["duration_s"], mode_changes=r["mode_changes"],
                          t1_timeouts=r["t1_timeouts"], cw_loss=r["cw_loss"], bursts=r["bursts"]) for r in E5],
                   ["variant", "done", "goodput_kbps", "duration_s", "mode_changes", "t1_timeouts", "cw_loss", "bursts"]), ""]

    # ---- E3 / E4 / E6: trace replay
    names = sorted(f[:-10] for f in os.listdir(a.traces) if f.endswith(".trace.csv"))
    rv = (("single", dict(agg=False)), ("agg", dict(agg=True)), ("agg, no priority", dict(agg=True, prio=False)),
          ("agg, 496 B cap", dict(agg=True, max_bytes=496)), ("agg, 0.3 s cap", dict(agg=True, max_air_s=0.3)))
    cells = []
    for n in names:
        for snr in (24.0, 8.0):
            for v, kw in rv:
                cells.append(dict(kind="replay", tag=dict(trace=n, variant=v, snr34=snr), p=dict(snr34=snr, lossless=True, **kw), seed=0,
                                  trace=os.path.join(a.traces, n + ".trace.csv")))
    rows = sweep(cells)
    R["E3_replay"] = [{k: v for k, v in r.items() if k != "lat_hop"} for r in rows]
    keep = ("single", "agg")
    sel = [r for r in rows if r["snr34"] == 24.0 and r["variant"] in keep]
    MD += ["## E3 trace replay (snr34 24 dB: 64-QAM 5/6 at 28.3k; lossless; tx frames only)\n",
           md_table([dict(trace=r["trace"], variant=r["variant"], frames=r["frames"], bursts=r["bursts"], bursts_per_kB=r["bursts_per_kB"],
                          frames_per_burst=r["frames_per_burst_mean"], lat_p95_ms=1e3 * r["lat_p95_s"], lat_max_ms=1e3 * r["lat_max_s"],
                          air_util_pct=100 * r["air_util"]) for r in sel],
                   ["trace", "variant", "frames", "bursts", "bursts_per_kB", "frames_per_burst", "lat_p95_ms", "lat_max_ms", "air_util_pct"]), ""]
    # E4: head-of-line between two next hops in the mixed trace
    ev = tnctrace.read_trace(os.path.join(a.traces, "mixed_two_stations.trace.csv"))
    from collections import Counter
    hops = [h for h, _ in Counter(e["hop"] for e in ev if e["dir"] == "tx" and e["type"] == "I").most_common(2)]
    cells = []
    for v, kw in (("single, FIFO", dict(agg=False, prio=False)), ("single, urgent first", dict(agg=False, prio=True)),
                  ("agg, FIFO", dict(agg=True, prio=False)), ("agg, urgent first", dict(agg=True, prio=True)),
                  ("agg, urgent first, 0.5 s cap", dict(agg=True, prio=True, max_air_s=0.5))):
        cells.append(dict(kind="replay", tag=dict(policy=v), p=dict(hop_snr={hops[0]: 24.0, hops[1]: 2.0}, lossless=True, **kw), seed=0,
                          trace=os.path.join(a.traces, "mixed_two_stations.trace.csv")))
    rows = sweep(cells)
    E4 = []
    for r in rows:
        d = dict(policy=r["policy"], bursts=r["bursts"], air_util_pct=100 * r["air_util"], urgent_p95_ms=1e3 * r["lat_urgent_p95_s"],
                 urgent_max_ms=1e3 * r["lat_urgent_max_s"])
        for i, h in enumerate(hops):
            lh = r["lat_hop"].get(h, {})
            d[f"hop{i + 1}_mean_ms"], d[f"hop{i + 1}_p95_ms"] = 1e3 * lh.get("mean_s", 0.0), 1e3 * lh.get("p95_s", 0.0)
        E4.append(d)
    R["E4_hol_mixed_trace"] = E4
    R["E4_hol_microbench"] = hol_microbench()
    MD += ["## E4 head-of-line blocking, mixed trace (hop 1 at 24 dB, hop 2 at 2 dB = QPSK 1/2 at 7.08k)\n",
           md_table(E4, list(E4[0].keys())), "", "Micro benchmark (8 frames to the slow hop at t = 0, one RR to the fast hop at 50 ms)\n",
           md_table(R["E4_hol_microbench"], ["policy", "rr_fast_hop_latency_s", "slow_hop_mean_s", "slow_hop_bursts"]), ""]
    # E6: broadcast
    cells = []
    for n in ("aprs_beacons", "mixed_two_stations"):
        for v, kw in (("broadcast at base mode, own group", dict(bcast_base=True)), ("broadcast like unicast (mode of the hop)", dict(bcast_base=False))):
            cells.append(dict(kind="replay", tag=dict(trace=n, variant=v), p=dict(snr34=24.0, lossless=True, agg=True, **kw), seed=0,
                              trace=os.path.join(a.traces, n + ".trace.csv")))
    rows = sweep(cells)
    R["E6_broadcast"] = [{k: v for k, v in r.items() if k != "lat_hop"} for r in rows]
    MD += ["## E6 broadcast frames (UI)\n", md_table([dict(trace=r["trace"], variant=r["variant"], bursts=r["bursts"], air_s=r["air_s"], lat_p95_ms=1e3 * r["lat_p95_s"],
                                                          frames_per_burst=r["frames_per_burst_mean"]) for r in rows],
                                                    ["trace", "variant", "bursts", "air_s", "lat_p95_ms", "frames_per_burst"]), ""]
    R["isolated_frame_latency"] = isolated_latency()
    MD += ["## Isolated frame latency (idle channel, includes 10 ms prep and 50 ms receive latency)\n",
           md_table(R["isolated_frame_latency"], ["snr34", "frame_bytes", "agg", "latency_s"]), ""]
    with open(os.path.join(a.out, "results.json"), "w") as fh:
        json.dump(R, fh, indent=1)
    with open(os.path.join(a.out, "results.md"), "w") as fh:
        fh.write("\n".join(MD))
    return R


if __name__ == "__main__":
    main()

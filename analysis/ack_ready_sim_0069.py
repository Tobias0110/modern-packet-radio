# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0069 items 2-4: ACK as soon as ready, sender time-out from a decode-time model; policies S / F / H / A / L in a protocol model.

    python3 -m analysis.ack_ready_sim_0069 [--jobs N] [--quick] [--out DIR]

Exchange logic: a copy of the data path of `tnc.radio_ack.run_exchange` (TxExchange / RxAssembly semantics: failed codewords repeated, the
same codewords again after a time-out, up to retry_max = 3 repeats), with the ACK timing replaced by a policy. No edit of `tnc/`; the test
`tests/test_ack_ready_sim_0069.py` shows that policy S with zero decode time and policy F reproduce `run_exchange` and the 0047 numbers.

Timing of one transmission, counted from the END of the data burst (the convention of `tnc.hwprofile`, task 0047):
  * the receiver is ready r after the end: r = decode-ready time of the payload sent (batch: the whole payload; streaming: the tail codeword)
    incl. the ACK build (`analysis.decode_model_0069`) + the rest of the ACK chain D1 (I/O wake-ups, adapters, TX path: 6.55 + 0.73 - 2.1 - 1.14
    = 4.04 ms, board-spike addendum 5 U5) + the chip filter delay (unknown: swept 0-7 ms), times a lognormal spread exp(s Z - s^2/2)
    (relative spread s; mean unchanged) plus rare events of +5 / +20 ms (heavy-tail option);
  * the ACK starts at a = max(TA/2, floor, hold, r) (TA/2 = 7.1 ms: the data-to-ACK turn-around already inside the 90 ms; floor = the receiver's
    `min_ack_delay_s`, HackRF blind period; hold = the policy's hold, 0 for ASAP);
  * the sender's time-out is T = TA + ACK + m + max(0, g - TA/2), g = the start the sender expects (policy), m its margin (5 ms in the protocol);
  * the ACK is in time if a + ACK <= T; otherwise the sender times out (spurious time-out), the late ACK is lost (half duplex: it collides with the
    retransmission or is not heard) and the receiver gets a duplicate burst, which it decodes again (new draw of r).
Round time (protocol column): ACK in time: d + a + TA/2 + ACK (= d + 53.25 ms when a = TA/2); time-out: d + T. Conservative column: + 36.75 ms per
round (burst + 90 ms instead of burst + 53.25 ms, two-column convention of task 0052).

Policies (receiver hold, sender expectation g):
  S  streaming payload, ACK when ready (reference): hold 0, g = floor
  F  fixed `min_ack_delay_s` = D on both stations (the existing mechanism): hold D, g = D
  H  hold-predicted: hold f(burst), g = f(burst) (the existing mechanism made size dependent; ideal hold)
  A  ASAP receiver (the chosen rule), g = f(burst) x (1 + k), margin m
  L  ASAP receiver, sender learns the peer: g = rho_hat x f_own(burst), rho_hat = max of the last W observed ratios (ACK start / own model)
     x (1 + k); first exchange and after a spurious time-out a default (x2); sender-only, no configuration
f = the fitted decode-time model c0 + c1 x info bits + c2 x symbols of the PEER (+ the D1 chain part) known to the sender (profile numbers).
"""
import argparse
import json
import math
import random
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from modem import olla
from modem.parallel import add_jobs_argument, pmap
from sounder import frame_v1 as F
from tnc import airtime, hwprofile

HW = hwprofile.PROTOCOL
TA2 = HW.ta_s / 2
ACK = HW.ack_s
OVH_PROT = HW.ta_s + HW.ack_s                 # 53.25 ms
OVH_CONS = HW.exchange_overhead_s             # task 0088: TA + ACK = 53.2 ms (was 90 ms, the conservative column)
CHAIN_S = (6.55 + 0.73 - 2.1 - 1.14) * 1e-3   # D1 parts outside the decoder and the ACK build (board-spike addendum 5 U5)
MODE_NAMES = {0: "QPSK 1/2", 6: "16-QAM 3/4", 10: "64-QAM 5/6"}


# ------------------------------------------------------------------ decode-time model (analysis.decode_model_0069)
def _dm():
    from analysis import decode_model_0069 as D
    return D


@lru_cache(maxsize=None)
def ready_model_s(mode, rate, n_user, variant="neon", payload="batch"):
    """Decode-ready time after the end of the burst incl. the ACK build (model of item 1), plus the D1 chain part."""
    return float(_dm().decode_ready_s(mode, rate, n_user, variant=variant, payload=payload)) + CHAIN_S


@lru_cache(maxsize=None)
def coeffs(variant, rate):
    """Batch fit c0 + c1 x info bits + c2 x symbols per symbol rate (one fit over all rates is poor: the matched-filter cost per symbol grows
    with the samples per symbol; per rate the residual is <= 0.41 ms, decode_model_0069 report)."""
    return _dm().fit_coeffs(variant, "batch", (rate,), False)


@lru_cache(maxsize=None)
def f_fit_s(mode, rate, n_user, variant="neon"):
    """The sender's view of the peer: the fitted model c0 + c1 x info bits + c2 x symbols (profile numbers) + the chain part."""
    w = _dm().work(mode, rate, n_user)
    return float(_dm().predict(coeffs(variant, rate), w["info_bits"], w["symbols"])) + CHAIN_S


# ------------------------------------------------------------------ spread
@lru_cache(maxsize=None)
def tail_probs(heavy, r_s):
    """Rare late events during a decode of r_s seconds: wake-ups every 0.667 ms (128 frames at 192 k); per wake-up 12 / 4 per 5.4 M above
    1.5 / 5 ms (addendum 5, 1 h); 'heavy' multiplies (1 = measured, 100 = stress). Returns (p of +5 ms, p of +20 ms)."""
    if not heavy:
        return 0.0, 0.0
    n = max(1.0, r_s / 0.000667)
    p5 = min(0.5, heavy * n * 4 / 5.4e6)
    return p5, min(0.5, heavy * n * 1 / 5.4e6)


def draw_r(rng, r0, s, heavy=0, chip_s=0.0):
    z = rng.gauss(0.0, 1.0)
    r = (r0 - CHAIN_S) * math.exp(s * z - s * s / 2) + CHAIN_S + chip_s if s else r0 + chip_s
    p5, p20 = tail_probs(heavy, r0)
    u = rng.random()
    if u < p20:
        r += 0.020
    elif u < p20 + p5:
        r += 0.005
    return r


def p_late(r0, s, threshold_s, chip_s=0.0, heavy=0):
    """P(r > threshold) for the lognormal spread (analytic) + the tail events (upper bound: any tail event counts if it can cross)."""
    x = threshold_s - CHAIN_S - chip_s
    base = r0 - CHAIN_S
    if x <= 0:
        p = 1.0
    elif s == 0:
        p = 1.0 if base > x else 0.0
    else:
        p = 0.5 * math.erfc((math.log(x / base) + s * s / 2) / (s * math.sqrt(2)))
    p5, p20 = tail_probs(heavy, r0)
    q = 0.0
    if s == 0:
        q = (p5 if base + 0.005 > x else 0.0) + (p20 if base + 0.020 > x else 0.0)
    else:
        for add, pp in ((0.005, p5), (0.020, p20)):
            if pp and x - add > 0:
                q += pp * 0.5 * math.erfc((math.log((x - add) / base) + s * s / 2) / (s * math.sqrt(2)))
            elif pp:
                q += pp
    return min(1.0, p + q)


# ------------------------------------------------------------------ policies
class Policy:
    """name in S F H A L; d (F), k, m (A, L), floor (all), variant (decoder of the peer: neon / scalar), window (L)."""

    def __init__(self, name, d=0.0, k=0.0, m=HW.ack_margin_s, floor=0.0, variant="neon", window=8, l_default=2.0):
        self.name, self.d, self.k, self.m, self.floor, self.variant = name, d, k, m, floor, variant
        self.window, self.l_default, self.obs = window, l_default, []
        self.payload = "streaming" if name == "S" else "batch"

    def label(self):
        return {"S": "S streaming", "F": f"F fixed {self.d * 1e3:g} ms", "H": "H hold f(burst)",
                "A": f"A ASAP, k {self.k:g}, m {self.m * 1e3:g} ms", "L": f"L learned, k {self.k:g}, m {self.m * 1e3:g} ms"}[self.name]

    def hold(self, mode, rate, n):
        if self.name == "F":
            return self.d
        if self.name == "H":
            return f_fit_s(mode, rate, n, self.variant)
        return 0.0

    def expect(self, mode, rate, n):
        """g: the ACK start the sender expects (its time-out is TA + ACK + m + max(0, g - TA/2))."""
        if self.name == "S":
            return self.floor
        if self.name == "F":
            return max(self.floor, self.d)
        if self.name == "H":
            return max(self.floor, f_fit_s(mode, rate, n, self.variant))
        if self.name == "A":
            return max(self.floor, f_fit_s(mode, rate, n, self.variant) * (1 + self.k))
        own = f_fit_s(mode, rate, n, "neon")                 # L: the sender's own (NEON) model shape, scaled by the learned ratio
        rho = max(self.obs[-self.window:]) * (1 + self.k) if self.obs else self.l_default
        return max(self.floor, own * rho)

    def margin(self):
        return self.m if self.name in ("A", "L") else HW.ack_margin_s

    def timeout_s(self, mode, rate, n):
        return HW.ta_s + ACK + self.margin() + max(0.0, self.expect(mode, rate, n) - TA2)

    def observe(self, mode, rate, n, a):
        if self.name == "L":
            self.obs.append(a / f_fit_s(mode, rate, n, "neon"))

    def spurious(self):
        if self.name == "L":
            self.obs = [max(self.obs[-self.window:] or [1.0]) * self.l_default]


# ------------------------------------------------------------------ one exchange (data path of tnc.radio_ack.run_exchange)
def cw_sizes(n_user):
    return airtime.codeword_user_sizes(n_user)


def exchange(n_user, opt, env, pol, rng, s=0.0, heavy=0, chip_s=0.0, retry_max=3, t0=0.0):
    """One burst with ACK and retries. Returns dict(t_prot, t_cons, delivered_bytes, rounds, spurious, timeouts, acked, cw_ok_last, ack_ok)."""
    sizes = cw_sizes(n_user)
    pending, got, attempts = list(range(len(sizes))), [False] * len(sizes), 0
    t_prot = t_cons = 0.0
    spurious = timeouts = rounds = 0
    feedback = []
    t = t0
    while True:
        cws = list(pending)
        n_send = n_user if len(cws) == len(sizes) else max(1, sum(sizes[c] for c in cws))
        d = airtime.burst_s(n_send, opt.mode, opt.rate)
        rounds += 1
        hdr_ok = env.hdr_ok(opt, t, d)
        cw_ok = env.cw_ok(opt, len(cws), t, d)
        if hdr_ok:
            for c, ok in zip(cws, cw_ok):
                got[c] = got[c] or ok
        ack_heard = env.ack_ok(t + d, hdr_ok)
        r0 = ready_model_s(opt.mode, opt.rate, n_send, pol.variant, pol.payload)
        r = draw_r(rng, r0, s, heavy, chip_s)
        a = max(TA2, pol.floor, pol.hold(opt.mode, opt.rate, n_send), r)
        T = pol.timeout_s(opt.mode, opt.rate, n_send)
        in_time = a + ACK <= T + 1e-12
        if ack_heard and in_time:
            dt = d + a + TA2 + ACK
            pol.observe(opt.mode, opt.rate, n_send, a)
        else:
            dt = d + T
            timeouts += 1
            if ack_heard and not in_time:
                spurious += 1
                pol.spurious()
        t_prot += dt
        t_cons += dt + (OVH_CONS - OVH_PROT)
        t += dt
        ok_round = ack_heard and in_time
        feedback.append((ok_round, cw_ok if ok_round else ()))
        if ok_round:
            pending = [c for c, ok in zip(cws, cw_ok) if not ok]
            if not pending:
                break
        attempts += 1
        if attempts > retry_max:
            break
    delivered = sum(sz for sz, g in zip(sizes, got) if g)
    return dict(t_prot=t_prot, t_cons=t_cons, delivered=delivered, rounds=rounds, spurious=spurious, timeouts=timeouts,
                acked=not pending, feedback=feedback)


class Lossless:
    def hdr_ok(self, opt, t, d):
        return True

    def cw_ok(self, opt, n, t, d):
        return [True] * n

    def ack_ok(self, t, hdr_ok):
        return hdr_ok

    def report(self, t):
        return 99.0


def opt_of(mode, rate):
    return SimpleNamespace(mode=mode, rate=rate, symbol_rate=olla.RATES[rate])


# ------------------------------------------------------------------ clean channel (analytic mean + Monte Carlo for the spread)
def clean_goodput(mode, rate, n_user, pol, s=0.0, heavy=0, chip_s=0.0, n_ex=2000, seed=1):
    rng = random.Random(seed)
    env, opt = Lossless(), opt_of(mode, rate)
    tp = tc = b = sp = 0.0
    for _ in range(n_ex):
        e = exchange(n_user, opt, env, pol, rng, s, heavy, chip_s)
        tp, tc, b, sp = tp + e["t_prot"], tc + e["t_cons"], b + e["delivered"], sp + e["spurious"]
    return dict(kbps_prot=8 * b / tp / 1e3, kbps_cons=8 * b / tc / 1e3, spurious_per_ex=sp / n_ex)


def min_margin(mode, rate, n_user, pol_name, s, k=0.0, variant="neon", heavy=0, chip_s=0.0, target=1e-3, floor=0.0):
    """Smallest margin m (ms grid 0.5) with P(late) < target per transmission for policy A (analytic)."""
    r0 = ready_model_s(mode, rate, n_user, variant, "batch")
    g = max(floor, f_fit_s(mode, rate, n_user, variant) * (1 + k))
    for m_ms in np.arange(0.0, 500.5, 0.5):
        T = HW.ta_s + ACK + m_ms * 1e-3 + max(0.0, g - TA2)
        thr = T - ACK                                     # ACK start must be <= T - ACK; a = max(TA/2, floor, r)
        if max(TA2, floor) > thr:
            continue
        if p_late(r0, s, thr, chip_s, heavy) < target:
            return float(m_ms)
    return None


# ------------------------------------------------------------------ fading channels with OLLA (closed loop)
def fading_run(task):
    """task: (scenario, snr34, n_user, policy kwargs, s, heavy, chip_s, seconds, seed, rate_set) -> totals."""
    from sounder.channel_emu import Emulator
    from tnc.radiolink import Channel, ChannelEnv
    scen, snr, n_user, pkw, s, heavy, chip_s, seconds, seed, rates = task
    rng = random.Random(seed)
    if scen == "clean":
        env = ChannelEnv(Channel(snr), rng)
    else:
        env = ChannelEnv(Channel(snr, Emulator(226_400.0, 5.0, seed, profile=scen)), rng)
    pol = Policy(**pkw)
    ctl = olla.Olla(olla.design_options(rates=tuple(olla.RATES[i] for i in rates)))
    t = tp = tc = 0.0
    b = sp = n_ex = 0
    modes = {}
    while tp < seconds:
        o = ctl.choose()
        rate = olla.RATES.index(o.symbol_rate)
        n = n_user
        cap = cap_bytes(o.mode, rate)
        n = min(n, cap)
        opt = SimpleNamespace(mode=o.mode, rate=rate, symbol_rate=o.symbol_rate)
        e = exchange(n, opt, env, pol, rng, s, heavy, chip_s, t0=tp)
        for ok, cw_ok in e["feedback"]:
            ctl.update(ok, cw_ok, snr34_db=env.report(tp) if ok else None)
        tp, tc, b, sp, n_ex = tp + e["t_prot"], tc + e["t_cons"], b + e["delivered"], sp + e["spurious"], n_ex + 1
        modes[o.name] = modes.get(o.name, 0) + 1
    return dict(t_prot=tp, t_cons=tc, bytes=b, spurious=sp, exchanges=n_ex, modes=modes)


@lru_cache(maxsize=None)
def cap_bytes(mode, rate, max_air_s=3.0, max_bytes=7936):
    """Largest user size <= max_bytes whose burst fits max_air_s (the 3 s cap of the burst-size study)."""
    lo, hi = 1, max_bytes
    if airtime.burst_s(hi, mode, rate) <= max_air_s:
        return hi
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if airtime.burst_s(mid, mode, rate) <= max_air_s:
            lo = mid
        else:
            hi = mid - 1
    return lo


# ------------------------------------------------------------------ outputs
SIZES = (250, 2048, 7936)
LADDER = ((0, 0), (6, 0), (10, 0), (10, 1), (10, 2))          # QPSK 1/2, 16-QAM 3/4, 64-QAM 5/6 at 28.3k; 64-QAM 5/6 at 14.15k / 7.08k (fallback rows)
SPREADS = (0.0, 0.10, 0.25, 0.50)
KS = (0.0, 0.25, 0.5)
MIX = ((250, 0.6), (2048, 0.25), (7936, 0.15))                # interactive-heavy mix by exchange count (stated, not measured)


def policies(variant, k=0.25, m=0.005, floor=0.0):
    return [Policy("S", variant=variant, floor=floor), Policy("F", d=0.022, variant=variant, floor=floor),
            Policy("F", d=0.045, variant=variant, floor=floor), Policy("F", d=0.090, variant=variant, floor=floor),
            Policy("H", variant=variant, floor=floor), Policy("A", k=k, m=m, variant=variant, floor=floor),
            Policy("L", k=k, m=m, variant=variant, floor=floor)]


def _clean_job(a):
    mode, rate, n, pkw, s, heavy, chip, n_ex, seed = a
    if n == "mix":
        rng = random.Random(seed)
        pol, opt, env = Policy(**pkw), opt_of(mode, rate), Lossless()
        tp = tc = b = sp = 0.0
        sizes, w = zip(*MIX)
        for _ in range(n_ex):
            e = exchange(rng.choices(sizes, w)[0], opt, env, pol, rng, s, heavy, chip)
            tp, tc, b, sp = tp + e["t_prot"], tc + e["t_cons"], b + e["delivered"], sp + e["spurious"]
        return dict(kbps_prot=8 * b / tp / 1e3, kbps_cons=8 * b / tc / 1e3, spurious_per_ex=sp / n_ex)
    return clean_goodput(mode, rate, n, Policy(**pkw), s, heavy, chip, n_ex, seed)


def pkw_of(p):
    return dict(name=p.name, d=p.d, k=p.k, m=p.m, floor=p.floor, variant=p.variant)


def clean_table(jobs, n_ex, s=0.10, heavy=1, chip=0.0):
    tasks, keys = [], []
    for variant in ("neon", "scalar"):
        for mode, rate in LADDER:
            for n in SIZES + ("mix",):
                if (mode, rate) != (10, 0) and n == "mix":
                    continue
                n_eff = n if n == "mix" else min(n, cap_bytes(mode, rate))
                for p in policies(variant):
                    keys.append((variant, mode, rate, n_eff, p.label()))
                    tasks.append((mode, rate, n_eff, pkw_of(p), s, heavy, chip, n_ex, 7))
    res = pmap(_clean_job, tasks, jobs=jobs)
    return [dict(variant=k[0], mode=MODE_NAMES[k[1]], rate_ksym=olla.RATES[k[2]] / 1e3, bytes=k[3], policy=k[4], **r) for k, r in zip(keys, res)]


def margin_table():
    rows = []
    for variant in ("neon", "scalar"):
        for s in SPREADS:
            for k in KS:
                for heavy in (0, 1, 100):
                    for chip in (0.0, 0.007):
                        worst, where = -1.0, None
                        for mode, rate in LADDER:
                            for n in (250, 2048, cap_bytes(mode, rate)):
                                m = min_margin(mode, rate, n, "A", s, k, variant, heavy, chip)
                                m = 1e9 if m is None else m
                                if m > worst:
                                    worst, where = m, (MODE_NAMES[mode], olla.RATES[rate] / 1e3, n)
                        rows.append(dict(variant=variant, spread=s, k=k, heavy=heavy, chip_ms=chip * 1e3,
                                         margin_ms=None if worst >= 1e9 else worst, worst_case=where))
    return rows


def spurious_curve(variant="neon", mode=10, rate=0, n=7936, k=0.0):
    """P(spurious) per transmission of policy A against the margin, analytic, for the spreads and the tail options."""
    r0, g = ready_model_s(mode, rate, n, variant, "batch"), f_fit_s(mode, rate, n, variant) * (1 + k)
    out = []
    for m_ms in (0, 2, 5, 10, 15, 20, 30, 40, 60, 80):
        T = HW.ta_s + ACK + m_ms * 1e-3 + max(0.0, g - TA2)
        row = {"margin_ms": m_ms}
        for s in SPREADS:
            for heavy in (0, 1, 100):
                row[f"s{s:g}_h{heavy}"] = p_late(r0, s, T - ACK, 0.0, heavy)
        out.append(row)
    return out


def spurious_cost(variant="neon"):
    """Cost of ONE spurious time-out (full burst repeated) in air time and in kbit/s at one spurious per exchange and per 1000 exchanges."""
    rows = []
    for mode, rate in LADDER:
        for n in SIZES:
            n = min(n, cap_bytes(mode, rate))
            d = airtime.burst_s(n, mode, rate)
            pol = Policy("A", k=0.25, m=0.005, variant=variant)
            r0 = ready_model_s(mode, rate, n, variant, "batch")
            a = max(TA2, r0)
            normal = d + a + TA2 + ACK
            T = pol.timeout_s(mode, rate, n)
            cost_s = d + T                                            # the timed-out round is added; the repeat round is then a normal one
            g0 = 8 * n / normal / 1e3
            rows.append(dict(mode=MODE_NAMES[mode], rate_ksym=olla.RATES[rate] / 1e3, bytes=n, burst_s=d, added_s=cost_s,
                             kbps=g0, kbps_1e3=8 * n / (normal + 1e-3 * cost_s) / 1e3, kbps_1e2=8 * n / (normal + 1e-2 * cost_s) / 1e3))
    return rows


def size_curve(variant="neon", mode=10, rate=0):
    """Does the best burst size move? Goodput (protocol column) against size for S, H, A (k 0.25, m 5 ms), clean, no spread."""
    rows = []
    for n in (256, 512, 1024, 2048, 3072, 4096, 6144, 7936):
        r = {"bytes": n}
        for p in (Policy("S", variant=variant), Policy("H", variant=variant), Policy("A", k=0.25, m=0.005, variant=variant)):
            r[p.name] = clean_goodput(mode, rate, n, p, 0.0, 0, 0.0, 1, 1)["kbps_prot"]
        rows.append(r)
    return rows


def mode_choice(variant="neon", n=7936):
    """Best fixed mode at 28.3k (AWGN PER tables) with and without the decode time: exchange time burst + 53.25 ms (+ ACK extra of A)."""
    from tnc import per_tables
    out = []
    for snr in range(6, 40, 2):
        best = {}
        for name, extra in (("S", False), ("A", True)):
            bb, arg = -1, None
            for o in olla.design_options(rates=(olla.RATES[0],)):
                nn = min(n, cap_bytes(o.mode, 0))
                per = per_tables.payload_per(o.mode, 0, per_tables.esn0_payload(float(snr), o.symbol_rate))
                ncw = len(cw_sizes(nn))
                d = airtime.burst_s(nn, o.mode, 0)
                a = max(TA2, ready_model_s(o.mode, 0, nn, variant, "batch" if extra else "streaming"))
                g = 8 * nn * (1 - per) / (d + a + TA2 + ACK) / 1e3
                if g > bb:
                    bb, arg = g, o.name
            best[name] = (arg, bb)
        out.append(dict(snr34_db=snr, best_S=best["S"][0], kbps_S=best["S"][1], best_A=best["A"][0], kbps_A=best["A"][1]))
    return out


def fading_table(jobs, seconds, seeds):
    tasks, keys = [], []
    for scen, snrs in (("clean", (30.0,)), ("ALPINE", (18.0, 26.0)), ("STRESS", (18.0, 26.0))):
        for snr in snrs:
            for variant in ("neon", "scalar"):
                for p in [Policy("S", variant=variant), Policy("F", d=0.090, variant=variant), Policy("H", variant=variant),
                          Policy("A", k=0.25, m=0.005, variant=variant), Policy("L", k=0.25, m=0.005, variant=variant)]:
                    for seed in seeds:
                        keys.append((scen, snr, variant, p.label()))
                        tasks.append((scen, snr, 7936, pkw_of(p), 0.10, 1, 0.0, seconds, seed, (0, 1, 2)))
    res = pmap(fading_run, tasks, jobs=jobs)
    agg = {}
    for k, r in zip(keys, res):
        a = agg.setdefault(k, dict(t_prot=0.0, t_cons=0.0, bytes=0, spurious=0, exchanges=0, modes={}))
        for f in ("t_prot", "t_cons", "bytes", "spurious", "exchanges"):
            a[f] += r[f]
        for mn, c in r["modes"].items():
            a["modes"][mn] = a["modes"].get(mn, 0) + c
    return [dict(scenario=k[0], snr34_db=k[1], variant=k[2], policy=k[3], kbps_prot=8 * a["bytes"] / a["t_prot"] / 1e3,
                 kbps_cons=8 * a["bytes"] / a["t_cons"] / 1e3, spurious_per_ex=a["spurious"] / max(1, a["exchanges"]),
                 exchanges=a["exchanges"], top_modes=sorted(a["modes"].items(), key=lambda x: -x[1])[:3]) for k, a in agg.items()]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("analysis/results/ack_ready_0069"))
    ap.add_argument("--quick", action="store_true")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    n_ex = 300 if a.quick else 4000
    res = {"chain_s": CHAIN_S, "ta2_s": TA2, "ack_s": ACK, "mix": MIX,
           "clean": clean_table(a.jobs, n_ex), "margins": margin_table(), "spurious_curve": spurious_curve(),
           "spurious_curve_scalar": spurious_curve("scalar"), "spurious_cost": spurious_cost(), "size_curve": size_curve(),
           "size_curve_scalar": size_curve("scalar"), "mode_choice": mode_choice(), "mode_choice_scalar": mode_choice("scalar"),
           "fading": fading_table(a.jobs, 60.0 if a.quick else 600.0, (1, 2) if a.quick else (1, 2, 3, 4))}
    (a.out / "results.json").write_text(json.dumps(res, indent=1))
    print("written", a.out / "results.json")


if __name__ == "__main__":
    main()


# ------------------------------------------------------------------ k x spread sweep (added after the first run: k, not m, carries a relative spread)
def _k_job(a):
    kind, mode, rate, n, k, m, s, variant, seed, extra = a
    if kind == "clean":
        return clean_goodput(mode, rate, n, Policy("A" if k is not None else "L", k=k or 0.25, m=m, variant=variant), s, 1, extra, 4000, seed)
    return fading_run(("ALPINE", 18.0, n, dict(name="A" if k is not None else "L", k=k or 0.25, m=m, variant=variant), s, 1, extra, 600.0, seed, (0, 1, 2)))


def k_sweep(jobs):
    """Policy A with k 0.25 / 0.5 / 1.0 / 2.0 (m 10 ms, which covers a 7 ms chip delay and the +5 ms tail events) and policy L, against the
    spread 0.10 / 0.25 / 0.50: spurious time-outs and goodput (clean, PER 0, chip delay 7 ms; and ALPINE 18 dB, 4 seeds, the realistic ACK loss)."""
    ks = (0.25, 0.5, 1.0, 2.0, None)
    tasks, keys = [], []
    for variant in ("neon", "scalar"):
        for s in (0.10, 0.25, 0.50):
            for k in ks:
                for mode, rate, n in ((10, 0, 7936), (0, 0, 7936), (10, 0, 2048)):
                    keys.append(("clean", variant, s, k, mode, rate, n))
                    tasks.append(("clean", mode, rate, n, k, 0.010, s, variant, 11, 0.007))
                for seed in (1, 2, 3, 4):
                    keys.append(("ALPINE18", variant, s, k, None, None, 7936))
                    tasks.append(("fade", None, None, 7936, k, 0.010, s, variant, seed, 0.007))
    res = pmap(_k_job, tasks, jobs=jobs)
    out, agg = [], {}
    for key, r in zip(keys, res):
        if key[0] == "clean":
            out.append(dict(scenario="clean", variant=key[1], spread=key[2], k=key[3], mode=MODE_NAMES[key[4]], bytes=key[6], **r))
        else:
            a = agg.setdefault(key, dict(t_prot=0.0, t_cons=0.0, bytes=0, spurious=0, exchanges=0))
            for f in a:
                a[f] += r[f]
    for key, a in agg.items():
        out.append(dict(scenario="ALPINE 18 dB", variant=key[1], spread=key[2], k=key[3], mode="OLLA", bytes=7936,
                        kbps_prot=8 * a["bytes"] / a["t_prot"] / 1e3, kbps_cons=8 * a["bytes"] / a["t_cons"] / 1e3,
                        spurious_per_ex=a["spurious"] / a["exchanges"]))
    return out


def main_k(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("analysis/results/ack_ready_0069"))
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    p = a.out / "results.json"
    res = json.loads(p.read_text())
    res["k_sweep"] = k_sweep(a.jobs)
    p.write_text(json.dumps(res, indent=1))
    print("k_sweep added to", p)

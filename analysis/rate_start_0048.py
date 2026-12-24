# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0048 item 6: first-contact rate start, age of the rate estimate, station profiles (study on the frame-level emulator).

    python3 -m analysis.rate_start_0048 [--part first|age|mix|all] [--seeds N] [--quick] [--out DIR] [--jobs N]

Model (everything reused from task 0040, nothing new in the physics): `tnc.aggregator.Aggregator` + `RateBook` (+ `tnc.ratestart.RateStart`,
the policy under study) -> `tnc.radio_ack.run_exchange` (radio ACK with bitmap, 3 retries, header-only probe burst and its header-SINR
report, the 90 ms exchange) against `tnc.radiolink.ChannelEnv` (measured PER curves, correlated Rayleigh fading of `sounder.channel_emu`,
payload report noise 1 dB, header report noise 1.2 dB from the field data of `analysis/field_gaps_0048.py`). One link, one direction of
traffic, reciprocal channel. Messages are sequences of 272-byte AX.25-style frames (paclen 256; a native item cannot be split, see the
report), every burst asks for its ACK (the native interface's reliable messages: `ack_policy="all"`), the closed loop sends the next message
when the previous one is finished. Goodput = user bytes delivered / time from the arrival of a message to the end of its last exchange
(burst + ACK + retries + pings), i.e. end-to-end per the goodput rule; silent gaps are not counted.

Channels: awgn, fade5 / fade13 (Rayleigh 5 Hz / 13.4 Hz Doppler), drift (sinusoid +-5 dB, 20 min), step3 / step6 / step10 (one step of
+-3 / 6 / 10 dB at a given time), steps (random telegraph process: a jump of +-3 / 6 / 10 dB every 300 s on average, within +-10 dB), walk (shadowing of a moving station: Ornstein-Uhlenbeck, sigma 8 dB, correlation time 60 s; median |difference| 3.0 / 4.8 / 6.8 dB at 10 / 30 / 100 s against 2.4 / 4.4 / 8.8 dB in the field data), fade5walk (Rayleigh 5 Hz on top of it; the mobile station), fade5steps / fade5step6 (Rayleigh plus steps). SNR
in 34 kHz at three operating points (10, 16, 22 dB: QPSK 3/4 / 16-QAM 2/3 / 64-QAM 5/6 region).

Parts
  first  (i): first message to a new destination, then 9 more (closed loop): time to the first data burst at the final mode (the mode the
         controller picks at the mean SNR), goodput of the 10 messages, accuracy of the first mode choice, for the policies a, b, b2, c0 / c2 / c4
         (the partner's burst was heard 5 s before; also with 3 dB asymmetry), d (c2, else b2) and sizes 256 B, 2 kB, 7.9 kB.
  age    (ii): estimate made at t0, burst at t0 + gap (1 s .. 10 min): error of the estimate in dB, mode against an oracle that knows the channel,
         and the goodput of one burst of N bytes: stale, grown margin, ping first (the cost rule with T_valid 10 s / 120 s), always ping, oracle.
  mix    (iii, iv): traffic mix (60 messages of 256 B .. 7.9 kB, silent gaps log-uniform 1 s .. 10 min) for the expiry policies (none, always,
         cost rule with T_valid, threshold, profile, detector, passive refresh), per channel; the profile table including the wrong choice.
Statistics: the same seed (channel, traffic) is used for every policy of a cell, so differences are paired; results give mean +- 1.96 standard
errors. Long run: `sim-start rs0048 python3 -m analysis.rate_start_0048 --part all --jobs 54` (docs/sim-box-procedure.md).
"""
import argparse
import json
import math
import random
import time
from pathlib import Path

import numpy as np

from modem import olla
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
from tnc import airtime, per_tables
from tnc.aggregator import Aggregator, RateBook, TxFrame
from tnc.radio_ack import run_exchange
from tnc.radiolink import Channel, ChannelEnv
from tnc import ratestart
from tnc.ratestart import PROFILES, Profile, RateStart

# the placeholder profiles of docs/native-interface.md 6a / 6b (what the first run of the study used); registered here only, for the sweeps
ratestart.PROFILES["legacy_fixed"] = Profile("fixed", 120.0, 1.0, 0.3, 16, 3, 0.35, 6.0, 1.0)
ratestart.PROFILES["legacy_mobile"] = Profile("mobile", 10.0, 1.0, 0.3, 8, 2, 0.5, 6.0, 0.5)

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "analysis" / "results" / "rate_start_0048"
KEY = "PEER"
SNR0 = (10.0, 16.0, 22.0)
FIRST_CH = ("awgn", "fade5", "fade13", "drift")
AGE_CH = ("awgn", "fade5", "fade13", "drift", "step3", "step6", "step10", "fade5step6", "walk", "fade5walk")
MIX_CH = ("awgn", "fade5", "fade13", "drift", "steps", "fade5steps", "walk", "fade5walk")
GAPS = (1.0, 3.0, 10.0, 30.0, 100.0, 300.0, 600.0)
SIZES3 = (256, 2048, 7936)
MIX_SIZES = (256, 512, 1024, 2048, 4096, 7936)
FD = {"fade5": 5.0, "fade13": 13.4}

# policy name -> RateStart kwargs (None = the default RateBook, no policy)
FIRST_POL = {
    "a": None,
    "b": dict(first_contact="b"),
    "b2": dict(first_contact="b2"),
    "c0": dict(first_contact="c", c_margin_db=0.0),
    "c2": dict(first_contact="c", c_margin_db=2.0),
    "c4": dict(first_contact="c", c_margin_db=4.0),
    "c2+3": dict(first_contact="c", c_margin_db=2.0),       # partner's burst 3 dB stronger than ours at the partner (asymmetry)
    "c2-3": dict(first_contact="c", c_margin_db=2.0),
    "c2_old": dict(first_contact="c", c_margin_db=2.0),        # the partner's burst was heard 120 s before (not 5 s)
    "d": dict(first_contact="d", c_margin_db=2.0, d_fallback="b2"),
    "d_nohear": dict(first_contact="d", c_margin_db=2.0, d_fallback="b2"),
    "dB": dict(first_contact="d", c_margin_db=2.0, d_fallback="b"),
    "dB_nohear": dict(first_contact="d", c_margin_db=2.0, d_fallback="b"),
}
ASYM = {"c2+3": 3.0, "c2-3": -3.0}
NO_HEAR = ("d_nohear", "dB_nohear")
HEARD_AGE = {"c2_old": 120.0}


def mix_pol():
    """Expiry policies of the traffic mix: name -> (RateStart kwargs or None, hear rate per s or 0, oracle)."""
    p = {"none": (None, 0.0, False), "oracle": (None, 0.0, True), "always": (dict(expiry="always", profile="legacy_mobile"), 0.0, False)}
    for t in (3, 10, 30, 100, 300, 1000):
        p[f"cost_T{t}"] = (dict(expiry="cost", profile="legacy_mobile", t_valid_s=float(t)), 0.0, False)
    for thr in (0.1, 1.0, 3.0):
        p[f"cost_T10_thr{thr:g}"] = (dict(expiry="cost", profile="legacy_mobile", t_valid_s=10.0, ping_air_s=thr), 0.0, False)
    p["cost_T10_g0"] = (dict(expiry="cost", profile="legacy_mobile", t_valid_s=10.0, growth_db=0.0), 0.0, False)       # ping only, no margin growth
    p["cost_T120_g0"] = (dict(expiry="cost", profile="legacy_fixed", t_valid_s=120.0, growth_db=0.0, detect=False), 0.0, False)
    p["noping_T10"] = (dict(expiry="cost", profile="legacy_mobile", t_valid_s=10.0, ping_air_s=1e9), 0.0, False)        # margin growth only
    p["legacy_prof_fixed"] = (dict(expiry="cost", profile="legacy_fixed", detect=False), 0.0, False)       # the placeholders of docs/native-interface.md 6b
    p["legacy_prof_mobile"] = (dict(expiry="cost", profile="legacy_mobile", detect=False), 0.0, False)
    for nm, thr in (("fixed", 0.3), ("mobile", 1.0)):                                             # the other ping threshold of each profile
        p[f"prof_{nm}_thr{thr:g}"] = (dict(expiry="cost", profile=nm, detect=False, ping_air_s=thr), 0.0, False)
    p["prof_fixed"] = (dict(expiry="cost", profile="fixed", detect=False), 0.0, False)
    p["prof_mobile"] = (dict(expiry="cost", profile="mobile", detect=False), 0.0, False)
    p["prof_auto"] = (dict(expiry="cost", profile="fixed", detect=True), 0.0, False)       # fixed station, link profile from the variability
    p["prof_today"] = (dict(expiry="none", profile=None), 0.0, False)
    for al in (0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.5, 0.7):                                                        # adaptation speed of the controller alone
        p[f"ctrl_a{al:g}"] = (dict(expiry="none", profile="legacy_mobile", detect=False, overrides=dict(alpha=al)), 0.0, False)
    for ln in (2, 3, 4):
        p[f"ctrl_l{ln}"] = (dict(expiry="none", profile="legacy_mobile", detect=False, overrides=dict(lost_to_base=ln)), 0.0, False)
    p["ctrl_fixed"] = (dict(expiry="none", profile="legacy_fixed", detect=False), 0.0, False)           # only the controller constants of 'fixed', no ageing
    for t in (10, 30, 100, 300):                                                                  # T_valid sweep, no margin growth
        p[f"fx_T{t}"] = (dict(expiry="cost", profile="legacy_fixed", t_valid_s=float(t), growth_db=0.0, detect=False), 0.0, False)
        p[f"mb_T{t}_w1"] = (dict(expiry="cost", profile="legacy_mobile", t_valid_s=float(t), growth_db=0.0, detect=False,
                                 overrides=dict(ping_weight=1.0)), 0.0, False)                    # mobile constants, ping replaces the estimate
        p[f"mb_T{t}_w05"] = (dict(expiry="cost", profile="legacy_mobile", t_valid_s=float(t), growth_db=0.0, detect=False), 0.0, False)
    for thr in (1.0, 2.0, 3.0):
        p[f"prof_auto_thr{thr:g}"] = (dict(expiry="cost", profile="fixed", detect=True, detector_thr_db=thr), 0.0, False)
    p["none_heard_blend"] = (dict(expiry="none", profile=None, passive="blend"), 1 / 60, False)
    for a in (3.0, -3.0):
        p[f"none_heard_blend{a:+g}"] = (dict(expiry="none", profile=None, passive="blend"), (1 / 60, a), False)
        p[f"none_heard_age{a:+g}"] = (dict(expiry="none", profile=None, passive="age"), (1 / 60, a), False)
    p["cost_T10_heard_age"] = (dict(expiry="cost", profile="legacy_mobile", t_valid_s=10.0, passive="age"), 1 / 60, False)
    p["cost_T10_heard_blend"] = (dict(expiry="cost", profile="legacy_mobile", t_valid_s=10.0, passive="blend"), 1 / 60, False)
    return p


MIX_POL = mix_pol()


# ---------------------------------------------------------------- channels
def make_channel(kind, snr0, seed, t_step=0.0):
    """kind = [fade5 | fade13] + [awgn | drift | step<dB> | steps]; a bare 'fade5' is Rayleigh around a constant mean."""
    rng = np.random.default_rng(seed)
    emu, rest = None, kind
    for f in FD:
        if kind.startswith(f):
            from sounder.channel_emu import Emulator
            emu, rest = Emulator(226_400.0, FD[f], seed % (2 ** 31)), kind[len(f):] or "awgn"
    fn = None
    if rest == "drift":
        ph = rng.uniform(0, 2 * math.pi)
        fn = lambda t: snr0 + 5.0 * np.sin(2 * math.pi * np.asarray(t, float) / 1200.0 + ph)       # noqa: E731
    elif rest.startswith("step") and rest != "steps":
        d = float(rest[4:]) * (1 if rng.random() < 0.5 else -1)
        fn = lambda t: snr0 + d * (np.asarray(t, float) >= t_step)                                    # noqa: E731
    elif rest == "walk":                      # shadowing of a moving station: Ornstein-Uhlenbeck, sigma 8 dB, correlation time 60 s (fits the field data)
        from scipy.signal import lfilter
        phi = math.exp(-1.0 / 60.0)
        x = lfilter([1.0], [1.0, -phi], rng.normal(0.0, 8.0 * math.sqrt(1 - phi * phi), 203_000))
        fn = lambda t: snr0 + x[np.minimum(np.asarray(t, float).astype(int) + 3000, len(x) - 1)]            # noqa: E731
    elif rest == "steps":
        n = 400
        t_j = np.cumsum(rng.exponential(300.0, n))
        lv, cur = [0.0], 0.0
        for _ in range(n):
            cur = float(np.clip(cur + rng.choice([-10, -6, -3, 3, 6, 10]), -10, 10))
            lv.append(cur)
        lv = np.array(lv)
        fn = lambda t: snr0 + lv[np.searchsorted(t_j, np.asarray(t, float))]                          # noqa: E731
    elif rest != "awgn":
        raise ValueError(kind)
    return Channel(snr0, emu, snr_fn=fn)


def snr_at(ch, t):
    return float(ch.snr34(t)[0])


def local_mean(ch, t, win=1.5):
    """What an oracle that knows the channel uses as the estimate: mean SNR in dB over the next `win` seconds (the burst's time)."""
    return float(np.mean(ch.snr34(t + np.arange(0.0, win, 0.025))))


def oracle_option(snr34, margin=1.0, extra=0.0):
    o = olla.Olla(olla.design_options(), margin=margin)
    o.est = snr34
    return o.choose(extra)


# ---------------------------------------------------------------- one station sending to one partner
class Sim:
    def __init__(self, ch, pol_kw, seed, oracle=False, hear_rate=0.0, hear_asym=0.0):
        self.policy = None if pol_kw is None else RateStart(**pol_kw)
        self.rates = RateBook(policy=self.policy)
        self.agg = Aggregator(rates=self.rates, ack_policy="all")
        self.ch, self.env, self.oracle, self.t_free, self.mid = ch, ChannelEnv(ch, random.Random(seed)), oracle, 0.0, 0
        self.hear_rate, self.hear_asym, self.hrng, self.t_heard_next = hear_rate, hear_asym, random.Random(seed + 7), None
        self.log = []                       # data bursts: (t_start, info_rate, est_before, true_snr, status, n_user)
        self.pings = self.unreach = self.gave_up = self.lost_bytes = 0

    def hear(self, t, snr34_db=None, asym=0.0, noise=1.2):
        """A burst of the partner was heard at time t (header SINR, `noise` dB estimation noise, `asym` dB stronger than the link we send on)."""
        s = (snr_at(self.ch, t) if snr34_db is None else snr34_db) + asym
        self.rates.heard(KEY, t, per_tables.esn0_header(s) + self.hrng.gauss(0.0, noise))

    def _hear_until(self, t):
        if not self.hear_rate:
            return
        if self.t_heard_next is None:
            self.t_heard_next = self.hrng.expovariate(self.hear_rate)
        while self.t_heard_next < t:
            self.hear(self.t_heard_next, asym=self.hear_asym)
            self.t_heard_next += self.hrng.expovariate(self.hear_rate)

    def message(self, t_arr, n):
        """Send a message of n user bytes (frames of 256 B payload); returns dict of the message."""
        self._hear_until(t_arr)
        t = max(t_arr, self.t_free) + 0.01
        nf = -(-n // 256)
        sizes = [256] * (nf - 1) + [n - 256 * (nf - 1)]
        self.mid += 1
        pay = {}
        for i, s in enumerate(sizes):
            fb = ((self.mid << 8) | i).to_bytes(4, "big") + bytes(s + 12)
            pay[fb[:4]] = s
            self.agg.add_tx(TxFrame(fb, KEY, t_arr))
        got, failed, bursts = 0, 0, 0
        while len(self.agg):
            self._hear_until(t)
            o = self.rates._o(KEY)
            if self.oracle and self.mid > 1:          # the first message of a link has no channel knowledge either
                o.est = local_mean(self.ch, t)
            est = o.est
            b = self.agg.build(t, until=t)
            out = run_exchange(b, t, self.env, self.rates)
            r = out.result
            if b.probe:
                self.pings += 1
                if r.status == "unreachable":
                    self.unreach += 1
                    r.failed_frames = self.agg.fail_queue(KEY, t)                  # what RadioMedium does: the queued frames fail fast
                    failed += sum(pay.pop(f.frame[:4], 0) for f in r.failed_frames)
            else:
                bursts += 1
                self.gave_up += r.status == "gave_up"
                self.log.append((t, b.opt.info_rate, est, snr_at(self.ch, t), r.status, b.n_user))
                for _, f in out.frames:         # (kind, frame) since the native interface (task 0048 item 5); the study ran before
                    got += pay.pop(f[:4], 0)
            t = out.t_end
        self.t_free = t
        return dict(t_arr=t_arr, t_end=t, n=n, delivered=got, failed=failed, bursts=bursts)


def gp(delivered, secs):
    return 8e-3 * delivered / secs if secs > 0 else 0.0          # kbit/s


# ---------------------------------------------------------------- (i) first contact
def first_contact(task):
    kind, snr0, pol, size, seed = task
    ch = make_channel(kind, snr0, seed)
    t0 = 100.0 + (seed % 997) * 1.3
    sim = Sim(ch, FIRST_POL[pol], seed)
    if sim.policy is not None and pol not in NO_HEAR:
        sim.hear(t0 - HEARD_AGE.get(pol, 5.0), asym=ASYM.get(pol, 0.0))
    final = oracle_option(snr0)
    t, tot, msgs = t0, 0, []
    for _ in range(10):
        m = sim.message(t, size)
        msgs.append(m)
        t = m["t_end"]
        tot += m["delivered"]
    t_fin = next((b[0] - t0 for b in sim.log if b[1] >= final.info_rate - 1), float("nan"))
    ch_burst = next(((b[2], b[3], b[1]) for b in sim.log if b[2] is not None), None)     # first burst at which an estimate existed
    if ch_burst is not None:
        orc = oracle_option(ch_burst[1]).info_rate
        err, rel = ch_burst[0] - ch_burst[1], ch_burst[2] / orc
        hi = float(ch_burst[2] > orc * 1.001)
    else:
        err = rel = hi = float("nan")
    return dict(t_final=t_fin, gp10=gp(tot, t - t0), t_msg1=msgs[0]["t_end"] - t0, lost=sum(m["n"] - m["delivered"] for m in msgs) / (10 * size),
                err_db=err, err2_db=err * err, rate_hi=hi, rate_rel=rel, pings=sim.pings, gave_up=sim.gave_up, n_first=sim.log[0][5])


# ---------------------------------------------------------------- (ii) age of the estimate
AGE_VARIANTS = {
    "oracle": None,
    "stale": None,
    "grow_T10": dict(expiry="cost", profile="legacy_mobile", t_valid_s=10.0, ping_air_s=1e9),
    "grow_T120": dict(expiry="cost", profile="legacy_fixed", t_valid_s=120.0, ping_air_s=1e9),
    "ping_T10": dict(expiry="cost", profile="legacy_mobile", t_valid_s=10.0, growth_db=0.0),
    "ping_T120": dict(expiry="cost", profile="legacy_fixed", t_valid_s=120.0, growth_db=0.0),
    "cost_T10": dict(expiry="cost", profile="legacy_mobile", t_valid_s=10.0),
    "cost_T120": dict(expiry="cost", profile="legacy_fixed", t_valid_s=120.0),
    "always": dict(expiry="always", profile="legacy_mobile"),
}


def age_run(task):
    kind, snr0, gap, size, seed = task
    t0 = 200.0 + (seed % 1009) * 1.7
    t1 = t0 + gap
    ch = make_channel(kind, snr0, seed, t_step=t0 + gap / 2)
    rng = random.Random(seed)
    ctl = olla.Olla(olla.design_options(), margin=1.0)                         # the estimate after 5 ACK reports 0.3 s apart (EWMA alpha 0.5)
    for dt in (1.2, 0.9, 0.6, 0.3, 0.0):
        ctl.update(True, (True,), snr34_db=snr_at(ch, t0 - dt) + rng.gauss(0.0, 1.0))
    z = ctl.est
    true1 = local_mean(ch, t1)                                                 # the channel's level when the burst goes
    res = dict(err_db=z - true1, orc_rate=oracle_option(true1).info_rate)
    for name, kw in AGE_VARIANTS.items():
        sim = Sim(ch, kw, seed * 31 + 5)
        o = sim.rates._o(KEY)
        o.est, o.margin = (true1 if name == "oracle" else z), ctl.margin
        if sim.policy is not None:
            sim.policy.note_report(KEY, t0, z)
        nf = -(-size // 256)
        for i in range(nf):
            sim.agg.add_tx(TxFrame(((1 << 8) | i).to_bytes(4, "big") + bytes((256 if i < nf - 1 else size - 256 * (nf - 1)) + 12), KEY, t1))
        t, got, ping, first_rate = t1 + 0.01, 0, 0, None
        while True:                                                            # ping (if any) and the first data burst
            b = sim.agg.build(t, until=t)
            out = run_exchange(b, t, sim.env, sim.rates)
            t = out.t_end
            if b.probe:
                ping += 1
                if out.result.status == "unreachable":
                    break
                continue
            first_rate = b.opt.info_rate
            got = sum(256 for _ in out.frames)
            break
        res[name] = dict(gp=gp(got, t - t1), rate=first_rate, ping=ping)
    return res


# ---------------------------------------------------------------- (iii) / (iv) traffic mix
N_MSG = 60


def mix_run(task):
    kind, snr0, pol, seed = task
    kw, hear, oracle = MIX_POL[pol]
    hear, asym = hear if isinstance(hear, tuple) else (hear, 0.0)
    rng = np.random.default_rng(seed + 12345)
    sizes = rng.choice(MIX_SIZES, N_MSG)
    gaps = np.exp(rng.uniform(math.log(1.0), math.log(600.0), N_MSG))
    ch = make_channel(kind, snr0, seed)
    sim = Sim(ch, kw, seed, oracle, hear, asym)
    t, tot, secs, lost = 50.0, 0, 0.0, 0
    cls = {c: [0, 0.0] for c in ("<10s", "10-100s", ">100s")}
    mob = []
    for n, g in zip(sizes, gaps):
        t += g
        m = sim.message(t, int(n))
        dt = m["t_end"] - t
        tot, secs, lost, t = tot + m["delivered"], secs + dt, lost + int(n) - m["delivered"], max(t, m["t_end"])
        c = cls["<10s" if g < 10 else "10-100s" if g < 100 else ">100s"]
        c[0] += m["delivered"]
        c[1] += dt
        if sim.policy is not None:
            mob.append(sim.policy.effective(KEY) == "mobile")
    return dict(gp=gp(tot, secs), bytes=int(tot), secs=secs, lost_frac=lost / int(sizes.sum()), pings=sim.pings, unreach=sim.unreach,
                gave_up=sim.gave_up, mobile_frac=float(np.mean(mob)) if mob else float("nan"),
                cls={k: gp(v[0], v[1]) for k, v in cls.items()}, cls_n={k: v[1] for k, v in cls.items()})


# ---------------------------------------------------------------- aggregation
def ci(x):
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    if len(x) < 2:
        return [float(np.mean(x)) if len(x) else float("nan"), float("nan"), len(x)]
    return [float(x.mean()), float(1.96 * x.std(ddof=1) / math.sqrt(len(x))), len(x)]


def paired(a, b):
    """mean and 1.96 SE of a - b (same seeds)"""
    return ci(np.asarray(a, float) - np.asarray(b, float))


def run_first(seeds, jobs, quick):
    chs, snrs = (("awgn", "fade5"), (16.0,)) if quick else (FIRST_CH, SNR0)
    sizes = (256, 2048) if quick else SIZES3
    tasks = [(k, s, p, z, sd) for k in chs for s in snrs for p in FIRST_POL for z in sizes for sd in seeds]
    t = time.time()
    res = pmap(first_contact, tasks, jobs=jobs)
    out = {}
    for tk, r in zip(tasks, res):
        out.setdefault("|".join(map(str, tk[:4])), []).append(r)
    cells = {}
    for key, rs in out.items():
        cells[key] = {f: ci([r[f] for r in rs]) for f in rs[0]}
        cells[key]["rms_err_db"] = [float(np.sqrt(np.nanmean([r["err2_db"] for r in rs]))), 0.0, len(rs)]
    for key, rs in out.items():                            # paired difference to policy a
        k, s, p, z = key.split("|")
        ra = out[f"{k}|{s}|a|{z}"]
        cells[key]["d_gp10"] = paired([r["gp10"] for r in rs], [r["gp10"] for r in ra])
        cells[key]["d_t_final"] = paired([r["t_final"] for r in rs], [r["t_final"] for r in ra])
    print(f"first: {len(tasks)} runs in {time.time() - t:.0f} s", flush=True)
    return cells


def run_age(seeds, jobs, quick):
    chs, snrs = (("awgn", "fade5", "step6"), (16.0,)) if quick else (AGE_CH, SNR0)
    gaps, sizes = ((1.0, 30.0, 300.0), (2048,)) if quick else (GAPS, SIZES3)
    tasks = [(k, s, g, z, sd) for k in chs for s in snrs for g in gaps for z in sizes for sd in seeds]
    t = time.time()
    res = pmap(age_run, tasks, jobs=jobs)
    out = {}
    for tk, r in zip(tasks, res):
        out.setdefault("|".join(map(str, tk[:4])), []).append(r)
    cells = {}
    for key, rs in out.items():
        c = {"err_db": ci([r["err_db"] for r in rs]), "abs_err_db": ci([abs(r["err_db"]) for r in rs]),
             "too_high": ci([r["err_db"] > 1.0 for r in rs]), "too_low": ci([r["err_db"] < -1.0 for r in rs])}
        for v in AGE_VARIANTS:
            c[v] = ci([r[v]["gp"] for r in rs])
            c["d_" + v] = paired([r[v]["gp"] for r in rs], [r["oracle"]["gp"] for r in rs])
            c["ping_" + v] = ci([r[v]["ping"] for r in rs])
        c["d_cost_vs_stale"] = paired([r["cost_T10"]["gp"] for r in rs], [r["stale"]["gp"] for r in rs])
        c["d_ping_vs_stale"] = paired([r["always"]["gp"] for r in rs], [r["stale"]["gp"] for r in rs])
        cells[key] = c
    print(f"age: {len(tasks)} runs in {time.time() - t:.0f} s", flush=True)
    return cells


def run_mix(seeds, jobs, quick, only=None):
    chs, snrs = (("awgn", "fade5"), (16.0,)) if quick else (MIX_CH, SNR0)
    pols = ("none", "always", "cost_T10", "prof_fixed", "prof_mobile", "prof_auto", "oracle") if quick else tuple(MIX_POL)
    if only:
        pols = tuple(dict.fromkeys(("none", *only)))
    tasks = [(k, s, p, sd) for k in chs for s in snrs for p in pols for sd in seeds]
    t = time.time()
    res = pmap(mix_run, tasks, jobs=jobs)
    out = {}
    for tk, r in zip(tasks, res):
        out.setdefault("|".join(map(str, tk[:3])), []).append(r)
    cells = {}
    for key, rs in out.items():
        k, s, p = key.split("|")
        rn = out[f"{k}|{s}|none"]
        c = {f: ci([r[f] for r in rs]) for f in ("gp", "lost_frac", "pings", "unreach", "gave_up", "mobile_frac")}
        c["d_gp_vs_none"] = paired([r["gp"] for r in rs], [r["gp"] for r in rn])
        for cl in rs[0]["cls"]:
            c["gp_" + cl] = ci([r["cls"][cl] for r in rs])
        cells[key] = c
    print(f"mix: {len(tasks)} runs in {time.time() - t:.0f} s", flush=True)
    return cells


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--part", choices=["first", "age", "mix", "all"], default="all")
    ap.add_argument("--seeds", type=int, default=100)
    ap.add_argument("--quick", action="store_true", help="smoke run: small grid, few seeds")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--master-seed", type=int, default=480006)
    ap.add_argument("--mix-only", help="comma list of mix policies to (re)run; needs --merge: the cells replace those of the merged file")
    ap.add_argument("--merge", help="results file whose parts are kept (with --mix-only)")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    seeds = spawn_seeds(a.master_seed, 4 if a.quick and a.seeds == 100 else a.seeds)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    f = out / "results.json"
    res = json.loads(Path(a.merge).read_text()) if a.merge else json.loads(f.read_text()) if f.exists() and not a.quick else {}
    res["meta"] = dict(seeds=len(seeds), master_seed=a.master_seed, profiles={k: v.__dict__ for k, v in PROFILES.items() if not k.startswith("legacy")}, n_msg=N_MSG,
                       quick=a.quick)
    for part, fn in (("first", run_first), ("age", run_age), ("mix", run_mix)):
        if a.part in (part, "all"):
            if part == "mix" and a.mix_only:
                res[part].update(fn(seeds, a.jobs, a.quick, a.mix_only.split(",")))
            else:
                res[part] = fn(seeds, a.jobs, a.quick)
    f.write_text(json.dumps(res, indent=1, sort_keys=True))
    print("wrote", f)


if __name__ == "__main__":
    main()

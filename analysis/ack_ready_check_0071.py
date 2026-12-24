# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0071 item 4: `tnc.radio_ack.run_exchange` with the ACK-ready rule (policy A, `HwProfile` presets h3_*) against the numbers of task 0069.

    python3 -m analysis.ack_ready_check_0071 [--jobs N] [--quick] [--out DIR]

Same cases, seeds and random draws as `analysis.ack_ready_sim_0069` (`clean_goodput`, `fading_run`), but the exchange is `run_exchange` itself:
  * the sender's time-out and expectation are `hw.ack_timeout_for(burst)`, built from the preset's rounded coefficients (the sim uses the per-rate fit at full precision);
  * the receiver's ready time is the true decode model of the sim (`ready_model_s`, fit residual included) times the lognormal spread, chip delay and the
    rare scheduler events, passed as `ready_fn` (the part that in the real system is measured: the device-time event decode_ready).
Not identical code paths (reported in analysis/results/ack_ready_check_0071/report.md): the closed loop here drives `modem.olla.Olla` through a small adaptor that
`run_exchange` calls as its `rates` object (the sim calls the controller itself after each exchange; the SINR report is drawn from `env.report` at the end of the
exchange in both, but one draw sequence differs), and bursts are synthetic (zero payload, `flag_rule=False`: the receiver answers whenever the header was decoded, as the sim).
"""
import argparse
import json
import random
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

from analysis import ack_ready_sim_0069 as S
from modem import olla
from modem.parallel import add_jobs_argument, pmap
from tnc import airtime, hwprofile
from tnc.radio_ack import run_exchange

HW = hwprofile.PROTOCOL
OVH_EXTRA = HW.exchange_overhead_s - HW.ta_s - HW.ack_s       # task 0088: 0 (one exchange definition, TA + ACK per round); was 36.75 ms (conservative column, 90 ms instead of TA + ACK)


# The decode-model coefficients of the h3 presets as they were in tasks 0069-0075 (fits of the spike proxy of task 0062), frozen here: the analyses and tests of those tasks (ready times
# drawn from the 0069 kernel model) stay reproducible although the presets carry the pinned board fit since task 0076 item 7. TX build model = the presets' (unchanged).
_B = hwprofile.H3_BATCH_NEON
HIST_NEON = replace(hwprofile.PROTOCOL, name="h3_batch_neon", decode_c0_s=5.7644e-3, decode_c1_s_per_bit=3.7439e-7, decode_c2_s_per_symbol=(4.3046e-6, 7.1023e-6, 12.6915e-6),
                    ack_ready_k=1.0, ack_ready_margin_s=0.010, build_t0_s=_B.build_t0_s, build_t1_s_per_bit=_B.build_t1_s_per_bit, build_t2_s_per_symbol=_B.build_t2_s_per_symbol)
HIST_SCALAR = replace(HIST_NEON, name="h3_batch_scalar", decode_c0_s=6.0270e-3, decode_c1_s_per_bit=1.4260e-6, decode_c2_s_per_symbol=(4.3046e-6, 7.1023e-6, 12.6916e-6))
HIST_UNKNOWN = replace(HIST_NEON, name="h3_unknown_peer", ack_ready_k=1.5)


def fake_burst(mode, rate, n_user):
    sizes = airtime.codeword_user_sizes(n_user)
    return SimpleNamespace(opt=SimpleNamespace(mode=mode, rate=rate, symbol_rate=olla.RATES[rate]), n_user=n_user, sizes=list(sizes),
                           codewords=[bytes(z) for z in sizes], ack_requested=True, probe=False, key="peer", bcast=False, seq=0, frames=[None])


class Adaptor:
    """The `rates` object of run_exchange for the OLLA controller (what `fading_run` does after each exchange)."""

    def __init__(self, ctl, env=None, report_at_start=False):
        self.ctl, self.env, self.report_at_start, self.t_start = ctl, env, report_at_start, 0.0

    def update(self, key, ack_ok, cw_ok, snr, **kw):
        if self.report_at_start and ack_ok:              # the 0069 sim asks the channel for the report at the START of the exchange; run_exchange passes the one at the ACK
            snr = self.env.report(self.t_start)
        self.ctl.update(ack_ok, cw_ok, snr34_db=snr)


def profile(variant="neon", k=1.0, m=0.010, base=None):
    b = base or (HIST_NEON if variant == "neon" else HIST_SCALAR)
    return replace(b, ack_ready_k=k, ack_ready_margin_s=m)


def make_ready(rng, variant, s, heavy, chip_s, payload="batch"):
    def ready(r_model, mode, rate, n):
        return S.draw_r(rng, S.ready_model_s(mode, rate, n, variant, payload), s, heavy, chip_s)
    return ready


class Lossless:
    hdr_ok = staticmethod(lambda opt, t, d: True)
    cw_ok = staticmethod(lambda opt, n, t, d: [True] * n)
    ack_ok = staticmethod(lambda t, h: h)
    report = staticmethod(lambda t: 99.0)


def clean_goodput(mode, rate, n_user, hw, variant="neon", s=0.10, heavy=1, chip_s=0.0, n_ex=4000, seed=1, payload="batch"):
    rng = random.Random(seed)
    ready = make_ready(rng, variant, s, heavy, chip_s, payload)
    b = fake_burst(mode, rate, n_user)
    tp = tc = nb = sp = 0.0
    for _ in range(n_ex):
        o = run_exchange(b, 0.0, Lossless, None, flag_rule=False, hw=hw, ready_fn=ready)
        tp += o.t_end
        tc += o.t_end + o.bursts * OVH_EXTRA
        nb += n_user
        sp += o.late_acks
    return dict(kbps_prot=8 * nb / tp / 1e3, kbps_cons=8 * nb / tc / 1e3, spurious_per_ex=sp / n_ex)


def fading_run(task):
    """(scenario, snr34, n_user, hw, variant, s, heavy, chip_s, seconds, seed, rate_set) -> totals; the structure of ack_ready_sim_0069.fading_run."""
    from sounder.channel_emu import Emulator
    from tnc.radiolink import Channel, ChannelEnv
    scen, snr, n_user, hw, variant, s, heavy, chip_s, seconds, seed, rates = task[:11]
    report_at_start = len(task) > 11 and task[11]
    rng = random.Random(seed)
    env = ChannelEnv(Channel(snr), rng) if scen == "clean" else ChannelEnv(Channel(snr, Emulator(226_400.0, 5.0, seed, profile=scen)), rng)
    ready = make_ready(rng, variant, s, heavy, chip_s)
    ctl = olla.Olla(olla.design_options(rates=tuple(olla.RATES[i] for i in rates)))
    ad = Adaptor(ctl, env, report_at_start)
    tp = tc = 0.0
    nb = sp = n_ex = 0
    while tp < seconds:
        o = ctl.choose()
        rate = olla.RATES.index(o.symbol_rate)
        n = min(n_user, S.cap_bytes(o.mode, rate))
        b = fake_burst(o.mode, rate, n)
        ad.t_start = tp
        out = run_exchange(b, tp, env, ad, flag_rule=False, hw=hw, ready_fn=ready)
        nb += sum(b.sizes[i] for i in out.rx_cw)                          # as the sim: codewords received at least once
        tc += (out.t_end - tp) + out.bursts * OVH_EXTRA
        tp, n_ex, sp = out.t_end, n_ex + 1, sp + out.late_acks
    return dict(t_prot=tp, t_cons=tc, bytes=nb, spurious=sp, exchanges=n_ex)


# ------------------------------------------------------------------ the comparison
CLEAN_CASES = [  # (label, mode, rate, n_user, variant, spread, k, m, chip_s, key of the stored 0069 row or None)
    ("64-QAM 5/6, 7936 B", 10, 0, 7936, "neon", 0.10, 1.0, 0.010, 0.007),
    ("64-QAM 5/6, 2048 B", 10, 0, 2048, "neon", 0.10, 1.0, 0.010, 0.007),
    ("64-QAM 5/6, 250 B", 10, 0, 250, "neon", 0.10, 0.25, 0.005, 0.0),
    ("QPSK 1/2, 7936 B", 0, 0, 7936, "neon", 0.10, 1.0, 0.010, 0.007),
    ("scalar 64-QAM 5/6, 7936 B", 10, 0, 7936, "scalar", 0.10, 1.0, 0.010, 0.007),
    ("64-QAM 5/6, 7936 B, spread 0.25", 10, 0, 7936, "neon", 0.25, 1.0, 0.010, 0.007),
    ("64-QAM 5/6, 7936 B, spread 0.25, k 0.25 m 5", 10, 0, 7936, "neon", 0.25, 0.25, 0.005, 0.007),
    ("64-QAM 5/6, 7936 B, spread 0.10, k 0.25 m 5, no chip", 10, 0, 7936, "neon", 0.10, 0.25, 0.005, 0.0),
    ("16-QAM 3/4, 7936 B, k 0.25 m 5, no chip", 6, 0, 7936, "neon", 0.10, 0.25, 0.005, 0.0),
]


def _clean_job(a):
    label, mode, rate, n, variant, s, k, m, chip, which = a
    if which == "tnc":
        r = clean_goodput(mode, rate, n, profile(variant, k, m), variant, s, 1, chip, 4000, 11)
    else:
        r = S.clean_goodput(mode, rate, n, S.Policy("A", k=k, m=m, variant=variant), s, 1, chip, 4000, 11)
    return dict(label=label, which=which, **r)


def _fade_job(a):
    which, scen, snr, variant, seed, seconds = a
    if which in ("tnc", "tnc-start"):
        r = fading_run((scen, snr, 7936, profile(variant), variant, 0.10, 1, 0.007, seconds, seed, (0, 1, 2), which == "tnc-start"))
    else:
        r = S.fading_run((scen, snr, 7936, dict(name="A", k=1.0, m=0.010, variant=variant), 0.10, 1, 0.007, seconds, seed, (0, 1, 2)))
    return dict(which=which, scen=scen, snr=snr, variant=variant, seed=seed, **r)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("analysis/results/ack_ready_check_0071"))
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--seeds", type=int, default=4, help="closed-loop seeds per case (0069 used 4)")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    seconds, seeds = (60.0, (1, 2)) if a.quick else (600.0, tuple(range(1, a.seeds + 1)))
    ct = [c + (w,) for c in CLEAN_CASES for w in ("tnc", "sim")]
    clean = pmap(_clean_job, ct, jobs=a.jobs)
    ft = [(w, scen, snr, "neon", sd, seconds) for scen, snr in (("ALPINE", 18.0), ("ALPINE", 26.0), ("STRESS", 18.0)) for sd in seeds for w in ("tnc", "tnc-start", "sim")]
    fade = pmap(_fade_job, ft, jobs=a.jobs)
    agg = {}
    for r in fade:
        g = agg.setdefault((r["scen"], r["snr"], r["which"]), dict(t_prot=0.0, t_cons=0.0, bytes=0, spurious=0, exchanges=0, per_seed=[]))
        for f in ("t_prot", "t_cons", "bytes", "spurious", "exchanges"):
            g[f] += r[f]
        g["per_seed"].append(8 * r["bytes"] / r["t_cons"] / 1e3)
    fading = [dict(scenario=k[0], snr34_db=k[1], which=k[2], kbps_prot=8 * g["bytes"] / g["t_prot"] / 1e3, kbps_cons=8 * g["bytes"] / g["t_cons"] / 1e3,
                   spurious_per_ex=g["spurious"] / max(1, g["exchanges"]), exchanges=g["exchanges"], per_seed_cons=g["per_seed"]) for k, g in agg.items()]
    res = dict(clean=clean, fading=fading, seconds=seconds, seeds=list(seeds))
    (a.out / "results.json").write_text(json.dumps(res, indent=1))
    print(f"{'case':58s} {'tnc cons':>9s} {'sim cons':>9s} {'diff':>6s} {'tnc spur':>9s} {'sim spur':>9s}")
    for i in range(0, len(clean), 2):
        t, s_ = clean[i], clean[i + 1]
        print(f"{t['label']:58s} {t['kbps_cons']:9.3f} {s_['kbps_cons']:9.3f} {t['kbps_cons'] - s_['kbps_cons']:6.3f} {t['spurious_per_ex']:9.4f} {s_['spurious_per_ex']:9.4f}")
    for f in fading:
        print(f"{f['scenario']} {f['snr34_db']:g} dB {f['which']:4s} cons {f['kbps_cons']:.3f} prot {f['kbps_prot']:.3f} spurious/ex {f['spurious_per_ex']:.4f} seeds {[round(x, 2) for x in f['per_seed_cons']]}")
    print("written", a.out / "results.json")


if __name__ == "__main__":
    main()

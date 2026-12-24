# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0072 item 1c: real peer decode model x model assumed by the sender, through `tnc.radio_ack.run_exchange`.

    python3 -m analysis.ack_mismatch_0072 [--jobs N] [--quick] [--out DIR]

Real peer (ready time drawn from its true model: NEON / scalar batch / streaming) x assumed model (the sender's time-out from the presets h3_batch_neon /
h3_batch_scalar / h3_streaming, k 1.0, m 10 ms). Extends analysis.ack_ready_check_0071 (fake_burst, Adaptor, make_ready, Lossless, OVH_EXTRA reused; same
spread 0.10, chip delay 7 ms, seeds). Then the variant "assumed NEON with larger k" (k sweep) against a scalar and a NEON peer. Analysis only: no preset or k is changed.
"""
import argparse
import json
import random
from pathlib import Path

from analysis import ack_ready_check_0071 as C, ack_ready_sim_0069 as S
from modem import olla
from modem.parallel import add_jobs_argument, pmap
from tnc import hwprofile
from tnc.radio_ack import run_exchange

REAL = {"neon": ("neon", "batch"), "scalar": ("scalar", "batch"), "streaming": ("neon", "streaming")}
PRESET = {"neon": C.HIST_NEON, "scalar": C.HIST_SCALAR, "streaming": hwprofile.H3_STREAMING,      # the 0069-0075 coefficients (frozen in C), not the presets since task 0076 item 7
          "unknown": C.HIST_UNKNOWN}          # "unknown": the preset of task 0073 (NEON coefficients, k 1.5), used with its own k
CASES = [("64-QAM 5/6", 10), ("16-QAM 3/4", 6)]
CAPS = (7936, 2048)
SPREAD, CHIP = 0.10, 0.007


def assumed_hw(name, k=1.0):
    if name == "unknown":
        k = PRESET[name].ack_ready_k
    return C.profile(base=PRESET[name], k=k, m=0.010)


def clean_job(a):
    real, assumed, k, mode, n, n_ex = a
    var, pay = REAL[real]
    r = C.clean_goodput(mode, 0, n, assumed_hw(assumed, k), var, SPREAD, 1, CHIP, n_ex, 11, pay)
    return dict(kind="clean", real=real, assumed=assumed, k=k, mode=mode, n=n, **r)


def fade_job(a):
    """OLLA closed loop under ALPINE; structure of ack_ready_check_0071.fading_run, with the payload kind of the real peer."""
    from sounder.channel_emu import Emulator
    from tnc.radiolink import Channel, ChannelEnv
    real, assumed, k, n_user, snr, seconds, seed = a
    var, pay = REAL[real]
    hw = assumed_hw(assumed, k)
    rng = random.Random(seed)
    env = ChannelEnv(Channel(snr, Emulator(226_400.0, 5.0, seed, profile="ALPINE")), rng)
    ready = C.make_ready(rng, var, SPREAD, 1, CHIP, pay)
    ctl = olla.Olla(olla.design_options(rates=tuple(olla.RATES[i] for i in (0, 1, 2))))
    ad = C.Adaptor(ctl)
    tp = tc = 0.0
    nb = sp = n_ex = 0
    while tp < seconds:
        o = ctl.choose()
        rate = olla.RATES.index(o.symbol_rate)
        b = C.fake_burst(o.mode, rate, min(n_user, S.cap_bytes(o.mode, rate)))
        out = run_exchange(b, tp, env, ad, flag_rule=False, hw=hw, ready_fn=ready)
        nb += sum(b.sizes[i] for i in out.rx_cw)
        tc += (out.t_end - tp) + out.bursts * C.OVH_EXTRA
        tp, n_ex, sp = out.t_end, n_ex + 1, sp + out.late_acks
    return dict(kind="alpine", real=real, assumed=assumed, k=k, n=n_user, snr=snr, seed=seed, t_prot=tp, t_cons=tc, bytes=nb, spurious=sp, exchanges=n_ex)


def agg_fade(rows):
    out = {}
    for r in rows:
        g = out.setdefault((r["real"], r["assumed"], r["k"], r["n"]), dict(t_prot=0.0, t_cons=0.0, bytes=0, spurious=0, exchanges=0))
        for f in g:
            g[f] += r[f]
    return [dict(real=k[0], assumed=k[1], k=k[2], n=k[3], kbps_prot=8 * g["bytes"] / g["t_prot"] / 1e3, kbps_cons=8 * g["bytes"] / g["t_cons"] / 1e3,
                 spurious=g["spurious"], exchanges=g["exchanges"], spurious_per_ex=g["spurious"] / max(1, g["exchanges"])) for k, g in out.items()]


KS = (1.0, 1.1, 1.2, 1.25, 1.5, 2.0, 3.0)


def run(jobs=None, quick=False, seeds=4, seconds=600.0, n_ex=4000, ks=KS):
    if quick:
        seeds, seconds, n_ex = 2, 60.0, 400
    names = list(REAL)
    ct = [(r, a, 1.0, m, n, n_ex) for r in names for a in names for _, m in CASES for n in CAPS]
    ct += [("scalar", "neon", k, m, n, n_ex) for k in ks if k != 1.0 for _, m in CASES for n in CAPS]
    ct += [("neon", "neon", k, m, n, n_ex) for k in ks if k != 1.0 for _, m in CASES for n in CAPS]
    ft = [(r, a, 1.0, n, 18.0, seconds, sd) for r in names for a in names for n in CAPS for sd in range(1, seeds + 1)]
    ft += [(r, "neon", k, n, 18.0, seconds, sd) for r in ("scalar", "neon") for k in ks if k != 1.0 for n in CAPS for sd in range(1, seeds + 1)]
    res = pmap(clean_job, ct, jobs=jobs) + pmap(fade_job, ft, jobs=jobs)
    clean = [r for r in res if r["kind"] == "clean"]
    return dict(clean=clean, alpine=agg_fade([r for r in res if r["kind"] == "alpine"]), seconds=seconds, seeds=seeds, n_clean=n_ex, ks=list(ks))


def run_unknown(jobs=None, quick=False, seeds=4, seconds=600.0, n_ex=4000):
    """Task 0073 item 1c: the unknown-peer preset (k 1.5) against NEON / scalar / streaming peers, next to the old assumption (h3_batch_neon, k 1.0)."""
    if quick:
        seeds, seconds, n_ex = 2, 60.0, 400
    names = list(REAL)
    ct = [(r, a, 1.0, m, n, n_ex) for r in names for a in ("neon", "unknown") for _, m in CASES for n in CAPS]
    ft = [(r, a, 1.0, n, 18.0, seconds, sd) for r in names for a in ("neon", "unknown") for n in CAPS for sd in range(1, seeds + 1)]
    res = pmap(clean_job, ct, jobs=jobs) + pmap(fade_job, ft, jobs=jobs)
    return dict(clean=[r for r in res if r["kind"] == "clean"], alpine=agg_fade([r for r in res if r["kind"] == "alpine"]),
                seconds=seconds, seeds=seeds, n_clean=n_ex)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("analysis/results/ack_mismatch_0072"))
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--seeds", type=int, default=4)
    ap.add_argument("--unknown", action="store_true", help="task 0073: only the unknown-peer preset (k 1.5) against the old assumption; writes results_unknown_0073.json")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    if a.unknown:
        res = run_unknown(a.jobs, a.quick, a.seeds)
        (a.out / "results_unknown_0073.json").write_text(json.dumps(res, indent=1))
        for r in res["clean"]:
            print(f"clean mode {r['mode']:2d} {r['n']:5d} B real {r['real']:9s} assumed {r['assumed']:9s} cons {r['kbps_cons']:7.2f} prot {r['kbps_prot']:7.2f} spur/ex {r['spurious_per_ex']:.3f}")
        for r in res["alpine"]:
            print(f"ALPINE18 {r['n']:5d} B real {r['real']:9s} assumed {r['assumed']:9s} cons {r['kbps_cons']:7.2f} prot {r['kbps_prot']:7.2f} spur/ex {r['spurious_per_ex']:.3f}")
        return
    res = run(a.jobs, a.quick, a.seeds)
    (a.out / "results.json").write_text(json.dumps(res, indent=1))
    for r in res["clean"]:
        if r["k"] == 1.0:
            print(f"clean mode {r['mode']:2d} {r['n']:5d} B real {r['real']:9s} assumed {r['assumed']:9s} cons {r['kbps_cons']:7.2f} prot {r['kbps_prot']:7.2f} spur/ex {r['spurious_per_ex']:.3f}")
    for r in res["alpine"]:
        if r["k"] == 1.0:
            print(f"ALPINE18 {r['n']:5d} B real {r['real']:9s} assumed {r['assumed']:9s} cons {r['kbps_cons']:7.2f} prot {r['kbps_prot']:7.2f} spur/ex {r['spurious_per_ex']:.3f}")
    print("written", a.out / "results.json")


if __name__ == "__main__":
    main()

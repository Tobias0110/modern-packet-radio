# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0032 item 2: the OLLA candidate (design thresholds lowered by L dB) on field-derived channels, against today's controller.
    python3 sim/rc_field.py [--lower 0,0.5,1,2] [--snrs 10,15,20,25,30,35] [--bursts 512,2048] [--duration 300] [--seeds 3] [--jobs N]
        [--out analysis/results/rc_candidate_20261028/field.json]
Channels (power gain g on the 1 kHz grid of sim/ratecontrol.py, mean 1), from the field statistics of 2026-10-25/26 (docs/test-plan.md):
  static      Rice K 24 dB, fd 0.5 Hz (stationary engine-off sites: burst-power sigma about 1 dB)
  moving      Rice K 12.5 dB, fd 6.7 Hz (50 km/h), log-normal shadowing sigma 4.2 dB, correlation time 1 s (Site B moving)
  hill        Rice K 5.8 dB, fd 6.7 Hz, shadowing sigma 7.5 dB, 1 s
  highway     Rice K 4.3 dB, fd 13.4 Hz (100 km/h), shadowing sigma 3.9 dB, 1 s, plus dropouts: 30 dB deeper for 2-10 s (uniform),
              on average one every 30 s (the field run had 22 loss stretches of 3+ bursts; the decodable part was 25-29 dB above
              free space)
  rayleigh*   Rayleigh, fd 0.5 / 5 / 13.4 Hz (the ADR 0016 references, as sim/rc_sweep.py, but new traces per seed)
  impulses    the static channel plus an SNR-independent codeword loss of 5 % (impulses that the blanker does not remove; the
              abstraction has no impulses, so this only shows how the outer loop reacts to losses the SNR report does not explain)
--real-rx: the receiver of the channel model is the full receiver of task 0029 instead of the abstraction: every codeword and header
PER curve is shifted by real - abstraction of its mode and rate (sim/real_thresholds.json, -1.5 to -2.7 dB), the controller keeps
its thresholds (minus lower_db). This is the case the candidate is meant for; without it the channel follows the abstraction and a
lower threshold is simply taken back by the OLLA margin.
Strategies: olla with lower_db in --lower, genie, base. Per cell: goodput, codeword PER, mode changes per minute, fraction of bursts one
rung too low (sim/ratecontrol.too_low; olla only). The SNR argument is the peak-power SNR in 34 kHz as in sim/ratecontrol.py.
ALPINE / STRESS (ADR 0005) are delay-spread profiles for the equalizer; the rate-control abstraction is flat, their effect enters
through the equalizer loss in the thresholds, so they are not separate channels here (sim/rc_sweep.py covers flat Rayleigh).
"""
import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np

SIM = Path(__file__).resolve().parent
sys.path.insert(0, str(SIM))
sys.path.insert(0, str(SIM.parent))
_cwd = os.getcwd()
os.chdir(SIM)
try:
    import ratecontrol as rc
finally:
    os.chdir(_cwd)
from fading_coded import jakes  # noqa: E402
from modem.parallel import add_jobs_argument, pmap, spawn_seeds  # noqa: E402

CHANNELS = {
    "static": dict(k_db=24.0, fd=0.5),
    "moving": dict(k_db=12.5, fd=6.7, shadow_db=4.2),
    "hill": dict(k_db=5.8, fd=6.7, shadow_db=7.5),
    "highway": dict(k_db=4.3, fd=13.4, shadow_db=3.9, dropouts=True),
    "rayleigh0.5": dict(k_db=None, fd=0.5),
    "rayleigh5": dict(k_db=None, fd=5.0),
    "rayleigh13": dict(k_db=None, fd=13.4),
    "impulses": dict(k_db=24.0, fd=0.5, extra_loss=0.05),
}
SHADOW_TAU_S = 1.0
RATE_LABEL = {28300.0: "28.3k", 14150.0: "14.15k", 7080.0: "7.08k", 7075.0: "7.08k"}


def real_offsets():
    """{(mode name as in ratecontrol.LAD, rate label): real - abstraction dB}."""
    d = json.loads((SIM / "real_thresholds.json").read_text())["thresholds"]
    return {(t["mode"].replace("-QAM", "QAM"), t["rate"]): t["real_db"] - t["abstraction_db"] for t in d}
DROP_DB, DROP_S, DROP_EVERY_S = 30.0, (2.0, 10.0), 30.0


def gain(ch, T, rng):
    """Power gain on the 1 kHz grid, mean 1 (before the dropouts)."""
    p = CHANNELS[ch]
    t = np.arange(int(T * rc.FS)) / rc.FS
    h = jakes(rng, p["fd"], t, 1, M=24)[0]
    if p["k_db"] is not None:
        k = 10 ** (p["k_db"] / 10)
        los = np.exp(1j * (2 * np.pi * p["fd"] * np.cos(rng.uniform(0, 2 * np.pi)) * t + rng.uniform(0, 2 * np.pi)))
        h = np.sqrt(k / (k + 1)) * los + np.sqrt(1 / (k + 1)) * h
    g = np.abs(h) ** 2
    if p.get("shadow_db"):
        a = np.exp(-1 / (SHADOW_TAU_S * rc.FS))
        w = rng.standard_normal(len(t)) * np.sqrt(1 - a * a)
        s = np.empty(len(t))
        s[0] = rng.standard_normal()
        for i in range(1, len(t)):
            s[i] = a * s[i - 1] + w[i]
        sh = 10 ** (p["shadow_db"] * s / 10)
        g = g * sh / np.mean(sh)
    if p.get("dropouts"):
        t0 = rng.exponential(DROP_EVERY_S)
        while t0 < T:
            d = rng.uniform(*DROP_S)
            g[int(t0 * rc.FS):int((t0 + d) * rc.FS)] *= 10 ** (-DROP_DB / 10)
            t0 += d + rng.exponential(DROP_EVERY_S)
    return g


def cell(arg):
    ch, snr, B, strat, lower, T, seed, real_rx, rule = arg
    rule, *rp = rule.split(":")          # "a", "a:1.0" (fast step), "a:0.5:3" (fast step, N lost ACKs)
    dkw = dict(dropout_rule=rule, fast_step=float(rp[0]) if rp else 0.5, drop_n=int(rp[1]) if len(rp) > 1 else 2)
    rng = np.random.default_rng(seed)
    g = gain(ch, T, rng)
    extra = CHANNELS[ch].get("extra_loss", 0.0)
    orig, orig_h = rc.per_cw, rc.per_hdr
    off = real_offsets() if real_rx else None
    if real_rx:
        rc.per_cw = lambda opt, K, s, gw: orig(opt, K, s - off[(opt[0]["name"], RATE_LABEL[opt[1]])], gw)
        rc.per_hdr = lambda s, gw: orig_h(s - off[("QPSK 1/2", RATE_LABEL[rc.BASE_RS])], gw)
    if extra:
        inner = rc.per_cw
        rc.per_cw = lambda *a: 1 - (1 - inner(*a)) * (1 - extra)
    try:
        r = rc.run(float(snr), 0.0, B, strat, T, seed=int(rng.integers(1 << 31)), g=g, lower_db=lower, rung_metric=strat == "olla", **dkw)
    finally:
        rc.per_cw, rc.per_hdr = orig, orig_h
    return {k: r[k] for k in ("goodput_kbps", "cw_per", "mode_changes_per_min", "rung_low_frac")}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--channels", default=",".join(CHANNELS))
    ap.add_argument("--lower", default="0,0.5,1,2")
    ap.add_argument("--dropout-rule", default="none", help="task 0033: comma list of none,a,b,c with optional :fast_step[:N], e.g. none,a:0.5,a:1,b,c:0.5:3; "
                    "crossed with --lower")
    ap.add_argument("--snrs", default="10,15,20,25,30,35")
    ap.add_argument("--bursts", default="512,2048")
    ap.add_argument("--duration", type=float, default=300.0)
    ap.add_argument("--seeds", type=int, default=3, help="channel realisations per cell (same realisations for every strategy)")
    ap.add_argument("--seed", type=int, default=32)
    ap.add_argument("--real-rx", action="store_true", help="channel model with the measured receiver thresholds (see above)")
    ap.add_argument("--out", type=Path, default=SIM.parent / "analysis" / "results" / "rc_candidate_20261028" / "field.json")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    strats = [("olla", float(x), r) for x in a.lower.split(",") for r in a.dropout_rule.split(",")] + [("genie", 0.0, "none"), ("base", 0.0, "none")]
    keys = [(ch, int(s), int(B)) for ch in a.channels.split(",") for s in a.snrs.split(",") for B in a.bursts.split(",")]
    seeds = spawn_seeds(a.seed, len(keys) * a.seeds)
    tasks, idx = [], []
    for k, key in enumerate(keys):
        for r in range(a.seeds):
            sd = seeds[k * a.seeds + r]
            for st, lo, ru in strats:
                tasks.append((*key, st, lo, a.duration, sd, a.real_rx, ru))
                idx.append((key, f"{st}" if st != "olla" else f"olla{lo:g}" + ("" if ru == "none" else f"_{ru}")))
    out = pmap(cell, tasks, jobs=a.jobs)
    res = {}
    for (key, name), r in zip(idx, out):
        res.setdefault("_".join(map(str, key)), {}).setdefault(name, []).append(r)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.with_suffix(".seeds.json").write_text(json.dumps(res))      # per-seed values (small), for paired statistics
    summ = {}
    for k, row in res.items():
        summ[k] = {n: {m: (float(np.mean([x[m] for x in v])) if v[0][m] is not None else None) for m in v[0]} for n, v in row.items()}
        print(k, "  ".join(f"{n} {s['goodput_kbps']:.1f}" for n, s in summ[k].items()), flush=True)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps({"channels": CHANNELS, "duration_s": a.duration, "seeds": a.seeds, "real_rx": a.real_rx, "strategies": [n for _, n in idx[:len(strats)]],
                                 "cells": summ}, indent=1))
    print("wrote", a.out)


if __name__ == "__main__":
    main()

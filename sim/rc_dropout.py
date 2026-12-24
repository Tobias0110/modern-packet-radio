# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0033 item 1: pure dropout test of the OLLA dropout-recovery rules (modem/olla.py `dropout_rule`, sim/ratecontrol.run).
    python3 sim/rc_dropout.py [--rules none,a:0.5,a:1,b,c:0.5] [--snrs 15,25,35] [--durations 2,5,10] [--channels static,moving]
        [--seeds 12] [--real-rx] [--lost-to-base 0,2] [--jobs N] [--out analysis/results/rc_dropout_20261029/dropout.json]
One 30 dB dropout of D seconds at t = 60 s on the static / moving channel of sim/rc_field.py (no other dropouts), 2048-byte bursts, the run
continues for 130 s after the dropout. Pre-dropout goodput G0 = bytes delivered in 30..60 s / 30 s. Recovery time = time from the end of
the dropout to the start of the first 5 s window (windows start every 1 s) whose goodput is >= 90 % of G0 (forward-looking moving average:
a trailing window would contain the dropout's zeros and could not give less than its length); 130 s if it never happens (censored,
counted). Also: goodput in the 60 s after the dropout relative to G0 and the margin (dB) 10 s after the dropout.
Rule spec: none | a | b | c with optional :fast_step[:N] (see sim/rc_field.py). --lost-to-base: 0 = the sim of task 0032 (no fall-back to the base
mode after lost ACKs), 2 = as modem/olla.py (after 2 lost ACKs the base mode); comma list, crossed with the rules.
--real-rx: the channel follows the measured receiver (as sim/rc_field.py).
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

SIM = Path(__file__).resolve().parent
sys.path.insert(0, str(SIM))
sys.path.insert(0, str(SIM.parent))
import rc_field as F  # noqa: E402
from modem.parallel import add_jobs_argument, pmap, spawn_seeds  # noqa: E402

rc = F.rc
T0, PRE_S, POST_S, WIN_S, FRAC = 60.0, 30.0, 130.0, 5.0, 0.9
B = 2048


def recovery(trace, t_end, g0):
    """(recovery time s, goodput 60 s after / g0, margin 10 s after the dropout) from trace rows (t, dt, bytes, margin)."""
    tr = np.array([(t, b) for t, dt, b, m in trace])
    mg = np.array([m for *_, m in trace])
    tt, by = tr[:, 0], tr[:, 1]
    rec = POST_S
    for s in np.arange(0.0, POST_S - WIN_S - 3.0, 1.0):
        sel = (tt >= t_end + s) & (tt < t_end + s + WIN_S)
        if by[sel].sum() * 8 / WIN_S / 1e3 >= FRAC * g0:
            rec = float(s)
            break
    sel = (tt >= t_end) & (tt < t_end + 60.0)
    after = by[sel].sum() * 8 / 60.0 / 1e3
    k = np.searchsorted(tt, t_end + 10.0)
    return rec, after / g0, float(mg[min(k, len(mg) - 1)])


def cell(arg):
    ch, snr, D, rule, ltb, seed, real_rx = arg
    rng = np.random.default_rng(seed)
    T = T0 + D + POST_S
    g = F.gain(ch, T, rng)
    g[int(T0 * rc.FS):int((T0 + D) * rc.FS)] *= 10 ** (-F.DROP_DB / 10)
    orig, orig_h = rc.per_cw, rc.per_hdr
    if real_rx:
        off = F.real_offsets()
        rc.per_cw = lambda opt, K, s, gw: orig(opt, K, s - off[(opt[0]["name"], F.RATE_LABEL[opt[1]])], gw)
        rc.per_hdr = lambda s, gw: orig_h(s - off[("QPSK 1/2", F.RATE_LABEL[rc.BASE_RS])], gw)
    name, *rp = rule.split(":")
    trace = []
    try:
        r = rc.run(float(snr), 0.0, B, "olla", T, seed=int(rng.integers(1 << 31)), g=g, dropout_rule=name,
                   fast_step=float(rp[0]) if rp else 0.5, drop_n=int(rp[1]) if len(rp) > 1 else 2, lost_to_base=ltb, trace=trace)
    finally:
        rc.per_cw, rc.per_hdr = orig, orig_h
    tt = np.array([t for t, *_ in trace])
    by = np.array([b for _, _, b, _ in trace])
    g0 = by[(tt >= T0 - PRE_S) & (tt < T0)].sum() * 8 / PRE_S / 1e3
    rec, rel, mg = recovery(trace, T0 + D, g0)
    return dict(g0=g0, rec_s=rec, censored=rec >= POST_S, after_rel=rel, margin10=mg)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rules", default="none,a:0.5,a:1,b,c:0.5")
    ap.add_argument("--channels", default="static,moving")
    ap.add_argument("--snrs", default="15,25,35")
    ap.add_argument("--durations", default="2,5,10")
    ap.add_argument("--lost-to-base", default="0,2")
    ap.add_argument("--seeds", type=int, default=12)
    ap.add_argument("--seed", type=int, default=33)
    ap.add_argument("--real-rx", action="store_true")
    ap.add_argument("--out", type=Path, default=SIM.parent / "analysis" / "results" / "rc_dropout_20261029" / "dropout.json")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    keys = [(ch, int(s), float(d)) for ch in a.channels.split(",") for s in a.snrs.split(",") for d in a.durations.split(",")]
    seeds = spawn_seeds(a.seed, len(keys) * a.seeds)
    tasks, idx = [], []
    for k, (ch, s, d) in enumerate(keys):
        for r in range(a.seeds):
            for ltb in map(int, a.lost_to_base.split(",")):
                for ru in a.rules.split(","):
                    tasks.append((ch, s, d, ru, ltb, seeds[k * a.seeds + r], a.real_rx))
                    idx.append((f"{ch}_{s}_{d:g}", f"{ru}|ltb{ltb}"))
    out = pmap(cell, tasks, jobs=a.jobs)
    res = {}
    for (key, name), r in zip(idx, out):
        res.setdefault(key, {}).setdefault(name, []).append(r)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps({"real_rx": a.real_rx, "seeds": a.seeds, "window_s": WIN_S, "frac": FRAC, "cells": res}))
    for key, row in res.items():
        print(key, "  ".join(f"{n} {np.mean([x['rec_s'] for x in v]):.1f}s" for n, v in row.items()), flush=True)
    print("wrote", a.out)


if __name__ == "__main__":
    main()

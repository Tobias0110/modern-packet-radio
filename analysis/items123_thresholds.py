# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0046 item 3: (a) coverage of the SNR slots near each mode's 10 % point by the pooled data (old preset 0032 runs + the new runs),
(b) the controller thresholds against the field (real threshold + field shift) and the goodput effect of lowering them.
    python3 -m analysis.items123_thresholds OUT.json NEWLABEL=DIR ...      (new runs: persnr dirs; old runs: threshold_check.PRESET)"""
import json, sys
import numpy as np
from pathlib import Path
from . import threshold_check as T
from modem import olla
from tnc import links

SLOTS = [(-4, 0), (0, 4), (4, 8), (8, 12), (12, 16), (16, 20), (20, 24), (24, 28)]


def s10(mode, rate, delta=0.0):
    """SNR34 at 10 % PER of the real-threshold curve (abstraction curve shifted by the real shift and delta)."""
    p = T.pred(mode, rate, T.GRID, T.shift_real(mode, rate) + delta)
    i = int(np.argmax(p <= 0.10))
    return float(np.interp(0.10, [p[i], p[i - 1]], [T.GRID[i], T.GRID[i - 1]]))


def main(argv):
    out = Path(argv[0])
    new = {a.partition("=")[0]: a.partition("=")[2] for a in argv[1:]}
    old = {k: v for k, v in T.PRESET.items()}
    data = {}
    for grp, runs in (("old", old), ("new", new)):
        for lab, p in runs.items():
            bs, _ = T.load_run(p)
            for b in bs:
                if b["imp"] and grp == "old":
                    continue
                data.setdefault((b["mode"], b["rate"]), []).append(dict(b, grp=grp, run=lab))
    res = {"modes": [], "slots": {}}
    for (mode, rate) in T.order(data):
        bs = data[(mode, rate)]
        t = s10(mode, rate)
        near = [b for b in bs if abs(b["snr"] - t) <= 2.0]
        r = {"mode": mode, "rate": rate, "s10_real": t, "slot": next((f"{a}..{b}" for a, b in SLOTS if a <= t < b), "out of range"),
             "n_total": len(bs), "n_near_old": sum(b["grp"] == "old" for b in near), "n_near_new": sum(b["grp"] == "new" for b in near),
             "n_near": len(near), "fail_near": sum(not b["ok"] for b in near)}
        r["ok100"] = r["n_near"] >= 100
        res["modes"].append(r)
    for a, b in SLOTS:
        ms = [r for r in res["modes"] if r["slot"] == f"{a}..{b}"]
        res["slots"][f"{a}..{b}"] = {"modes_with_10pct_point_here": len(ms), "covered_ge100": sum(r["ok100"] for r in ms),
                                     "uncovered": [f"{r['mode']} {r['rate']} ({r['n_near']})" for r in ms if not r["ok100"]]}
    # controller thresholds: Es/N0 needed (design) against the field 10 % point (real + field shift)
    rate_map = {"28.3k": 28300.0, "14.15k": 14150.0, "7.08k": 7075.0}
    opts = {(fec_name, o.symbol_rate): o for o in olla.design_options() for fec_name in [olla.fec.MODES[o.mode]["name"]]}
    cmp_ = []
    for r in res["modes"]:
        o = opts.get((r["mode"], rate_map[r["rate"]]))
        if o is None:
            continue
        es_field = r["s10_real"] + 10 * np.log10(34e3 / o.symbol_rate)
        cmp_.append({"mode": r["mode"], "rate": r["rate"], "design_esn0": o.threshold_db, "field10_esn0_real": es_field, "design_minus_real": o.threshold_db - es_field})
    res["controller"] = cmp_
    out.write_text(json.dumps(res, indent=1, default=float))
    print(f"{'mode':11}{'rate':7}{'s10':>6}{'slot':>8}{'old':>5}{'new':>5}{'near':>6}{'fail':>5}")
    for r in res["modes"]:
        print(f"{r['mode']:11}{r['rate']:7}{r['s10_real']:6.1f}{r['slot']:>8}{r['n_near_old']:5d}{r['n_near_new']:5d}{r['n_near']:6d}{r['fail_near']:5d}{'  ok' if r['ok100'] else ''}")
    for k, v in res["slots"].items():
        print(k, v)
    for c in cmp_:
        print(c["mode"], c["rate"], round(c["design_esn0"], 1), round(c["field10_esn0_real"], 1), round(c["design_minus_real"], 2))


if __name__ == "__main__":
    main(sys.argv[1:])

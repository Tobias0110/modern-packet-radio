#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0092: compare the loop tables at scan 10 / 1024 (run by analysis/loop_rows_0092_run.sh) with the published 10 / 4096 table of 0091
(a minus 0091, b = DC removal off minus a) and write analysis/results/update80_0092/loop_rows/{compare.md,summary_small.json}.
Metric: delivered kbit/s per transfer (as analysis/h4_rerun_0091.py), paired by seed, median per row over the 8 seeds.

    python3 analysis/loop_rows_0092.py
"""
import json
import os
import statistics as st
import sys
from collections import defaultdict

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from h4_rerun_0091 import load, paired, table  # noqa: E402

D = os.path.join(REPO, "analysis", "results", "update80_0092", "loop_rows")
PREV = os.path.join(REPO, "analysis", "results", "h4_rerun_0091", "table_hat150_v3b_104096", "table.json")


def relabel(g, scan):
    """Rows of the table's scan label only, renamed to one common label so that tables of different block sizes pair."""
    return {k.rsplit("|", 1)[0] + "|X": v for k, v in g.items() if k.endswith("|" + scan)}


def main_preset(p0, a, c):
    L = ["<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->",
         "# Task 0092 B: published table at scan 10 / 1024 with the preset 92 (hand-over 7.404 ms), delivered kbit/s, paired median per row over 8 seeds", ""]
    summ = {}
    res_all = {}
    for title, n_, o_ in (("P1. published (preset 92) minus 0091 published (10/4096)", c, p0), ("P2. preset effect alone: preset 92 minus run a (preset 8.34 ms), both 10/1024", c, a)):
        res = paired(n_, o_)
        res_all[title] = res
        t, g, d = table(title, res)
        sc = []
        for k, v in sorted(res.items()):
            if v["diff"] < -0.005:
                rng = max(o_[k].values()) - min(o_[k].values())
                sc.append((k, v["diff"], v["lo"], v["hi"], rng, v["hi"] < 0, -v["diff"] > rng))
        t += ["Lower rows against the seed scatter (seed range of the reference column):", ""]
        t += [f"- {k.replace('|X', '').replace('|', ' / ')}: {df:+.3f} kbit/s, paired seeds {lo:+.2f} .. {hi:+.2f}, reference range {rng:.2f}; all seeds lower: {'YES' if al else 'no'}; "
              f"drop larger than the reference range: {'YES' if big else 'no'}" for k, df, lo, hi, rng, al, big in sc] or ["- none"]
        t.append("")
        L += t
        allv = [v["diff"] for v in res.values()]
        summ[title] = dict(groups=g, min=min(allv), median=st.median(allv), max=max(allv), down=[dict(key=k, diff=df, lo=lo, hi=hi, ref_range=rng, all_lower=al, beyond_range=big) for k, df, lo, hi, rng, al, big in sc])
    r1, r2 = list(res_all.values())
    L += ["## Published auto rows: median of 8 seeds [min .. max over seeds], delivered kbit/s", "",
          "| scenario | Es/N0 | size B | 0091 10/4096 | preset 92 (published) | minus 0091 | run a (8.34 ms) | minus run a |", "|---|---|---|---|---|---|---|---|"]
    for k in sorted((k for k in r1 if k.split("|")[2] == "auto"), key=lambda k: (k.split("|")[0], float(k.split("|")[1]), int(k.split("|")[3]))):
        sc, es, _, size, _x = k.split("|")
        if int(size) < 1000 or (sc, es) not in (("AWGN", "30"), ("ALPINE", "30"), ("STRESS", "25")):
            continue
        def rg(g):
            return f"{st.median(g[k].values()):.2f} [{min(g[k].values()):.1f} .. {max(g[k].values()):.1f}]"
        L.append(f"| {sc} | {es} | {size} | {rg(p0)} | {rg(c)} | {r1[k]['diff']:+.2f} | {rg(a)} | {r2[k]['diff']:+.2f} |")
    open(os.path.join(D, "compare_preset92.md"), "w").write("\n".join(L) + "\n")
    json.dump(summ, open(os.path.join(D, "summary_small_preset92.json"), "w"), indent=0)
    print("wrote compare_preset92.md")


def main():
    p0, h0 = load(PREV)
    a, ha = load(os.path.join(D, "table_dc1", "table.json"))
    b, hb = load(os.path.join(D, "table_dc0", "table.json"))
    p0, a, b = relabel(p0, "10/4096"), relabel(a, "10/1024"), relabel(b, "10/1024")
    f = os.path.join(D, "table_dc1_preset92", "table.json")
    if os.path.exists(f):                   # preset 92 (hand-over 7.404 ms): the published table; compared with 0091 and with a
        c, _ = load(f)
        c = relabel(c, "10/1024")
        main_preset(p0, a, c)
        return
    L = ["<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->",
         "# Task 0092: loop rows at scan 10 / 1024, delivered kbit/s, paired median per row over 8 seeds", ""]
    summ = {}
    allrows = {}
    for title, n_, o_ in (("A. product (MODEM_DC=1, 10/1024) minus 0091 published (10/4096)", a, p0), ("B. DC removal effect: MODEM_DC=1 minus MODEM_DC=0 (both 10/1024)", a, b)):
        res = paired(n_, o_)
        allrows[title] = res
        t, g, d = table(title, res)
        # the seed scatter: a row is "below the scatter" when every one of its seeds is lower, or when the median drop exceeds the reference's seed range
        sc = []
        for k, v in sorted(res.items()):
            if v["diff"] < -0.005:
                ref = o_[k]
                rng = max(ref.values()) - min(ref.values())
                sc.append((k, v["diff"], v["lo"], v["hi"], rng, v["hi"] < 0, -v["diff"] > rng))
        t += ["Rows whose median went down against the seed scatter (seed range of the reference column; 'all seeds lower' = max paired difference < 0):", ""]
        t += [f"- {k.replace('|X', '').replace('|', ' / ')}: {df:+.3f} kbit/s, paired seeds {lo:+.2f} .. {hi:+.2f}, reference seed range {rng:.2f}; "
              f"all seeds lower: {'YES' if al else 'no'}; drop larger than the reference range: {'YES' if big else 'no'}" for k, df, lo, hi, rng, al, big in sc] or ["- none"]
        t.append("")
        L += t
        summ[title] = dict(groups=g, down=[dict(key=k, diff=df, lo=lo, hi=hi, ref_range=rng, all_lower=al, beyond_range=big) for k, df, lo, hi, rng, al, big in sc])
    L += ["## Published rows (policy auto): median of 8 seeds, delivered kbit/s [min .. max over seeds]", "",
          "| scenario | Es/N0 | size B | 0091 10/4096 | a: 10/1024, DC on | a - 0091 | b: 10/1024, DC off | a - b |", "|---|---|---|---|---|---|---|---|"]
    ra, rb = allrows[list(allrows)[0]], allrows[list(allrows)[1]]
    keys = sorted((k for k in ra if k.split("|")[2] == "auto"), key=lambda k: (k.split("|")[0], float(k.split("|")[1]), int(k.split("|")[3])))
    for k in keys:
        sc, es, _, size, _x = k.split("|")
        if int(size) < 1000 or (sc, es) not in (("AWGN", "30"), ("ALPINE", "30"), ("STRESS", "25")):
            continue
        def rg(g):
            return f"{st.median(g[k].values()):.2f} [{min(g[k].values()):.1f} .. {max(g[k].values()):.1f}]"
        L.append(f"| {sc} | {es} | {size} | {rg(p0)} | {rg(a)} | {ra[k]['diff']:+.2f} | {rg(b)} | {rb[k]['diff']:+.2f} |")
    open(os.path.join(D, "compare.md"), "w").write("\n".join(L) + "\n")
    json.dump(summ, open(os.path.join(D, "summary_small.json"), "w"), indent=0)
    print("wrote", os.path.join(D, "compare.md"))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0093 V: the published loop rows after the SSID header field (A) and RX_DC_FIT_TOL 0 (E) minus the 0092 preset-92 table, delivered kbit/s,
paired by seed, median per row over 8 seeds; writes analysis/results/update81_0093/loop_rows/{compare.md,summary_small.json}.

    python3 analysis/loop_rows_0093.py [NEW_TABLE_JSON]
"""
import json
import os
import statistics as st
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from h4_rerun_0091 import load, paired, table  # noqa: E402

D = os.path.join(REPO, "analysis", "results", "update81_0093", "loop_rows")
OLD = os.path.join(REPO, "analysis", "results", "update80_0092", "loop_rows", "table_dc1_preset92", "table.json")


def relabel(g):
    return {k.rsplit("|", 1)[0] + "|X": v for k, v in g.items() if k.endswith("|10/1024")}


def main():
    new_f = sys.argv[1] if len(sys.argv) > 1 else os.path.join(D, "table_dc1_preset92", "table.json")
    o, _ = load(OLD)
    n, _ = load(new_f)
    o, n = relabel(o), relabel(n)
    res = paired(n, o)
    t, g, d = table("0093 (A + E) minus 0092 preset 92, both 10/1024", res)
    allv = [v["diff"] for v in res.values()]
    L = ["<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->",
         "# Task 0093 V: published loop rows, 0093 minus 0092 (preset 92), delivered kbit/s, paired median per row over 8 seeds", ""] + t
    out = []
    for k, v in sorted(res.items()):
        if abs(v["diff"]) > 0.005:
            rng = max(o[k].values()) - min(o[k].values())
            out.append((k, v["diff"], v["lo"], v["hi"], rng, abs(v["diff"]) > rng))
    L += ["Rows with a median change (seed range of the 0092 column for scale):", ""]
    L += [f"- {k.replace('|X', '').replace('|', ' / ')}: {df:+.3f} kbit/s, paired seeds {lo:+.2f} .. {hi:+.2f}, 0092 range {rng:.2f}; beyond the range: {'YES' if big else 'no'}"
          for k, df, lo, hi, rng, big in out] or ["- none"]
    L += ["", f"All {len(allv)} rows: min {min(allv):+.3f}, median {st.median(allv):+.3f}, max {max(allv):+.3f}", "",
          "## Published auto rows: median of 8 seeds [min .. max], delivered kbit/s", "",
          "| scenario | Es/N0 | size B | 0092 | 0093 | change |", "|---|---|---|---|---|---|"]
    for k in sorted((k for k in res if k.split("|")[2] == "auto"), key=lambda k: (k.split("|")[0], float(k.split("|")[1]), int(k.split("|")[3]))):
        sc, es, _, size, _x = k.split("|")
        if int(size) < 1000 or (sc, es) not in (("AWGN", "30"), ("ALPINE", "30"), ("STRESS", "25")):
            continue
        def rg(x):
            return f"{st.median(x[k].values()):.2f} [{min(x[k].values()):.1f} .. {max(x[k].values()):.1f}]"
        L.append(f"| {sc} | {es} | {size} | {rg(o)} | {rg(n)} | {res[k]['diff']:+.2f} |")
    open(os.path.join(D, "compare.md"), "w").write("\n".join(L) + "\n")
    json.dump(dict(groups=g, n_rows=len(allv), min=min(allv), median=st.median(allv), max=max(allv),
                   changed=[dict(key=k, diff=df, lo=lo, hi=hi, ref_range=rng, beyond_range=big) for k, df, lo, hi, rng, big in out]),
              open(os.path.join(D, "summary_small.json"), "w"), indent=0)
    print("wrote compare.md")


if __name__ == "__main__":
    main()

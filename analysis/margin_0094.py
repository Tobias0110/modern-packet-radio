#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0094 B: the published loop table with the ACK-ready margin 10 ms and 12.5 ms (analysis/margin_0094_run.sh), per row goodput (delivered kbit/s, median of
8 seeds [min .. max]), time-outs and late ACKs per transfer, the paired delta (12.5 - 10 ms, per seed, then the median) and the table's scatter (seed range of the
10 ms column). Writes analysis/results/update82_0094/margin.md and margin_small.json.

    python3 analysis/margin_0094.py [DIR]       (DIR holds m10/table.json and m12.5/table.json)
"""
import json
import os
import statistics as st
import sys
from collections import defaultdict

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(REPO, "analysis", "results", "update82_0094")


def load(path):
    d = json.load(open(path))
    g = defaultdict(dict)
    for r in d["rows"]:
        k = r["key"].split("|")
        g[tuple(k[:4])][int(k[5])] = r
    return g, d["head"]


def main(argv=None):
    base = (argv or sys.argv[1:] or [os.path.join(D, "margin")])[0]
    a, ha = load(os.path.join(base, "m10", "table.json"))
    b, hb = load(os.path.join(base, "m12.5", "table.json"))
    assert ha["ack_margin_ms"] == 10 and abs(hb["ack_margin_ms"] - 12.5) < 1e-9 and ha["hw"] == hb["hw"] == "pi4_hat150", (ha["ack_margin_ms"], hb["ack_margin_ms"])
    rows = []
    for k in sorted(a, key=lambda k: (k[0], float(k[1]), k[2], int(k[3]))):
        sa, sb = a[k], b[k]
        seeds = sorted(set(sa) & set(sb))
        ga = [sa[s]["delivered_kbps"] for s in seeds]
        gb = [sb[s]["delivered_kbps"] for s in seeds]
        d = [y - x for x, y in zip(ga, gb)]
        tout = lambda S: st.mean(S[s]["timeouts"] for s in seeds)  # noqa: E731
        late = lambda S: st.mean(S[s]["ack_late"] for s in seeds)  # noqa: E731
        dur = lambda S: st.mean(S[s]["seconds"] for s in seeds)  # noqa: E731
        scatter = max(ga) - min(ga)
        rows.append(dict(scenario=k[0], esn0=k[1], policy=k[2], size=int(k[3]), g10=st.median(ga), g125=st.median(gb), g10_rng=(min(ga), max(ga)), g125_rng=(min(gb), max(gb)),
                         delta=st.median(d), dmin=min(d), dmax=max(d), mean_delta=st.mean(d), scatter=scatter, n_down=sum(1 for x in d if x < -1e-9),
                         to10=tout(sa), to125=tout(sb), late10=late(sa), late125=late(sb), sec10=dur(sa), sec125=dur(sb),
                         lose_beyond=st.median(d) < 0 and -st.median(d) > scatter, all_down=all(x < -1e-9 for x in d),
                         ok10=sum(1 for s in seeds if sa[s]["ok"]), ok125=sum(1 for s in seeds if sb[s]["ok"])))
    L = ["<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->",
         "# Task 0094 B: ACK-ready margin 10 ms against 12.5 ms, published loop table, profile pi4_hat150, scan 10/1024, 8 seeds", "",
         f"Runs: `analysis/margin_0094_run.sh` (one sim-box job, both margins in sequence, `--jobs 54`), tables `margin/m10`, `margin/m12.5` (`table.json` not in git). "
         f"Goodput = delivered kbit/s per seed; per row the median of 8 seeds [min .. max]; delta = paired per seed (12.5 minus 10 ms), median [min .. max]; scatter = max - min of the "
         f"8 seeds of the 10 ms column; time-outs and late ACKs are per transfer (mean over the seeds).", "",
         "| scenario | Es/N0 | policy | size B | 10 ms kbit/s | 12.5 ms kbit/s | delta kbit/s [min .. max] | scatter | seeds down | time-outs/transfer 10 -> 12.5 | late ACKs/transfer 10 -> 12.5 |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['scenario']} | {r['esn0']} | {r['policy']} | {r['size']} | {r['g10']:.2f} [{r['g10_rng'][0]:.1f} .. {r['g10_rng'][1]:.1f}] | {r['g125']:.2f} [{r['g125_rng'][0]:.1f} .. {r['g125_rng'][1]:.1f}] | "
                 f"{r['delta']:+.2f} [{r['dmin']:+.2f} .. {r['dmax']:+.2f}] | {r['scatter']:.2f} | {r['n_down']} / 8 | {r['to10']:.2f} -> {r['to125']:.2f} | {r['late10']:.2f} -> {r['late125']:.2f} |")
    ds = [r["delta"] for r in rows]
    lose = [r for r in rows if r["lose_beyond"]]
    down = [r for r in rows if r["delta"] < -1e-9]
    L += ["", f"All {len(rows)} rows: delta min {min(ds):+.3f}, median {st.median(ds):+.3f}, max {max(ds):+.3f} kbit/s; rows with a negative median delta: {len(down)}; "
          f"rows that lose beyond the scatter (median delta < 0 and |delta| > the seed range of the 10 ms column): {len(lose)}; transfers not ok: {sum(8 - r['ok10'] for r in rows)} (10 ms) / {sum(8 - r['ok125'] for r in rows)} (12.5 ms).", ""]
    for r in down:
        L.append(f"- negative: {r['scenario']} {r['esn0']} {r['policy']} {r['size']} B: {r['delta']:+.3f} (range {r['dmin']:+.2f} .. {r['dmax']:+.2f}), scatter {r['scatter']:.2f}, {r['n_down']} of 8 seeds down")
    lossy = [r for r in rows if r["to10"] > 0.5 and r["size"] >= 1000]
    fx = [r for r in rows if r["policy"] == "fixed" and r["size"] == 1000]
    L += ["", "## Fixed 1 kB rows", "", "| scenario | Es/N0 | 10 ms | 12.5 ms | delta |", "|---|---|---|---|---|"] + \
         [f"| {r['scenario']} | {r['esn0']} | {r['g10']:.2f} | {r['g125']:.2f} | {r['delta']:+.2f} |" for r in fx]
    # cost of a lost ACK detected 2.5 ms later: lossy rows = rows with time-outs at 10 ms; goodput change per row where the time-outs exist
    L += ["", "## Lossy rows (>= 0.5 time-outs per transfer at 10 ms, size >= 1 kB)", "", "| scenario | Es/N0 | policy | size B | time-outs/transfer | delta kbit/s | delta % |", "|---|---|---|---|---|---|---|"]
    for r in lossy:
        L.append(f"| {r['scenario']} | {r['esn0']} | {r['policy']} | {r['size']} | {r['to10']:.2f} -> {r['to125']:.2f} | {r['delta']:+.3f} | {100 * r['delta'] / r['g10']:+.2f} |")
    if lossy:
        L.append(f"\nLossy rows: median delta {st.median(r['delta'] for r in lossy):+.3f} kbit/s, mean {st.mean(r['delta'] for r in lossy):+.3f}, min {min(r['delta'] for r in lossy):+.3f}.")
    open(os.path.join(D, "margin.md"), "w").write("\n".join(L) + "\n")
    json.dump(dict(n_rows=len(rows), delta=dict(min=min(ds), median=st.median(ds), max=max(ds)), negative=[(r["scenario"], r["esn0"], r["policy"], r["size"], r["delta"], r["scatter"]) for r in down],
                   lose_beyond_scatter=[(r["scenario"], r["esn0"], r["policy"], r["size"], r["delta"], r["scatter"]) for r in lose],
                   lossy_median=st.median(r["delta"] for r in lossy) if lossy else None, rows=rows), open(os.path.join(D, "margin_small.json"), "w"), indent=0)
    print("\n".join(L[-40:]))


if __name__ == "__main__":
    main()

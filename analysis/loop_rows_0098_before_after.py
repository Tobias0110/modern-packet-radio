#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0098 C.3: the published strict loop table (task 0096, tx_output_latency 0) against the same table re-made with pi4_hat150's tx_output_latency_s = 5 ms
(analysis/results/update86_0098/loop_rows_fair/python_pub): per row (8 seeds) the median goodput before / after in kbit/s, written to
analysis/results/update86_0098/latency_before_after.md."""
import json
import os
import statistics as st

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
B = os.path.join(REPO, "analysis/results/update86_0098/latency_runs/python_l0/table.json")
A = os.path.join(REPO, "analysis/results/update86_0098/loop_rows_fair/python_pub/table.json")
OUT = os.path.join(REPO, "analysis/results/update86_0098/latency_before_after.md")


def by_row(path, field="goodput"):
    d = {}
    for r in json.load(open(path))["rows"]:
        d.setdefault(r["key"].rsplit("|", 1)[0], []).append(r[field])
    return d


A853 = os.path.join(REPO, "analysis/results/update86_0098/latency_runs/python_l853/table.json")


def main():
    b, a, c = by_row(B), by_row(A), by_row(A853)
    tb, ta, lb, la = by_row(B, "timeouts"), by_row(A, "timeouts"), by_row(B, "ack_late"), by_row(A, "ack_late")
    lines = ["# Task 0098 C.3: published strict loop table before / after tx_output_latency_s (pi4_hat150)", "",
             "Median goodput of the 8 seeds per row, kbit/s (exchange definition of task 0088, two-modem loop, scan 10/1024, V3b). Before: L = 0 (the published table of task 0096; re-run on this tree:",
             "480 of 480 transfers identical in every field, `latency_runs/python_l0`); 5 ms: `loop_rows_fair/python_pub` (the measured value of the 4-period buffer, the chosen one);",
             "8.53 ms: `latency_runs/python_l853` (what the 8-period buffer would give). The delta of a row is the difference of the medians. Columns `to`, `late`: sums over the 8 seeds of the",
             "sender's time-outs and of ACKs that arrived after the sender's bound, L = 0 -> L = 5 ms.", "",
             "| row | L = 0 | L = 5 ms | delta kbit/s | delta % | L = 8.53 ms | delta % | to | late |", "|---|---|---|---|---|---|---|---|---|"]
    r5, r8, ab5, ab8 = [], [], [], []
    for k in b:
        mb, ma, mc = st.median(b[k]), st.median(a[k]), st.median(c[k])
        p5 = 100.0 * (ma - mb) / mb if mb > 0 else 0.0
        p8 = 100.0 * (mc - mb) / mb if mb > 0 else 0.0
        lines.append(f"| {k} | {mb:.2f} | {ma:.2f} | {ma - mb:+.2f} | {p5:+.1f} | {mc:.2f} | {p8:+.1f} | {sum(tb[k])} -> {sum(ta[k])} | {sum(lb[k])} -> {sum(la[k])} |")
        if mb > 0.5:
            r5.append(p5)
            r8.append(p8)
            ab5.append(ma - mb)
            ab8.append(mc - mb)
    lines += ["", f"Rows with a median above 0.5 kbit/s: {len(r5)}. L = 5 ms: mean delta {st.mean(ab5):+.3f} kbit/s, median delta {st.median(ab5):+.3f} kbit/s, median {st.median(r5):+.2f} %, worst {min(r5):+.1f} %, best {max(r5):+.1f} %.",
              f"L = 8.53 ms: mean delta {st.mean(ab8):+.3f} kbit/s, median delta {st.median(ab8):+.3f} kbit/s, median {st.median(r8):+.2f} %, worst {min(r8):+.1f} %, best {max(r8):+.1f} %.",
              f"Time-outs of all 480 transfers: L = 0 {sum(map(sum, tb.values()))}, L = 5 ms {sum(map(sum, ta.values()))}; late ACKs: {sum(map(sum, lb.values()))} -> {sum(map(sum, la.values()))}."]
    open(OUT, "w").write("\n".join(lines) + "\n")
    print("\n".join(lines[-3:]))


if __name__ == "__main__":
    main()

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Markdown tables from the RESULT lines of `demod_bench --stages` (task 0076 item 3): stage times in ms and as a share of the call, per cell
(bytes, rate, mode), plus the grouped shares of the planning chat's callgrind split. Usage: stage_table.py stages.log [plain.log]
(plain.log: RESULT lines of the same cells from the product build, for the timer overhead)."""
import json
import sys

GROUPS = [
    ("clock grid in all", ["grid regressors", "grid PRESS+training", "grid tracking", "grid ramp FFT", "grid ramp magnitude", "grid rest"]),
    ("  of which ramp FFT", ["grid ramp FFT"]),
    ("  of which ramp search without FFT (magnitude loop)", ["grid ramp magnitude"]),
    ("payload equaliser rows", ["payload equaliser rows"]),
    ("payload training", ["payload training"]),
    ("payload tracking (with its ramp FFT)", ["payload tracking", "tracking ramp FFT", "tracking ramp magnitude"]),
    ("header, refine, matched filter, decode, SINR, other", ["other", "refine", "header front", "header equaliser", "header tracking", "header decode",
                                                              "payload matched filter", "payload decode", "SINR"]),
]


def load(path):
    out = []
    for line in open(path):
        if line.startswith("RESULT ") and '"stages"' in line:
            out.append(json.loads(line[7:]))
    return out


def main():
    cells = load(sys.argv[1])
    plain = {}
    if len(sys.argv) > 2:
        for line in open(sys.argv[2]):
            if line.startswith("RESULT "):
                d = json.loads(line[7:])
                plain[(d["bytes"], d["rate"], d["mode"])] = d["median_ms"]
    head = ["stage"] + ["%d B r%d m%d" % (c["bytes"], c["rate"], c["mode"]) for c in cells]
    names = list(cells[0]["stages_ms"].keys())
    print("Stage times in ms (median call of the cell; the entries are exclusive and add up to the call):\n")
    print("| " + " | ".join(head) + " |")
    print("|" + "---|" * len(head))
    for n in names:
        print("| %s | " % n + " | ".join("%.2f" % c["stages_ms"][n] for c in cells) + " |")
    print("| **call (timers)** | " + " | ".join("**%.2f**" % c["call_ms"] for c in cells) + " |")
    print("\nShare of the call in percent:\n")
    print("| " + " | ".join(head) + " |")
    print("|" + "---|" * len(head))
    for n in names:
        print("| %s | " % n + " | ".join("%.1f" % (100 * c["stages_ms"][n] / c["call_ms"]) for c in cells) + " |")
    print("\nGrouped like the callgrind split of the planning chat (percent of the call):\n")
    print("| group | " + " | ".join(head[1:]) + " |")
    print("|" + "---|" * len(head))
    for g, members in GROUPS:
        print("| %s | " % g + " | ".join("%.1f" % (100 * sum(c["stages_ms"][m] for m in members) / c["call_ms"]) for c in cells) + " |")
    print("\nTimer cost per cell:\n")
    print("| cell | timer pairs | pair ns | overhead ms | overhead % of call | call without timers (product build) ms | call with timers ms |")
    print("|---|---|---|---|---|---|---|")
    for c in cells:
        k = (c["bytes"], c["rate"], c["mode"])
        ovh = c["pairs"] * c["pair_ns"] * 1e-6
        print("| %d B r%d m%d | %d | %.1f | %.3f | %.3f | %s | %.2f |" % (k[0], k[1], k[2], c["pairs"], c["pair_ns"], ovh, 100 * ovh / c["call_ms"],
                                                                  "%.2f" % plain[k] if k in plain else "-", c["call_ms"]))


main()

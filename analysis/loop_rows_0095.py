#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0095: the published loop rows after parts D-G compared SEED BY SEED with the 0094 margin-12.5 table (the current published setting).
No behaviour change is expected, so every transfer must give the same result fields, not only the same row medians.

    python3 analysis/loop_rows_0095.py [NEW_TABLE_JSON]     -> analysis/results/update83_0095/loop_rows/compare.md
"""
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(REPO, "analysis", "results", "update83_0095", "loop_rows")
OLD = os.path.join(REPO, "analysis", "results", "update82_0094", "margin", "m12.5", "table.json")
# the result fields of one transfer; wall_s (host wall clock) is not a result
FIELDS = ("ok", "goodput", "seconds", "confirmed_bytes", "delivered_kbps", "bursts", "probes", "cw_lost", "retries", "gave_up", "timeouts",
          "ack_late", "probe_late", "rx_not_in_time", "wait_ms", "dec_ms", "ack_end_ms", "post_ms", "conflicts", "findings", "modes")


def rows(path):
    return {r["key"]: r for r in json.load(open(path))["rows"]}


def main():
    new_f = sys.argv[1] if len(sys.argv) > 1 else os.path.join(D, "table", "table.json")
    o, n = rows(OLD), rows(new_f)
    missing = sorted(set(o) ^ set(n))
    diffs = [(k, f, o[k].get(f), n[k].get(f)) for k in sorted(set(o) & set(n)) for f in FIELDS if o[k].get(f) != n[k].get(f)]
    L = ["<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->",
         "# Task 0095: published loop rows after D-G against the 0094 margin-12.5 table, seed by seed", "",
         f"Transfers: {len(n)} new, {len(o)} reference; keys only on one side: {len(missing)}.",
         f"Fields compared per transfer: {', '.join(FIELDS)} (not wall_s, the host's wall clock).",
         f"**Differing values: {len(diffs)}.**", ""]
    L += [f"- {k}: {f} {a!r} -> {b!r}" for k, f, a, b in diffs[:50]] or ["Every transfer is identical in every compared field."]
    os.makedirs(D, exist_ok=True)
    open(os.path.join(D, "compare.md"), "w").write("\n".join(L) + "\n")
    print(f"{len(n)} transfers, {len(missing)} keys on one side only, {len(diffs)} differing values")
    return 1 if diffs or missing else 0


if __name__ == "__main__":
    sys.exit(main())

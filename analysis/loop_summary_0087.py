#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Summary over seeds of the large IQ loop run (task 0087 item 0): analysis/results/loop_0087/table.json -> summary.md / summary.json.

Per scenario, Es/N0, policy and file size: goodput mean, standard deviation and range over the seeds at scan 100 ms / 4096 blocks
(the present receiver) and, for the policy auto, at scan 10 ms / 1024 blocks; the paired difference per seed (10/1024 minus 100/4096)
with its spread and the number of seeds where it is negative; time-outs and retries per transfer; the model's value. The table rows
themselves are made by tools/loop_table.py (unchanged); this script only reads them.

    python3 analysis/loop_summary_0087.py [--table analysis/results/loop_0087/table.json]
"""
import argparse
import json
import statistics as st
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TABLE = REPO / "analysis" / "results" / "loop_0087" / "table.json"


def _stats(xs):
    xs = list(xs)
    return {"n": len(xs), "mean": st.fmean(xs), "sd": st.stdev(xs) if len(xs) > 1 else 0.0, "min": min(xs), "max": max(xs),
            "median": st.median(xs)}


def summarise(rows):
    groups = defaultdict(lambda: defaultdict(dict))      # (scen, esn0, policy, size) -> knob -> seed -> row
    for r in rows:
        c = r["case"]
        knob = r["key"].split("|")[4]
        groups[(c["scenario"], c["esn0_db"], c["policy"], c["size"])][knob][c["seed"]] = r
    out = []
    for (scen, esn0, pol, size), by in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2], kv[0][3])):
        base = by.get("100/4096", {})
        g = {"scenario": scen, "esn0_db": esn0, "policy": pol, "size": size}
        if base:
            g["now"] = _stats(r["goodput"] for r in base.values())
            g["model"] = _stats(r["model_goodput"] for r in base.values())
            g["now_minus_model"] = _stats(r["goodput"] - r["model_goodput"] for r in base.values())
            g["now_timeouts"] = _stats(r["timeouts"] for r in base.values())
            g["now_retries"] = _stats(r["retries"] for r in base.values())
            g["all_ok_now"] = all(r["ok"] for r in base.values())
        fast = by.get("10/1024", {})
        if fast:
            seeds = sorted(set(base) & set(fast))
            diffs = [fast[s]["goodput"] - base[s]["goodput"] for s in seeds]
            g["fast"] = _stats(fast[s]["goodput"] for s in seeds)
            g["gain"] = _stats(diffs)
            g["gain_negative_seeds"] = sum(d < 0 for d in diffs)
            g["fast_timeouts"] = _stats(fast[s]["timeouts"] for s in seeds)
            g["fast_retries"] = _stats(fast[s]["retries"] for s in seeds)
            g["all_ok_fast"] = all(fast[s]["ok"] for s in seeds)
        out.append(g)
    return out


def gain_pool(rows, pred):
    """Statistics of the per-seed gains (10/1024 minus 100/4096) pooled over every row and seed that satisfies pred."""
    by = defaultdict(dict)
    for r in rows:
        c = r["case"]
        if not pred(c):
            continue
        by[(c["scenario"], c["esn0_db"], c["policy"], c["size"], c["seed"])][r["key"].split("|")[4]] = r["goodput"]
    d = [v["10/1024"] - v["100/4096"] for v in by.values() if "10/1024" in v and "100/4096" in v]
    return _stats(d) if d else None


def to_md(head, groups, rows):
    L = ["<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->",
         "# Large IQ loop run: summary over seeds (task 0087 item 0)", "",
         f"Source: `analysis/results/loop_0087/table.json` ({len(rows)} transfers; made on the sim-box with `tools/loop_table.py --seeds 8 "
         f"--sizes 10000,100000,1000000 --jobs 54` at code `08d14ba`, harness unchanged; the assumptions are in the table header: RX filter delay "
         f"7 ms H3-era until HAT group 5, sender time-out in stream time, channel per attempt). Script: `analysis/loop_summary_0087.py`. "
         "mean +- sd [min, max] over the seeds; gain = 10/1024 minus 100/4096 paired per seed. kbit/s.", "",
         "## Gain of scan 10 ms / 1024 blocks (policy auto), per scenario and size", "",
         "| scenario | Es/N0 dB | size B | 100/4096 | 10/1024 | gain mean +- sd | gain [min, max] | seeds < 0 | time-outs / transfer 100 -> 10 | retries 100 -> 10 | model |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for g in groups:
        if "gain" not in g:
            continue
        L.append(f"| {g['scenario']} | {g['esn0_db']:.0f} | {g['size']} | {g['now']['mean']:.1f} +- {g['now']['sd']:.1f} | "
                 f"{g['fast']['mean']:.1f} +- {g['fast']['sd']:.1f} | {g['gain']['mean']:+.1f} +- {g['gain']['sd']:.1f} | "
                 f"[{g['gain']['min']:+.1f}, {g['gain']['max']:+.1f}] | {g['gain_negative_seeds']} / {g['gain']['n']} | "
                 f"{g['now_timeouts']['mean']:.1f} -> {g['fast_timeouts']['mean']:.1f} | {g['now_retries']['mean']:.1f} -> {g['fast_retries']['mean']:.1f} | "
                 f"{g['model']['mean']:.1f} |")
    L += ["", "## Pooled gains (every seed of every row)", "", "| subset | n | median | mean | sd | min | max |", "|---|---|---|---|---|---|---|"]
    subsets = [("all", lambda c: True)]
    for size in sorted({r["case"]["size"] for r in rows}):
        subsets.append((f"size {size}", lambda c, s=size: c["size"] == s))
    for scen in sorted({r["case"]["scenario"] for r in rows}):
        subsets.append((scen, lambda c, s=scen: c["scenario"] == s))
    subsets.append(("the 0086 rows (sizes 10000, 100000)", lambda c: c["size"] in (10000, 100000)))
    subsets.append(("the 0086 rows, seed 1 only", lambda c: c["size"] in (10000, 100000) and c["seed"] == 1))
    for name, pred in subsets:
        s = gain_pool(rows, pred)
        if s:
            L.append(f"| {name} | {s['n']} | {s['median']:+.2f} | {s['mean']:+.2f} | {s['sd']:.2f} | {s['min']:+.2f} | {s['max']:+.2f} |")
    L += ["", "## Present receiver against the model, per row (all policies)", "",
          "| scenario | Es/N0 dB | policy | size B | goodput mean +- sd | model | goodput - model mean [min, max] | time-outs / transfer | all ok |",
          "|---|---|---|---|---|---|---|---|---|"]
    for g in groups:
        if "now" not in g:
            continue
        m = g["now_minus_model"]
        L.append(f"| {g['scenario']} | {g['esn0_db']:.0f} | {g['policy']} | {g['size']} | {g['now']['mean']:.1f} +- {g['now']['sd']:.1f} | "
                 f"{g['model']['mean']:.1f} | {m['mean']:+.1f} [{m['min']:+.1f}, {m['max']:+.1f}] | {g['now_timeouts']['mean']:.1f} | "
                 f"{'yes' if g['all_ok_now'] else 'no'} |")
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--table", default=str(TABLE))
    a = ap.parse_args(argv)
    t = json.loads(Path(a.table).read_text())
    groups = summarise(t["rows"])
    out = Path(a.table).parent
    (out / "summary.json").write_text(json.dumps({"groups": groups, "pooled": {
        "all": gain_pool(t["rows"], lambda c: True)}}, indent=1))
    (out / "summary.md").write_text(to_md(t.get("head"), groups, t["rows"]))
    print(f"wrote {out / 'summary.md'}, summary.json")


if __name__ == "__main__":
    main()

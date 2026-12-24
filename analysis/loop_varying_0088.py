#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0088 B.3: does the negative sign of scan 10 ms / 1024 blocks at 1 MB with fading survive a time-varying channel?

Reads the loop tables of tools/loop_table.py --channel varying / varying_norm (analysis/results/loop_varying_0088/<cfg>/table.json) and the
per-attempt reference (analysis/results/loop_0087/table.json) and writes analysis/results/loop_varying_0088/summary.md / summary.json:
per configuration, scenario, Es/N0 and size the paired difference over the seeds (scan 10 / 1024 minus 100 / 4096, policy auto) of the delivered
rate (`delivered_kbps`: the file size over the transfer time, or the confirmed bytes over max_s for a transfer that hit max_s; both scan variants
see the same channel realisation, so the pair is fair also when capped), its median / mean / range, the seeds with a negative difference, and the
transfers that hit max_s. The 0087 rows (channel per attempt) use `goodput` (none hit max_s there).

    python3 analysis/loop_varying_0088.py [--cfgs v1,n1,v5,n5]
"""
import argparse
import json
import statistics as st
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BASE = REPO / "analysis" / "results" / "loop_varying_0088"
REF = REPO / "analysis" / "results" / "loop_0087" / "table.json"
NAMES = {"v1": "varying, fd 1 Hz, Rayleigh power fades", "n1": "varying_norm, fd 1 Hz, power normalised", "v5": "varying, fd 5 Hz, Rayleigh power fades",
         "n5": "varying_norm, fd 5 Hz, power normalised", "attempt": "per attempt (task 0087, code 08d14ba)"}


def pairs(rows, metric):
    g = defaultdict(dict)
    for r in rows:
        c = r["case"]
        if c["policy"] != "auto" or c["scenario"] == "AWGN":
            continue
        g[(c["scenario"], c["esn0_db"], c["size"], c["seed"])][c.get("scan_ms", 100.0)] = r
    out = defaultdict(list)
    for k, v in g.items():
        if 100.0 in v and 10.0 in v:
            out[k[:3]].append((v[10.0][metric] - v[100.0][metric], (not v[100.0]["ok"]) + (not v[10.0]["ok"]), v[100.0][metric], v[10.0][metric]))
    return out


def summarise(cfg, rows, metric):
    res = []
    for k, xs in sorted(pairs(rows, metric).items()):
        d = [x[0] for x in xs]
        res.append(dict(cfg=cfg, scenario=k[0], esn0_db=k[1], size=k[2], n=len(d), median=st.median(d), mean=st.fmean(d), min=min(d), max=max(d),
                        negative=sum(1 for x in d if x < 0), capped=sum(x[1] for x in xs), base_median=st.median(x[2] for x in xs),
                        fast_median=st.median(x[3] for x in xs)))
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cfgs", default="v1,n1,v5,n5")
    a = ap.parse_args(argv)
    allr = summarise("attempt", json.load(open(REF))["rows"], "goodput")
    for cfg in a.cfgs.split(","):
        p = BASE / cfg / "table.json"
        if p.exists():
            allr += summarise(cfg, json.load(open(p))["rows"], "delivered_kbps")
    lines = ["<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->",
             "# Task 0088 B.3: scan 10 ms / 1024 blocks against 100 ms / 4096 with a time-varying channel", "",
             "Made by `analysis/loop_varying_0088.py`. Paired over 8 seeds (policy auto, the same channel realisation for both scan variants): the "
             "difference of the delivered rate in kbit/s (10 / 1024 minus 100 / 4096; a transfer that hit max_s = 900 s counts with its confirmed "
             "bytes). 'capped': transfers of the pair set that hit max_s. 'base' / 'fast': median rate of each variant.", "",
             "| channel | scenario | Es/N0 dB | size B | median | mean | range | negative | capped | base | fast |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in allr:
        lines.append(f"| {NAMES.get(r['cfg'], r['cfg'])} | {r['scenario']} | {r['esn0_db']:g} | {r['size']} | **{r['median']:+.1f}** | {r['mean']:+.1f} | "
                     f"{r['min']:+.1f} .. {r['max']:+.1f} | {r['negative']} / {r['n']} | {r['capped']} | {r['base_median']:.1f} | {r['fast_median']:.1f} |")
    (BASE / "summary.md").write_text("\n".join(lines) + "\n")
    (BASE / "summary.json").write_text(json.dumps(allr, indent=1) + "\n")
    print("\n".join(lines[6:]))


if __name__ == "__main__":
    main()

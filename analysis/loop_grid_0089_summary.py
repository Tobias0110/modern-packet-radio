#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0089 B.3 / B.4a: summaries of the loop grids of analysis/loop_grid_0089.py.

knobs: per channel model (per attempt, varying_norm 1 / 5 Hz), point and size: the median delivered rate of every scan-interval / block-size
       combination over the 8 seeds, the paired difference to the present receiver (100 ms / 4096) with the negative seeds, the capped transfers,
       and the mean time decomposition (seconds per transfer, loop_decomp_0088 parts, transfers that arrived) of the parts that change.
caps:  per Doppler, point and size: the median delivered rate per burst cap and the paired difference to the default cap 7936 B.

Metric: delivered_kbps (file size over transfer time, or the confirmed bytes over max_s = 900 s for a transfer that hit it).

    python3 analysis/loop_grid_0089_summary.py knobs     # -> analysis/results/knobs_0089/summary.md, summary_small.json
    python3 analysis/loop_grid_0089_summary.py caps      # -> analysis/results/tracking_0089/loop_caps/summary.md
"""
import argparse
import json
import statistics as st
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PATHS = {"knobs": REPO / "analysis/results/knobs_0089", "caps": REPO / "analysis/results/tracking_0089/loop_caps"}
PARTS = ("scan_wait", "decode_wait", "ack_detect", "retry_burst", "timeout", "payload")
HDR = "<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->"


def chan(c):
    return "per attempt" if c.get("channel", "attempt") == "attempt" else f"{c['channel']} {c['fd_hz']:g} Hz"


def knobs(rows):
    g = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        c = r["case"]
        g[(chan(c), c["scenario"], c["esn0_db"], c["size"])][(c["scan_ms"], c["block"])][c["seed"]] = r
    base = (100.0, 4096)
    out = []
    for k in sorted(g, key=lambda k: (["per attempt", "varying_norm 1 Hz", "varying_norm 5 Hz"].index(k[0]), k[1], k[2], k[3])):
        v = g[k]
        for kn in ((100.0, 4096), (10.0, 1024), (10.0, 4096), (100.0, 1024)):
            rs = v.get(kn, {})
            if not rs:
                continue
            d = [rs[s]["delivered_kbps"] - v[base][s]["delivered_kbps"] for s in rs if s in v[base]]
            ok = [r for r in rs.values() if r["decomp"]]
            parts = {p: st.fmean(r["decomp"]["parts"][p] for r in ok) for p in PARTS} if ok else None
            out.append(dict(channel=k[0], scenario=k[1], esn0_db=k[2], size=k[3], scan_ms=kn[0], block=kn[1], n=len(rs),
                            median=st.median(r["delivered_kbps"] for r in rs.values()), diff_median=st.median(d) if kn != base else 0.0,
                            negative=sum(x < 0 for x in d) if kn != base else 0, capped=sum(not r["ok"] for r in rs.values()),
                            seconds=st.median(r["seconds"] for r in rs.values()), parts=parts))
    return out


def caps(rows):
    g = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        c = r["case"]
        g[(c["fd_hz"], c["scenario"], c["esn0_db"], c["size"])][c["max_burst_bytes"]][c["seed"]] = r
    out = []
    for k in sorted(g):
        v = g[k]
        for cap in (7936, 2048, 512):
            rs = v.get(cap, {})
            d = [rs[s]["delivered_kbps"] - v[7936][s]["delivered_kbps"] for s in rs if s in v[7936]]
            out.append(dict(fd_hz=k[0], scenario=k[1], esn0_db=k[2], size=k[3], cap=cap, n=len(rs), median=st.median(r["delivered_kbps"] for r in rs.values()),
                            diff_median=st.median(d) if cap != 7936 else 0.0, positive=sum(x > 0 for x in d) if cap != 7936 else 0,
                            capped=sum(not r["ok"] for r in rs.values()), bursts=st.median(r["bursts"] for r in rs.values())))
    return out


def knobs_md(res, head):
    L = [HDR, "# Task 0089 B.3: the scan knobs (scan interval x block size) per attempt and with a time-varying channel", "",
         f"Made by `analysis/loop_grid_0089_summary.py knobs` from `analysis/loop_grid_0089.py knobs` (sim-box, {head['date']}, {head['wall_s']} s, seeds "
         f"{head['seeds']}, policy auto, max_s {head['max_s']:g} s; {head['note']}). The hand-over margin (2048 samples, `HAND_OVER_MARGIN` in "
         "cpp/tools/rx_chain.h) is a constant of the C++ tool and not settable in modem_server without a code change: **not run** (task rule: no C++ "
         "change; scan_wait_0081 fact 16: about 9 ms per data burst, bit-identical).", "",
         "Delivered rate in kbit/s (median of 8 seeds); 'diff' = paired median against 100 ms / 4096 (the present receiver), 'neg' = seeds below it; "
         "'capped' = transfers that hit 900 s. Time per transfer (s, mean over the transfers that arrived): the parts of `loop_decomp_0088` that change.", "",
         "| channel | point | size B | scan ms / block | rate | diff | neg | capped | transfer s | scan wait | decode wait | ACK detect | retries | time-outs | payload |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in res:
        p = r["parts"] or {}
        f = lambda x: "-" if x is None else f"{x:.2f}"      # noqa: E731
        L.append(f"| {r['channel']} | {r['scenario']} {r['esn0_db']:g} | {r['size']} | {r['scan_ms']:g} / {r['block']} | {r['median']:.1f} | "
                 f"{r['diff_median']:+.1f} | {r['negative']} | {r['capped']} | {r['seconds']:.1f} | " + " | ".join(f(p.get(x)) for x in PARTS) + " |")
    return L


def caps_md(res, head):
    L = [HDR, "# Task 0089 B.4a: the burst cap of ADR 0016 with a time-varying channel (present receiver)", "",
         f"Made by `analysis/loop_grid_0089_summary.py caps` from `analysis/loop_grid_0089.py caps` (sim-box, {head['date']}, {head['wall_s']} s, seeds "
         f"{head['seeds']}, varying_norm, scan 100 ms / 4096, policy auto, max_s {head['max_s']:g} s). Pilot spacing is fixed at 16 by frame v1 (no header "
         "field): pilot overhead 1/17 of the payload symbols in every row; spacing is studied in `study_summary.md` only.", "",
         "| fd Hz | point | size B | cap B | rate kbit/s | diff to 7936 | seeds better | capped | data bursts |", "|---|---|---|---|---|---|---|---|---|"]
    for r in res:
        L.append(f"| {r['fd_hz']:g} | {r['scenario']} {r['esn0_db']:g} | {r['size']} | {r['cap']} | {r['median']:.1f} | {r['diff_median']:+.1f} | "
                 f"{r['positive']} | {r['capped']} | {r['bursts']:.0f} |")
    return L


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("grid", choices=("knobs", "caps"))
    ap.add_argument("--dir", default=None, help="task 0091: read table.json from and write the summary into this folder (default: the 0089 folder)")
    a = ap.parse_args(argv)
    if a.dir:
        PATHS[a.grid] = Path(a.dir).resolve()
    d = json.load(open(PATHS[a.grid] / "table.json"))
    res = (knobs if a.grid == "knobs" else caps)(d["rows"])
    md = (knobs_md if a.grid == "knobs" else caps_md)(res, d["head"])
    (PATHS[a.grid] / "summary.md").write_text("\n".join(md) + "\n")
    (PATHS[a.grid] / "summary_small.json").write_text(json.dumps(res, indent=0) + "\n")
    print("\n".join(md[6:]))


if __name__ == "__main__":
    main()

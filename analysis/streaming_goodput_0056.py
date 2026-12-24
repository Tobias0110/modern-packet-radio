# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0056 item 4: streaming loss in goodput terms (no new simulation).

    python3 -m analysis.streaming_goodput_0056 [--out DIR]

Input: the sim-box thresholds of task 0054 item 4 (`analysis/results/streaming_rx_0054/long/results.json`: Es/N0 at 10 % payload PER of the batch
receiver and the loss of the receivers "causal" = single 256-pilot checkpoint and "grow" = checkpoints 256/512/1024/2048 pilots).
For each channel and burst size the modes that have a batch threshold form the ladder of that cell group (AWGN: all 11 modes; Rician / Rayleigh: only
the three modes the fading study measured, QPSK 1/2, 16-QAM 3/4, 64-QAM 5/6, and of them only those where the batch reaches 10 % PER). At an Es/N0 the
best mode is the fastest one whose threshold is at or below it; its goodput is user bits over (burst air time + exchange overhead)
(`tnc.airtime.burst_s` at 28.3 ksym/s; two columns of `docs/tnc-design.md` section 3 / `analysis/two_column_0052.py`: conservative = burst + 90 ms,
protocol = burst + 53.25 ms). PER at the threshold is taken as 10 % but not subtracted (the project's ladder convention, burst-only PER <= 10 %); the
streaming receiver has the same convention. The streaming ladder is the batch ladder with every threshold shifted by that mode's measured loss.

Choices (marked in the output):
  * clock offset: the +50 ppm cells (worst case of the design range); the 0 ppm cell where +50 ppm has no value ("ppm0").
  * negative measured losses (threshold noise, about +-0.1 dB at 200 frames) are set to 0.
  * a mode without a measured loss (the receiver did not reach 10 % PER in the swept range, or the batch has no threshold in the other channel
    of the pair) gets the LARGEST measured loss of the same receiver, channel and size ("assumed: size"); if there is none of that size, the
    largest of the same channel ("assumed: channel"), else of all cells of the same kind ("assumed: kind"). Where the true loss exceeds the sweep range
    (256-only receiver at 4096 / 7936 B on AWGN) this under-states the loss.
"""
import argparse
import csv
import json
from pathlib import Path

import numpy as np

from modem import fec
from tnc import airtime

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "analysis/results/streaming_rx_0054/long/results.json"
OUT = REPO / "analysis/results/streaming_goodput_0056"
CONV = {"conservative": airtime.EXCHANGE_OVERHEAD_S, "protocol": airtime.EXCHANGE_OVERHEAD_S - airtime.HEADER_S}
RECEIVERS = ("grow", "causal")
MODE_ID = {m["name"]: m["id"] for m in fec.MODES}
STEP = 0.25


def load(path=SRC):
    return json.load(open(path))["cells"]


def pick(cells):
    """{(channel, bytes): {mode: {thr, grow, causal, marks}}} with +50 ppm preferred, 0 ppm as fallback; losses clipped at 0, missing = None."""
    best = {}
    for c in cells:
        if c["thr_batch"] is None:
            continue
        key = (c["channel"], c["bytes"], c["mode"])
        rank = 0 if c["sfo_ppm"] == 50 else 1
        if key in best and best[key][0] <= rank:
            continue
        lo = {r: (None if c.get(f"loss_{r}") is None else max(0.0, c[f"loss_{r}"])) for r in RECEIVERS}
        best[key] = (rank, {"thr": c["thr_batch"], **lo, "ppm0": rank == 1})
    groups = {}
    for (ch, nb, mode), (_, d) in best.items():
        groups.setdefault((ch, nb), {})[mode] = d
    return groups


def fill_losses(groups):
    """Assumption for a missing loss: largest measured loss of the same receiver, channel and size, else channel, else kind (awgn / fading)."""
    for r in RECEIVERS:
        for (ch, nb), modes in groups.items():
            for mode, d in modes.items():
                if d[r] is not None:
                    d[r + "_src"] = "measured"
                    continue
                kind = ch == "awgn"
                tiers = (("size", [x[r] for m2, x in modes.items() if x[r] is not None]),
                         ("channel", [x[r] for (c2, _), g in groups.items() if c2 == ch for x in g.values() if x[r] is not None]),
                         ("kind", [x[r] for (c2, _), g in groups.items() if (c2 == "awgn") == kind for x in g.values() if x[r] is not None]))
                for name, vals in tiers:
                    if vals:
                        d[r], d[r + "_src"] = max(vals), "assumed: " + name
                        break
    return groups


def kbps(nbytes, mode, column):
    return nbytes * 8 / (airtime.burst_s(nbytes, MODE_ID[mode], 0) + CONV[column]) / 1e3


def best_goodput(thr_by_mode, nbytes, esn0, column):
    """(kbit/s, mode) of the fastest mode whose threshold is <= esn0; (0, None) below all."""
    g = [(kbps(nbytes, m, column), m) for m, t in thr_by_mode.items() if t <= esn0 + 1e-9]
    return max(g) if g else (0.0, None)


def curves(groups):
    """One row per (channel, bytes, esn0): batch / grow / causal best-mode goodput for both columns."""
    rows, summary = [], []
    for (ch, nb), modes in sorted(groups.items()):
        thr = {r: {m: d["thr"] + (d[r] if r != "batch" else 0.0) for m, d in modes.items()} for r in ("batch",) + RECEIVERS}
        lo = min(thr["batch"].values())
        hi = max(max(t.values()) for t in thr.values())
        grid = np.arange(np.floor(lo * 4) / 4, hi + 1.0 + 1e-9, STEP)
        low_mode = min(modes, key=lambda m: modes[m]["thr"])
        acc = {(col, r): [] for col in CONV for r in RECEIVERS}
        for x in grid:
            row = {"channel": ch, "bytes": nb, "esn0_db": round(float(x), 2)}
            for col in CONV:
                gb, mb = best_goodput(thr["batch"], nb, x, col)
                row[f"batch_{col}_kbps"], row["batch_mode"] = round(gb, 2), mb
                for r in RECEIVERS:
                    gs, ms = best_goodput(thr[r], nb, x, col)
                    row[f"{r}_{col}_kbps"], row[f"{r}_mode"] = round(gs, 2), ms
                    if gb > 0 and x >= lo + 1.0:
                        acc[(col, r)].append(100.0 * (1 - gs / gb))   # span: from the first batch mode up to the top of the ladder + 1 dB
            rows.append(row)
        s = {"channel": ch, "bytes": nb, "modes": sorted(modes, key=lambda m: MODE_ID[m]), "span_db": [round(float(lo + 1.0), 2), round(float(hi + 1.0), 2)], "edge_loss_db": {r: round(modes[low_mode][r], 2) for r in RECEIVERS}, "edge_mode": low_mode,
             "loss_db": {r: {m: round(d[r], 2) for m, d in modes.items()} for r in RECEIVERS},
             "loss_source": {r: {m: d[r + "_src"] for m, d in modes.items()} for r in RECEIVERS},
             "ppm0_modes": [m for m, d in modes.items() if d["ppm0"]]}
        for col in CONV:
            for r in RECEIVERS:
                a = np.array(acc[(col, r)])
                s[f"{r}_{col}"] = {"mean_pct": round(float(a.mean()), 1) if a.size else None, "max_pct": round(float(a.max()), 1) if a.size else None,
                                   "points": int(a.size)}
        summary.append(s)
    return rows, summary


def md_tables(rows, summary):
    L = ["# Streaming loss in goodput terms (task 0056 item 4)", "",
         "Best-mode goodput of the streaming receiver (thresholds = batch + measured loss) against the batch receiver, 28.3 ksym/s, +50 ppm cells. "
         "Mean / max over the Es/N0 span from 1 dB above the lowest batch threshold of the ladder to 1 dB above the highest (where the top mode is reached the loss is 0; "
         "the 'edge' column is the loss of the lowest mode in dB = how much earlier the link closes: no goodput at all in that window, a range effect, left out of the percentages). Column: **conservative** = burst + 90 ms (headline), protocol = burst + 53.25 ms in brackets.",
         "", "| channel | bytes | modes in the ladder | grow mean % | grow max % | 256-only mean % | 256-only max % | edge loss dB grow / 256-only | loss assumed for |", "|---|---|---|---|---|---|---|---|---|"]
    for s in summary:
        ass = sorted({m for r in RECEIVERS for m, v in s["loss_source"][r].items() if v != "measured"})
        a = lambda r, k: f"{s[f'{r}_conservative'][k]} ({s[f'{r}_protocol'][k]})"   # noqa: E731
        L.append(f"| {s['channel']} | {s['bytes']} | {len(s['modes'])} | {a('grow', 'mean_pct')} | {a('grow', 'max_pct')} | {a('causal', 'mean_pct')} | "
                 f"{a('causal', 'max_pct')} | {s['edge_loss_db']['grow']} / {s['edge_loss_db']['causal']} | {', '.join(ass) if ass else '-'} |")
    L += ["", "## kbit/s at chosen Es/N0 (conservative column)", "", "| channel | bytes | Es/N0 dB | batch | grow | 256-only |", "|---|---|---|---|---|---|"]
    for r in rows:
        key = (r["channel"], r["bytes"])
        if key in {("awgn", 4096), ("rice13", 4096), ("rice5", 4096), ("rice13", 1024), ("ray5", 1024)} and abs(r["esn0_db"] * 2 - round(r["esn0_db"] * 2)) < 1e-9 \
                and int(round(r["esn0_db"] * 2)) % 2 == 0:
            if r["batch_conservative_kbps"] != r["grow_conservative_kbps"] or r["batch_conservative_kbps"] != r["causal_conservative_kbps"]:
                L.append(f"| {r['channel']} | {r['bytes']} | {r['esn0_db']:.1f} | {r['batch_conservative_kbps']:.1f} ({r['batch_mode']}) | "
                         f"{r['grow_conservative_kbps']:.1f} ({r['grow_mode']}) | {r['causal_conservative_kbps']:.1f} ({r['causal_mode']}) |")
    return "\n".join(L) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=OUT)
    a = p.parse_args(argv)
    groups = fill_losses(pick(load()))
    rows, summary = curves(groups)
    a.out.mkdir(parents=True, exist_ok=True)
    with open(a.out / "curves.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    (a.out / "results.json").write_text(json.dumps(summary, indent=1))
    (a.out / "table.md").write_text(md_tables(rows, summary))
    print((a.out / "table.md").read_text())


if __name__ == "__main__":
    main()

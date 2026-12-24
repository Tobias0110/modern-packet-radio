# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0033 item 1: summary tables from the box runs of sim/rc_field.py (field_*.seeds.json, per-seed values) and sim/rc_dropout.py
(dropout_*.json). Writes summary.json and prints the tables of docs/test-plan.md (Task 0033 item 1).
    python3 sim/rc_dropout_report.py [analysis/results/rc_dropout_20261029]
Goodput change = per cell (channel, SNR, burst size) the relative change of the seed-mean goodput of a rule against rule none, then
mean / worst / best over the cells of a channel; "+-" is the 95 % half-width of the mean of the per-seed paired changes (seeds are paired:
same channel realisation and same random draws for every rule), which is a rough lower bound of the uncertainty (cells are correlated).
"""
import json
import sys
from pathlib import Path

import numpy as np

D = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "analysis" / "results" / "rc_dropout_20261029")
CH_ORDER = ["static", "moving", "hill", "highway", "rayleigh0.5", "rayleigh5", "rayleigh13", "impulses"]


def field(path):
    res = json.loads(path.read_text())
    rules = [n for n in next(iter(res.values())) if n.startswith("olla")]
    out = {}
    for ch in CH_ORDER:
        keys = [k for k in res if k.rsplit("_", 2)[0] == ch]
        row = {}
        for r in rules:
            if r == "olla0":
                continue
            cells, seeds, per, mc, rl, per0, mc0, rl0 = [], [], [], [], [], [], [], []
            for k in keys:
                a = np.array([x["goodput_kbps"] for x in res[k]["olla0"]])
                b = np.array([x["goodput_kbps"] for x in res[k][r]])
                cells.append(b.mean() / a.mean() - 1)
                seeds += list(b / a - 1)
                for lst, name, n in ((per, "cw_per", r), (per0, "cw_per", "olla0"), (mc, "mode_changes_per_min", r),
                                     (mc0, "mode_changes_per_min", "olla0"), (rl, "rung_low_frac", r), (rl0, "rung_low_frac", "olla0")):
                    lst.append(np.mean([x[name] for x in res[k][n]]))
            s = np.array(seeds)
            row[r] = dict(mean_pct=100 * np.mean(cells), worst_pct=100 * min(cells), best_pct=100 * max(cells),
                          ci95_pct=100 * 1.96 * s.std(ddof=1) / np.sqrt(len(s)), cells=len(cells),
                          per=float(np.mean(per)), per_today=float(np.mean(per0)), per_max_cell_increase=float(max(np.array(per) - np.array(per0))),
                          mode_changes=float(np.mean(mc)), mode_changes_today=float(np.mean(mc0)),
                          rung_low=float(np.mean(rl)), rung_low_today=float(np.mean(rl0)))
        out[ch] = row
    return out


def dropout(path):
    d = json.loads(path.read_text())["cells"]
    out = {}
    for key, row in d.items():
        ch, snr, dur = key.split("_")
        for name, v in row.items():
            o = out.setdefault((ch, dur, name), {"rec": [], "cens": [], "after": []})
            o["rec"] += [x["rec_s"] for x in v]
            o["cens"] += [x["censored"] for x in v]
            o["after"] += [x["after_rel"] for x in v]
    return {f"{c}_{d}s_{n}": dict(rec_mean=float(np.mean(v["rec"])), rec_median=float(np.median(v["rec"])), rec_p90=float(np.percentile(v["rec"], 90)),
                                  censored=float(np.mean(v["cens"])), after_rel=float(np.mean(v["after"])), n=len(v["rec"]))
            for (c, d, n), v in out.items() for v in [v]}


def main():
    summ = {}
    for rx in ("abstraction", "real_rx"):
        f = D / f"field_{rx}.seeds.json"
        if f.exists():
            summ[f"field_{rx}"] = field(f)
            print(f"\n== field {rx}: goodput change vs today's controller (mean / worst / best over cells, 95 % half-width) ==")
            for ch, row in summ[f"field_{rx}"].items():
                print(ch, " | ".join(f"{r[5:]}: {v['mean_pct']:+.1f} ({v['worst_pct']:+.1f}/{v['best_pct']:+.1f}) +-{v['ci95_pct']:.1f}" for r, v in row.items()))
            print("-- codeword PER (rule vs today, max single-cell increase), mode changes/min, rung-low share --")
            for ch, row in summ[f"field_{rx}"].items():
                t = next(iter(row.values()))
                print(ch, f"today per {t['per_today']:.3f} mc {t['mode_changes_today']:.1f} low {t['rung_low_today']:.3f} || " +
                      " | ".join(f"{r[5:]}: {v['per']:.3f} (+{v['per_max_cell_increase']:.3f}) {v['mode_changes']:.1f} {v['rung_low']:.3f}" for r, v in row.items()))
        f = D / f"dropout_{rx}.json"
        if f.exists():
            summ[f"dropout_{rx}"] = dropout(f)
            print(f"\n== dropout test {rx}: recovery time to 90 % of pre-dropout goodput, mean s [censored share], over SNR and seeds ==")
            names = sorted({k.split("_", 2)[2] for k in summ[f"dropout_{rx}"]})
            for ch in ("static", "moving"):
                for dur in ("2", "5", "10"):
                    print(ch, dur + "s", " ".join(f"{n}: {summ[f'dropout_{rx}'][f'{ch}_{dur}s_{n}']['rec_mean']:.1f}[{summ[f'dropout_{rx}'][f'{ch}_{dur}s_{n}']['censored']:.2f}]" for n in names))
    (D / "summary.json").write_text(json.dumps(summ, indent=1))


main()

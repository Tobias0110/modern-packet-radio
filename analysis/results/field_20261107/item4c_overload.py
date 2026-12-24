# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0059 item 4(c): do ADC-overloaded bursts still decode? (2026-11-07 moving runs, tuner 49.6; analysis only)

    python3 analysis/results/field_20261107/item4c_overload.py

field_check decodes every burst and marks a burst "overloaded" when more than 1 % of its input samples sit at the ADC limit
(analysis.overload.OVERLOAD_FRAC); those bursts are kept out of the PER table. Here, from the bursts.csv of each run (final path:
blanker + channel filter): PER of overloaded against clean bursts per modulation, at comparable header SINR (sinr_hdr_train_db bins)
and speed (GPS log next to the recording; speed only, no coordinates written), PER against the clipped fraction, and the mode table /
best mode / goodput with the overloaded bursts excluded (as field_check) and included. Goodput per mode = the field_check.json value at
PER 0 (user bits over burst airtime) x (1 - PER), so both ways use field_check's definition.
Writes item4c_overload.json / .md.
"""
import csv
import json
from datetime import datetime
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
RUNS = ["20261107T134912Z", "20261107T140214Z", "20261107T150357Z", "20261101T143335Z"]
OVF = 0.01
MIN_BURSTS, MAX_PER = 3, 0.10  # field_check best-mode rule (analysis.field_check MIN_BURSTS, MAX_PER)


def speeds(rec, t_s):
    meta = REPO / "recordings" / (rec + ".sigmf-meta")
    gl = REPO / "recordings" / (rec + ".gps.jsonl")
    if not meta.exists() or not gl.exists():
        return np.full(len(t_s), np.nan)
    cap = json.loads(meta.read_text())["captures"][0]
    t0 = datetime.fromisoformat(cap["core:datetime"].replace("Z", "+00:00")).timestamp()
    pts = [json.loads(l) for l in open(gl) if '"gspeed_ms"' in l]
    gt = np.array([p["rx_utc"] for p in pts])
    gv = np.array([3.6 * float(p["gspeed_ms"]) for p in pts])
    return np.interp(t0 + np.asarray(t_s), gt, gv, left=np.nan, right=np.nan)


def modulation(m):
    return m.split()[0] if m else "?"


def table(rows, gp0):
    """Mode table like field_check.mode_table from csv rows; goodput = gp0[(mode, rate)] x (1 - PER)."""
    g = {}
    for r in rows:
        if r["hdr_ok"] in ("True", "1") and r["mode_name"] and int(float(r["length"] or 0)) > 0:
            g.setdefault((r["mode_name"], r["rate"]), []).append(r["pay_ok"] in ("True", "1"))
    out = []
    for (m, rt), oks in sorted(g.items()):
        per = 1 - sum(oks) / len(oks)
        gp = gp0.get((m, rt))
        out.append({"mode": m, "rate": rt, "bursts": len(oks), "per": per, "goodput_kbps": None if gp is None else gp * (1 - per)})
    return out


def best(t):
    c = [x for x in t if x["bursts"] >= MIN_BURSTS and x["per"] <= MAX_PER and x["goodput_kbps"] is not None]
    return max(c, key=lambda x: x["goodput_kbps"]) if c else None


def main():
    res = {}
    for rid in RUNS:
        run = REPO / "analysis" / "results" / f"field_rec_rtlsdr_{rid}"
        j = json.loads((run / "field_check.json").read_text())
        rows = list(csv.DictReader(open(run / "bursts.csv")))
        gp0 = {}
        for t in j.get("modes_incl_overloaded") or j.get("modes") or []:
            if t.get("per", 1) < 1 and t.get("goodput_kbps"):
                gp0[(t["mode"], t["rate"])] = t["goodput_kbps"] / (1 - t["per"])
        rec = Path(j["recording"]).stem
        t_s = [float(r["t_s"]) for r in rows]
        v = speeds(rec, t_s)
        clip = np.array([float(r["clip_frac"] or 0) for r in rows])
        hdr = np.array([r["hdr_ok"] in ("True", "1") for r in rows])
        pay = np.array([r["pay_ok"] in ("True", "1") for r in rows])
        has = np.array([bool(r["mode_name"]) and int(float(r["length"] or 0)) > 0 for r in rows]) & hdr
        sinr = np.array([float(r["sinr_hdr_train_db"] or "nan") for r in rows])
        mod = np.array([modulation(r["mode_name"]) for r in rows])
        ov = clip > OVF
        r = {"bursts": len(rows), "overloaded": int(ov.sum()), "overloaded_header_ok": int((ov & hdr).sum()), "clean_header_rate": float(hdr[~ov].mean()),
             "overloaded_header_rate": float(hdr[ov].mean()) if ov.any() else None}
        # PER by modulation, overloaded vs clean at comparable header SINR (only bins where both exist)
        cmp_ = []
        for m in ("QPSK", "16-QAM", "64-QAM"):
            for lo, hi in ((10, 20), (20, 25), (25, 30), (30, 99)):
                sel = has & (mod == m) & (sinr >= lo) & (sinr < hi)
                a, b = sel & ov, sel & ~ov
                if a.sum() and b.sum():
                    cmp_.append({"mod": m, "sinr_hdr_bin": [lo, hi], "overloaded": [int(a.sum()), float(1 - pay[a].mean())],
                                 "clean": [int(b.sum()), float(1 - pay[b].mean())],
                                 "speed_median_kmh_overloaded": float(np.nanmedian(v[a])) if np.isfinite(v[a]).any() else None,
                                 "speed_median_kmh_clean": float(np.nanmedian(v[b])) if np.isfinite(v[b]).any() else None})
        r["per_overloaded_vs_clean"] = cmp_
        # PER against the clipped fraction, all payload bursts with a header
        bins = [(0, 1e-9), (1e-9, 0.01), (0.01, 0.02), (0.02, 0.05), (0.05, 0.10), (0.10, 0.20), (0.20, 1.01)]
        r["per_vs_clip"] = []
        for lo, hi in bins:
            for m in ("QPSK", "16-QAM", "64-QAM"):
                sel = has & (mod == m) & (clip >= lo) & (clip < hi)
                if sel.sum():
                    r["per_vs_clip"].append({"clip": [lo, hi], "mod": m, "bursts": int(sel.sum()), "per": float(1 - pay[sel].mean())})
        t_ex = table([x for x, o in zip(rows, ov) if not o], gp0)
        t_all = table(rows, gp0)
        r["best_excluded"], r["best_all"] = best(t_ex), best(t_all)
        r["table_excluded"], r["table_all"] = t_ex, t_all
        r["speed_overloaded_kmh"] = [float(np.nanpercentile(v[ov], q)) for q in (10, 50, 90)] if ov.any() and np.isfinite(v[ov]).any() else None
        res[rid] = r
    (OUT / "item4c_overload.json").write_text(json.dumps(res, indent=1))
    L = ["# Item 4(c): ADC-overloaded bursts (clip fraction > 1 %), decoded anyway (task 0059)", ""]
    for rid, r in res.items():
        be, ba = r["best_excluded"], r["best_all"]
        L += [f"## {rid}: {r['bursts']} bursts, {r['overloaded']} overloaded (header OK {r['overloaded_header_ok']}; header rate overloaded "
              f"{'-' if r['overloaded_header_rate'] is None else format(100 * r['overloaded_header_rate'], '.0f')} %, clean {100 * r['clean_header_rate']:.0f} %); "
              f"speed of the overloaded bursts p10/p50/p90 {r['speed_overloaded_kmh'] and [round(x) for x in r['speed_overloaded_kmh']]} km/h", "",
              f"Best mode excluded (field_check): {be and (be['mode'] + ' @' + be['rate'] + f' {be['goodput_kbps']:.1f} kbit/s')}; "
              f"all bursts: {ba and (ba['mode'] + ' @' + ba['rate'] + f' {ba['goodput_kbps']:.1f} kbit/s')}", "",
              "| modulation | header SINR bin dB | overloaded: bursts, PER | clean: bursts, PER |", "|---|---|---|---|"]
        for c in r["per_overloaded_vs_clean"]:
            L.append(f"| {c['mod']} | {c['sinr_hdr_bin'][0]}-{c['sinr_hdr_bin'][1]} | {c['overloaded'][0]}, {100 * c['overloaded'][1]:.0f} % | {c['clean'][0]}, {100 * c['clean'][1]:.0f} % |")
        L += ["", "| clip fraction | modulation | bursts | PER |", "|---|---|---|---|"]
        for c in r["per_vs_clip"]:
            L.append(f"| {100 * c['clip'][0]:.0f}-{min(100, 100 * c['clip'][1]):.0f} % | {c['mod']} | {c['bursts']} | {100 * c['per']:.0f} % |")
        L.append("")
    (OUT / "item4c_overload.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()

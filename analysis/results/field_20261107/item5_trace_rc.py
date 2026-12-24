# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0059 item 5: can the existing trace tools (analysis/trace.py, sim/trace_rc.py -> sim/ratecontrol.py) replay the moving ladder runs?

Adapter test only (no new simulator, nothing in sim/ or analysis/trace.py changed): per-burst bursts.csv -> per-burst SNR proxy -> the PER
abstraction of sim/ratecontrol.per_cw (flat window, K = 8*254, convention 'pep'), compared with the measured pay_ok of the mode actually sent.
Proxies: (a) sinr_hdr_db (Es/N0 of the QPSK header at 14.15 ksym/s; snr34 = sinr - 3.81 dB, snr_peak = snr34 + 5.41 dB);
(b) snr_db = power_db + const of the run (noise reference of the recorder; only runs that have power_db).
Result: the abstraction is far too optimistic for 16/64-QAM, so the replay (item 5) is not run; see item5_trace_rc.md.
usage: python3 analysis/results/field_20261107/item5_trace_rc.py   (1 process)
"""
import csv, json, sys, pathlib, collections
import numpy as np
REPO = pathlib.Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO))
from analysis import trace as T
RUNS = ["20261107T134912Z", "20261107T140214Z", "20261101T143335Z"]
RS = {"28.3k": 28300., "14.15k": 14150., "7.08k": 7080.}
def f(x):
    try: return float(x)
    except (TypeError, ValueError): return np.nan
out = {}
with T.ratecontrol_model("pep", 7075.0) as rc:
    opts = {(m["name"], int(rs)): (m, rs) for m, rs in rc.OPTIONS}
    for r in RUNS:
        rows = list(csv.DictReader(open(REPO / f"analysis/results/field_rec_rtlsdr_{r}/bursts.csv")))
        t = np.array([f(x["t_s"]) for x in rows]); has_p = "power_db" in rows[0]
        res = {"bursts": len(rows), "duration_s": float(t[-1]), "burst_gap_s": np.percentile(np.diff(t), [0, 50, 100]).round(3).tolist(),
               "has_power_db": has_p, "hdr_fail_frac": float(np.mean([x["hdr_ok"] != "True" for x in rows])),
               "clip_gt2pct_frac": float(np.nanmean([f(x["clip_frac"]) > 0.02 for x in rows])), "by_mode": {}}
        agg = collections.defaultdict(lambda: [0, 0.0, 0.0, 0])
        for x in rows:
            sh = f(x["sinr_hdr_db"])
            if x["hdr_ok"] != "True" or not np.isfinite(sh): continue
            key = (x["mode_name"], int(RS[x["rate"]]))
            if key not in opts: key = min(opts, key=lambda k: (k[0] != x["mode_name"], abs(k[1] - RS[x["rate"]])))
            def succ(sp): return 1 - rc.per_cw(opts[key], 8 * 254, sp, np.array([1.0]))
            pa = succ(sh - 10 * np.log10(34e3 / 14150) + T.PAPR_SOUNDER)
            pb = succ(f(x["snr_db"]) + T.PAPR_SOUNDER) if has_p and np.isfinite(f(x["snr_db"])) else np.nan
            a = agg[x["mode_name"].split()[0] + " " + x["rate"]]; a[0] += 1; a[1] += pa; a[2] += pb; a[3] += x["pay_ok"] == "True"
        for k, (n, pa, pb, s) in sorted(agg.items()):
            res["by_mode"][k] = {"n": n, "model_sinr_hdr": round(pa / n, 3), "model_snr_power": round(pb / n, 3) if has_p else None, "measured": round(s / n, 3)}
        out[r] = res
        print(r, {k: res[k] for k in ("bursts", "duration_s", "burst_gap_s", "has_power_db", "hdr_fail_frac", "clip_gt2pct_frac")})
        for k, v in res["by_mode"].items(): print(f"  {k:13s} {v}")
json.dump(out, open(pathlib.Path(__file__).with_suffix(".json"), "w"), indent=1)

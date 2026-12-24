# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Item 8 (task 0046): mobile runs against position and speed (GPS log + bursts.csv), 2026-11-01 row 50 vs 2026-10-25 rows 13 and 17.
Goodput per mode as in analysis.field_check.mode_table (user bytes over burst airtime x (1 - PER); the clean kbit/s of each mode is
taken from a PER 0 run). Writes items678_mobile.json and items678_mobile.png. Analysis only, no TX."""
import csv, json, sys
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO))
from analysis import gps as G
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
OUT = Path(__file__).parent
RUNS = {"11-01 row 50 (0 dBm, Site A to Site G)": "20261101T143335Z", "10-25 row 13 (-10 dBm, Site A to Site G, old table)": "20261025T140231Z",
        "10-25 row 17 (0 dBm, highway)": "20261025T150221Z"}
ST = json.load(open(REPO / "bench" / "station.local.json")); TX = (ST["tx_lat"], ST["tx_lon"])
clean = {(m["mode"], m["rate"]): m["goodput_kbps"] / (1 - m["per"]) for m in
         json.load(open(REPO / "analysis/results/field_rec_rtlsdr_20261101T133839Z/field_check.json"))["modes"] if m["per"] < 1}


def t0_of(rec):
    m = json.load(open(REPO / "recordings" / f"rec_rtlsdr_{rec}.sigmf-meta"))
    s = m["captures"][0]["core:datetime"]
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def load(rec):
    rows = [r for r in csv.DictReader(open(REPO / f"analysis/results/field_rec_rtlsdr_{rec}/bursts.csv"))]
    rows = [r for r in rows if r["hdr_ok"] == "True" and r["mode_name"]]
    log = G.load_log(REPO / "recordings" / f"rec_rtlsdr_{rec}.gps.jsonl")
    t = t0_of(rec) + np.array([float(r["t_s"]) for r in rows])
    g = G.at_times(log, t)
    d, b = G.distance_bearing(g["lat"], g["lon"], *TX)
    for i, r in enumerate(rows):
        r["_t"] = float(r["t_s"]); r["_v"] = g["speed_mps"][i] * 3.6; r["_d"] = d[i]; r["_ok"] = r["pay_ok"] == "True"
        s = r["sinr_pay_db"] or r["sinr_pay_pilot_db"]
        r["_sinr"] = float(s) if s not in ("", None) else np.nan
        r["_clip"] = float(r["clip_frac"]) if r.get("clip_frac") else 0.0
        r["_lat"], r["_lon"] = g["lat"][i], g["lon"][i]
    return rows, log


def table(rs, min_n=5):
    """Per (mode, rate): n, ok, PER, goodput; best sustainable (PER <= 10 %, n >= min_n)."""
    out = {}
    for r in rs:
        out.setdefault((r["mode_name"], r["rate"]), []).append(r["_ok"])
    tab = [{"mode": m, "rate": rt, "n": len(v), "ok": int(sum(v)), "per": 1 - sum(v) / len(v),
            "kbps": clean.get((m, rt), np.nan) * sum(v) / len(v)} for (m, rt), v in out.items()]
    c = [t for t in tab if t["n"] >= min_n and t["per"] <= 0.10]
    return tab, (max(c, key=lambda t: t["kbps"]) if c else None)


def main():
    res = {}; fig, ax = plt.subplots(3, 1, figsize=(11, 10))
    for name, rec in RUNS.items():
        rs, log = load(rec)
        ok = [r for r in rs if np.isfinite(r["_d"])]
        res[name] = {"rec": rec, "bursts_with_header": len(rs), "with_gps": len(ok)}
        v = np.array([r["_v"] for r in ok]); d = np.array([r["_d"] for r in ok]); t = np.array([r["_t"] for r in ok])
        res[name]["speed_kmh"] = {"median": float(np.median(v)), "p90": float(np.percentile(v, 90)), "max": float(v.max()), "mean": float(v.mean())}
        res[name]["dist_m"] = {"min": float(d.min()), "max": float(d.max())}
        res[name]["whole_run"] = [t_ for t_ in table(ok)[0] if t_["n"] > 0]
        res[name]["whole_best"] = table(ok)[1]
        res[name]["by_speed"] = {}
        for lab, lo, hi in (("<= 30 km/h", 0, 30), ("30-60 km/h", 30, 60), (">60 km/h", 60, 999)):
            s = [r for r in ok if lo <= r["_v"] < hi or (lo == 0 and r["_v"] < 0)]
            tb, bs = table(s)
            res[name]["by_speed"][lab] = {"bursts": len(s), "best": bs, "median_sinr_db": float(np.nanmedian([r["_sinr"] for r in s])) if s else None,
                                          "per_16qam23_28k": next(((1 - x["ok"] / x["n"]), x["n"]) for x in tb + [{"ok": 0, "n": 0}] if x.get("mode") == "16-QAM 2/3" and x.get("rate") == "28.3k") if s and any(x["mode"] == "16-QAM 2/3" and x["rate"] == "28.3k" for x in tb) else None}
        res[name]["by_distance"] = {}
        edges = [0, 450, 550, 650, 750, 850, 1000, 2000, 3000, 4000, 6000]
        for lo, hi in zip(edges[:-1], edges[1:]):
            s = [r for r in ok if lo <= r["_d"] < hi]
            if not s: continue
            tb, bs = table(s, 4)
            res[name]["by_distance"][f"{lo}-{hi} m"] = {"bursts": len(s), "speed_kmh_median": float(np.median([r['_v'] for r in s])),
                "sinr_db_median": float(np.nanmedian([r["_sinr"] for r in s])), "best": bs,
                "ok_frac_all_modes": float(np.mean([r["_ok"] for r in s]))}
        # time series: 20 s windows
        tw = np.arange(0, t.max() + 20, 20)
        series = []
        for a, b in zip(tw[:-1], tw[1:]):
            s = [r for r in ok if a <= r["_t"] < b]
            if not s: continue
            tb, bs = table(s, 3)
            # one-number goodput: mean over all (mode,rate) bursts weighted by airtime is not useful; use best with PER <= 10 % at n >= 3
            series.append({"t0": float(a), "dist_m": float(np.mean([r["_d"] for r in s])), "speed_kmh": float(np.mean([r["_v"] for r in s])),
                           "sinr_db": float(np.nanmedian([r["_sinr"] for r in s])), "best": bs, "ok_frac": float(np.mean([r["_ok"] for r in s])), "n": len(s)})
        res[name]["series20s"] = series
        c = 0 if "row 50" in name else 1 if "row 13" in name else 2
        k = list(RUNS).index(name)
        sd = [x["dist_m"] for x in series]; sk = [x["best"]["kbps"] if x["best"] else 0 for x in series]
        ax[0].plot([x["t0"] + 10 for x in series], sd, "o-", label=name); ax[1].plot(sd, sk, "o", label=name)
        ax[2].plot(sd, [x["sinr_db"] for x in series], "o", label=name)
    ax[0].set_ylabel("distance to TX (m)"); ax[0].set_xlabel("time in run (s)"); ax[0].legend(fontsize=7); ax[0].grid()
    ax[1].set_ylabel("best sustainable goodput in 20 s window (kbit/s)"); ax[1].set_xlabel("distance (m)"); ax[1].grid()
    ax[2].set_ylabel("median payload SINR (dB)"); ax[2].set_xlabel("distance (m)"); ax[2].grid()
    plt.tight_layout(); plt.savefig(OUT / "items678_mobile.png", dpi=80)
    (OUT / "items678_mobile.json").write_text(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    main()

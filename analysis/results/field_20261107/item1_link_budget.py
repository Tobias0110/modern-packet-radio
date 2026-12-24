# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0059 item 1: link budget of the first amplifier field day, 2026-11-07 (analysis only).

    python3 -m analysis.results.field_20261107.item1_link_budget   (or: python3 analysis/results/field_20261107/item1_link_budget.py)

Per recording (site card rows 20261107*): calibrated burst power (field_check: RTL-SDR tuner 49.6 calibration of task 0016, dBm = dBFS + k),
noise in 34 kHz, SNR; distance from the GPS log (median, min, max; no coordinates are written); free-space loss at the TX log frequency;
excess loss against free space for 0 dBi antennas = P_tx - P_rx - FSPL. P_tx = +22.8 dBm mean at the amplifier output after the low-pass
(true scale, bench/amplifier_path.json, +-0.5 dB); the antenna cable loss is unknown (not subtracted, so it is inside the excess).
Antenna gains: the repo states the nominal gains of the X510 and the NR-770HSP as about 11 dB together (analysis/results/field_20261101/
item0_link_budget.md); "excess with antennas" = excess + 11 dB. ADC margin: tuner 49.6 clips at -66.3 dBm with the QPSK sounder
(task 0016), about -68.4 dBm for 64-QAM bursts (7.3 vs 5.2 dB peak-to-mean); per-burst power percentiles against that, overload events.
Writes item1_link_budget.json / .md next to this file.
"""
import csv
import json
import math
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
P_TX = 22.8
ANT_DB = 11.0
CLIP64 = -66.3 - 2.1
FREQ = 144.85e6  # TX log of 2026-11-07: every run at 144.850 MHz


def fspl(d_m, f=FREQ):
    return 20 * math.log10(d_m) + 20 * math.log10(f) - 147.55


def gps_distances(rec):
    import sys
    sys.path.insert(0, str(REPO))
    from analysis import gps
    st = json.loads((REPO / "bench" / "station.local.json").read_text())
    f = REPO / "recordings" / (rec + ".gps.jsonl")
    if not f.exists():
        return None
    d, v = [], []
    for line in open(f):
        if '"lat"' not in line:
            continue
        p = json.loads(line)
        if not p.get("fix_ok", True):
            continue
        d.append(gps.distance_bearing(p["lat"], p["lon"], st["tx_lat"], st["tx_lon"])[0])
        v.append(3.6 * float(p.get("gspeed_ms") or 0))
    return {"median_m": float(np.median(d)), "min_m": float(min(d)), "max_m": float(max(d)), "speed_median_kmh": float(np.median(v)),
            "speed_max_kmh": float(max(v))} if d else None


def main():
    rows = []
    for r in csv.DictReader(open(REPO / "docs" / "onair-site-card.csv")):
        if not r["utc_start"].startswith("20261107"):
            continue
        run = REPO / r["run_dir"]
        j = json.loads((run / "field_check.json").read_text())
        k = j["burst_power_dbm"] - j["burst_power_db"]
        b = list(csv.DictReader(open(run / "bursts.csv")))
        pw = np.array([float(x["power_db"]) + k for x in b if x.get("power_db") not in ("", None, "nan")])
        clip = np.array([float(x["clip_frac"] or 0) for x in b])
        rec = Path(j["recording"]).stem if j.get("recording") else run.name.replace("field_", "")
        g = gps_distances(rec)
        d = g["median_m"] if g else float(r["distance_to_tx_m"] or "nan")
        if not g and not r["distance_to_tx_m"]:
            d = float("nan")
        e = P_TX - j["burst_power_dbm"] - fspl(d) if d == d else None
        ov = j.get("overload") or {}
        rows.append({"recording": rec, "site": r["site_name"], "los_nlos": r["los_nlos"], "notes": r["notes"][:200],
                     "distance_card_m": r["distance_to_tx_m"], "gps": g, "rx_dbm": j["burst_power_dbm"], "noise_dbm": j["noise_power_dbm"],
                     "snr_db": j["snr_db_34k_median"], "header_rate": j["header_crc_rate"], "fspl_db": fspl(d) if d == d else None,
                     "excess_0dbi_db": e, "excess_with_antennas_db": None if e is None else e + ANT_DB,
                     "burst_dbm_p50_p90_p99_max": [float(np.percentile(pw, q)) for q in (50, 90, 99)] + [float(pw.max())] if len(pw) else None,
                     "margin_to_clip64_db_at_max": float(CLIP64 - pw.max()) if len(pw) else None,
                     "bursts_with_clipped_samples": int((clip > 0).sum()), "bursts": len(b),
                     "overload_events": len(ov.get("events") or []), "overload_s": ov.get("event_s"), "overloaded_bursts": ov.get("bursts")})
    rows.sort(key=lambda x: x["recording"])
    res = {"p_tx_dbm": P_TX, "freq_hz": FREQ, "antenna_gains_db": ANT_DB, "clip64_dbm": CLIP64, "rows": rows}
    (OUT / "item1_link_budget.json").write_text(json.dumps(res, indent=1))
    L = ["| recording | site | distance (GPS median, min-max) | speed median / max km/h | P_rx dBm | noise dBm | SNR dB | header | FSPL dB | excess 0 dBi | excess incl. ~11 dB antennas | burst power p50 / p99 / max dBm | margin to clip (64-QAM) at max | clipped bursts / overload events (s) |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    def f(v, spec):
        return "-" if v is None or v != v else format(v, spec)
    for x in rows:
        g = x["gps"] or {}
        bp = x["burst_dbm_p50_p90_p99_max"]
        L.append(f"| {x['recording'][-16:]} | {x['site']} | {g.get('median_m', float('nan')):.0f} m ({g.get('min_m', float('nan')):.0f}-{g.get('max_m', float('nan')):.0f}) | "
                 f"{g.get('speed_median_kmh', 0):.0f} / {g.get('speed_max_kmh', 0):.0f} | {x['rx_dbm']:.1f} | {x['noise_dbm']:.1f} | {x['snr_db']:.1f} | {100 * x['header_rate']:.0f} % | "
                 f"{f(x['fspl_db'], '.1f')} | {f(x['excess_0dbi_db'], '+.1f')} | {f(x['excess_with_antennas_db'], '+.1f')} | {bp[0]:.1f} / {bp[2]:.1f} / {bp[3]:.1f} | {x['margin_to_clip64_db_at_max']:+.1f} | "
                 f"{x['bursts_with_clipped_samples']} / {x['overload_events']} ({x['overload_s'] or 0:.1f}) |")
    (OUT / "item1_link_budget_table.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()

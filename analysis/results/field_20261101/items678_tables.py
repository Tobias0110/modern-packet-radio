# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Items 7/8 (task 0046): small tables from the committed json files (noise per NC row, SNR and best mode per FC row, overload).
Writes items678_noise.csv and items678_headline.csv. Analysis only."""
import csv, glob, json
from pathlib import Path
REPO = Path(__file__).resolve().parents[3]; HERE = Path(__file__).parent
card = {r["run_dir"].split("/")[-1]: r for r in csv.DictReader(open(REPO / "docs/onair-site-card.csv"))}
with open(HERE / "items678_noise.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["utc", "site", "engine", "noise_dbm_34k", "median_dbm", "floor_dbm", "excess_db", "verdict", "spurs_above_10dB_outside_channel"])
    for p in sorted(glob.glob(str(REPO / "analysis/results/noise_rec_rtlsdr_20261101T*/noise_check.json"))):
        d = json.load(open(p)); r = card[Path(p).parent.name]; note = r["notes"]
        eng = "on" if "engine on" in note else "off" if "engine off" in note else "n/a (indoors)"
        sp = "; ".join(f"{s['rf_hz']/1e6:.4f} MHz +{s['above_floor_db']:.0f} dB" for s in d["whiteness"]["spurs"] if not s["in_channel"] and s["above_floor_db"] >= 10)
        w.writerow([r["utc_start"], r["site_name"], eng, round(d["noise_used_dbm"], 1), round(d["noise_dbm"]["median"], 1), round(d["receiver_floor_dbm"], 1), round(d["excess_db"], 1), d["verdict"].split(" (")[0], sp])
with open(HERE / "items678_headline.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["row_utc", "site", "dist_m", "tx_nominal_dbm_label", "burst_dbm", "noise_dbm", "snr_db_34k", "best_mode", "rate", "per", "burst_only_goodput_kbps", "bursts_in_mode", "mode_sinr_db"])
    for p in sorted(glob.glob(str(REPO / "analysis/results/field_rec_rtlsdr_20261101T*/field_check.json"))):
        d = json.load(open(p)); r = card[Path(p).parent.name]
        if d["kind"] != "v1" or not (r["site_name"].startswith(("Site A", "Site B"))): continue
        b = d["best"]
        w.writerow([r["utc_start"], r["site_name"], r["distance_to_tx_m"], r["notes"].split(";")[0].strip(), round(d["burst_power_dbm"], 1), round(d["noise_power_dbm"], 1), round(d["snr_db_34k_median"], 1),
                    b["mode"] if b else "none", b["rate"] if b else "", round(b["per"], 3) if b else "", round(b["goodput_kbps"], 1) if b else "", b["bursts"] if b else "", round(b["sinr_db"], 1) if b else ""])

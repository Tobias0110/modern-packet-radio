# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Per-speed / per-segment table of frame v1 runs (analysis.onair_report.v1_speed_table, task 0059 item 4a) on synthetic data."""
import csv
import json
from datetime import datetime

import numpy as np

from analysis import onair_report as O

T0 = datetime.fromisoformat("2026-11-07T13:00:00+00:00").timestamp()
HEAD = ("t_s,hdr_ok,mode_name,rate,length,sinr_hdr_train_db,sinr_pay_db,pay_ok,clip_frac").split(",")


def make_run(tmp_path, bursts, speeds_kmh, with_gps=True):
    """bursts: list of (t_s, hdr_ok, mode, rate, pay_ok, clip); speeds_kmh(t) -> km/h; GPS at 5 Hz along a line."""
    rec = tmp_path / "recordings"
    rec.mkdir()
    stem = rec / "rec_x"
    stem.with_suffix(".sigmf-meta").write_text(json.dumps({"global": {"sounder:duration_s": 60.0},
                                                           "captures": [{"core:datetime": "2026-11-07T13:00:00.000Z"}]}))
    if with_gps:
        lat = 48.0
        with open(stem.with_suffix(".gps.jsonl"), "w") as fh:
            for k in range(0, 600):
                t = k * 0.2
                lat += speeds_kmh(t) / 3.6 * 0.2 / 111000.0
                fh.write(json.dumps({"rx_utc": T0 + t, "type": "pvt", "itow_ms": k, "fix_ok": True, "fix_type": 3, "lat": lat, "lon": 16.0,
                                     "gspeed_ms": speeds_kmh(t) / 3.6, "heading_deg": 0.0, "num_sv": 9}) + "\n")
    run = tmp_path / "run"
    run.mkdir()
    with open(run / "bursts.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(HEAD)
        for t, hdr, mode, rate, ok, clip in bursts:
            w.writerow([float(t) + 0.01, hdr, mode, rate if hdr else "", 254, 20.0, 15.0 if ok != "nan" else "nan", ok, clip])
    (run / "field_check.json").write_text(json.dumps({"recording": "rec_x.cf32"}))
    return run, rec


def test_speed_bins_and_goodput(tmp_path):
    sp = lambda t: 0.0 if t < 20 else 50.0 if t < 40 else 100.0   # noqa: E731
    b = []
    for i in range(10):                       # stationary: QPSK 1/2 @28.3k all ok
        b.append((1 + i, True, "QPSK 1/2", "28.3k", True, 0.0))
    for i in range(10):                       # 30-60: 4 of 10 fail, one burst overloaded and excluded
        b.append((21 + i, True, "QPSK 1/2", "28.3k", i >= 4, 0.5 if i == 9 else 0.0))
    b.append((35.0, False, "", "", "nan", 0.0))   # header failure
    for i in range(6):                        # > 90: a second mode
        b.append((41 + i, True, "16-QAM 1/2", "14.15k", True, 0.0))
    run, rec = make_run(tmp_path, b, sp)
    r = O.v1_speed_table(run, recordings=rec)
    rows = {x["bin"]: x for x in r["bins"]}
    assert set(rows) == {"0-5 km/h", "30-60 km/h", ">90 km/h"}
    s = rows["0-5 km/h"]
    assert s["bursts"] == 10 and s["header_pct"] == 100 and s["modes"][0]["per"] == 0 and s["best"]["mode"] == "QPSK 1/2"
    m = rows["30-60 km/h"]
    assert m["bursts"] == 11 and m["header_ok"] == 10 and m["overloaded_excluded"] == 1
    q = m["modes"][0]
    assert q["bursts"] == 9 and abs(q["per"] - 4 / 9) < 1e-9 and abs(q["sinr_db"] - 15.0) < 1e-9
    # goodput = user bits x (1 - PER) / airtime; PER 0 -> twice-plus the 4/9-lossy value
    assert abs(q["goodput_kbps"] / s["modes"][0]["goodput_kbps"] - 5 / 9) < 1e-9
    assert [x["mode"] for x in rows[">90 km/h"]["modes"]] == ["16-QAM 1/2"]
    assert "dist_tx_km_median" in s and "lat" not in json.dumps(r)
    assert "| 30-60 km/h |" in O.speed_table_md([r])


def test_segments_and_no_gps(tmp_path):
    sp = lambda t: 100.0 if t < 25 else 20.0 if t < 45 else 65.0   # noqa: E731
    b = [(t + 0.5, True, "QPSK 1/2", "14.15k", True, 0.0) for t in (5, 10, 15, 30, 35, 40, 52, 55, 58)]
    run, rec = make_run(tmp_path, b, sp)
    r = O.v1_speed_table(run, recordings=rec, segments=True)
    seg = {x["bin"]: x["bursts"] for x in r["segments"]}
    assert seg == {"highway": 3, "town": 3, "country road": 3}
    assert O.segment_of(5, np.array([0.0, 20.0]), np.array([90.0, 90.0])) == "highway"
    assert O.segment_of(100, np.array([0.0]), np.array([90.0])) is None
    run2, rec2 = make_run(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, b, sp, with_gps=False)
    assert "note" in O.v1_speed_table(run2, recordings=rec2)

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis/gps.py: loading the log, interpolation, distance / bearing, speed bins, expected Doppler."""
import json

import numpy as np
import pytest

from analysis import gps

T0 = 1_760_000_000.0


def write_log(path, n=250, rate=25.0, speed=lambda t: 10.0, heading=lambda t: 90.0, drop=(), bad=(), host_only=()):
    from datetime import datetime, timezone
    with open(path, "w") as fh:
        for i in range(n):
            if i in drop:
                continue
            t = i / rate
            u = datetime.fromtimestamp(T0 + t, timezone.utc).isoformat(timespec="milliseconds")
            m = {"rx_utc": T0 + t + 0.05, "rx_mono": 5.0 + t, "type": "pvt", "itow_ms": 1000 + int(t * 1000),
                 "utc": None if i in host_only else u, "valid_time": i not in host_only, "valid_date": True,
                 "fix_type": 0 if i in bad else 3, "fix_ok": i not in bad, "num_sv": 8,
                 "lat": 48.0 + 1e-5 * t, "lon": 16.0, "gspeed_ms": speed(t), "heading_deg": heading(t),
                 "h_acc_m": 2.5, "s_acc_ms": 0.2}
            fh.write(json.dumps(m) + "\n")
        fh.write("garbage\n")


def test_load_drops_invalid_and_uses_gps_time(tmp_path):
    write_log(tmp_path / "l.jsonl", bad={3, 4}, host_only={7})
    log = gps.load_log(tmp_path / "l.jsonl")
    assert len(log["t_utc"]) == 248
    assert log["t_utc"][0] == pytest.approx(T0, abs=1e-3)           # GPS time, not rx_utc (+0.05)
    assert np.all(np.diff(log["t_utc"]) > 0)
    assert any("host receive time" in n for n in log["notes"])
    assert set(log) >= {"t_utc", "lat", "lon", "speed_mps", "heading_deg", "fix", "nsat", "hacc_m", "sacc_mps"}
    assert log["hacc_m"][0] == 2.5 and log["sacc_mps"][0] == 0.2 and log["nsat"][0] == 8
    assert len(gps.load_log(tmp_path / "l.jsonl", decimate=5)["t_utc"]) == 50


def test_empty_log(tmp_path):
    (tmp_path / "e.jsonl").write_text("")
    log = gps.load_log(tmp_path / "e.jsonl")
    assert len(log["t_utc"]) == 0 and log["notes"]
    assert np.isnan(gps.at_times(log, [T0])["lat"]).all()


def test_interpolation_gaps_and_heading(tmp_path):
    # 5 s gap (samples 50..149 dropped) in the middle, heading wraps through north, speed ramps
    write_log(tmp_path / "g.jsonl", drop=set(range(50, 150)), speed=lambda t: 2.0 * t,
              heading=lambda t: 350.0 + 4.0 * t)
    log = gps.load_log(tmp_path / "g.jsonl")
    g = gps.at_times(log, [T0 + 0.5, T0 + 1.0 + 0.013, T0 + 3.0, T0 - 1.0, T0 + 9.9, T0 + 20.0])
    assert g["speed_mps"][0] == pytest.approx(1.0, abs=1e-6)
    assert g["speed_mps"][1] == pytest.approx(2.026, abs=1e-6)
    assert g["lat"][0] == pytest.approx(48.0 + 0.5e-5, abs=1e-9)
    assert np.isnan(g["speed_mps"][2]) and np.isnan(g["speed_mps"][3]) and np.isnan(g["speed_mps"][5])  # gap, before, after
    assert g["speed_mps"][4] == pytest.approx(19.8, abs=1e-3)
    # heading through north: 358 + t
    write_log(tmp_path / "h.jsonl", heading=lambda t: 358.0 + 1.0 * t, n=100)
    h = gps.at_times(gps.load_log(tmp_path / "h.jsonl"), T0 + np.array([1.0, 2.0, 3.0]))["heading_deg"]
    assert np.allclose((h - [359, 360, 361] + 180) % 360 - 180, 0, atol=0.1)


def test_distance_bearing():
    d, b = gps.distance_bearing(48.0, 16.0, 49.0, 16.0)
    assert d == pytest.approx(111_195, rel=1e-3) and b == pytest.approx(0.0, abs=1e-6)
    d, b = gps.distance_bearing(0.0, 0.0, 0.0, 1.0)
    assert d == pytest.approx(111_195, rel=1e-3) and b == pytest.approx(90.0)
    d, b = gps.distance_bearing(np.array([48.0, 48.0]), np.array([16.0, 16.0]), 47.0, 16.0)
    assert b == pytest.approx([180.0, 180.0]) and d[0] == pytest.approx(111_195, rel=1e-3)
    d, b = gps.distance_bearing(48.2, 16.37, 48.2, 16.37)
    assert d == 0.0
    _, b = gps.distance_bearing(48.0, 16.0, 48.0, 15.0)
    assert b == pytest.approx(270.0, abs=0.5)


def test_speed_bin():
    v = np.array([0.0, 0.99, 1.0, 30 / 3.6, 30.1 / 3.6, 60 / 3.6, 60.5 / 3.6, np.nan])
    assert list(gps.speed_bin(v)) == ["stationary", "stationary", "<=30 km/h", "<=30 km/h", "30-60 km/h", "30-60 km/h",
                                      ">60 km/h", ""]
    assert gps.speed_bin(20.0) == ">60 km/h"
    assert gps.speed_bin(0.2) == "stationary"


def test_expected_doppler():
    assert gps.expected_doppler_hz(100 / 3.6) == pytest.approx(13.4, abs=0.05)
    assert gps.C_LIGHT / 144.88e6 == pytest.approx(2.07, abs=0.005)
    v = 100 / 3.6
    assert gps.expected_doppler_hz(v, 90.0, 90.0) == pytest.approx(13.4, abs=0.05)
    assert gps.expected_doppler_hz(v, 90.0, 0.0) == pytest.approx(0.0, abs=1e-9)
    assert gps.expected_doppler_hz(v, 90.0, 270.0) == pytest.approx(-13.4, abs=0.05)
    assert gps.expected_doppler_hz(np.array([0.0, v])).shape == (2,)

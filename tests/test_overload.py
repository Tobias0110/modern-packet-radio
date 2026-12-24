# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0030 part 1: ADC overload flag (analysis.overload, field_check, drive_test helpers); synthetic, no hardware."""
import csv
import json

import numpy as np

from analysis import drive_test as DT
from analysis import field_check as FC
from analysis import overload as OV
from sounder import frame_v1 as F
from tests.test_field_check import make


def test_clip_mask_limits():
    x = np.array([1 + 0j, -1 + 0j, 0.5 + 1j, 0.5 - 1j, 0.5 + 0.5j, 127 / 128 + 0j, -127 / 128 + 0j])
    assert OV.clip_mask(x, "rtlsdr").tolist() == [1, 1, 1, 1, 0, 0, 0]
    soapy = np.array([-0.9953125, 0.996875, -0.9875, 0.9890625, 0.0]) + 0.1j   # (u8 - 127.4) / 128: codes 0, 255, 1, 254, 127
    assert OV.clip_mask(soapy, "rtlsdr").tolist() == [1, 1, 0, 0, 0]
    assert OV.clip_mask(x, "hackrf").tolist() == [1, 1, 1, 1, 0, 1, 0]   # +127/128 is the HackRF maximum, -127/128 is not a limit
    assert OV.clip_mask(x, "other").tolist() == [1, 1, 1, 1, 0, 0, 0]


def test_event_merge():
    fs = 1000.0
    m = np.zeros(1000, bool)
    m[100:120] = True            # block 100..119 ms
    m[150:160] = True            # gap 30 ms < 50 ms: merged
    m[400:402] = True            # 2 of 1 ms block = 100 % but in a different place, gap > 50 ms
    m[700:705] = True
    m[703:705] = False
    iv = OV.clip_intervals(m, fs, t0=2.0, block_s=0.001, frac=0.01)
    assert len(iv) == 3 and abs(iv[0][0] - 2.1) < 1e-9 and abs(iv[0][1] - 2.16) < 1e-9
    assert OV.merge_intervals([[0, 1], [1.02, 2], [5, 6]]) == [[0, 2], [5, 6]]   # across windows
    ev, tot = OV.events_summary(OV.merge_intervals([[0, 1], [1.02, 2], [5, 6]]))
    assert len(ev) == 2 and abs(tot - 3.0) < 1e-12


def _clip_file(tmp_path, a, b):
    f = make(tmp_path, name="clipped")
    x = np.fromfile(f, np.complex64)
    seg = x[a:b] * 30
    x[a:b] = np.clip(seg.real, -1, 1) + 1j * np.clip(seg.imag, -1, 1)
    x.tofile(f)
    return f


def test_field_check_flags_clipped_stretch(tmp_path):
    f = make(tmp_path, name="clean")
    res = FC.main([str(f), "--out", str(tmp_path / "o0")])
    assert res["overload"] == {"bursts": 0, "failed": 0, "times_s": [], "events": [], "event_s": 0.0}
    assert FC.overload_line(res) == "overload: none"
    rows = list(csv.DictReader(open(tmp_path / "o0" / "bursts.csv")))
    assert "clip_frac" in rows[0] and all(float(r["clip_frac"]) == 0 for r in rows)
    n_ok = sum(t["payload_ok"] for t in res["modes"])

    g = _clip_file(tmp_path, int(0.30 * F.FS), int(0.60 * F.FS))
    res = FC.main([str(g), "--out", str(tmp_path / "o1")])
    ov = res["overload"]
    assert ov["bursts"] >= 1 and len(ov["events"]) == 1 and 0.28 < ov["event_s"] < 0.35
    assert abs(ov["events"][0]["start_s"] - 0.30) < 0.01
    assert all(0.28 < t < 0.62 for t in ov["times_s"])
    assert "overloaded" in FC.overload_line(res) and "1 events" in FC.overload_line(res)
    assert sum(t["bursts"] for t in res["modes_incl_overloaded"]) > sum(t["bursts"] for t in res["modes"])
    assert res["payload_ok"]["incl_overloaded"] >= res["payload_ok"]["excl_overloaded"]
    rows = list(csv.DictReader(open(tmp_path / "o1" / "bursts.csv")))
    assert sum(float(r["clip_frac"]) > OV.OVERLOAD_FRAC for r in rows) == ov["bursts"]
    assert n_ok >= 1


def test_clip_across_window_boundary_is_one_event(tmp_path):
    g = _clip_file(tmp_path, int(0.9 * F.FS), int(1.1 * F.FS))
    res = FC.main([str(g), "--out", str(tmp_path / "o"), "--window", "1.0"])
    assert len(res["overload"]["events"]) == 1 and 0.15 < res["overload"]["event_s"] < 0.25


def test_drive_test_overload_rows():
    rows = [{"mode": "QPSK 1/2", "rate": "28.3k", "status": "found", "pay_ok": True, "overload": False},
            {"mode": "QPSK 1/2", "rate": "28.3k", "status": "found", "pay_ok": False, "overload": True},
            {"mode": "QPSK 1/2", "rate": "28.3k", "status": "found", "pay_ok": False, "overload": False},
            {"mode": "QPSK 1/2", "rate": "28.3k", "status": "lost", "pay_ok": False, "overload": True}]
    for r in rows:
        r |= {"snr_db": 0.0, "sinr_pay_db": 0.0, "sinr_pay_pilot_db": 0.0, "per_awgn": None}
    m = DT.mode_compare(rows)[0]
    assert m["sent"] == 2 and m["found"] == 2 and m["per_of_found"] == 0.5 and m["overloaded"] == 2
    assert m["sent_incl_overloaded"] == 4 and abs(m["per_of_found_incl_overloaded"] - 2 / 3) < 1e-12
    scan = {"clip_blocks": np.r_[np.zeros(10), np.ones(5), np.zeros(10)]}
    rows[0] |= {"t_s": 0.0, "dur_s": 0.001}
    s = DT.overload_summary([{"overload": True, "status": "found", "pay_ok": False, "t_s": 0.03},
                             {"overload": False, "status": "found", "pay_ok": True, "t_s": 0.1}], scan)
    assert s["bursts"] == 1 and s["failed"] == 1 and len(s["events"]) == 1 and abs(s["event_s"] - 5 * DT.BLOCK_S) < 1e-9
    assert abs(DT.scan_clip_frac(scan, 10 * DT.BLOCK_S, 4 * DT.BLOCK_S) - 1.0) < 1e-12

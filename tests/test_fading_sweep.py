# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Fading sweep (task 0011 part 2): simulation references, level settings, bookkeeping and the dry-run pipeline (no hardware)."""
import csv
import json

import numpy as np
import pytest

from analysis import fading_sweep as FS


def test_simulation_references():
    assert FS.sim_curve("QPSK 1/2", 13.4)[0] == pytest.approx(10.38, abs=0.01)
    assert FS.sim_curve("16-QAM 3/4", 0.5)[0] == pytest.approx(21.23, abs=0.01)
    assert FS.sim_curve("64-QAM 5/6", 5.0)[0] == pytest.approx(28.5, abs=0.01)
    for name in FS.MODES:
        for fd in FS.FDS:
            assert FS.sim_per(name, fd, FS.sim_curve(name, fd)[0]) == pytest.approx(0.1, abs=0.03)
    assert FS.sim_per("QPSK 1/2", 13.4, 7.0) > 0.3 > FS.sim_per("QPSK 1/2", 13.4, 14.0)


def test_settings_keep_headroom_and_flag_unreachable():
    prev = -1
    for target in (3.0, 12.0, 20.0, 28.0, 34.0):
        gain, level, achieved = FS.settings_fading(target, 28300.0, 8.0)
        assert level <= FS.MAX_DBFS - 8.0 + 1e-9 and achieved == pytest.approx(target, abs=0.01) and gain >= prev
        prev = gain
    tab = {"rows": [{"modulation": "qpsk", "gain_set": g, "lime_dbm": -40.0 + g} for g in (0.0, 2.0, 4.0)]}
    assert FS.settings_fading(40.0, 28300.0, 8.0, tab)[2] < 40.0 - 5   # table too short: reported, the sweep skips the point
    g, level, a = FS.settings_fading(20.0, 7075.0)                    # +3 dB per halving of the payload rate: 6 dB less level at 7.075 k
    assert a == pytest.approx(20.0, abs=0.01) and level <= -20.0


def test_burst_gain_and_stats_helpers():
    from sounder.channel_emu import Emulator
    e = Emulator(226_400.0, 5.0, 1)
    e.events = [(0, 0, 2264), (1, 100_000, 2264), ("x", 5, 5)]
    g = FS.burst_gain_db(e, 0, 1)
    assert np.isfinite(g) and np.isnan(FS.burst_gain_db(e, 7, 9))
    assert FS.pmean_db([10.0, 20.0, np.nan]) == pytest.approx(10 * np.log10(55.0))


def test_summarize_crossing():
    rows = []
    for x, p in ((8.0, 0.4), (10.0, 0.2), (12.0, 0.05), (14.0, 0.01)):
        rows.append({"mode": "QPSK 1/2", "fd_hz": 13.4, "profile": "flat", "per_all": p, "per_given_header": p / 2,
                     "esn0_real_db": x, "esn0_ref_db": x + 0.2})
    s = FS.summarize(rows)["QPSK 1/2 fd 13.4 flat"]
    t = 10 + 2 * (np.log10(0.2) - np.log10(0.1)) / (np.log10(0.2) - np.log10(0.05))
    assert s["t10_real_per_all"] == pytest.approx(t) and s["sim_t10_db"] == pytest.approx(10.38, abs=0.01)
    assert s["delta_real_per_all_db"] == pytest.approx(t - s["sim_t10_db"]) and s["t10_nominal_per_all"] == pytest.approx(t + 0.2)


def test_dry_run_pipeline(tmp_path):
    rows = FS.main(["--dry-run", "--modes", "QPSK 1/2", "--fds", "13.4", "--offsets=0:0", "--bursts", "14", "--ref-bursts", "8",
                    "--out", str(tmp_path)])
    r = rows[0]
    assert r["mode"] == "QPSK 1/2" and r["fd_hz"] == 13.4 and r["sent"] >= 10 and r["header_ok"] >= 6
    assert abs(r["esn0_ref_db"] - r["target_esn0_db"]) < 1.5        # average Es/N0 from the static reference recording
    assert abs(r["gain_avg_db"]) < 6 and r["esn0_real_db"] == pytest.approx(r["esn0_ref_db"] + r["gain_avg_db"])
    assert r["sim_per_at_esn0_real"] is not None and 0 <= r["per_all"] <= 1
    z = np.load(next(tmp_path.glob("gain_*.npz")))
    assert z["gain"].shape[1] == 1 and z["fd_hz"] == 13.4 and len(z["event_tag"]) >= 10 and float(z["esn0_ref_db"]) == pytest.approx(r["esn0_ref_db"])
    assert list(csv.DictReader(open(tmp_path / "points.csv")))[0]["mode"] == "QPSK 1/2"
    assert "QPSK 1/2 fd 13.4 flat" in json.loads((tmp_path / "summary.json").read_text())["results"]


def test_dry_run_static_reference_matches_noise_setting():
    """Fake loop without fading: the receiver's SINR of the reference recording follows the Es/N0 set in software."""
    import analysis.rx_v1 as rx
    from sounder.emu_radio import FakeLoop
    for esn0 in (14.0, 22.0):
        loop = FakeLoop(-20.0, esn0 - 10 * np.log10(34e3 / 28300.0), None, seed=4)
        st = FS.stats(rx.receive(loop.record(FS.source(-20.0, 0.01, "16-QAM 3/4", 250, 28300.0, "OE3TEC"), 1.5)))
        assert st["sent"] >= 10 and st["sinr_pay_mean_db"] == pytest.approx(esn0, abs=1.0)

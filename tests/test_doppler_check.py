# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0015 whole chain: synthetic recording with Jakes/Rayleigh fading of a known Doppler (sounder.channel_emu) plus a
synthetic GPS log of the matching constant speed -> analysis.analyze (GPS columns, summary) -> analysis.doppler_check."""
import csv
import json
from datetime import datetime, timezone

import numpy as np
import pytest

from analysis import analyze, doppler_check, gps, synth
from sounder import common as C
from sounder.channel_emu import Emulator
from sounder.sigmf import write_meta

CFG = C.FrameConfig()
FS = CFG.symbol_rate * C.SPS
T0 = datetime(2026, 10, 18, 10, 0, 0, tzinfo=timezone.utc).timestamp()


def make_run(tmp_path, fd, seconds=16, seed=3, speed=None, snr=25, heading=90.0):
    """Recording at the native rate (226.4 kS/s) starting at T0, GPS log 25 Hz at the speed matching fd."""
    n_frames = int(seconds * CFG.symbol_rate / C.frame_layout(CFG).length)
    x, fs = synth.recording(None, n_frames, snr, 0.0, 0.0, fs_out=FS, cfg=CFG, seed=seed, emu=Emulator(FS, fd, seed))
    rec = tmp_path / "run.cf32"
    x.astype(np.complex64).tofile(rec)
    v = fd * gps.C_LIGHT / gps.FREQ_HZ if speed is None else speed
    with open(tmp_path / "run.gps.jsonl", "w") as fh:
        for i in range(int((seconds + 12) * 25)):
            t = T0 - 4 + i / 25
            fh.write(json.dumps({"rx_utc": t + 0.1, "itow_ms": 1000 + 40 * i, "valid_time": True, "valid_date": True,
                                 "utc": datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="milliseconds"),
                                 "fix_type": 3, "fix_ok": True, "num_sv": 10, "lat": 48.0 + v * (i / 25) / 111_195,
                                 "lon": 16.0, "gspeed_ms": v, "heading_deg": heading, "h_acc_m": 3.0,
                                 "s_acc_ms": 0.2}) + "\n")
    write_meta(rec.with_suffix(".sigmf-meta"), sample_rate=FS, center_freq=144.925e6,
               start_time=datetime.fromtimestamp(T0, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
               description="test", sounder={"signal_offset_hz": 0.0, "nominal_offset_hz": 0.0,
                                            "gps": {"file": "run.gps.jsonl"}})
    return rec, v


@pytest.mark.parametrize("fd,bin_", [(5.0, "30-60 km/h"), (13.4, ">60 km/h")])
def test_chain_known_doppler(tmp_path, fd, bin_):
    rec, v = make_run(tmp_path, fd)
    out = tmp_path / "res"
    s = analyze.main([str(rec), "--out", str(out), "--no-plots", "--tx-lat", "48.0", "--tx-lon", "16.0"])
    rows = list(csv.DictReader(open(out / "frames.csv")))
    assert {"utc_s", "lat", "lon", "speed_mps", "heading_deg", "gps_fix", "speed_bin", "dist_tx_m", "bearing_tx_deg"} <= set(rows[0])
    assert len(rows) > 600
    assert float(rows[0]["utc_s"]) == pytest.approx(T0 + float(rows[0]["t_s"]))
    assert all(float(r["speed_mps"]) == pytest.approx(v) for r in rows)
    assert {r["speed_bin"] for r in rows} == {bin_}
    assert float(rows[-1]["dist_tx_m"]) > float(rows[0]["dist_tx_m"]) > 0
    assert s["gps"]["frames_per_speed_bin"][bin_] == len(rows) and s["gps"]["speed_kmh"]["mean"] == pytest.approx(v * 3.6)
    assert json.loads((out / "summary.json").read_text())["gps"]["file"] == "run.gps.jsonl"

    res = doppler_check.main([str(out), "--window", "8", "--step", "2"])
    assert res["windows_used"] >= 3
    assert res["fd_gps_median_hz"] == pytest.approx(fd, rel=0.02)
    assert res["fd_meas_median_hz"] == pytest.approx(fd, rel=0.25), res["agreement"]
    assert 0.75 <= res["agreement"]["ratio_median"] <= 1.25
    assert res["agreement"]["rms_deviation_hz"] < 0.3 * fd
    assert res["emulator_fd_hz"] == fd and res["emulator_fd_hz_from_gps"] == fd
    assert (out / "doppler_check.json").exists() and (out / "doppler_check.png").exists()


def test_no_gps_unchanged(tmp_path):
    rec, _ = make_run(tmp_path, 5.0, seconds=4)
    (tmp_path / "run.gps.jsonl").unlink()
    analyze.main([str(rec), "--out", str(tmp_path / "res"), "--no-plots"])
    head = open(tmp_path / "res" / "frames.csv").readline()
    assert "speed_mps" not in head and "gps" not in json.loads((tmp_path / "res" / "summary.json").read_text())
    with pytest.raises(SystemExit):
        doppler_check.main([str(tmp_path / "res")])


def test_stationary_run_has_no_moving_windows(tmp_path):
    rec, _ = make_run(tmp_path, 0.5, seconds=12, speed=0.2)
    out = tmp_path / "res"
    analyze.main([str(rec), "--out", str(out), "--no-plots"])
    res = doppler_check.main([str(out)])
    assert res["windows_used"] == 0 and "note" in res

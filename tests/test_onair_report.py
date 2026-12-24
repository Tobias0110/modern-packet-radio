# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Campaign report (analysis/onair_report.py) on synthetic sounder and frame v1 recordings and on a committed result directory."""
import csv
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from analysis import analyze, onair_report, rx_v1, synth, synth_v1
from sounder import common as C
from sounder import frame_v1 as F

REPO = Path(__file__).resolve().parent.parent
LOOPBACK = REPO / "analysis" / "results" / "loopback_sounder_qpsk_20261014T205308Z"
CARD_COLS = ("run_id,utc_start,site_name,latitude,longitude,distance_to_tx_m,bearing_to_tx_deg,los_nlos,rx_antenna,rx_height_m,rx_cable,"
             "weather,tx_antenna,tx_height_m,tx_gain,antenna_port_dbm,listen_result,recorder_device,recorder_gain,recorder_rate,run_dir,notes")


def card(path, rows):
    with open(path, "w") as fh:
        fh.write(CARD_COLS + "\n")
        for r in rows:
            d = dict.fromkeys(CARD_COLS.split(","), "") | r
            fh.write(",".join(d[k] for k in CARD_COLS.split(",")) + "\n")
    return path


def write_meta(path, **g):
    path.with_suffix(".sigmf-meta").write_text(json.dumps({"global": {"core:datatype": "cf32_le", **g}}))


@pytest.fixture(scope="module")
def sounder_run(tmp_path_factory):
    d = tmp_path_factory.mktemp("snd")
    cfg = C.FrameConfig()
    x, fs = synth.recording("ALPINE", 200, 20.0, 300.0, 10.0, cfg=cfg, seed=5)
    rec = d / "synth_alpine.cf32"
    x.astype(np.complex64).tofile(rec)
    write_meta(rec, **{"core:sample_rate": fs, "sounder:nominal_offset_hz": 0.0, "sounder:frame": cfg.as_dict()})
    out = d / "run"
    analyze.main([str(rec), "--out", str(out), "--no-plots"])
    return rec, out


def test_report_sounder_without_card_or_calibration(sounder_run, tmp_path):
    rec, run = sounder_run
    out, res = onair_report.build([run], None, None, tmp_path / "rep")
    md = (out / "report.md").read_text()
    assert "unknown site" in md and "Rician K-factor" in md and "Rayleigh" in md
    assert "absolute power omitted" in md and "no receiver calibration" in md
    assert "Excess loss" not in md       # no path-loss table without calibration
    r = res["sounder"][run.name]
    assert r["site"] == "unknown site" and r["absolute"] is None
    assert r["frames"] >= 190 and np.isfinite(r["snr_db"]["50"])
    assert 2.0 < r["delay_run_us"] < 12.0                         # ALPINE 5.7 us
    assert res["campaign"]["runs"] == 1 and res["campaign"]["note"] == ""   # a run without card row counts as on-air
    assert (out / "results.json").exists() and list(out.glob("*.png"))
    assert "Bridged and missing frames" in md


def test_report_card_calibration_and_path_loss(sounder_run, tmp_path):
    rec, run = sounder_run
    cal = tmp_path / "cal.json"
    cal.write_text(json.dumps({"offset_db": -90.0, "uncertainty_db": 1.5}))
    c = card(tmp_path / "card.csv", [{"run_id": "r1", "site_name": "Valley A", "distance_to_tx_m": "1000", "antenna_port_dbm": "-10",
                                      "los_nlos": "LOS", "run_dir": str(run)}])
    out, res = onair_report.build([run], c, cal, tmp_path / "rep", predict_on=False)
    r = res["sounder"][run.name]
    a = r["absolute"]
    assert r["site"] == "Valley A" and a is not None
    assert a["fspl_db"] == pytest.approx(75.7, abs=0.2)           # free space at 1 km, 144.88 MHz (docs/onair-evaluation.md)
    assert a["excess_db"] == pytest.approx(a["path_loss_db"] - a["fspl_db"])
    md = (out / "report.md").read_text()
    assert "Valley A" in md and "Excess loss" in md and "on-air" in md
    # card present but calibration missing: omitted with a note
    out2, res2 = onair_report.build([run], c, None, tmp_path / "rep2", predict_on=False)
    assert res2["sounder"][run.name]["absolute"] is None


def test_report_from_recording_input(sounder_run, tmp_path):
    rec, _ = sounder_run
    out, res = onair_report.build([rec], None, None, tmp_path / "rep", predict_on=False)
    assert (out / "analysis" / rec.stem / "frames.csv").exists() and len(res["sounder"]) == 1


def test_report_speed_bins_when_gps_columns_present(sounder_run, tmp_path):
    rec, run = sounder_run
    d = tmp_path / "gps_run"
    shutil.copytree(run, d)
    rows = list(csv.DictReader(open(d / "frames.csv")))
    for i, r in enumerate(rows):
        r["speed_mps"] = "0.0" if i < 100 else "12.0"
        r["speed_bin"] = "0-2 km/h" if i < 100 else "40-50 km/h"
    with open(d / "frames.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    out, res = onair_report.build([d], None, None, tmp_path / "rep", predict_on=False)
    bins = res["sounder"][d.name]["speed_bins"]
    assert {b["bin"] for b in bins} == {"0-2 km/h", "40-50 km/h"} and "Speed (GPS columns present)" in (out / "report.md").read_text()
    assert res["sounder"][d.name]["speed"]["max_mps"] == 12.0


def test_report_v1_run_with_prediction(tmp_path):
    modes = [("QPSK 1/2", 28300)] * 3 + [("16-QAM 1/2", 14150)] * 3
    bursts = [F.build_burst(F.Header(source="OE3TEC", seq=i), F.test_payload(i, 150), m, r) for i, (m, r) in enumerate(modes)]
    y, _ = synth_v1.recording(bursts, 14.0, fs_out=250e3)
    rec = tmp_path / "v1.cf32"
    y.astype(np.complex64).tofile(rec)
    write_meta(rec, **{"core:sample_rate": 250e3, "sounder:nominal_offset_hz": 0.0})
    run = tmp_path / "v1run"
    rx_v1.main([str(rec), "--out", str(run)])
    out, res = onair_report.build([run], None, None, tmp_path / "rep")
    md = (out / "report.md").read_text()
    modes_out = res["v1"]["v1run"]["modes"]
    assert {m["mode"] for m in modes_out} == {"QPSK 1/2", "16-QAM 1/2"}
    assert all(m["per"] == 0.0 and m["predicted_per"] is not None and m["predicted_per"] < 0.05 for m in modes_out)
    assert "PER predicted" in md and "Frame v1 runs" in md


def test_report_committed_loopback_result(tmp_path):
    c = card(tmp_path / "card.csv", [{"run_id": "b1", "site_name": "Bench loopback", "los_nlos": "bench", "run_dir": str(LOOPBACK.relative_to(REPO))}])
    out, res = onair_report.build([LOOPBACK], c, None, tmp_path / "rep")
    r = res["sounder"][LOOPBACK.name]
    assert r["bench"] and r["site"] == "Bench loopback" and r["frames"] == 500
    assert r["k_capped"] and r["doppler_floor"]                  # static loopback: K capped, no physical Doppler
    assert r["prediction"] is not None and r["prediction"]["goodput"]["2048"]["genie"]["kbps"] > 10
    md = (out / "report.md").read_text()
    assert "no on-air sounder runs" in md and "bench (no on-air)" in md
    assert r["gaps"]["missing"] == 0

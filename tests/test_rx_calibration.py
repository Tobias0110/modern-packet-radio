# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Receiver level calibration (analysis/rx_calibration.py) against the software fakes: no hardware is touched."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

from analysis import onair_report, record, rx_calibration as RC
from sounder import common as C

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_onair_report import card, sounder_run  # noqa: E402,F401  (fixture)
from test_record import fake  # noqa: E402,F401  (fixture: fake SoapySDR RX)

K = 16.0       # fake receiver: signal dBFS = P_in + sum(gains) + K
ATTEN = 48.6   # fake chain loss


def fake_hw(**kw):
    return RC.FakeHardware(RC.FakeWorld(atten_db=kw.pop("atten_db", ATTEN), k_db=K, **kw))


def run_main(argv, hw):
    return RC.main(argv, hw=hw)


@pytest.fixture(scope="module")
def bench(tmp_path_factory):
    d = tmp_path_factory.mktemp("rxcal")
    hw = fake_hw()
    chain = run_main(["chain", "--conducted", "--fake", "--out", str(d / "chain")], hw)
    assert hw.w.log == [("select", "fsu"), ("select", "term")]
    hw2 = fake_hw()
    cal = run_main(["receiver", "--conducted", "--fake", "--chain", str(d / "chain" / "chain.json"), "--out", str(d / "rx"),
                    "--lna", "0,8", "--vga", "0,16", "--amp-settings", "8:26", "--tx-gains", "30:54:8", "--seconds", "1"], hw2)
    return d, chain, cal, hw, hw2


def test_setting_key():
    assert RC.setting_key({"VGA": 20.0, "LNA": 16.0, "AMP": 0.0}) == "AMP=0,LNA=16,VGA=20"
    assert RC.setting_key({"AMP": 14.0, "LNA": 16, "VGA": 20.04}) == "AMP=14,LNA=16,VGA=20"
    assert RC.setting_key("VGA=20, LNA=16") == "LNA=16,VGA=20"
    assert RC.setting_key({"TUNER": 29.7}) == "TUNER=29.7"
    assert RC.setting_key({"TUNER": 29.700000001}) == "TUNER=29.7"
    assert RC.setting_key({"LNA": 0.0, "VGA": -0.0}) == "LNA=0,VGA=0"


def test_setting_key_matches_record_metadata(fake, tmp_path, monkeypatch):
    # the key of a recording's metadata (as written by record.py) finds the calibrated setting and gets into sounder:calibration
    cal_file = tmp_path / "rx_calibration.json"
    cal_file.write_text(json.dumps({"device": "rtlsdr", "freq_hz": 144.925e6, "rate_hz": 250e3, "measured": "2026-10-18T00:00:00Z",
                                    "settings": {"TUNER=20.7": {"offset_db": -71.5, "dbm_per_dbfs": -60.0}, "TUNER=9.9": {"offset_db": None}}}))
    monkeypatch.setattr(RC, "CAL_FILE", cal_file)
    monkeypatch.setattr(RC, "calibration_path", lambda device: cal_file)
    base = tmp_path / "rec"
    record.main(["--duration", "0.4", "--out", str(base), "--gain", "20.7"])
    meta = json.loads(base.with_suffix(".sigmf-meta").read_text())
    g = meta["global"]
    assert RC.key_from_meta(meta) == "TUNER=20.7"
    assert g["sounder:calibration"] == {"file": "rx_calibration.json", "measured": "2026-10-18T00:00:00Z", "key": "TUNER=20.7",
                                        "offset_db": -71.5, "dbm_per_dbfs": -60.0}
    record.main(["--duration", "0.4", "--out", str(base), "--gain", "9.9"])  # fake device accepts any value
    g = json.loads(base.with_suffix(".sigmf-meta").read_text())["global"]
    assert g["sounder:calibration"]["note"] == "this gain setting is not calibrated" and "offset_db" not in g["sounder:calibration"]
    cal_file.unlink()
    record.main(["--duration", "0.4", "--out", str(base), "--gain", "20.7"])
    assert "sounder:calibration" not in json.loads(base.with_suffix(".sigmf-meta").read_text())["global"]


def test_fit_recovers_offset_and_excludes_clipping_and_noise():
    # true model: band dBFS = P + 30, power_db = band - 5, noise -70 dBFS, clipping from P = -45
    noise = -70.0
    pts = []
    for p in np.arange(-110, -40, 5.0):
        band = 10 * np.log10(10 ** ((p + 30) / 10) + 10 ** (noise / 10))
        clip = 1e-2 if p >= -45 else 0.0
        pts.append({"tx_gain": 0, "p_in_dbm": float(p), "band_dbfs": band, "power_db": band - 5 if p + 30 > noise + 10 else None, "clip": clip})
    s = RC.fit_setting(pts, noise)
    assert s["dbm_per_dbfs"] == pytest.approx(-30.0, abs=0.01)
    assert s["offset_db"] == pytest.approx(-25.0, abs=0.05)  # power_db = band - 5 (noise-corrected band: tiny bias)
    assert s["residual_db"] < 0.05 and s["slope"] == pytest.approx(1.0, abs=0.01)
    assert s["clip_input_dbm"] == -45.0
    assert s["points"] == len([p for p in pts if p["clip"] == 0 and p["p_in_dbm"] + 30 >= noise + RC.POWER_MARGIN_DB])
    assert s["noise_dbm_34k"] == pytest.approx(-100.0, abs=0.01)
    assert s["linear_range_db"] == pytest.approx(-50.0 + 100.0, abs=0.01)
    # a compressed top point (clip) and a point 3 dB above the noise do not move the fit
    assert min(p["p_in_dbm"] for p in pts if p["clip"] == 0 and p["power_db"] is not None) > -100.0
    # all points within 10 dB of the noise: no fit
    s0 = RC.fit_setting([p for p in pts if p["p_in_dbm"] < -100], noise)
    assert s0["valid"] is False and s0["offset_db"] is None


def test_chain_step(bench):
    d, chain, _, hw, _ = bench
    assert chain["attenuation_db"]["loss_mean_db"] == pytest.approx(ATTEN, abs=0.3)
    assert chain["repeatability_db"] < 0.2
    assert len(chain["rows"]) == 14 and chain["rows"][0]["tx_gain"] == 30 and chain["rows"][-1]["tx_gain"] == 56
    assert all(r["above_noise_db"] > 15 for r in chain["rows"])
    assert (d / "chain" / "chain.csv").exists() and json.loads((d / "chain" / "chain.json").read_text())["schema"] == "rx_cal_chain/1"
    assert not hw.w.moved_while_tx and hw.w.max_gain_seen <= RC.MAX_TX_GAIN and hw.w.path == "term"


def test_receiver_step(bench):
    d, _, cal, _, hw = bench
    s = cal["settings"]
    g24, g16, gamp, g0 = (s["AMP=0,LNA=8,VGA=16"], s["AMP=0,LNA=0,VGA=16"], s["AMP=14,LNA=8,VGA=26"], s["AMP=0,LNA=0,VGA=0"])
    assert list(s) == ["AMP=0,LNA=0,VGA=0", "AMP=0,LNA=0,VGA=16", "AMP=0,LNA=8,VGA=0", "AMP=0,LNA=8,VGA=16", "AMP=14,LNA=8,VGA=26"]
    assert g24["dbm_per_dbfs"] == pytest.approx(-(24 + K), abs=0.3)      # fit recovers the fake's offset
    assert g16["dbm_per_dbfs"] == pytest.approx(-(16 + K), abs=0.3)
    assert g16["offset_db"] - g24["offset_db"] == pytest.approx(8.0, abs=0.4)  # power_db follows the same gain law
    assert g24["residual_db"] < 0.3 and g24["slope"] == pytest.approx(1.0, abs=0.05) and g24["points"] >= 3 and g16["points"] >= 2
    # no linear range at gain 0: the signal is below the quantisation floor
    assert g0["valid"] is False and g0["offset_db"] is None
    # clipping: the points from the onset up are excluded and listed as the clipping onset, the rest still gives the same law
    assert gamp["clip_input_dbm"] is not None and gamp["points"] <= g24["points"] and gamp["clip_input_dbm"] > -70
    if gamp["valid"]:
        assert gamp["offset_db"] - g24["offset_db"] == pytest.approx(-24.0, abs=0.7)
    assert gamp["dbm_per_dbfs"] == pytest.approx(-(48 + K), abs=0.4)
    assert g16["noise_dbm_34k"] > g24["noise_dbm_34k"] + 5                   # the quantisation floor refers to a lower power at high gain
    assert cal["offset_db"] == s[cal["reference_setting"]]["offset_db"] and cal["device"] == "hackrf" and cal["serial"] == "FAKE0001"
    assert cal["uncertainty_components"]["fsu_level"]["status"] == "not verified"
    assert cal["uncertainty_db"] is not None and cal["uncertainty_db"] < 1.0
    assert json.loads((d / "rx" / "rx_calibration.json").read_text())["settings"].keys() == s.keys()
    assert hw.w.log == [("select", "fsu"), ("select", "term")] and not hw.w.moved_while_tx and hw.w.max_gain_seen <= 56


def test_refusals(tmp_path):
    with pytest.raises(SystemExit, match="conducted"):
        RC.main(["chain", "--fake"])
    with pytest.raises(SystemExit, match="above the limit"):
        RC.main(["chain", "--conducted", "--fake", "--tx-gains", "30:60:2", "--out", str(tmp_path / "x")])
    with pytest.raises(SystemExit, match="below 20 dB"):
        RC.main(["chain", "--conducted", "--fake", "--fsu-att", "10", "--out", str(tmp_path / "x")])
    with pytest.raises(SystemExit, match="conducted"):
        RC.main(["receiver", "--fake", "--chain", str(tmp_path / "none.json")])


def test_receiver_refuses_hot_chain(bench, tmp_path):
    d = bench[0]
    chain = json.loads((d / "chain" / "chain.json").read_text())
    for r in chain["rows"]:
        r["p_in_dbm"] += 40
    (tmp_path / "hot.json").write_text(json.dumps(chain))
    hw = fake_hw()
    with pytest.raises(SystemExit, match="above the limit"):
        run_main(["receiver", "--conducted", "--fake", "--chain", str(tmp_path / "hot.json"), "--out", str(tmp_path / "o")], hw)
    assert hw.w.log == []  # nothing was touched
    # below the chain range the operating-point table is used down to TABLE_MIN_GAIN (4); gains 0 and 2 stay refused
    with pytest.raises(SystemExit, match="outside the measured chain range"):
        run_main(["receiver", "--conducted", "--fake", "--chain", str(d / "chain" / "chain.json"), "--tx-gains", "0:2:2",
                  "--out", str(tmp_path / "o")], hw)


def test_missing_attenuators_abort_and_switch_returns_to_term(tmp_path):
    hw = fake_hw(atten_db=5.0)
    with pytest.raises(RuntimeError, match="attenuators are not in the chain"):
        run_main(["chain", "--conducted", "--fake", "--out", str(tmp_path / "c")], hw)
    assert hw.w.log[-1] == ("select", "term") and hw.w.path == "term" and not hw.w.running
    assert hw.w.max_gain_seen == 30  # stopped at the first reading


def test_switch_term_after_tx_failure(tmp_path, monkeypatch):
    hw = fake_hw()

    def boom(self, *a, **k):
        raise RuntimeError("writeStream failed")
    monkeypatch.setattr(RC.FakeLime, "transmit", boom)
    with pytest.raises(RuntimeError, match="TX thread"):
        run_main(["chain", "--conducted", "--fake", "--out", str(tmp_path / "c")], hw)
    assert hw.w.log == [("select", "fsu"), ("select", "term")]


def test_onair_report_uses_per_setting_offset(sounder_run, tmp_path):
    rec, run = sounder_run
    meta = json.loads(rec.with_suffix(".sigmf-meta").read_text())
    meta["global"]["sounder:gain_elements"] = {"AMP": 0.0, "LNA": 16.0, "VGA": 20.0}
    rec.with_suffix(".sigmf-meta").write_text(json.dumps(meta))
    cal = tmp_path / "cal.json"
    cal.write_text(json.dumps({"offset_db": -50.0, "uncertainty_db": 9.0, "settings": {
        "AMP=0,LNA=16,VGA=20": {"offset_db": -90.0, "uncertainty_db": 1.2},
        "AMP=0,LNA=8,VGA=20": {"offset_db": -70.0}, "AMP=0,LNA=0,VGA=0": {"offset_db": None}}}))
    c = card(tmp_path / "card.csv", [{"run_id": "r1", "site_name": "Valley A", "distance_to_tx_m": "1000", "antenna_port_dbm": "-10",
                                      "los_nlos": "LOS", "run_dir": str(run)}])
    _, res = onair_report.build([run], c, cal, tmp_path / "rep", predict_on=False)
    a = res["sounder"][run.name]["absolute"]
    assert a is not None and a["uncertainty_db"] == 1.2
    prx_90 = a["p_rx_dbm"]
    # the same run with another setting in the metadata gives another power, offset 20 dB higher
    meta["global"]["sounder:gain_elements"] = {"AMP": 0.0, "LNA": 8.0, "VGA": 20.0}
    rec.with_suffix(".sigmf-meta").write_text(json.dumps(meta))
    _, res = onair_report.build([run], c, cal, tmp_path / "rep2", predict_on=False)
    assert res["sounder"][run.name]["absolute"]["p_rx_dbm"] == pytest.approx(prx_90 + 20.0)
    # a setting that is not calibrated: no absolute power (the top-level offset belongs to another setting)
    meta["global"]["sounder:gain_elements"] = {"AMP": 0.0, "LNA": 0.0, "VGA": 0.0}
    rec.with_suffix(".sigmf-meta").write_text(json.dumps(meta))
    _, res = onair_report.build([run], c, cal, tmp_path / "rep3", predict_on=False)
    assert res["sounder"][run.name]["absolute"] is None
    # no gain information at all: no offset (the reference setting may not be the one used)
    assert onair_report.calibration_offset(json.loads(cal.read_text()), None) == (None, None)
    assert onair_report.calibration_offset(json.loads(cal.read_text()), "LNA=8, VGA=20, AMP=0")[0] == -70.0

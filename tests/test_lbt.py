# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Listen-before-talk with sensitivity check and manual listen (sounder.lbt, sounder.tx). Fakes only: fake listening
device, calibration files in tmp_path, fake clock, fake radio and relay board. Nothing is transmitted."""
import json

import pytest

from analysis import listen
from sounder import lbt, tx
from test_onair import CLEAR, env, switch_writes  # noqa: F401  (fixture)

REAL_RUN_LBT = tx.run_lbt
FREQ = 144.925e6


def cal_file(path, device, key, noise, freq=FREQ):
    path.write_text(json.dumps({"schema": "rx_calibration/1", "device": device, "freq_hz": freq,
                                "measured": "2026-10-18T19:28:02Z",
                                "settings": {key: {"noise_dbm_34k": noise}, "UNCAL=1.0": {"noise_dbm_34k": None}}}))
    return path


@pytest.fixture
def real_lbt(env, monkeypatch):  # noqa: F811
    """The real tx.run_lbt with a fake listening device that reports the given gain elements."""
    monkeypatch.setattr(tx, "run_lbt", REAL_RUN_LBT)
    env.listened = []
    env.elements = {"TUNER": 28.0}

    def fake_listen(seconds, freq, gain, device, gain_check=None, **kw):
        env.ev.append("listen")
        if gain_check:
            gain_check(env.elements)
        env.listened.append((device, gain))
        return CLEAR | {"device": device, "gain_elements": env.elements}
    monkeypatch.setattr(listen, "listen_channel", fake_listen)
    return env


def last_log(env):
    return json.loads(env.log.read_text().splitlines()[-1])


def test_margin_is_the_occupancy_threshold():
    assert lbt.DETECTION_MARGIN_DB == listen.LBT_MAX_OVER_FLOOR_DB == 10.0


def test_threshold_formula_and_limit(tmp_path):
    hk = cal_file(tmp_path / "hackrf.json", "hackrf", "AMP=0,LNA=16,VGA=20", -102.0)
    rtl = cal_file(tmp_path / "rtl.json", "rtlsdr", "TUNER=28", -123.0)
    with pytest.raises(lbt.SensitivityRefused, match="too insensitive") as e:
        lbt.sensitivity("hackrf", {"LNA": 16, "VGA": 20, "AMP": 0}, FREQ, cal_path=hk)
    assert e.value.info["threshold_dbm"] == pytest.approx(-92.0)
    info = lbt.sensitivity("rtlsdr", {"TUNER": 28.0}, FREQ, cal_path=rtl)
    assert info["threshold_dbm"] == pytest.approx(-113.0) and info["noise_dbm_34k"] == -123.0
    assert info["setting_key"] == "TUNER=28"
    assert info["calibration_file"] == "rtl.json" and info["calibration_measured"] == "2026-10-18T19:28:02Z"
    # configurable limit: -113 dBm is not good enough for a -120 limit, the HackRF passes a -90 limit
    with pytest.raises(lbt.SensitivityRefused):
        lbt.sensitivity("rtlsdr", {"TUNER": 28.0}, FREQ, limit_dbm=-120.0, cal_path=rtl)
    assert lbt.sensitivity("hackrf", {"LNA": 16, "VGA": 20, "AMP": 0}, FREQ, limit_dbm=-90.0, cal_path=hk)["threshold_dbm"] == -92.0


def test_uncalibrated_refused_unless_override(tmp_path):
    rtl = cal_file(tmp_path / "rtl.json", "rtlsdr", "TUNER=28", -123.0)
    for cp, el, what in ((rtl, {"TUNER": 38.6}, "not calibrated"), (rtl, {"UNCAL": 1.0}, "not calibrated"),
                         (tmp_path / "none.json", {"TUNER": 28.0}, "no calibration file"),
                         (cal_file(tmp_path / "far.json", "rtlsdr", "TUNER=28", -123.0, freq=433e6), {"TUNER": 28.0}, "MHz")):
        with pytest.raises(lbt.SensitivityRefused, match=what) as e:
            lbt.sensitivity("rtlsdr", el, FREQ, cal_path=cp)
        assert cp.name in str(e.value)
        info = lbt.sensitivity("rtlsdr", el, FREQ, allow_uncalibrated=True, cal_path=cp)
        assert info["threshold_dbm"] is None and info["uncalibrated_override"] and what in info["reason"]


def test_tx_refuses_hackrf_like_before_anything_moves(real_lbt, tmp_path):
    cal = cal_file(tmp_path / "h.json", "hackrf", "TUNER=28", -102.0)
    with pytest.raises(SystemExit, match="too insensitive"):
        tx.main(real_lbt.args + ["--lbt-device", "hackrf", "--lbt-calibration", str(cal)])
    assert real_lbt.ev == ["listen"] and not real_lbt.board.writes and not real_lbt.listened
    r = last_log(real_lbt)
    assert r["status"].startswith("refused: listening device hackrf") and r["lbt"]["clear"] is False
    assert r["lbt"]["threshold_dbm"] == pytest.approx(-92.0) and r["lbt"]["limit_dbm"] == -105.0
    assert r["lbt"]["device"] == "hackrf" and r["lbt"]["calibration_file"] == "h.json"
    assert r["lbt"]["calibration_measured"] and r["lbt"]["setting_key"].startswith("TUNER=28")


def test_tx_accepts_rtl_like_and_logs(real_lbt, tmp_path):
    cal = cal_file(tmp_path / "r.json", "rtlsdr", "TUNER=28", -123.0)
    tx.main(real_lbt.args + ["--lbt-calibration", str(cal)])
    assert "transmit" in real_lbt.ev and real_lbt.ev[0] == "listen"
    r = last_log(real_lbt)
    assert r["status"] == "ok" and r["lbt"]["threshold_dbm"] == pytest.approx(-113.0)
    assert r["lbt"]["noise_dbm_34k"] == -123.0 and r["lbt"]["margin_db"] == 10.0 and r["lbt"]["clear"]
    assert r["lbt"]["calibration_file"] == "r.json" and r["lbt"]["device"] == "rtlsdr"


def test_tx_limit_is_configurable(real_lbt, tmp_path):
    cal = cal_file(tmp_path / "r.json", "rtlsdr", "TUNER=28", -123.0)
    with pytest.raises(SystemExit, match="too insensitive"):
        tx.main(real_lbt.args + ["--lbt-calibration", str(cal), "--lbt-max-threshold-dbm", "-120"])
    assert last_log(real_lbt)["lbt"]["limit_dbm"] == -120.0 and "transmit" not in real_lbt.ev


def test_tx_refuses_uncalibrated_setting_override_logged(real_lbt, tmp_path):
    cal = cal_file(tmp_path / "r.json", "rtlsdr", "TUNER=8.7", -123.0)
    with pytest.raises(SystemExit, match="not calibrated"):
        tx.main(real_lbt.args + ["--lbt-calibration", str(cal)])
    assert "transmit" not in real_lbt.ev and not real_lbt.board.writes
    assert last_log(real_lbt)["status"].startswith("refused: listen-before-talk sensitivity unknown")
    tx.main(real_lbt.args + ["--lbt-calibration", str(cal), "--lbt-allow-uncalibrated"])
    r = last_log(real_lbt)
    assert r["status"] == "ok" and r["lbt"]["uncalibrated_override"] is True and r["lbt"]["threshold_dbm"] is None


class Clock:
    def __init__(self):
        self.t, self.slept = 1000.0, 0.0

    def monotonic(self):
        return self.t

    def sleep(self, s):
        self.t += s
        self.slept += s


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(lbt, "monotonic", c.monotonic)
    monkeypatch.setattr(lbt, "sleep", c.sleep)
    monkeypatch.setattr(lbt, "say", lambda *a, **k: None)
    return c


def test_manual_logs_text_and_waits_60s(real_lbt, clock):
    tx.main(real_lbt.args + ["--lbt-device", "manual", "--lbt-manual-confirmed", "listened 62 s on 144.925, nothing heard"])
    assert clock.slept >= 60.0 and "listen" not in real_lbt.ev  # no receiver involved, no sensitivity check
    r = last_log(real_lbt)
    assert r["status"] == "ok" and r["lbt"]["manual"] and r["lbt"]["device"] == "manual"
    assert r["lbt"]["manual_text"] == "listened 62 s on 144.925, nothing heard"
    assert r["lbt"]["manual_confirmed_utc"] and r["lbt"]["manual_wait_s"] == 60.0
    assert r["lbt"]["sensitivity_check"] == "skipped (manual)" and r["lbt"]["waited_s"] >= 60.0
    assert real_lbt.ev.index("transmit") > 0


def test_manual_wait_not_below_60_and_text_required(real_lbt, clock):
    with pytest.raises(SystemExit, match="at least 60"):
        tx.main(real_lbt.args + ["--lbt-device", "manual", "--lbt-manual-confirmed", "quiet", "--lbt-manual-wait", "30"])
    with pytest.raises(SystemExit, match="lbt-manual-confirmed"):  # --yes and no text
        tx.main(real_lbt.args + ["--lbt-device", "manual"])
    with pytest.raises(SystemExit, match="only goes with"):
        tx.main(real_lbt.args + ["--lbt-manual-confirmed", "quiet"])
    assert real_lbt.ev == [] and not real_lbt.board.writes and clock.slept == 0
    tx.main(real_lbt.args + ["--lbt-device", "manual", "--lbt-manual-confirmed", "quiet", "--lbt-manual-wait", "90"])
    assert clock.slept >= 90.0 and last_log(real_lbt)["lbt"]["manual_wait_s"] == 90.0


def test_manual_prompts_for_text_without_yes(real_lbt, clock, monkeypatch):
    answers = iter(["OE3TEC", "channel quiet for 70 s"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    tx.main([x for x in real_lbt.args if x != "--yes"] + ["--lbt-device", "manual"])
    assert last_log(real_lbt)["lbt"]["manual_text"] == "channel quiet for 70 s" and clock.slept >= 60.0


def test_manual_abort_during_wait_keeps_everything_closed(real_lbt, clock, monkeypatch):
    def interrupt(s):
        clock.t += s
        if clock.t > 1020:
            raise KeyboardInterrupt
    monkeypatch.setattr(lbt, "sleep", interrupt)
    with pytest.raises(SystemExit, match="aborted by the operator"):
        tx.main(real_lbt.args + ["--lbt-device", "manual", "--lbt-manual-confirmed", "quiet on the channel"])
    assert real_lbt.ev == [] and not real_lbt.board.writes
    assert last_log(real_lbt)["status"] == "aborted"

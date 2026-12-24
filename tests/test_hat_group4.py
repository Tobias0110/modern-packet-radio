# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0087 item D (HAT group 4): the limit and step logic of bench/hat_group4.py, the TX stream generator g4_tone.py, and text checks of
tools/raspi-board/hat0084/group4.sh (the TX bits only inside _burst, the trap before the dispatch, hat_pa safe in setup and end). No hardware."""
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parent.parent
HAT = REPO / "tools" / "raspi-board" / "hat0084"
sys.path.insert(0, str(HAT))
sys.path.insert(0, str(REPO / "tools"))
import g3_analyse as G  # noqa: E402
import g4_tone as T  # noqa: E402
import i2s_file as F  # noqa: E402
from bench import hat_group4 as H  # noqa: E402

SH = (HAT / "group4.sh").read_text()


# ---- limits and steps -------------------------------------------------------------------------------------------------------------------------
def test_constants_as_specified():
    assert (H.J2_BOUND_DBM, H.IDLE_LIMIT_DBM, H.TX_LIMIT_DBM, H.STEP_DB) == (25.0, -30.0, 10.0, 3.0)
    assert H.TX_LIMIT_DBM == H.EST_FULLSCALE_DBM + 18.0 and H.TX_LIMIT_DBM == H.J2_BOUND_DBM - 15.0
    # with 20 dB pads and 20 dB FSU attenuation the mixer sees at most -30 dBm at the limit
    assert H.TX_LIMIT_DBM - 20 - 20 == -30.0


def test_idle_and_tx_level_limits():
    assert H.idle_reason(-30.0) is None and H.idle_reason(-29.9)
    assert H.level_reason(10.0) is None and H.level_reason(10.1)
    assert H.overload_reason(0) is None and H.overload_reason(1)
    assert H.temp_reason(74999) is None and H.temp_reason(75000) and H.temp_reason(None) is None


def test_tx_levels_steps_of_3_db():
    lv = H.tx_levels(-30.0)
    assert lv[0] == -30.0 and lv[-1] == 0.0 and len(lv) == 11
    assert all(abs(b - a - 3.0) < 1e-9 for a, b in zip(lv, lv[1:]))
    odd = H.tx_levels(-29.0)
    assert odd[-1] == 0.0 and max(b - a for a, b in zip(odd, odd[1:])) <= 3.0 + 1e-9
    with pytest.raises(ValueError):
        H.tx_levels(1.0)
    assert H.predicted_dbm(0.0) <= H.TX_LIMIT_DBM


def test_jump_rule():
    # prev reading clearly above its floor: a 3 dB step may rise by 5 dB at most
    assert H.jump_reason(-40.0, -90.0, -37.0) is None
    assert H.jump_reason(-40.0, -90.0, -35.0) is None
    assert H.jump_reason(-40.0, -90.0, -34.9)
    assert H.jump_reason(None, 0, -10.0) is None                       # no previous reading
    assert H.jump_reason(-85.0, -90.0, -30.0) is None                  # the previous one was in the noise: not judged
    assert H.next_step_reason(5.0) is None and H.next_step_reason(5.1)
    assert H.next_step_reason(None) is None


def test_tone_position_rule():
    assert H.tone_reason(10e3, -40.0, -90.0) is None
    assert H.tone_reason(11.4e3, -40.0, -90.0) is None
    assert "-10 kHz" in H.tone_reason(-10e3, -40.0, -90.0)
    assert H.tone_reason(12e3, -40.0, -90.0)
    assert H.tone_reason(-10e3, -75.0, -90.0) is None                  # within 20 dB of the floor: not judged


def fake_trace(tone_off=10e3, tone=-40.0, image=-70.0, lo=-80.0, floor=-100.0):
    fr = np.linspace(430e6 - 20e3, 430e6 + 20e3, 801)
    y = np.full(fr.shape, floor)
    for off, lvl in ((tone_off, tone), (-tone_off, image), (0.0, lo)):
        y[np.argmin(np.abs(fr - (430e6 + off)))] = lvl
    return fr, y


def test_read_tx_trace():
    r = H.read_tx_trace(*fake_trace())
    assert r["tone_dbm"] == -40.0 and abs(r["tone_off_hz"] - 10e3) < 100 and r["image_dbm"] == -70.0 and r["lo_dbm"] == -80.0
    assert r["floor_dbm"] == -100.0 and r["max_dbm"] == -40.0
    m = H.read_tx_trace(*fake_trace(tone_off=-10e3, image=-70.0))     # mirrored: the tone shows at -10 kHz
    assert m["tone_off_hz"] < 0 and H.tone_reason(m["tone_off_hz"], m["tone_dbm"], m["floor_dbm"])


def test_fit_relation():
    rows = [{"dbfs": d, "tone_dbm": -8.0 + d, "floor_dbm": -100.0} for d in (-30, -27, -24, -21)]
    f = H.fit_relation(rows)
    assert f["slope"] == pytest.approx(1.0) and f["dbm_at_0dbfs"] == pytest.approx(-8.0) and f["n"] == 4
    assert H.fit_relation(rows[:2])["slope"] is None


# ---- refusals ---------------------------------------------------------------------------------------------------------------------------------
def test_att_and_pads_refusals():
    H.check_att(20.0)
    H.check_att(30.0)
    with pytest.raises(SystemExit):
        H.check_att(19.9)
    with pytest.raises(SystemExit):
        H.main(["tx", "--cabling", "j2-pads-fsu", "--pads-db", "20", "--pads-watt", "1", "--att", "10"])
    with pytest.raises(SystemExit):
        H.main(["tx", "--cabling", "j2-pads-fsu", "--pads-db", "20", "--pads-watt", "0.5"])
    with pytest.raises(SystemExit):
        H.main(["idle", "--cabling", "j2-pads-fsu", "--pads-watt", "1"])        # --pads-db is required
    with pytest.raises(SystemExit):
        H.main(["idle", "--cabling", "j2-pads-j1", "--pads-db", "20", "--pads-watt", "1"])
    with pytest.raises(SystemExit):
        H.check_pads(10.0, 1.0)
    H.check_pads(20.0, 1.0)


def tx_json(dbfs=-12.0, dbm=-20.0):
    return {"rows": [{"dbfs": dbfs, "tone_dbm": dbm - 1.0}, {"dbfs": dbfs, "tone_dbm": dbm}, {"dbfs": -30.0, "tone_dbm": -38.0}]}


def test_j1_computation_and_refusals():
    tx = tx_json()
    assert H.tx_j2_level(tx, -12.0) == -20.0                            # the maximum of the readings at that level
    assert H.j1_level(tx, -12.0, 80.0) == -100.0
    with pytest.raises(SystemExit):
        H.tx_j2_level(tx, -9.0)                                         # not measured
    H.check_loop(-100.0, 80.0, None)
    H.check_loop(-33.0, 80.0, None)
    with pytest.raises(SystemExit):
        H.check_loop(-32.9, 90.0, None)                                 # above -30 dBm - 3 dB
    with pytest.raises(SystemExit):
        H.check_loop(-100.0, 60.0, None)                                # the first run needs >= 80 dB
    with pytest.raises(SystemExit):
        H.check_loop(-100.0, 60.0, {"runs": []})
    H.check_loop(-100.0, 60.0, {"runs": [{"pads_db": 80.0}]})           # lower pads after a loop reading


def test_group3_gain_from_the_calibration(tmp_path):
    p = tmp_path / "board.json"
    p.write_text(json.dumps({"x1_response": [{"freq_hz": 430000000, "gain_db": 37.4}, {"freq_hz": 437700000, "gain_db": 18.0}]}))
    assert H.group3_gain_db(p) == 37.4
    assert 30 < H.group3_gain_db() < 45                                  # the committed group 3 result


def test_rfloop_and_supply_helpers():
    assert H.rfloop_pass(-79.0, -80.0) and H.rfloop_pass(-77.0, -80.0) and not H.rfloop_pass(-76.9, -80.0)
    s = H.supply_seconds(H.IDLE_PLAN)
    assert 60 < s <= H.SUPPLY_MAX_S
    with pytest.raises(SystemExit):
        H.supply_seconds([("x", 430e6, 2e6, 10.0)])
    assert H.burst_seconds(H.sweep_time_est(40e3, 300.0) + 2.0) <= 10
    with pytest.raises(SystemExit):
        H.burst_seconds(7.5)


def test_parse_line_markers():
    assert H.parse_line("#tx on 1765000000.5\r") == ("tx_on", "1765000000.5")
    assert H.parse_line("#play started") == ("play", None)
    assert H.parse_line("#tx off 1.0")[0] == "tx_off"
    assert H.parse_line("#temp_end 51234 throttled 0x0") == ("temp_end", 51234)
    assert H.parse_line(json.dumps({"t": 1.0, "event": "state", "state": "tx_on"}))[0] == "pa_tx_on"
    assert H.parse_line(json.dumps({"t": 1.0, "event": "state", "state": "rx_held"})) is None
    assert H.parse_line('#tone loop -12 {"phase": 1}') == ("tone", {"phase": 1})
    assert H.parse_line("something else") is None


# ---- the TX stream generator ------------------------------------------------------------------------------------------------------------------
def spectrum_peak(path):
    x, h = G.read_i2s(path)
    return G.tone_metrics(x, h["rate"]), h


def test_tone_file_frequency_sign_level_format(tmp_path):
    p = tmp_path / "t.i2s"
    n = T.write_tone_file(p, -20.0, 1.0)
    hdr, words = F.read_file(p)
    assert hdr["rate_hz"] == 150000 and hdr["order"] == "iq" and hdr["fmt"] == "s32msb" and hdr["slot_bits"] == 32
    assert len(words) == n == 150000
    m, _ = spectrum_peak(p)
    assert m["phase"] == 1 and abs(m["tone_hz"] - 10e3) < 20                  # +10 kHz: slot 0 = I, slot 1 = Q, exp(+j...)
    assert abs(m["tone_dbfs"] - (-20.0)) < 0.1                                # the peak of the complex exponential
    assert abs(float(np.abs(words[:, 0]).max()) / 2 ** 31 - 0.1) < 1e-3       # I peaks at 10^(-20/20)
    assert words.dtype == np.dtype("<i4")


def test_tone_full_scale_not_clipped_and_refusal(tmp_path):
    z = T.make_tone(0.0, 0.1)
    assert np.abs(z).max() < 1.0
    p = tmp_path / "f.i2s"
    T.write_tone_file(p, 0.0, 0.1)
    _, words = F.read_file(p)
    assert int(np.abs(words.astype(np.int64)).max()) <= 2 ** 31 - 1
    with pytest.raises(ValueError):
        T.make_tone(0.5, 0.1)


def test_zero_file_and_cli(tmp_path):
    p = tmp_path / "z.i2s"
    r = subprocess.run([sys.executable, str(HAT / "g4_tone.py"), "--zeros", "--seconds", "0.5", "--out", str(p)], capture_output=True, text=True)
    assert r.returncode == 0
    _, words = F.read_file(p)
    assert len(words) == 75000 and not words.any()
    for bad in (["--seconds", "11", "--zeros"], ["--seconds", "1"], ["--seconds", "1", "--zeros", "--dbfs", "-3"]):
        assert subprocess.run([sys.executable, str(HAT / "g4_tone.py"), *bad, "--out", str(p)], capture_output=True).returncode != 0


# ---- group4.sh --------------------------------------------------------------------------------------------------------------------------------
def code_lines(text):
    return [l for l in text.splitlines() if not l.lstrip().startswith("#")]


def function_body(name):
    m = re.search(r"^%s\(\) \{[^\n]*\n(.*?)^\}" % re.escape(name), SH, re.M | re.S)
    assert m, name
    return m.group(1)


def test_bash_syntax():
    assert subprocess.run(["bash", "-n", str(HAT / "group4.sh")]).returncode == 0


def test_allow_tx_only_inside_burst():
    body = "\n".join(code_lines(function_body("burst")))
    outside = "\n".join(code_lines(SH.replace(function_body("burst"), "")))
    assert "--allow-tx" in body
    assert "--allow-tx" not in outside
    # the i2s_play of the board is started with --transmit only in the burst
    assert "--transmit" in body and "--transmit" not in outside
    # no write of a set TX bit elsewhere: MODE 0x0F / 0x0f, CK_SEL loopback set
    for pat in (r"MODE 0x0[fF]", r"MODE 15", r"rf_loopback_en 1", r"dig_loopback_en 1"):
        assert not re.search(pat, outside), pat


def test_trap_before_the_dispatch_and_ways():
    code = "\n".join(code_lines(SH))
    disp = code.index('case "$STEP" in\nsetup)')
    for sig in ("trap on_exit EXIT", "trap 'exit 143' TERM", "trap 'exit 130' INT", "trap 'exit 129' HUP"):
        assert sig in code and code.index(sig) < disp, sig
    assert code.index("trap on_exit EXIT") > code.index('. "$HERE/lib.sh"')    # after lib.sh's own EXIT trap
    # the trap function: TX bits off first, then hat_pa safe (not in the _burst child, which hat_pa supervises)
    on_exit = function_body("on_exit")
    assert on_exit.index("chip_tx_off") < on_exit.index("pa safe")
    assert 'if [ "$STEP" != _burst ]; then pa safe' in on_exit
    body = function_body("chip_tx_off"); assert "ctl write MODE 0x01" in body and "m0 & ~0x0c" in body
    # _burst installs its own trap before touching the chip
    b = function_body("burst")
    assert b.index("trap on_exit EXIT") < b.index("ctl --allow-tx")


def test_hat_pa_safe_in_setup_and_end():
    setup = re.search(r"^setup\)\n(.*?)^supply\)", SH, re.M | re.S).group(1)
    end = re.search(r"^end\)\n(.*?)^_burst\)", SH, re.M | re.S).group(1)
    assert "pa safe" in setup and setup.index("pa safe") < setup.index("ctl reset")
    assert "pa safe" in end and "pa_row1" in end and 'FINAL_MODE=0x01' in end
    assert '"row": 1' in function_body("pa_row1")


def test_burst_refuses_without_pinctrl_evidence_and_long_bursts():
    b = function_body("burst")
    assert b.index("burst_evidence") < b.index("ctl --allow-tx")
    ev = function_body("burst_evidence")
    assert "pinctrl get 22,23" in ev and "hat_pa.py" in ev and "return 1" in ev
    assert "want22=hi" in ev and "want22=lo" in ev and r"\| +lo( |$)" in ev
    assert "<= 10" in b                                                       # a burst is at most 10 s
    # the burst is only started through hat_pa run (--tx unless rfloop)
    assert re.search(r'pa --log "\$OUT/pa.log" run "\$\{tx\[@\]\}" -- bash', SH) and "tx=(--tx); [ \"$STEP\" = rfloop ] && tx=()" in SH
    # the TX supply supply step has no TX bits and the temperature is read at both ends of a burst
    assert "#temp_start" in b and "#temp_end" in b and "TEMP_STOP_MC" in b


@pytest.fixture
def no_stray_work_dir():
    """group4.sh creates $WORK/hat0084 (here: the repository root); remove it again if the test made it."""
    d = REPO / "hat0084"
    existed = d.exists()
    yield
    if not existed and d.exists():
        import shutil
        shutil.rmtree(d)


def test_burst_refusal_runs_under_a_fake_environment(tmp_path, no_stray_work_dir):
    """Run the _burst step with a fake pinctrl that shows GPIO22 as an input: it must refuse before any chip access (no board, no hat_pa parent)."""
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "pinctrl").write_text('#!/bin/sh\necho "22: ip pd | lo"\necho "23: ip pd | lo"\n')
    (fake / "pinctrl").chmod(0o755)
    f = tmp_path / "x.i2s"
    T.write_tone_file(f, -30.0, 0.2)
    # the script sources cpp/tools/board_placement.sh, which refuses without isolcpus: use the not-product flag through PLACED=1
    env = {"PATH": f"{fake}:/usr/bin:/bin", "PLACED": "1", "PLACE_NOT_PRODUCT": "1", "PLACE_BOARD": "nanopi", "HOME": str(tmp_path)}
    r = subprocess.run(["bash", str(HAT / "group4.sh"), "_burst", str(f), "3"], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 2 and "REFUSED" in r.stdout
    assert "#tx on" not in r.stdout
    r = subprocess.run(["bash", str(HAT / "group4.sh"), "_burst", str(f), "11"], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 2 and "at most 10 s" in r.stdout


@pytest.mark.parametrize("p22,p23,rfloop,pins_ok", [
    ("22: op -- pd | hi // GPIO22 = output", "23: op -- pd | lo // GPIO23 = output", False, True),    # the real format, TX supply on
    ("22: op -- pd | lo // GPIO22 = output", "23: op -- pd | lo // GPIO23 = output", True, True),     # rfloop: GPIO22 low
    ("22: op -- pd | lo // GPIO22 = output", "23: op -- pd | lo // GPIO23 = output", False, False),   # tx wants GPIO22 high
    ("22: op -- pd | hi // GPIO22 = output", "23: op -- pd | lo // GPIO23 = output", True, False),    # rfloop wants GPIO22 low
    ("22: op -- pd | hi // GPIO22 = output", "23: op -- pd | hi // GPIO23 = output", False, False),   # GPIO23 high: never
    ("22: op -- pd | hi // GPIO22 = output", "23: ip    pd | lo // GPIO23 = input", False, False),   # GPIO23 not driven
    ("22: ip    pd | hi // GPIO22 = input", "23: op -- pd | lo // GPIO23 = output", False, False),   # GPIO22 not ours
])
def test_burst_pin_evidence_formats(tmp_path, no_stray_work_dir, p22, p23, rfloop, pins_ok):
    """The pin check on pinctrl's real output format: when the pins are right the next check (the hat_pa parent) is what refuses here."""
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "pinctrl").write_text(f'#!/bin/sh\necho "{p22}"\necho "{p23}"\n')
    (fake / "pinctrl").chmod(0o755)
    f = tmp_path / "x.i2s"
    T.write_tone_file(f, -30.0, 0.2)
    env = {"PATH": f"{fake}:/usr/bin:/bin", "PLACED": "1", "PLACE_NOT_PRODUCT": "1", "PLACE_BOARD": "nanopi", "HOME": str(tmp_path)}
    args = ["bash", str(HAT / "group4.sh"), "_burst", str(f), "3"] + (["--rfloop"] if rfloop else [])
    r = subprocess.run(args, capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 2 and "#tx on" not in r.stdout
    assert ("not hat_pa.py run" in r.stdout) == pins_ok and ("pinctrl does not show" in r.stdout) == (not pins_ok)


def test_burst_checks_devices_before_any_tx_bit():
    b = function_body("burst")
    assert b.index('"${PLAY_DEVICE:-}"') < b.index("ctl --allow-tx")
    assert "export DEVICE PLAY_DEVICE" in function_body("run_burst")

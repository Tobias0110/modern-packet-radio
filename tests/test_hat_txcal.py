# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0088 part C (SX1255 TX LO / DC calibration): the stream generator txcal_stream.py, the limit model and refusals of tools/sx1255_txcal.py
and bench/hat_txcal.py, the closed-form loopback search on the simulated chip, the FSU search on a simulated FSU, the end state of the product
tool on every way out the fake board can produce, and text checks of tools/raspi-board/hat0088/txcal.sh. No hardware."""
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parent.parent
H88 = REPO / "tools" / "raspi-board" / "hat0088"
for p in (H88, REPO / "tools" / "raspi-board" / "hat0084", REPO / "tools"):
    sys.path.insert(0, str(p))
import g3_analyse as G3  # noqa: E402
import sx1255_ctl as CTL  # noqa: E402
import sx1255_txcal as T  # noqa: E402
import txcal_stream as S  # noqa: E402
from bench import hat_txcal as B  # noqa: E402

SH = (H88 / "txcal.sh").read_text()


# ---- the stream ---------------------------------------------------------------------------------------------------------------------------------
def test_stream_dc_plus_tone(tmp_path):
    x = S.make_stream(0.3, -0.2, 1.0, dbfs=-20.0, tone_hz=10e3)
    assert len(x) == 150000
    assert abs(x.mean() - complex(0.3, -0.2)) < 1e-3
    spec = np.abs(np.fft.fft(x - x.mean()))
    f = np.fft.fftfreq(len(x), 1 / S.RATE)
    assert abs(f[np.argmax(spec)] - 10e3) < 2                      # the tone above the LO (g4_tone's sign)
    assert abs(np.max(np.abs(x - complex(0.3, -0.2))) - 0.1) < 1e-9  # -20 dBFS = 0.1 FS peak
    p = tmp_path / "s.i2s"
    S.write_stream_file(p, x)
    y, h = G3.read_i2s(p)
    assert h["rate"] == 150000 and np.max(np.abs(y - x)) < 1e-8


def test_stream_clip_and_offset_refusals(tmp_path):
    S.check_levels(0.9, -0.9)                                       # 0.9 FS per component is allowed
    S.check_levels(0.88, 0.0, -20.0)                                # 0.88 + 0.1 = 0.98
    with pytest.raises(ValueError):
        S.check_levels(0.89, 0.0, -20.0)                            # 0.99 > 0.98
    with pytest.raises(ValueError):
        S.check_levels(0.0, 0.91)
    with pytest.raises(ValueError):
        S.make_stream(0.0, 0.0, 1.0, dbfs=0.5)
    with pytest.raises(ValueError):
        S.make_stream(0.0, 0.0, 11.0)
    r = subprocess.run([sys.executable, str(H88 / "txcal_stream.py"), "--i-dc", "0.9", "--dbfs", "-20", "--seconds", "1", "--out", str(tmp_path / "x")],
                       capture_output=True, text=True)
    assert r.returncode == 2 and "REFUSED" in r.stderr and not (tmp_path / "x").exists()
    r = subprocess.run([sys.executable, str(H88 / "txcal_stream.py"), "--i-dc", "0.5", "--zeros", "--seconds", "0.5", "--out", str(tmp_path / "y")],
                       capture_output=True, text=True)
    assert r.returncode == 0 and (tmp_path / "y").exists()


def test_pattern_states_and_repetition():
    st = [(0.0, 0.0, 0.12), (0.1, 0.0, 0.06), (0.0, 0.1, 0.09)]
    assert S.pattern_lengths(st) == [18000, 9000, 13500]
    x = S.make_pattern(st, 0.6)
    assert len(x) == 90000
    assert x[0] == 0 and x[18000] == 0.1 and x[27000] == 0.1j and x[40500] == 0 and x[58500] == 0.1
    assert S.parse_pattern("0,0,0.12;0.1,0,0.06") == [(0.0, 0.0, 0.12), (0.1, 0.0, 0.06)]
    with pytest.raises(ValueError):
        S.make_pattern([(0.95, 0, 0.1)], 1.0)


# ---- limits -------------------------------------------------------------------------------------------------------------------------------------
def test_limit_model_matches_group4b():
    assert T.predict_j2_dbm(0, 0) == pytest.approx(T.LEAK_DBM_LOWEST, abs=1e-9)                 # zeros: the leakage
    assert T.predict_j2_dbm(0, 0, tone_dbfs=0.0) == pytest.approx(T.FS_TONE_DBM_LOWEST, abs=1e-9)
    assert T.LEAK_AMP_FS == pytest.approx(0.7534, abs=1e-3)
    # every offset the search may write at the lowest gain stays below +10 dBm; at 9 dB more it does not
    assert T.predict_j2_dbm(0, 0, 0.9, 0.9) == pytest.approx(-0.34 + 20 * math.log10(0.9 * math.sqrt(2) + 0.7534), abs=0.01)
    assert T.search_box_reason(0, 0, 0.9) is None and T.search_box_reason(0, 2, 0.9) is None
    assert T.search_box_reason(1, 1, 0.9) and T.search_box_reason(3, 0, 0.9)
    assert T.search_box_reason(2, 0, 0.3) is None and T.search_box_reason(2, 0, 0.9)   # a smaller box allows more gain
    assert T.search_box_reason(0, 0, 0.95)                         # beyond MAX_DC
    # task 0090: the 0089 model (leakage measured gain-independent up to mixer 4) allows the working point with a small box, not a large one
    assert T.search_box_reason(3, 4, 0.2, leak_model="0089") is None and T.search_box_reason(3, 4, 0.2)
    assert T.search_box_reason(3, 4, 0.3, leak_model="0089")
    assert T.gain_db(3, 2) == 13.0 and T.txfe1_value(3, 15) == 0x3F
    for bad in ((4, 0), (0, 16), (-1, 0)):
        with pytest.raises(ValueError):
            T.txfe1_value(*bad)
    assert T.rxfe1_value(6, 0) == 0xC0 and T.rxfe1_value(1, 15) == 0x3E
    with pytest.raises(ValueError):
        T.rxfe1_value(0, 0)


def test_carrier_words_and_exact_beat():
    w = T.carrier_words(430e6, 20000.0)
    assert w["delta_words"] == 546 and w["f_cyc"] == 546 / 4096
    assert w["offset_hz"] == pytest.approx(19995.1, abs=0.1) and w["offset_hz"] / w["f_cyc"] == pytest.approx(150000.0)
    # the words are those of sx1255_ctl's freq command (TX on the wanted frequency, RX below it)
    import argparse
    m = CTL.ResetModel()
    fr = CTL.cmd_freq(CTL.Ctl(m), argparse.Namespace(rx=w["rx_mhz"], tx=w["tx_mhz"]), 38.4e6)
    assert fr["tx"]["freq_rf"] == w["word_tx"] and fr["rx"]["freq_rf"] == w["word_rx"]
    assert T.carrier_words(430e6, 0.0)["f_cyc"] == 0


def test_bench_gain_step_rules():
    assert B.step_db((0, 0), (1, 0)) == 3.0 and B.step_db((3, 0), (3, 1)) == 2.0
    assert B.gain_jump_reason(-10.0, -80.0, -5.0, 3.0, "LO") is None
    assert B.gain_jump_reason(-10.0, -80.0, -4.9, 3.0, "LO")
    assert B.gain_jump_reason(-10.0, -80.0, -6.0, 2.0, "LO") is None and B.gain_jump_reason(-10.0, -80.0, -5.9, 2.0, "LO")
    assert B.gain_jump_reason(-79.0, -80.0, 0.0, 3.0, "LO") is None                 # previous reading in the noise: not judged
    assert B.next_gain_reason(5.0, 3.0) is None and B.next_gain_reason(5.1, 3.0)
    assert B.next_gain_reason(None, 3.0) is None
    # a measured LO line replaces the model: the offset adds in phase to it
    assert B.predict_measured(-2.8, 0, 0) == pytest.approx(-2.8)
    assert B.predict_measured(-20.0, 0, 0, 0.5 + 0j) == pytest.approx(20 * math.log10(0.1 + 10 ** ((-0.34 + 20 * math.log10(0.5)) / 20)))
    assert B.predict_measured(None, 0, 0, 0j, -10.0) == T.predict_j2_dbm(0, 0, 0, 0, -10.0)


def test_bench_levels_and_ids_and_compare():
    ok, skip = B.usable_levels([-30.0, -12.0, -9.0, -6.0], complex(0.53, -0.53))
    assert ok == [-30.0, -12.0, -9.0] and skip == [-6.0]       # 0.53 + 0.355 fits, 0.53 + 0.501 does not
    assert B.parse_pairs("0,0 3,2") == ((0, 0), (3, 2))
    assert B.board_id_from("hat-x", []) == ("hat-x", "")
    assert B.board_id_from(None, ["#hat uuid = 4206e123-301a-41dd-ac42-44835b072184"])[0] == "hat-4206e123"
    with pytest.raises(B.StopRun):
        B.board_id_from(None, ["#hat uuid = "])
    v = B.compare_verdict(-70.0, -66.0, -2.8)
    assert v["within_tolerance"] and v["loopback_minus_fsu_db"] == pytest.approx(4.0)
    assert not B.compare_verdict(-70.0, -60.0, -2.8)["within_tolerance"]


# ---- refusals -----------------------------------------------------------------------------------------------------------------------------------
def test_tool_refuses_without_allow_tx_low_pads_and_high_gain(capsys):
    assert T.main(["--j2-pads-db", "20", "--board-id", "x"]) == 2
    assert "--allow-tx" in capsys.readouterr().err
    assert T.main(["--allow-tx", "--j2-pads-db", "10", "--board-id", "x"]) == 2
    assert T.main(["--allow-tx", "--board-id", "x"]) == 2                              # pads not confirmed
    assert T.main(["--allow-tx", "--j2-pads-db", "20", "--dac-gain", "3"]) == 2         # prediction above +10 dBm
    assert "above the limit" in capsys.readouterr().err
    assert T.main(["--allow-tx", "--j2-pads-db", "20", "--dac-gain", "4"]) == 2         # test mode
    assert T.main(["--allow-tx", "--j2-pads-db", "20", "--tx-offset-hz", "0"]) == 2     # the line would sit on the RX DC
    assert T.main(["--fake", "--store", "x.json"]) == 2                                 # --store needs --board-id
    assert T.main(["_child", "--result-file", "x"]) == 2                                # the child without --allow-tx


def test_predict_role_and_board_side_refusal(capsys):
    assert T.main(["predict"]) == 0
    assert T.main(["predict", "--dac-gain", "3", "--mixer-gain", "4"]) == 2             # -2.8 + 17 dB
    assert T.main(["predict", "--dac-gain", "3", "--mixer-gain", "4", "--pred-dbm", "4.0"]) == 0   # the PC's measured prediction
    assert T.main(["predict", "--pred-dbm", "10.5"]) == 2
    assert T.main(["predict", "--i-dc", "0.9", "--tone-dbfs", "-20"]) == 2              # would clip
    capsys.readouterr()


def test_bench_refusals():
    with pytest.raises(SystemExit):
        B.main(["leak", "--pads-db", "20", "--pads-watt", "1", "--att", "10"])
    with pytest.raises(SystemExit):
        B.main(["leak", "--pads-db", "10", "--pads-watt", "1"])
    with pytest.raises(SystemExit):
        B.main(["leak", "--pads-db", "20", "--pads-watt", "0.5"])
    with pytest.raises(SystemExit, match="refused before the first step"):
        B.main(["leak", "--pads-db", "20", "--pads-watt", "1", "--dac-gain", "3", "--mixer-gain", "4"])
    with pytest.raises(SystemExit, match="refused before the first step"):
        B.main(["search", "--pads-db", "20", "--pads-watt", "1", "--dac-gain", "3"])
    with pytest.raises(SystemExit, match="increasing"):
        B.main(["gainsweep", "--pads-db", "20", "--pads-watt", "1", "--gains", "1,0 0,0"])
    with pytest.raises(SystemExit):
        B.main(["repeat", "--pads-db", "20", "--pads-watt", "1"])
    with pytest.raises(ValueError):
        B.main(["leak", "--pads-db", "20", "--pads-watt", "1", "--dac-gain", "5"])


def test_reading_refuses_a_burst_above_the_limit():
    class NoFsu:
        def setup(self, *a, **k):
            raise AssertionError("the FSU must not be touched")
    a = B.build_parser().parse_args(["leak", "--pads-db", "20", "--pads-watt", "1"])
    with pytest.raises(B.StopRun, match="not started"):
        B.reading(NoFsu(), a, gain=(3, 4))
    with pytest.raises(B.StopRun, match="not started"):
        B.reading(NoFsu(), a, gain=(0, 0), pred_dbm=10.2)


# ---- the loopback search on the simulated chip ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kw", [{}, {"imbalance_db": 1.0, "imbalance_deg": 3.0, "compress": 0.06, "leak": 0.8 * np.exp(-0.7j), "seed": 5},
                                {"loop_db": -35.0, "noise_rms": 3e-5, "seed": 9}])
def test_closed_form_converges_to_the_floor(kw):
    chip = T.FakeChip(**kw)
    res = T.loop_search(chip, chip.f_cyc, log=lambda *_: None)
    c = complex(*res["correction"])
    floor = chip.fsu_floor_dbm
    assert chip.lo_dbm(c) <= floor + 0.5, (chip.lo_dbm(c), floor, res)
    assert chip.lo_dbm(0j) == pytest.approx(T.FS_TONE_DBM_LOWEST + 20 * math.log10(abs(complex(kw.get("leak", 0.75 * np.exp(2j))))), abs=0.01)
    assert res["feasible"] and res["sign"]["sign"] == 1
    assert res["n_readings"] <= 4 and chip.captures == res["n_readings"]
    assert res["suppression_db"] > 60
    assert abs(c - chip.optimum()) < 1e-3


def test_fit_pattern_any_alignment():
    chip = T.FakeChip(noise_rms=1e-5, seed=3)
    states = [0.1 + 0j, 0.2 + 0j, 0.1 + 0.1j]
    lens = T.seg_lengths(T.SEG_S)
    ref = None
    for _ in range(4):
        x = chip.capture(states, lens, 0.85)[T.SKIP_SAMPLES:]
        ph = T.fit_pattern(x, chip.f_cyc, lens)["phasors"]
        rel = [p / ph[0] for p in ph]               # the start phase is random per capture; the ratios are not
        want = [complex(chip.u(s) / chip.u(states[0])) for s in states]
        assert np.allclose(rel, want, atol=1e-3)
        ref = rel


def test_sign_no_line_and_infeasible():
    with pytest.raises(T.TxcalError, match="sign"):
        T.loop_search(T.FakeChip(sign=-1), 546 / 4096, log=lambda *_: None)
    with pytest.raises(T.TxcalError, match="no line"):
        T.loop_search(T.FakeChip(loop_db=-160.0, board_db=-200.0), 546 / 4096, log=lambda *_: None)
    big = T.FakeChip(leak=1.2 + 0.2j)
    res = T.loop_search(big, big.f_cyc, log=lambda *_: None)
    assert not res["feasible"] and "not reachable" in res["stop_reason"]
    assert max(abs(v) for v in res["correction"]) <= T.MAX_DC_FS
    with pytest.raises(T.TxcalError, match="clipped"):
        T.loop_search(T.FakeChip(loop_db=+5.0), 546 / 4096, log=lambda *_: None)


def test_direct_coupling_biases_the_loopback_null():
    """A path that bypasses the TX DC (TX VCO straight into the RX) is nulled together with the leakage: J2 keeps |direct / h|."""
    chip = T.FakeChip(direct=2e-4 * np.exp(0.3j), fsu_floor_dbm=-120.0)
    res = T.loop_search(chip, chip.f_cyc, log=lambda *_: None)
    want = chip.fs_dbm + 20 * math.log10(abs(chip.direct / chip.h))
    assert chip.lo_dbm(complex(*res["correction"])) == pytest.approx(want, abs=1.0)


# ---- the FSU search on a simulated FSU -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_fsu_search_reaches_the_floor(seed):
    chip = T.FakeChip(seed=seed, imbalance_db=0.7, imbalance_deg=3.0)
    rng = np.random.default_rng(seed)
    calls = []

    def read(c):
        calls.append(c)
        return chip.lo_dbm(c) + 0.1 * rng.standard_normal(), chip.fsu_floor_dbm - 2.0 + 0.3 * rng.standard_normal()

    s = B.fsu_search(read)
    assert s["stop_reason"] == "floor" and s["n_readings"] <= B.MAX_READINGS
    assert s["best_dbm"] <= chip.fsu_floor_dbm - 2.0 + B.FLOOR_MARGIN_DB + 1.0
    assert len(calls) == s["n_readings"] == sum(1 for h in s["readings"] if "lo_dbm" in h)
    assert all(abs(c.real) <= T.MAX_DC_FS and abs(c.imag) <= T.MAX_DC_FS for c in calls)


def test_fsu_search_respects_the_limit_and_the_budget():
    chip = T.FakeChip()
    read = lambda c: (chip.lo_dbm(c), chip.fsu_floor_dbm)  # noqa: E731
    s = B.fsu_search(read, max_readings=5)
    assert s["n_readings"] == 5 and s["stop_reason"] == "max_readings"
    s = B.fsu_search(read, allowed=lambda c: abs(c) < 0.3)
    assert all(abs(complex(*h["c"])) < 0.3 for h in s["readings"] if "lo_dbm" in h)
    assert any("refused" in h for h in s["readings"])


# ---- the end state of the product tool ----------------------------------------------------------------------------------------------------------
def regs_tx_off(board):
    r = board.regs.regs
    return r[CTL.ADDR["MODE"]] & 0x0C == 0 and r[CTL.ADDR["CK_SEL"]] & 0x0C == 0 and r[CTL.ADDR["TXFE1"]] == 0 and board.row == 1


def fake_args(tmp_path, *extra):
    return T.parse_args(["--fake", "--result-file", str(tmp_path / "child.json"), *extra])


def test_run_board_normal_end_state(tmp_path):
    board = T.FakeBoard(T.FakeChip())
    a = fake_args(tmp_path)
    rc, res = T.run_board(a, board, ["--fake"])
    assert rc == 0 and res["end_ok"] and regs_tx_off(board) and board.tx_bits_seen
    assert res["tx_off_child"]["tx_off"] and res["tx_off_parent"]["tx_off"]
    assert board.pa_calls[0] == ("safe",) and board.pa_calls[-2:] == [("safe",), ("status",)]
    assert board.chip.lo_dbm(complex(*res["correction"])) <= board.chip.fsu_floor_dbm + 0.5


@pytest.mark.parametrize("exc", [T.TxcalError("simulated"), ValueError("bug"), KeyboardInterrupt(), SystemExit(143)])
def test_run_board_end_state_on_every_way_out(tmp_path, exc):
    board = T.FakeBoard(T.FakeChip(), fail_at=(2, exc))
    a = fake_args(tmp_path)
    if isinstance(exc, T.TxcalError):
        rc, res = T.run_board(a, board, ["--fake"])
        assert rc == 1 and "simulated" in res["error"]
    else:
        with pytest.raises(type(exc)):
            T.run_board(a, board, ["--fake"])
    assert board.tx_bits_seen and regs_tx_off(board)
    assert board.pa_calls[-2:] == [("safe",), ("status",)]


def test_child_refuses_without_evidence(tmp_path):
    board = T.FakeBoard(T.FakeChip())
    a = fake_args(tmp_path)
    board.row = 1                                                  # GPIO22 not high: pinctrl shows inputs
    assert T.child_body(a, board, board.chip, a.result_file) == 2
    assert board.regs.regs[CTL.ADDR["MODE"]] & 0x0C == 0
    board.row = 2
    board.parent_args = lambda: "bash something"                   # not under hat_pa run
    assert T.child_body(a, board, board.chip, a.result_file) == 2
    assert board.regs.regs[CTL.ADDR["MODE"]] & 0x0C == 0 and board.chip.captures == 0
    assert T.pins_ok("22: op -- pd | hi // GPIO22 = output\n23: op -- pd | lo // GPIO23 = output")
    assert not T.pins_ok("22: op -- pd | hi // GPIO22 = output\n23: op -- pd | hi // GPIO23 = output")


def test_fake_cli_writes_the_shared_entry_format(tmp_path):
    out, store = tmp_path / "r.json", tmp_path / "board.json"
    r = subprocess.run([sys.executable, str(REPO / "tools" / "sx1255_txcal.py"), "--fake", "--board-id", "fake", "--out", str(out), "--store", str(store)],
                       capture_output=True, text=True, env={"TMPDIR": str(tmp_path), "PATH": "/usr/bin:/bin"}, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Placement:" in r.stdout and "#txcal_result " in r.stdout
    e = json.loads(out.read_text())["entry"]
    for k in ("method", "board_id", "freq_hz", "tx_dac_gain", "tx_mixer_gain", "correction", "uncorrected_level", "residual_level", "suppression_db",
              "level_unit", "n_readings", "seconds", "converged", "feasible"):
        assert k in e, k
    d = json.loads(store.read_text())
    assert d["board_id"] == "fake" and T.latest_entry(d, "loopback", 430e6, 0, 0)["correction"] == e["correction"]
    with pytest.raises(ValueError):
        T.append_entry(store, dict(e, board_id="other"))


def test_lo_target_check_reproduces_the_c4_table():
    """Task 0089 C.4: M at the working point (3, 4) with the stored 0088 correction scaled by c(g) is +10.8 dB, so N = 35 needs 24.2 dB of
    suppression; the measured median 33.9 dB meets it with 9.7 dB to spare; at (3, 0) 33.1 dB is marginal; at (0, 0) 34 dB fails."""
    c0 = complex(0.5351, 0.4838)
    c34 = T.scale_correction(c0, T.gain_scale_db(3, 4))
    r = T.lo_target_check([33.9] * 5, 3, 4, c34)
    assert r["met"] is True and abs(r["m_db"] - 10.8) < 0.15 and abs(r["required_suppression_db"] - 24.2) < 0.15 and abs(r["margin_db"] - 9.7) < 0.15
    c30 = T.scale_correction(c0, T.gain_scale_db(3, 0))
    assert abs(T.stream_peak_limit_fs(c30) - 0.79) < 0.01 and abs(T.stream_peak_limit_fs(c0) - 0.445) < 0.001
    r30 = T.lo_target_check([33.1] * 5, 3, 0, c30)
    assert r30["met"] is True and 0.0 <= r30["margin_db"] < 1.0
    r00 = T.lo_target_check([34.0] * 5, 0, 0, c0)
    assert r00["met"] is False and r00["required_suppression_db"] > 46
    # the median, not the mean: one low outlier does not decide
    assert T.lo_target_check([33.9, 34.2, 33.5, 2.0, 34.0], 3, 4, c34)["median_suppression_db"] == 33.9
    few = T.lo_target_check([40.0] * 4, 3, 4, c34)
    assert few["met"] is None and "too few" in few["verdict"]
    assert T.LO_TARGET_N_DB == 35.0


def test_fake_cli_target_verdict(tmp_path):
    out = tmp_path / "r.json"
    cmd = [sys.executable, str(REPO / "tools" / "sx1255_txcal.py"), "--fake", "--out", str(out)]
    env = {"TMPDIR": str(tmp_path), "PATH": "/usr/bin:/bin"}
    r = subprocess.run(cmd + ["--target-readings", "3"], capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 2 and "at least 5" in r.stderr
    r = subprocess.run(cmd + ["--target-readings", "5"], capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    d = json.loads(out.read_text())
    t = d["entry"]["lo_target"]
    assert t["readings"] == 5 and len(d["run"]["suppression_readings_db"]) == 5 and t["met"] in (True, False)
    assert "#info LO target: " in r.stdout


# ---- txcal.sh ---------------------------------------------------------------------------------------------------------------------------------------
def code_lines(text):
    return [l for l in text.splitlines() if not l.lstrip().startswith("#")]


def function_body(name):
    m = re.search(r"^%s\(\) \{[^\n]*\n(.*?)^\}" % re.escape(name), SH, re.M | re.S)
    assert m, name
    return m.group(1)


def test_bash_syntax():
    assert subprocess.run(["bash", "-n", str(H88 / "txcal.sh")]).returncode == 0


def test_allow_tx_only_inside_burst():
    body = "\n".join(code_lines(function_body("burst")))
    outside = "\n".join(code_lines(SH.replace(function_body("burst"), "")))
    assert "--allow-tx" in body and "--allow-tx" not in outside
    assert "--transmit" in body and "--transmit" not in outside
    for pat in (r"MODE 0x0[fF7]\b", r"MODE 15", r"MODE 7\b", r"rf_loopback_en 1", r"dig_loopback_en 1"):
        assert not re.search(pat, outside), pat


def test_trap_before_dispatch_and_end_state():
    code = "\n".join(code_lines(SH))
    disp = code.index('case "$STEP" in\nsetup)')
    for sig in ("trap on_exit EXIT", "trap 'exit 143' TERM", "trap 'exit 130' INT", "trap 'exit 129' HUP"):
        assert sig in code and code.index(sig) < disp, sig
    assert code.index("trap on_exit EXIT") > code.index('. "$H88/../hat0084/lib.sh"')
    on_exit = function_body("on_exit")
    assert on_exit.index("chip_tx_off") < on_exit.index("pa safe")
    off = function_body("chip_tx_off")
    assert "ctl write TXFE1 0x00" in off and "ck & ~0x0c" in off and "m0 & ~0x0c" in off
    b = function_body("burst")
    assert b.index("trap on_exit EXIT") < b.index("ctl --allow-tx")
    assert b.index("burst_evidence") < b.index("ctl --allow-tx") and b.index('"${PLAY_DEVICE:-}"') < b.index("ctl --allow-tx")
    assert "<= 10" in b and "#temp_start" in b and "#temp_end" in b
    setup = re.search(r"^setup\)\n(.*?)^burst\)", SH, re.M | re.S).group(1)
    end = re.search(r"^end\)\n(.*?)^_burst\)", SH, re.M | re.S).group(1)
    assert setup.index("pa safe") < setup.index("ctl reset") and "RX_LNA=6 RX_PGA=0" in setup
    assert "pa safe" in end and "pa_row1" in end and "FINAL_MODE=0x01" in end
    assert "SUMMARY_PREFIX=hat0088" in SH


def test_burst_always_with_the_tx_supply_and_the_predict_check():
    ev = function_body("burst_evidence")
    assert r"\| +hi( |$)" in ev and "want22" not in ev                  # GPIO22 high in every burst, also rfloop (owner, C.1)
    assert "pinctrl get 22,23" in ev and "hat_pa.py" in ev
    assert 'run --tx -- bash "$H88/txcal.sh" _burst' in function_body("run_burst")
    burst_step = re.search(r"^burst\)\n(.*?)^rxfloor\)", SH, re.M | re.S).group(1)
    assert burst_step.index("predict") < burst_step.index("run_burst") and "exit 2" in burst_step
    assert "tx-driver) MODEV=0x0F" in SH and "tx-only) MODEV=0x07" in SH


@pytest.fixture
def no_stray_work_dir():
    d = REPO / "hat0088"
    existed = d.exists()
    yield
    if not existed and d.exists():
        import shutil
        shutil.rmtree(d)


@pytest.mark.parametrize("pins,why", [("22: ip pd | lo\n23: ip pd | lo", "pinctrl does not show"),
                                      ("22: op -- pd | lo // GPIO22 = output\n23: op -- pd | lo // GPIO23 = output", "pinctrl does not show"),
                                      ("22: op -- pd | hi // GPIO22 = output\n23: op -- pd | lo // GPIO23 = output", "not hat_pa.py run")])
def test_burst_refuses_under_a_fake_environment(tmp_path, no_stray_work_dir, pins, why):
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "pinctrl").write_text('#!/bin/sh\nprintf "%s\\n"\n' % pins.replace("\n", "\\n"))
    (fake / "pinctrl").chmod(0o755)
    f = tmp_path / "x.i2s"
    S.write_stream_file(f, S.make_stream(0.1, 0.0, 0.2, dbfs=-30.0))
    env = {"PATH": f"{fake}:/usr/bin:/bin", "PLACED": "1", "PLACE_NOT_PRODUCT": "1", "PLACE_BOARD": "nanopi", "HOME": str(tmp_path)}
    r = subprocess.run(["bash", str(H88 / "txcal.sh"), "_burst", str(f), "3", "--txfe1", "0", "--mode", "0x0F"], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 2 and why in r.stdout and "#tx on" not in r.stdout
    r = subprocess.run(["bash", str(H88 / "txcal.sh"), "_burst", str(f), "11", "--txfe1", "0", "--mode", "0x0F"], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 2 and "at most 10 s" in r.stdout
    r = subprocess.run(["bash", str(H88 / "txcal.sh"), "_burst", str(f), "3", "--txfe1", "64", "--mode", "0x0F"], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 2 and "REFUSED" in r.stdout                       # tx_dac_gain 4: a test mode


def test_loop_path_bounds_and_watchdog(tmp_path, no_stray_work_dir):
    """Task 0092 H.2: the continuous start is bounded (60..3700 s, no other burst kind), watched (temperature) and ends with the TX bits off."""
    b = function_body("burst")
    loop = b[b.index('if [ -n "$loops" ]; then\n        local largs'):]
    loop = loop[:loop.index("exit $prc") + 9]
    for want in ("--loop-seconds", "--xrun-continue", "--max-lock-mb 120", "--tail-ms 25", "#temp_stop", "TEMP_STOP_MC", "kill -TERM", "chip_tx_off",
                 "#loop_ps", "#play done rc", "#temp_end"):
        assert want in loop, want
    assert loop.index("kill -TERM") < loop.index("chip_tx_off")
    assert b.index('"$loops" -le 3700') < b.index("burst_evidence") < b.index("ctl --allow-tx")
    play = re.search(r"^play\)\n(.*?)^rxfloor\)", SH, re.M | re.S).group(1)
    assert play.index('"$LOOPSECS" -le 3700') < play.index("--loop \"$LOOPSECS\"")
    f = tmp_path / "x.i2s"
    S.write_stream_file(f, S.make_stream(0.1, 0.0, 0.2, dbfs=-30.0))
    env = {"PATH": "/usr/bin:/bin", "PLACED": "1", "PLACE_NOT_PRODUCT": "1", "PLACE_BOARD": "nanopi", "HOME": str(tmp_path)}
    base = ["bash", str(H88 / "txcal.sh"), "_burst", str(f), "3", "--txfe1", "0", "--mode", "0x0F"]
    for extra, why in ((["--loop", "5000", "--capdir", str(tmp_path)], "--loop 60..3700"), (["--loop", "30", "--capdir", str(tmp_path)], "--loop 60..3700"),
                       (["--loop", "3600", "--capdir", str(tmp_path), "--starts", "2", "--first", "0"], "not with --starts"),
                       (["--loop", "3600", "--capdir", str(tmp_path), "--rfloop"], "not with --starts"),
                       (["--loop", "3600"], "--capdir DIR")):
        r = subprocess.run(base + extra, capture_output=True, text=True, env=env, timeout=60)
        assert r.returncode == 2 and why in r.stdout and "#tx on" not in r.stdout, (extra, r.stdout)


def test_only_loop_metrics_print_the_json_loop_marker():
    """bench/hat_txcal.TxBurst parses every '#loop ' line as JSON: only loop_metrics may print it (a '#loop start' line broke the H.2 check)."""
    hits = [l for l in code_lines(SH) if re.search(r'echo "#loop ', l)]
    assert hits == ['    echo "#loop $m"; item loop INFO "$m"'], hits

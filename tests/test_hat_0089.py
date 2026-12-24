# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0089 part C (no FSU, J2 -> 40 dB -> J1): the stream extensions (tones, I/Q imbalance; bit-identical without them), the metrics
extensions (the line phasor, the line table with the TX image, pattern states), the 0089 limit model (J1 at most -30 dBm, the working point),
the c(g) scaling, TXFE2 back at reset on every way out, and the steps of bench/hat_0089.py on a time-domain fake HAT (jump rule, clipping,
interrupt, the Q15 / Q14 / Q16 / C.3 / C.5 analyses). No hardware."""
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
import sx1255_ctl as CTL  # noqa: E402
import sx1255_txcal as T  # noqa: E402
import txcal_stream as S  # noqa: E402
from bench import hat_0089 as H  # noqa: E402

SH = (H88 / "txcal.sh").read_text()
RATE = S.RATE
C0 = complex(0.5351276, 0.4838453)          # the stored 0088 FSU correction at the lowest gain (bench/hat_txcal/hat-4206e123.json)
F_CYC = T.carrier_words(430e6, 20000.0)["f_cyc"]


# ---- the stream ---------------------------------------------------------------------------------------------------------------------------------
def test_stream_without_imbalance_is_bit_identical(tmp_path):
    a = S.make_stream(0.1, -0.05, 0.5, dbfs=-20.0, tone_hz=10e3)
    b = S.make_stream(0.1, -0.05, 0.5, dbfs=-20.0, tone_hz=[10e3], iq_gain_db=0.0, iq_phase_deg=0.0)
    assert np.array_equal(a, b)
    S.write_stream_file(tmp_path / "a", a)
    r = subprocess.run([sys.executable, str(H88 / "txcal_stream.py"), "--i-dc", "0.1", "--q-dc", "-0.05", "--dbfs", "-20", "--tone-hz", "10000",
                        "--iq-gain-db", "0", "--iq-phase-deg", "0", "--seconds", "0.5", "--out", str(tmp_path / "b")], capture_output=True, text=True)
    assert r.returncode == 0 and (tmp_path / "a").read_bytes() == (tmp_path / "b").read_bytes()


@pytest.mark.parametrize("g,ph", [(1.0, 0.0), (0.0, 5.0), (-0.5, -2.5)])
def test_stream_imbalance_gives_the_expected_image(g, ph):
    x = S.make_stream(0.0, 0.0, 1.0, dbfs=-20.0, tone_hz=10e3, iq_gain_db=g, iq_phase_deg=ph)
    n = np.arange(len(x))
    tone, img = abs(np.mean(x * np.exp(-2j * np.pi * 10e3 / RATE * n))), abs(np.mean(x * np.exp(2j * np.pi * 10e3 / RATE * n)))
    a, b = 10 ** (g / 40), 10 ** (-g / 40)
    phi = math.radians(ph)
    # I = a cos, Q = b sin(wt + phi): image / tone = |a - b e^{j phi}| / |a + b e^{-j phi}|  (exact for this model)
    expect = abs(a - b * np.exp(1j * phi)) / abs(a + b * np.exp(-1j * phi))
    assert img / tone == pytest.approx(expect, rel=1e-3)


def test_stream_two_tones_and_levels():
    x = S.make_stream(0.0, 0.0, 1.0, dbfs=-20.0, tone_hz=[4000.0, 14000.0])
    n = np.arange(len(x))
    for f in (4000.0, 14000.0):
        assert abs(np.mean(x * np.exp(-2j * np.pi * f / RATE * n))) == pytest.approx(0.1, rel=1e-3)
    S.check_levels(0.78, 0.0, -20.0, n_tones=2)                    # 0.78 + 2 x 0.1 = 0.98
    with pytest.raises(ValueError):
        S.check_levels(0.79, 0.0, -20.0, n_tones=2)
    with pytest.raises(ValueError):
        S.check_levels(0.88, 0.0, -20.0, iq_gain_db=1.0)             # the imbalance raises one component


# ---- metrics ----------------------------------------------------------------------------------------------------------------------------------------
def synth(lines, n=150000, noise=1e-7, seed=0):
    rng = np.random.default_rng(seed)
    k = np.arange(n)
    x = sum(a * np.exp(2j * np.pi * f / RATE * k) for f, a in lines)
    return x + noise * (rng.standard_normal(n) + 1j * rng.standard_normal(n))


def test_metrics_phasor_and_default_keys():
    a = 1e-3 * np.exp(0.7j)
    x = synth([(F_CYC * RATE, a)])
    m = T.loop_metrics(x, RATE, F_CYC)
    for k in ("frames", "peak_fs", "dc_dbfs", "offset_hz", "clipped", "leak_plus_dbfs", "leak_minus_dbfs", "bin_noise_dbfs", "bin_n", "floor_dbfs_hz"):
        assert k in m
    assert "lines" not in m and "states" not in m                     # unchanged without the new options
    p = complex(m["leak_plus_re"], m["leak_plus_im"])
    assert abs(p) == pytest.approx(1e-3, rel=1e-3) and 20 * math.log10(abs(p)) == pytest.approx(m["leak_plus_dbfs"], abs=1e-9)
    # the phasor is referred to the first analysed sample (after SKIP_SAMPLES): a phase step of the line shows as the same step
    m2 = T.loop_metrics(synth([(F_CYC * RATE, a * np.exp(0.5j))]), RATE, F_CYC)
    assert np.angle(complex(m2["leak_plus_re"], m2["leak_plus_im"]) / p) == pytest.approx(0.5, abs=1e-3)


def test_line_table_tx_image_is_not_the_rx_mirror():
    off = F_CYC * RATE
    x = synth([(off, 1e-3), (off + 10e3, 3e-3), (off - 10e3, 3e-3 * 10 ** (-47 / 20)), (-(off + 10e3), 3e-3 * 10 ** (-30 / 20))])
    m = T.loop_metrics(x, RATE, F_CYC, tone_hz=10e3, tones_hz=[10e3])
    ln = m["lines"]
    assert ln["tx_image_db_10000"] == pytest.approx(47.0, abs=0.1)
    assert ln["tone_10000"]["dbfs"] - ln["rx_mirror_10000"]["dbfs"] == pytest.approx(30.0, abs=0.1)
    assert m["tone"]["image_db"] == pytest.approx(30.0, abs=0.5)      # g3_analyse's image_db is the RX mirror, not the TX image
    assert ln["bin_noise_dbfs"] < -120


def test_metrics_pattern_states():
    st = [(0.0, 0.0, 0.18), (0.2, 0.0, 0.09)]
    s = S.make_pattern(st, 4.0)[12345:12345 + 450000]                    # a random alignment of the pattern
    x = (0.3 + s * 0.01 * 1j) * np.exp(2j * np.pi * F_CYC * np.arange(len(s)))
    m = T.loop_metrics(x, RATE, F_CYC, pattern_s=[0.18, 0.09])
    r = [complex(d["re"], d["im"]) for d in m["states"]]
    assert abs(r[1] - r[0]) == pytest.approx(0.002, rel=1e-3) and abs(r[0]) == pytest.approx(0.3, rel=1e-3)


# ---- the model, the limits, c(g) --------------------------------------------------------------------------------------------------------------------
def test_gain_tables_and_c_scaling():
    assert T.gain_limit_db(3, 4) == pytest.approx(9.0 + 7.4)
    assert T.gain_limit_db(3, 6) == pytest.approx(9.0 + 7.4 + 5.0)
    assert T.gain_scale_db(3, 0) == pytest.approx(8.88) and T.gain_scale_db(3, 4) == pytest.approx(16.30)
    assert T.gain_scale_db(3, 4) - T.gain_scale_db(3, 0) == pytest.approx(sum(T.MIXER_STEPS_MEAS_DB), abs=0.05)
    c3 = H.c_at(C0, (3, 0))
    assert abs(c3 - complex(0.1894, 0.1743)) < 0.004                 # the 0088 search at dac 3 (search_d3.json)
    assert abs(c3) / abs(C0) == pytest.approx(10 ** (-8.88 / 20))
    assert H.c_at(C0, (3, 4), g_db=10.0) == pytest.approx(C0 * 10 ** (-0.5))


def test_j1_limit_at_the_working_point():
    full = T.predict_j2_pep_dbm(3, 4, 0j, 0.0, 1)
    assert full == pytest.approx(20 * math.log10(10 ** (-3.1 / 20) + 10 ** ((-0.34 + 16.4) / 20)))
    assert T.j1_limit_reason(full) and "J1" in T.j1_limit_reason(full)    # a full-scale tone at (3, 4) is refused
    assert T.j1_limit_reason(T.predict_j2_pep_dbm(3, 4, 0j, -15.0, 1)) is None
    assert T.j1_limit_reason(T.predict_j2_pep_dbm(3, 4)) is None            # zeros: the leakage, -43 dBm at J1
    assert T.j1_limit_reason(T.predict_j2_pep_dbm(3, 4, 0j, -20.0, 2)) is None
    assert T.j1_limit_reason(T.predict_j2_pep_dbm(3, 5, 0j, -15.0, 1)) is None
    assert T.j1_limit_reason(T.predict_j2_pep_dbm(3, 6, 0j, -15.0, 1))      # mixer 6: 2.5 dB per code beyond 4 with the leakage scaled
    # Q15a: an offset-binary word would make -d about sqrt(2) FS: allowed at the lowest gain only
    assert T.j1_limit_reason(T.predict_j2_pep_dbm(0, 0, -0.03 + 0j, word_format_worst=True)) is None
    assert T.j1_limit_reason(T.predict_j2_pep_dbm(3, 0, -0.03 + 0j, word_format_worst=True))
    assert T.j1_limit_reason(T.predict_j2_pep_dbm(3, 4, 0j, -15.0, 1, excess_db=5.0))
    assert T.j1_limit_reason(9.9, pads_db=40.0) is None and T.j1_limit_reason(10.1, pads_db=40.0)


def test_plan_and_cli_refusals():
    a = H.parse(["plan"])
    rows = H.plan_rows(a)
    assert [r["step"] for r in rows if r["refused"]] == ["full-scale tone at the working point (NOT run)"]
    assert max(r["pred_j1_dbm"] for r in rows if not r["refused"]) <= -30.0
    assert all(r["rx_peak_dbfs"] <= H.RX_PEAK_TARGET_DBFS for r in rows if not r["refused"])
    with pytest.raises(SystemExit):
        H.parse(["scatter", "--pads-db", "30"])
    with pytest.raises(SystemExit):
        H.main(["mixer", "--mixers", "0,4,6"], runner=FakeRunner(FakeHat()))     # refused before the first step
    with pytest.raises(ValueError):
        H.parse(["scatter", "--dac-gain", "4"])


def test_choose_rx_never_clips_the_model():
    for rfloop in (True, False):
        for lines in ([-3.1], [-3.1, 6.0], [-3.1, 0.96, 0.96]):
            r = H.choose_rx(lines, rfloop)
            assert r["peak_dbfs"] <= H.RX_PEAK_TARGET_DBFS
            if rfloop:
                assert r["rx"][0] == 6
    # 0088 C.1: the loop line -62.6 dBFS at 6,8 and -49.6 at 6,15 for J2 -3.1 dBm; group 4c: the cable tone -15.6 dBFS at LNA 1 PGA 15 (J2 -12.3 dBm)
    assert -3.1 + H.path_db("loop", 6, 8) == pytest.approx(-62.6, abs=0.1)
    assert -3.1 + H.path_db("loop", 1, 15) == pytest.approx(-49.6, abs=0.1)
    assert -12.3 + H.path_db("cable", 1, 15) == pytest.approx(-15.6, abs=0.1)


def test_burst_args_quote_the_pattern():
    sp = {"gain": (3, 4), "rx": (6, 15), "rfloop": True, "secs": 10.0, "states": [(0.1 + 0.2j, 0.18), (0j, 0.09)], "txfe2": 0x1C}
    args = H.burst_args(sp, 2.5)
    assert args[args.index("--pattern") + 1] == '"0.100000,0.200000,0.180;0.000000,0.000000,0.090"'
    assert args[args.index("--txfe2") + 1] == "28" and "--rfloop" in args and "--rec" in args and args[-2:] == ["--seconds", "10"]
    sp2 = {"gain": (3, 4), "rx": (6, 15), "rfloop": False, "secs": 4.0, "c": 0j, "dbfs": -15.0, "tones": [10000.0], "iq_gain_db": 0.5, "iq_phase_deg": -1.0}
    a2 = H.burst_args(sp2, 5.0)
    assert "--rfloop" not in a2 and a2[a2.index("--tones") + 1] == "10000" and a2[a2.index("--iq-gain-db") + 1] == "0.5000"


# ---- pure analyses ----------------------------------------------------------------------------------------------------------------------------------
def test_staircase_fit():
    k = np.arange(-24, 25)
    rng = np.random.default_rng(3)
    smooth = k + 0.1 * rng.standard_normal(len(k))
    assert H.staircase_fit(k, smooth)["quantum_steps"] == 1
    stair = 8 * np.floor((k + 3) / 8) + 0.1 * rng.standard_normal(len(k))
    f = H.staircase_fit(k, stair)
    assert f["quantum_steps"] == 8 and f["quantum_fs"] == pytest.approx(1 / 128) and len(f["jump_positions"]) == 6


def test_quad2d_fit_finds_the_minimum():
    g, p = np.meshgrid(np.linspace(-1, 1, 5), np.linspace(-5, 5, 5))
    pw = 3 * (g - 0.2) ** 2 + 0.05 * (p + 1.5) ** 2 + 0.1 * (g - 0.2) * (p + 1.5) + 1e-5
    f = H.quad2d_fit(g.ravel(), p.ravel(), pw.ravel())
    assert f["x_min"] == pytest.approx(0.2, abs=1e-6) and f["y_min"] == pytest.approx(-1.5, abs=1e-6) and f["p_min"] == pytest.approx(1e-5, abs=1e-9)


def test_format_verdicts():
    g = 0.01 * np.exp(1j)
    d = (3 / 128, 2.5 / 128)

    def states(fmt):
        val = [0, d[0], -d[0], 1j * d[0], -1j * d[0], d[1], -d[1]]
        if fmt == "obin":
            val = [(-1 - 1j) if v == 0 else complex(v.real if v.real >= 0 else 2 + v.real, v.imag if v.imag >= 0 else 2 + v.imag) - (1 + 1j) for v in map(complex, val)]
            val = [complex(v.real if abs(v.real) > 1e-12 else -1, v.imag if abs(v.imag) > 1e-12 else -1) for v in val]
        if fmt == "floor8":
            val = [complex(math.floor(complex(v).real * 128) / 128, math.floor(complex(v).imag * 128) / 128) for v in val]
        return [0.3 + g * complex(v).real + 1j * g * complex(v).imag for v in val]
    assert H.format_verdict(states("twos"), d)["verdict"].startswith("two's complement")
    v8 = H.format_verdict(states("floor8"), d)
    assert v8["verdict"].startswith("two's complement") and v8["I_half_lsb"]["minus_over_plus_db"] == pytest.approx(20 * math.log10(1.5), abs=0.01)
    assert "offset-binary" in H.format_verdict(states("obin"), d)["verdict"]


# ---- TXFE2 and the end state ------------------------------------------------------------------------------------------------------------------------
def test_python_end_state_restores_txfe2():
    board = T.FakeBoard(T.FakeChip())
    ctl = board.ctl(allow_tx=True)
    ctl.write(CTL.ADDR["TXFE2"], 0x07)
    ctl.write(CTL.ADDR["MODE"], 0x0F)
    off = T.chip_tx_off(ctl)
    assert off["tx_off"] and off["TXFE2"] == 0x1F == T.TXFE2_RESET and board.regs.regs[CTL.ADDR["TXFE2"]] == 0x1F


def function_body(name):
    m = re.search(r"^%s\(\) \{.*?^\}" % re.escape(name), SH, re.M | re.S)
    assert m, name
    return m.group(0)


def test_bash_txfe2_restore_in_the_trap_and_the_checks():
    assert subprocess.run(["bash", "-n", str(H88 / "txcal.sh")]).returncode == 0
    off = function_body("chip_tx_off")
    assert 'ctl write TXFE2 "$TXFE2_RESET"' in off and off.index("ctl write TXFE1 0x00") < off.index("ctl write TXFE2")
    assert "TXFE2_RESET=31" in SH
    assert "txfe2_reset PASS" in function_body("tx_off_check")
    b = function_body("burst")
    assert b.index("burst_evidence") < b.index("ctl write TXFE2") < b.index("ctl --allow-tx write MODE")
    outside = SH.replace(b, "").replace(off, "")
    assert "ctl write TXFE2" not in outside                           # TXFE2 changed only in _burst; restored only in chip_tx_off
    end = re.search(r"^end\)\n(.*?)^_burst\)", SH, re.M | re.S).group(1)
    assert "chip_tx_off" in end and "tx_off_check" in end


@pytest.fixture
def no_stray_work_dir():
    d = REPO / "hat0088"
    existed = d.exists()
    yield
    if not existed and d.exists():
        import shutil
        shutil.rmtree(d)


def test_bash_burst_refuses_a_bad_txfe2(tmp_path, no_stray_work_dir):
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "pinctrl").write_text('#!/bin/sh\nprintf "22: ip pd | lo\\n23: ip pd | lo\\n"\n')
    (fake / "pinctrl").chmod(0o755)
    f = tmp_path / "x.i2s"
    S.write_stream_file(f, S.make_stream(0.0, 0.0, 0.2, dbfs=-30.0))
    env = {"PATH": f"{fake}:/usr/bin:/bin", "PLACED": "1", "PLACE_NOT_PRODUCT": "1", "PLACE_BOARD": "nanopi", "HOME": str(tmp_path)}
    r = subprocess.run(["bash", str(H88 / "txcal.sh"), "_burst", str(f), "3", "--txfe1", "0x34", "--mode", "0x0F", "--txfe2", "64"],
                       capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 2 and "--txfe2" in r.stdout and "#tx on" not in r.stdout


# ---- the fake HAT -------------------------------------------------------------------------------------------------------------------------------------
class FakeHat:
    """Time domain: the stream as txcal_stream makes it -> the chip's I/Q imbalance -> an optional DAC word quantisation -> + the leakage (which
    enters after the gain: c_null(g) = C0 10^(-g/20)) -> x full scale at J2 (gain_scale_db; TXFE2 may add a gain) -> the RX paths of the model
    (bench.hat_0089.path_db), the beat at +offset, a random start and phase, a little noise; the board's metrics code on the capture."""

    def __init__(self, imb_db=0.3, imb_deg=2.0, quant=None, tank_db=None, jump_at=None, j1_in_loop=False, rx_extra_db=0.0, cap_s=2.6, seed=1):
        self.imb_db, self.imb_deg, self.quant, self.tank_db = imb_db, imb_deg, quant, tank_db or {}
        self.jump_at, self.j1_in_loop, self.rx_extra_db, self.cap_s = jump_at, j1_in_loop, rx_extra_db, cap_s
        self.rng = np.random.default_rng(seed)
        self.n = 0
        self.args = []

    def tx(self, stream, gain, txfe2):
        y = stream
        if self.quant == "floor8":                                         # the DAC word first, then the analogue I/Q imbalance
            y = np.floor(y.real * 128) / 128 + 1j * np.floor(y.imag * 128) / 128
        y = S.apply_iq_imbalance(y, self.imb_db, self.imb_deg)
        g = T.gain_scale_db(*gain) + self.tank_db.get(txfe2, 0.0) + (5.0 if self.jump_at and self.n >= self.jump_at else 0.0)
        leak = S.apply_iq_imbalance(np.array([C0 * 10 ** (-T.gain_scale_db(*gain) / 20)]), self.imb_db, self.imb_deg)[0]
        y = y - leak                                                       # the leakage (-3.1 dBm at J2), nulled exactly by c(g)
        return y * 10 ** ((T.FS_TONE_DBM_LOWEST + g) / 20)                # sqrt(mW) at J2

    def capture(self, sp):
        self.n += 1
        secs = sp["secs"]
        if sp.get("states"):
            s = S.make_pattern([(c.real, c.imag, t) for c, t in sp["states"]], secs)
        elif sp.get("dbfs") is None:
            s = S.make_stream(sp.get("c", 0j).real, sp.get("c", 0j).imag, secs)
        else:
            s = S.make_stream(sp["c"].real, sp["c"].imag, secs, sp["dbfs"], sp["tones"], RATE, sp.get("iq_gain_db", 0.0), sp.get("iq_phase_deg", 0.0))
        j2 = self.tx(s, sp["gain"], sp.get("txfe2"))
        lna, pga = sp["rx"]
        paths = (["loop"] + (["cable", "board"] if self.j1_in_loop else [])) if sp.get("rfloop", True) else ["cable", "board"]
        h = sum(10 ** ((H.path_db(p, lna, pga) + self.rx_extra_db) / 20) * np.exp(1j * k) for k, p in enumerate(paths))
        n = int(self.cap_s * RATE)
        st = int(self.rng.integers(0, len(s) - n))
        k = np.arange(n)
        x = h * j2[st:st + n] * np.exp(1j * (2 * np.pi * F_CYC * k + self.rng.uniform(0, 2 * np.pi)))
        x = x + 1e-7 * (self.rng.standard_normal(n) + 1j * self.rng.standard_normal(n)) + 2e-4
        x = np.clip(x.real, -1, 1) + 1j * np.clip(x.imag, -1, 1)
        tones = sp.get("tones") if sp.get("dbfs") is not None else None
        return T.loop_metrics(x, RATE, F_CYC, tones[0] if tones else None, tones, [t for _, t in sp["states"]] if sp.get("states") else None)


class FakeRunner:
    def __init__(self, hat, fail_at=None):
        self.hat, self.fail_at, self.setups, self.ends, self.bursts = hat, fail_at, [], 0, []

    def setup(self, res, rx):
        self.setups.append(rx)
        res["_synced"] = True

    def burst(self, sp, args):
        self.bursts.append(args)
        if self.fail_at and len(self.bursts) == self.fail_at[0]:
            raise self.fail_at[1]
        return {"rc": 0, "loop": self.hat.capture(sp), "temp_end_mc": 41000, "placement": "Placement: fake"}

    def end(self, res):
        self.ends += 1
        res["end"] = {"rc": 0}
        return True

    def sleep(self, s):
        pass


def run(step, hat, *extra, fail_at=None):
    runner = FakeRunner(hat, fail_at)
    a = H.parse([step, "--no-write", "--fake-commit", *extra])
    rc = H.run_step(a, step, H.STEPS[step], runner)
    return rc, a.last_result, runner


def test_take_refuses_above_the_limit_without_touching_the_board():
    runner = FakeRunner(FakeHat())
    a = H.parse(["image", "--no-write", "--fake-commit"])
    ctx = H.Ctx(a, {}, runner)
    with pytest.raises(H.StopRun, match="not started"):
        ctx.take({"gain": (3, 4), "rx": (6, 8), "rfloop": True, "secs": 4.0, "c": 0j, "dbfs": 0.0, "tones": [10000.0]}, "full scale")
    assert runner.bursts == []


def test_paths_on_the_fake():
    rc, res, runner = run("paths", FakeHat())
    s = res["summary"]
    assert rc == 0 and runner.ends == 1 and s["j1_path_in_loop_reading"].startswith("no")
    assert s["loop_6_8_dbfs"] == pytest.approx(-62.6, abs=0.5)
    rc, res, _ = run("paths", FakeHat(j1_in_loop=True))
    assert res["summary"]["j1_path_in_loop_reading"] == "yes"


def test_scatter_on_the_fake():
    rc, res, runner = run("scatter", FakeHat(), "--n", "3")
    s = res["summary"]
    assert rc == 0 and runner.ends == 1 and len(runner.bursts) == 9
    assert s["const_uncorrected_dbfs"]["median"] == pytest.approx(-49.6, abs=0.5)        # RX 6,15 chosen
    assert s["const_corrected_below_uncorrected_db"] > 40 and s["pattern_suppression_db"]["median"] > 40
    assert all("Placement" in r["placement"] for r in res["rows"]["pattern"])


def test_jump_rule_stops_and_ends():
    rc, res, runner = run("scatter", FakeHat(jump_at=4), "--n", "6", "--modes", "const")
    assert rc == 1 and "jump rule" in res["stop"] and runner.ends == 1 and len(runner.bursts) == 4
    assert res["stop_reading"]["levels"]["lo"] > res["rows"]["const_uncorrected"][0]["levels"]["lo"] + 4


def test_rx_clipping_stops():
    rc, res, runner = run("paths", FakeHat(rx_extra_db=60.0))
    assert rc == 1 and "clipped" in res["stop"] and runner.ends == 1


@pytest.mark.parametrize("exc", [KeyboardInterrupt(), RuntimeError("ssh")])
def test_end_on_every_way_out(exc):
    runner = FakeRunner(FakeHat(), fail_at=(2, exc))
    a = H.parse(["scatter", "--no-write", "--fake-commit", "--n", "3"])
    with pytest.raises(type(exc)):
        H.run_step(a, "scatter", H.STEPS["scatter"], runner)
    assert runner.ends == 1 and a.last_result["stop"].startswith("interrupted")


def test_drift_on_the_fake():
    rc, res, _ = run("drift", FakeHat(), "--minutes", "3", "--interval-s", "60")
    s = res["summary"]
    assert rc == 0 and len(s["series"]) == 3 and s["suppression_db"]["median"] > 40 and s["temp_c"]["median"] == 41.0


@pytest.mark.parametrize("quant,expect", [(None, "two's complement"), ("floor8", "two's complement")])
def test_dacfmt_on_the_fake(quant, expect):
    rc, res, _ = run("dacfmt", FakeHat(quant=quant), "--repeats", "1")
    assert rc == 0 and res["summary"]["verdicts"][0].startswith(expect)
    half = res["summary"]["I_half_lsb_minus_over_plus_db"]["median"]
    assert half == pytest.approx(0.0 if quant is None else 20 * math.log10(1.5), abs=0.3)
    assert res["rows"][0]["pred_j1_dbm"] <= -30


@pytest.mark.parametrize("quant,q", [(None, 1), ("floor8", 8)])
def test_dacstep_on_the_fake(quant, q):
    rc, res, runner = run("dacstep", FakeHat(quant=quant), "--k-max", "16")
    assert rc == 0 and len(runner.bursts) == 2 * 5
    for ax in ("I", "Q"):
        assert res["summary"][ax]["quantum_steps"] == q, res["summary"][ax]


def test_image_on_the_fake():
    rc, res, runner = run("image", FakeHat(imb_db=0.3, imb_deg=2.0))
    s = res["summary"]
    assert rc == 0 and len(runner.bursts) == 52
    assert s["image_db_uncorrected"][0] == pytest.approx(-20 * math.log10(abs(10 ** (0.3 / 40) - 10 ** (-0.3 / 40) * np.exp(1j * math.radians(2.0)))
                                                                         / abs(10 ** (0.3 / 40) + 10 ** (-0.3 / 40) * np.exp(-1j * math.radians(2.0)))), abs=0.3)
    assert s["image_db_best_reading"] > s["image_db_uncorrected"][0] + 15
    assert s["fit_min_at"][0] == pytest.approx(-0.3, abs=0.05) and s["fit_min_at"][1] == pytest.approx(-2.0, abs=0.3)


def test_tank_on_the_fake_and_its_jump_stop():
    hat = FakeHat(tank_db={0x1C: -1.0, 0x1D: 0.5})
    rc, res, runner = run("tank", hat)
    s = res["summary"]
    assert rc == 0 and len(s) == 16 and [r["txfe2"] for r in s][:2] == [0x1F, 0x17] and s[-1]["txfe2"] == 0x1F
    by = {r["txfe2"]: r for r in s}
    assert by[0x1C]["gain_db"] == pytest.approx(-1.0, abs=0.05) and by[0x1D]["gain_db"] == pytest.approx(0.5, abs=0.05)
    assert all(r["null_suppression_db"] > 30 for r in s)
    assert all(b[b.index("--txfe2") + 1] for b in runner.bursts)
    rc, res, runner = run("tank", FakeHat(tank_db={0x2F: 3.0}))
    assert rc == 1 and "jump rule" in res["stop"] and runner.ends == 1


def test_mixer_on_the_fake():
    rc, res, runner = run("mixer", FakeHat(), "--mixers", "0,1,2,3,4,5")
    s = res["summary"]
    assert rc == 0 and [r["mixer"] for r in s] == [0, 1, 2, 3, 4, 5]
    for r in s[:5]:
        assert r["tone_step_db"] == pytest.approx(r["g_table_db"] - T.gain_scale_db(3, 0), abs=0.1)
        assert r["suppression_table_db"] > 40
    assert s[5]["g_table_db"] is None and s[5]["suppression_run_db"] > 30          # above code 4: c scaled with the run's own step

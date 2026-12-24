# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0090 H3 (bench/hat_0090_lime.py): refusals, the points and the chip LO arithmetic, the droop / alias-rejection arithmetic on synthetic captures
(g3_analyse.py on synthetic I2S files), and whole runs against a fake Lime and a fake board (the Lime is muted and the board `end` runs on every way out;
the chip's TX is never touched). No hardware."""
import json
import math
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools" / "raspi-board" / "hat0084"))
import g3_analyse as G  # noqa: E402
from bench import hat_0090_lime as H  # noqa: E402

FS = 150000


# ---- refusals and plan ------------------------------------------------------------------------------------------------------------------------
def test_refusals(tmp_path):
    with pytest.raises(SystemExit, match="at least 40"):
        H.parse(["plan", "--pads-db", "30"])
    with pytest.raises(SystemExit, match="--cabling-confirmed"):
        H.parse(["run", "--pads-db", "40"])
    H.parse(["plan", "--pads-db", "40"])
    H.parse(["run", "--pads-db", "40", "--cabling-confirmed"])
    with pytest.raises(SystemExit):
        H.parse(["run", "--pads-db", "40", "--cabling-confirmed", "--repeats", "0"])
    bad = tmp_path / "cal.json"
    bad.write_text(json.dumps({"level_ok": False, "max_tone_dbm": -20.0, "rows": []}))
    with pytest.raises(SystemExit, match="did not pass"):
        H.load_group3(bad, bad)


def cal_board(max_tone=-101.3, pads=40.0, chip_dbfs=-64.27):
    cal = {"level_ok": True, "max_tone_dbm": max_tone, "pads_db": pads, "rows": [{"freq_hz": 430e6, "tone_dbm": -101.68}]}
    board = {"tones": [{"freq_mhz": 430.0, "metrics": {"tone_dbfs": chip_dbfs, "phase": 1}}]}
    return cal, board


def test_plan_predicts_j1_and_refuses_a_high_level():
    cal, board = cal_board()
    a = H.parse(["plan", "--pads-db", "40"])
    plan, pts = H.build_plan(a, cal, board)
    assert plan["predicted_j1_dbm"] == pytest.approx(-101.3) and plan["group3_chip_gain_db"] == pytest.approx(37.41, abs=0.01)
    assert plan["captures"] == len(pts) * 3 and plan["estimate_s"] > plan["captures"] * H.CAPTURE_S
    # more pads: lower; a calibration made with fewer pads than used: the difference is credited, with more it would be debited
    assert H.predicted_j1_dbm(cal, 50.0) == pytest.approx(-111.3)
    hot, board2 = cal_board(max_tone=-31.0)
    with pytest.raises(SystemExit, match="above -33"):
        H.build_plan(a, hot, board2)
    assert all(not any(w in " ".join(plan["board_steps"]) for w in ("--allow-tx", "burst", "play"))
               for _ in [0])


# ---- points -----------------------------------------------------------------------------------------------------------------------------------
def test_wrap_and_points():
    assert H.wrap_bb(10e3) == 10e3 and H.wrap_bb(-10e3) == -10e3
    assert H.wrap_bb(150e3 + 17e3) == pytest.approx(17e3) and H.wrap_bb(-150e3 - 30e3) == pytest.approx(-30e3)
    assert H.wrap_bb(80e3) == pytest.approx(-70e3) and H.wrap_bb(-100e3) == pytest.approx(50e3)
    pts = H.build_points(2)
    assert pts[0]["kind"] == pts[-1]["kind"] == "centre"
    inb = [p for p in pts if p["kind"] == "inband"]
    assert {abs(p["b_hz"]) for p in inb} == {k * 1e3 for k in H.INBAND_B_KHZ} and len(inb) == 2 * len(H.INBAND_B_KHZ)
    al = [p for p in pts if p["kind"] == "alias"]
    assert len(al) == 2 * 2 * len(H.ALIAS_B_KHZ)
    assert all(abs(p["d_hz"]) > 75e3 and H.wrap_bb(p["d_hz"]) == pytest.approx(p["b_hz"]) for p in al)
    assert {p["k"] for p in al} == {-2, -1, 1, 2} and any(p["d_hz"] == pytest.approx(150e3 + 17e3) for p in al) and any(p["d_hz"] == pytest.approx(-300e3 - 30e3) for p in al)
    assert len(H.build_points(3)) == len(pts) + 2 * len(H.ALIAS_B_KHZ)
    # every alias / transition baseband frequency has an in-band reference point (rejection needs the same b)
    ref_b = {round(p["b_hz"]) for p in inb}
    assert all(round(p["b_hz"]) in ref_b for p in pts if p["kind"] in ("alias", "transition"))
    assert H.build_points(1)[0]["d_hz"] == 10e3


def test_chip_lo_puts_the_tone_at_d():
    d = 150e3 + 17e3
    assert H.chip_lo_mhz(d) * 1e6 == pytest.approx(430.010e6 - d)
    assert H.chip_lo_mhz(10e3) == pytest.approx(430.000)                        # the centre point: chip LO = Lime LO
    assert H.chip_lo_mhz(10e3, corr_hz=-740.0) * 1e6 == pytest.approx(430.0e6 - 740.0)
    for p in H.build_points(3):
        assert 429.0 < H.chip_lo_mhz(p["d_hz"]) < 431.0                          # within X1's 428-432 MHz passband


# ---- capture analysis (g3_analyse on synthetic captures) ---------------------------------------------------------------------------------------
def write_i2s(path, x):
    scale = 2.0 ** 31
    i = np.clip(np.round(x.real * scale), -scale, scale - 1).astype("<i4")
    q = np.clip(np.round(x.imag * scale), -scale, scale - 1).astype("<i4")
    hdr = struct.pack("<IHHIBBBBQQQII", 0x46533249, 1, 64, FS, 32, 0, 0, 1, 0, len(x), 0, 0, 128).ljust(64, b"\0")
    path.write_bytes(hdr + np.stack([i, q], axis=1).tobytes())


def capture(tmp_path, b_hz, amp_dbfs, seed=1, floor_dbfs_hz=-135.5):
    n = FS
    t = np.arange(n) / FS
    sig = math.sqrt(FS * 10 ** (floor_dbfs_hz / 10) / 2)
    rng = np.random.default_rng(seed)
    x = 10 ** (amp_dbfs / 20) * np.exp(2j * np.pi * b_hz * t) + sig * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    p = tmp_path / ("c%d.i2s" % seed)
    write_i2s(p, x)
    y, h = G.read_i2s(p)
    return G.tone_metrics(y, h["rate"], abs(b_hz))


def test_levels_at_the_expected_sign_and_detection(tmp_path):
    m = capture(tmp_path, -17e3, -64.3)                                          # a tone at negative baseband: the minus window is the tone
    assert H.level_at_sign(m, -17e3) == pytest.approx(-64.3, abs=0.3) and H.level_at_sign(m, 17e3) < -100
    assert H.detected(H.level_at_sign(m, -17e3), m["floor_dbfs_hz"])
    # noise only: the reading sits at floor + 17.5 dB: never "detected"
    for seed in range(6):
        n = capture(tmp_path, 5e3, -200.0, seed=seed)
        assert not H.detected(H.level_at_sign(n, 5e3), n["floor_dbfs_hz"])
        assert H.level_at_sign(n, 5e3) - n["floor_dbfs_hz"] == pytest.approx(H.NOISE_READING_DB, abs=2.0)
    # a tone 25 dB above the noise reading is detected, 20 dB is not
    w = capture(tmp_path, 5e3, -135.5 + H.NOISE_READING_DB + 25.0, seed=11)
    assert H.detected(H.level_at_sign(w, 5e3), w["floor_dbfs_hz"])


def rd(level, floor=-135.5, tone_hz=0.0):
    return {"level_dbfs": level, "floor_dbfs_hz": floor, "tone_hz": tone_hz, "detected": H.detected(level, floor)}


def synthetic_points(droop=lambda b: -0.2 * (abs(b) / 17e3) ** 2, rej=lambda d: 60.0, l0=-64.3, spread=0.1, floor=-135.5, rng=np.random.default_rng(5)):
    pts = []
    for p in H.build_points(2):
        d, b = p["d_hz"], p["b_hz"]
        if p["kind"] in ("centre", "inband"):
            lvl = l0 + droop(b)
        else:
            lvl = l0 + droop(b) - rej(d)
        pts.append(dict(p, reads=[rd(lvl + spread * rng.standard_normal(), floor) for _ in range(3)]))
    return pts


def test_droop_and_alias_arithmetic():
    droop = lambda b: -3.0 * (abs(b) / 70e3) ** 4                                # -3 dB at 70 kHz, -0.17 dB at 34 kHz.. a smooth roll-off
    an = H.analyse(synthetic_points(droop=droop, rej=lambda d: 38.0 if abs(d) < 200e3 else 44.0))
    inb = {r["b_hz"]: r for r in an["inband"]}
    assert an["reference_dbfs"] == pytest.approx(-64.3 + np.mean([droop(5e3), droop(10e3)]), abs=0.2)
    assert inb[17000]["droop_db"] == pytest.approx(droop(17e3) - np.mean([droop(5e3), droop(10e3)]), abs=0.2)
    assert inb[70000]["droop_db"] == pytest.approx(-3.0, abs=0.3) and inb[70000]["n"] == 3          # per sign: 3 repeats
    assert an["edge_17k"]["plus"]["droop_db"] == pytest.approx(inb[17000]["droop_db"], abs=0.5)
    rows = [r for r in an["rows"] if r["kind"] == "alias"]
    assert len(rows) == 20
    for r in rows:
        assert r["bound"] == "measured" and r["rejection_db"] == pytest.approx(38.0 if abs(r["d_hz"]) < 200e3 else 44.0, abs=0.5)
    assert an["alias_into_channel_min_rejection_db"] == pytest.approx(38.0, abs=0.5) and an["alias_into_channel_bound"] == "measured"
    assert an["drift"]["max_minus_min_db"] < 0.5


def test_a_rejection_beyond_the_noise_is_a_lower_bound():
    pts = synthetic_points(rej=lambda d: 90.0)                                   # the alias line is below the detection level (-64.3 - 90 = -154 dBFS)
    an = H.analyse(pts)
    rows = [r for r in an["rows"] if r["kind"] == "alias"]
    assert all(r["bound"] == "at least" and r["detected_reads"] == 0 for r in rows)
    # lower bound = in-band level minus the detection level (floor + 17.5 + 6 = -112 dBFS): about 48 dB
    assert all(r["rejection_db"] == pytest.approx(-64.3 - (-135.5 + 23.5), abs=1.5) for r in rows)
    assert an["alias_into_channel_bound"] == "at least"


def test_drift_of_the_centre_point():
    pts = synthetic_points()
    pts[-1]["reads"] = [rd(-63.0) for _ in range(3)]                             # the last centre read 1.3 dB higher: drift reported
    assert H.analyse(pts)["drift"]["max_minus_min_db"] == pytest.approx(1.3, abs=0.4)


# ---- whole runs against a fake board and a fake Lime -------------------------------------------------------------------------------------------
class Chain:
    """The decimator: level of the Lime tone at the offset d from the chip LO."""

    def __init__(self, l0=-64.3, tcxo_hz=-740.0, floor=-135.5, jump_at=None, jump_db=0.0, peak=0.002):
        self.l0, self.tcxo, self.floor, self.jump_at, self.jump_db, self.peak = l0, tcxo_hz, floor, jump_at, jump_db, peak
        self.reads, self.steps, self.env, self.rng = 0, [], [], np.random.default_rng(3)
        self.lime = {"muted": 0, "closed": 0, "started": 0, "stopped": 0, "gain_first": True}

    def response(self, d):
        """flat with a droop to -3 dB at 70 kHz, then 40 dB of rejection (folded): the alias line is below the first in-band level by this much."""
        a = abs(wrap(d))
        droop = -3.0 * (a / 70e3) ** 4
        return droop if abs(d) < 75e3 else droop - 40.0


def wrap(d):
    return (d + FS / 2) % FS - FS / 2


@pytest.fixture
def fake(monkeypatch, tmp_path):
    ch = Chain()
    cal, board = cal_board()
    (tmp_path / "cal.json").write_text(json.dumps(cal))
    (tmp_path / "board.json").write_text(json.dumps(board))
    monkeypatch.setattr(H, "OUT", tmp_path / "out")
    monkeypatch.setattr(H, "sync_up", lambda: None)
    monkeypatch.setattr(H.G3, "git_commit", lambda: "test")

    def ssh(*args, env=None, timeout=120):
        ch.steps.append(args[0])
        ch.env.append(env)
        assert args[0] in ("setup", "tone", "end"), "only the group 3 steps without any TX"
        assert not any("allow-tx" in str(x) or "tx" == str(x) for x in args)
        return 0, "PASS fake\nSUMMARY group3_%s: OK" % args[0]
    monkeypatch.setattr(H, "ssh_group3", ssh)

    def read_tone(freq_mhz, label, offset_hz):
        ch.reads += 1
        ch.env.append({"OFFSET_HZ": offset_hz})
        d = H.F_RF - freq_mhz * 1e6 + ch.tcxo                                  # the tone's offset from the chip LO incl. the TCXO difference
        b = wrap(d)
        lvl = ch.l0 + ch.response(d) + 0.1 * ch.rng.standard_normal()
        if ch.jump_at is not None and ch.reads >= ch.jump_at:
            lvl += ch.jump_db
        fl = ch.floor
        tone_hz = b
        noise_reading = fl + H.NOISE_READING_DB + 0.5 * ch.rng.standard_normal()
        lin = lambda x: 10 ** (x / 10)  # noqa: E731
        lp = 10 * math.log10(lin(lvl if b > 0 else -300) + lin(noise_reading))
        lm = 10 * math.log10(lin(lvl if b < 0 else -300) + lin(noise_reading))
        assert abs(abs(tone_hz) - offset_hz) < 3500 or lvl < -100, "the board is told where to look (OFFSET_HZ = |b|)"
        return 0, {"phase": 1 if b > 0 else -1, "tone_hz": tone_hz, "tone_dbfs": max(lp, lm), "level_plus_dbfs": lp, "level_minus_dbfs": lm, "floor_dbfs_hz": fl,
                   "peak_abs_fs": ch.peak}, "#tone"
    monkeypatch.setattr(H, "read_tone", read_tone)

    class Radio:
        def info(self):
            return {"gain": "min"}

        def mute(self):
            ch.lime["muted"] += 1

        def close(self):
            ch.lime["closed"] += 1

    class Stream:
        def __init__(self):
            ch.lime["started"] += 1

        def __enter__(self):
            return self

        def __exit__(self, *a):
            ch.lime["stopped"] += 1

    monkeypatch.setattr(H, "open_lime", lambda: (Radio(), 226400.0))
    monkeypatch.setattr(H, "start_tone", lambda radio, fs: Stream())
    ch.args = ["run", "--pads-db", "40", "--cabling-confirmed", "--cal", str(tmp_path / "cal.json"), "--board-json", str(tmp_path / "board.json"), "--repeats", "2", "--k-max", "1"]
    ch.tmp = tmp_path
    return ch


def result(fake):
    return json.loads((fake.tmp / "out" / "h3_droop_alias.json").read_text())


def test_run_measures_droop_and_alias_rejection(fake):
    assert H.main(fake.args) == 0
    d = result(fake)
    assert d["stop"] is None and d["end_ok"] and fake.steps[0] == "setup" and fake.steps[-1] == "end" and fake.reads == len(H.build_points(1)) * 2
    assert fake.lime == {"muted": 1, "closed": 1, "started": 1, "stopped": 1, "gain_first": True}
    assert d["freq_corr_hz"] == pytest.approx(-740.0, abs=2.0)                    # the TCXO offset of the first reading corrects every later LO
    an = d["analysis"]
    inb = {r["b_hz"]: r for r in an["inband"]}
    assert inb[70000]["droop_db"] == pytest.approx(-3.0, abs=0.5) and inb[17000]["droop_db"] == pytest.approx(-0.01, abs=0.3)
    rows = [r for r in an["rows"] if r["kind"] == "alias"]
    assert len(rows) == 10 and all(r["rejection_db"] == pytest.approx(40.0, abs=1.0) and r["bound"] == "measured" for r in rows)
    assert an["alias_into_channel_min_rejection_db"] == pytest.approx(40.0, abs=1.0) and "alias into the channel" in d["channel_meaning"]
    # the OFFSET_HZ of every tone step is |b| (the analysis looks around it)
    offs = [e["OFFSET_HZ"] for e in fake.env if e]
    assert min(offs) == 5000 and max(offs) == 70000
    # after the TCXO correction the baseband tone sits on its nominal frequency within the chip LO resolution
    assert all(abs(r["tone_hz"] - p["b_hz"]) < 100 for p in d["points"][1:] for r in p["reads"] if r["detected"])


def test_run_stops_when_the_level_rises(fake):
    fake.jump_at, fake.jump_db = 10, 8.0
    assert H.main(fake.args) == 1
    d = result(fake)
    assert "above the first" in d["stop"] and d["end_ok"] and fake.lime["muted"] == 1 and fake.steps[-1] == "end"
    assert "analysis" not in d and fake.reads < 20


def test_run_stops_on_a_wrong_first_reading_and_rx_peak(fake):
    fake.l0 = -40.0                                                              # 24 dB above the group 3 level: wrong cabling
    assert H.main(fake.args) == 1
    d = result(fake)
    assert "group 3 level" in d["stop"] and fake.reads == 1 and fake.lime["muted"] == 1 and fake.steps[-1] == "end"
    fake.l0, fake.peak, fake.steps = -64.3, 0.6, []
    assert H.main(fake.args) == 1
    assert "RX peak" in result(fake)["stop"] and fake.steps[-1] == "end"


def test_every_exception_mutes_the_lime_and_ends_the_board(fake, monkeypatch):
    n = {"k": 0}
    orig = H.read_tone

    def boom(*a, **k):
        n["k"] += 1
        if n["k"] == 4:
            raise KeyboardInterrupt("owner pressed ^C")
        return orig(*a, **k)
    monkeypatch.setattr(H, "read_tone", boom)
    with pytest.raises(KeyboardInterrupt):
        H.main(fake.args)
    assert fake.lime["muted"] == 1 and fake.lime["closed"] == 1 and fake.lime["stopped"] == 1 and fake.steps[-1] == "end"
    d = result(fake)
    assert "KeyboardInterrupt" in d["exception"] and d["end_ok"]


def test_board_setup_failure_ends_the_board_and_never_opens_the_lime(fake, monkeypatch):
    def ssh(*args, env=None, timeout=120):
        fake.steps.append(args[0])
        return (1 if args[0] == "setup" else 0), "FAIL setup"
    monkeypatch.setattr(H, "ssh_group3", ssh)
    assert H.main(fake.args) == 1
    assert fake.lime["started"] == 0 and fake.steps == ["setup", "end"]

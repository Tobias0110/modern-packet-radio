# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0091 L.2 (bench/hat_0091_weak.py) without hardware: seq <-> level, interleaving, the J1 limit, the threshold and its uncertainty, burst counting
inside a capture window, the way out of `run` (fake Lime and board), and a decode / alignment smoke test on a synthetic capture."""
import math
import os
from pathlib import Path

import numpy as np
import pytest

from bench import hat_0091_weak as W

REPO = Path(__file__).resolve().parents[1]
from sim.iqloop import layer as L

HAVE_SERVER = L.available()


def fake_man(n_levels=4, reps=2, burst_s=0.1, gap_s=0.03, mode="qpsk"):
    fs = W.CORE_RATE
    n = int(burst_s * fs)
    pos, ncyc = W.cycle_layout([n] * (n_levels * reps), fs, gap_s)
    m = W.MODES[mode]
    return {"mode": mode, "mode_id": m["id"], "ladder_mode": m["mode"], "user_bytes": m["user"], "fs": fs, "cycle_n": ncyc, "cycle_s": ncyc / fs, "n_levels": n_levels,
            "reps": reps, "levels_rel_db": list(range(n_levels)), "centre_dbfs": -30.0, "levels_dbfs": [-30.0 + i for i in range(n_levels)], "peak_fs": 0.1,
            "bursts": [{"idx": i, "level": i % n_levels, "seq": W.seq_encode(m["id"], i), "start": a, "end": b} for i, (a, b) in enumerate(pos)]}


# ---- seq, levels, interleaving ---------------------------------------------------------------------------------------------------------------------
def test_seq_level_mapping_round_trips():
    seen = set()
    for mid in range(3):
        for idx in range(64):
            s = W.seq_encode(mid, idx)
            assert 0 <= s < 0x10000 and s not in seen
            seen.add(s)
            assert W.seq_decode(s, 8) == (mid, idx, idx % 8)
    assert W.seq_decode(0x0123, 8) is None and W.seq_decode(0x8000, 8) is None
    with pytest.raises(ValueError):
        W.seq_encode(0, 256)


def test_interleaving_every_level_in_every_cycle():
    man = fake_man(8, 3)
    levels = [b["level"] for b in man["bursts"]]
    assert levels == [i % 8 for i in range(24)]
    # consecutive bursts never share a level, each cycle holds every level `reps` times
    assert all(levels[i] != levels[i + 1] for i in range(23))
    assert all(levels.count(l) == 3 for l in range(8))


def test_cyc_blocks_wrap_phase_continuous():
    x = np.arange(10, dtype=np.complex64)
    g = W.cyc_blocks(x, block=4)
    got = np.concatenate([next(g)[1] for _ in range(5)])
    assert list(got.real) == [i % 10 for i in range(20)]


# ---- limits ----------------------------------------------------------------------------------------------------------------------------------------
def test_j1_prediction_and_refusals():
    # the calibration point: tone RMS -12 dBFS, minimum gain, 40 dB pads -> -101.68 dBm (+3 dB for the peak)
    assert W.j1_peak_dbm(-12.0, 0.0, 0.0, 40.0) == pytest.approx(-101.68 + 3.0)
    assert W.j1_peak_dbm(-12.0, 10.0, 0.0, 40.0) == pytest.approx(-101.68 + 3.0 + 10.0)
    assert W.j1_peak_dbm(-12.0, 0.0, 0.0, 30.0) == pytest.approx(-101.68 + 3.0 + 10.0)      # less pads, more signal
    c = {"qpsk": -34.0, "ack": -34.0, "qam64": -14.0}
    rows = W.check_j1(c, W.LEVELS_DB, ["qpsk", "qam64"], 0.0, 0.0, 40.0)
    assert rows["qam64"] < W.TOOL_CAP_J1_DBM


def test_cap_reached_with_gain():
    with pytest.raises(SystemExit, match="cap"):
        W.check_j1({"qpsk": -12.0}, [0.0], ["qpsk"], 45.0, 0.0, 40.0)
    with pytest.raises(SystemExit, match="project limit"):
        W.check_j1({"qpsk": -12.0}, [0.0], ["qpsk"], 80.0, 0.0, 40.0)
    W.check_j1({"qpsk": -12.0}, [0.0], ["qpsk"], 30.0, 0.0, 40.0)                           # -68.7: fine


def test_plan_refuses_and_run_requires_confirmation(tmp_path, monkeypatch):
    monkeypatch.setattr(W, "OUT", tmp_path)
    a = W.parse(["run", "--modes", "qpsk", "--states", "A", "--lime-gain", "60"])
    with pytest.raises(SystemExit):
        W.do_plan(a, mans={"qpsk": fake_man()}, write=False)
    a = W.parse(["run", "--modes", "qpsk", "--states", "A"])
    with pytest.raises(SystemExit, match="cabling-confirmed"):
        W.do_run(a)
    with pytest.raises(SystemExit):
        W.parse(["plan", "--centre-dbfs", "nope=1"])


def test_only_floor_and_idle_states():
    with pytest.raises(SystemExit):
        W.check_states(["E"])
    W.check_states(["A", "B", "C", "D7"])


# ---- statistics ------------------------------------------------------------------------------------------------------------------------------------
def test_threshold_interpolation_and_bound_status():
    lv = [0, 1, 2, 3, 4]
    sent = [100] * 5
    fail = [90, 50, 20, 5, 0]               # PER .9 .5 .2 .05 0: crosses .10 between level 2 (.2) and 3 (.05): 2 + 1*(.2-.1)/(.2-.05)
    t, st = W.threshold_point(lv, fail, sent)
    assert st == "ok" and t == pytest.approx(2 + 0.1 / 0.15)
    assert W.threshold_point(lv, [5, 4, 3, 2, 1], sent) == (0.0, "below_range")
    assert W.threshold_point(lv, [100, 90, 80, 70, 60], sent)[1] == "above_range"
    assert W.threshold_point(lv, [0] * 5, [0] * 5)[1] == "nodata"


def test_threshold_is_monotone_robust_and_uncertainty_sensible():
    lv = np.arange(8.0)
    sent = np.full(8, 200)
    fail = np.array([190, 150, 70, 30, 35, 6, 1, 0])        # a non-monotone point (35 after 30)
    t, st = W.threshold_point(lv, fail, sent)
    assert st == "ok" and 4.0 < t < 6.0
    r = W.threshold(lv, fail, sent)
    assert r["threshold"] == pytest.approx(t) and 0.05 < r["sd"] < 1.0
    r2 = W.threshold(lv, fail, np.full(8, 2000) * 1)        # more data than failures-scaled: only checks that the call works
    assert r2["status"] in ("ok", "above_range", "below_range")
    # ten times more bursts at the same PER -> sd about sqrt(10) smaller
    big = W.threshold(lv, fail * 10, sent * 10)
    assert big["sd"] < r["sd"] / 2


def test_delta_threshold_sign_uncertainty_and_bounds():
    a = {"threshold": 3.0, "status": "ok", "sd": 0.3}
    b = {"threshold": 4.5, "status": "ok", "sd": 0.4}
    d = W.delta_threshold(a, b)
    assert d["delta_db"] == pytest.approx(1.5) and d["sd_db"] == pytest.approx(0.5) and d["note"] is None
    d = W.delta_threshold(a, {"threshold": 7.0, "status": "above_range", "sd": None})
    assert d["delta_db"] == pytest.approx(4.0) and d["sd_db"] is None and "bound" in d["note"]
    assert W.delta_threshold(a, {"threshold": None, "status": "nodata", "sd": None})["delta_db"] is None


def test_wilson_interval():
    lo, hi = W.wilson(0, 200)
    assert lo == 0.0 and 0.015 < hi < 0.02
    lo, hi = W.wilson(100, 200)
    assert lo == pytest.approx(0.431, abs=0.005) and hi == pytest.approx(0.569, abs=0.005)
    assert W.wilson(0, 0) == (0.0, 1.0)


# ---- counting bursts inside a capture window ------------------------------------------------------------------------------------------------------
def test_burst_windows_count_only_whole_bursts_with_guard():
    man = fake_man(4, 2)                                   # 8 bursts, 130 ms each with the gap: cycle about 1.04 s
    Tc = man["cycle_s"]
    wins = W.burst_windows(man, 0.0, 10.0)
    # 10 s capture, 50 ms guard: about 9.9 s / Tc cycles of 8 bursts, every window wholly inside
    assert all(w[3] >= W.GUARD_S and w[4] <= 10.0 - W.GUARD_S for w in wins)
    assert abs(len(wins) - 8 * (10.0 - 0.1) / Tc) <= 8
    per_level = [sum(1 for w in wins if w[1] == l) for l in range(4)]
    assert max(per_level) - min(per_level) <= 2
    # a window of exactly one burst: the burst at 30 ms .. 130 ms is cut by the guard, the next one fits
    w1 = W.burst_windows(man, 0.0, 0.40, guard=0.0)
    assert [w[0] for w in w1][:2] == [0, 1] and all(w[4] <= 0.40 for w in w1)
    w2 = W.burst_windows(man, 0.0, 0.40, guard=0.05)
    assert 0 not in [w[0] for w in w2]
    # the phase shifts which burst is first: capture time 0 = stream time `phase`
    ph = man["bursts"][3]["start"] / man["fs"] - 0.02
    w3 = W.burst_windows(man, ph, 3.0)
    assert w3[0][0] == 3 + 0 and w3[0][3] == pytest.approx(0.02) or w3[0][3] >= W.GUARD_S


def test_coarse_phase_from_header_events_and_count_capture():
    man = fake_man(4, 2)
    fs = man["fs"]
    true_phase = 0.4321
    ev = []
    for b in man["bursts"][:6]:
        t = (b["start"] / fs - true_phase) % man["cycle_s"]
        ev.append({"seq": b["seq"], "start": int(t * W.CORE_RATE) + 40})        # 40 samples of decode bias
    ev.append({"seq": 0x9999, "start": 12345})                                  # not ours: ignored
    ph, n = W.coarse_phase(ev, man)
    assert n == 6 and ph == pytest.approx(true_phase, abs=0.002)
    wins = W.burst_windows(man, ph, 5.0)
    got = [(w[2], w[3]) for w in wins if w[1] == 3]
    sent, ok = W.count_capture(wins, 4, got)
    assert ok[3] == sent[3] > 0 and ok[0] == 0 and sum(sent) == len(wins)
    assert W.coarse_phase([], man) == (None, 0)
    # the seq repeats every cycle: a decode in one cycle does not count the same burst of another cycle
    w0 = [w for w in wins if w[0] == 3]
    assert len(w0) >= 4
    s1, o1 = W.count_capture(wins, 4, [(w0[1][2], w0[1][3] + 0.004)])
    assert sum(o1) == 1 and o1[3] == 1


def synth_capture(man, phase, t_cap=5.0, snr_amp=0.05, rate=W.RATE, seed=1):
    """On-off bursts of unit-power noise-like content at the stream's burst positions (what the power refinement sees), plus a floor."""
    rng = np.random.default_rng(seed)
    n = int(t_cap * rate)
    x = 0.01 * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    for b in man["bursts"]:
        for m in range(-2, int(t_cap / man["cycle_s"]) + 3):
            t0, t1 = b["start"] / man["fs"] - phase + m * man["cycle_s"], b["end"] / man["fs"] - phase + m * man["cycle_s"]
            a, e = int(t0 * rate), int(t1 * rate)
            if e > 0 and a < n:
                a, e = max(a, 0), min(e, n)
                x[a:e] += snr_amp * (rng.standard_normal(e - a) + 1j * rng.standard_normal(e - a))
    return x


def test_power_refinement_and_level_power():
    man = fake_man(4, 2)
    true_phase = 0.3377
    x = synth_capture(man, true_phase)
    ph = W.refine_phase(x, man, true_phase + 0.006)
    assert ph == pytest.approx(true_phase, abs=0.0006)
    wins = W.burst_windows(man, ph, len(x) / W.RATE)
    lp, gp = W.level_power(x, man, wins)
    p_burst = lp[0][0] / lp[0][1]
    assert p_burst == pytest.approx(2 * 0.05 ** 2 + 2 * 0.01 ** 2, rel=0.1)
    assert gp[0] / gp[1] == pytest.approx(2 * 0.01 ** 2, rel=0.1)


def test_expected_sent_for_unaligned_capture():
    man = fake_man(4, 2)
    es = W.expected_sent(man, 10.0)
    assert len(es) == 4 and abs(es[0] - 2 * 9.9 / man["cycle_s"]) <= 1


def toy_row(label, state, fails, n=100, mode="qpsk", power=1.0):
    return {"label": label, "mode": mode, "state": state, "align": "header", "sent": [n] * 4, "cpp_ok": [n - f for f in fails], "py_ok": None,
            "level_power": {str(i): [power * 10 ** (i / 10), 10] for i in range(4)}, "gap_power": [0.1, 100]}


def test_label_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(W, "OUT", tmp_path / "out")
    monkeypatch.setattr(W, "CAPS", tmp_path / "caps")
    assert W.run_path("") == tmp_path / "out" / "weak_run.json"
    assert W.run_path("hi") == tmp_path / "out" / "weak_run_hi.json"
    assert W.decode_path("hi") == tmp_path / "caps" / "weak_decode_hi.json"
    assert W.decode_path("") == tmp_path / "caps" / "weak_decode.json"
    assert W.caps_dir("hi") == tmp_path / "caps" / "hi" and W.caps_dir("") == tmp_path / "caps"
    assert W.manifest_path("qpsk", "hi") == tmp_path / "caps" / "hi" / "stream_qpsk.json"
    assert W.stream_path("qpsk") == tmp_path / "caps" / "stream_qpsk.npy"
    with pytest.raises(SystemExit):
        W.parse(["run", "--label", "a/b"])
    assert W.parse(["summary", "--labels", "x,y"]).labels == ["x", "y"] and W.parse(["summary", "--label", "x"]).labels == ["x"] and W.parse(["summary"]).labels == [""]


def test_run_writes_labelled_files_and_decode_jobs(dirs):
    r, radio = FakeRunner(dirs), FakeRadio()
    mans = {"qpsk": (np.zeros(100, np.complex64), fake_man(8, 4))}
    a = W.parse(["run", "--modes", "qpsk", "--states", "A", "--rounds", "1", "--bursts", "5", "--cabling-confirmed", "--label", "lowA"])
    assert W.do_run(a, r, lambda g: (radio, W.CORE_RATE, 0.0), mans) == 0
    assert (dirs / "out" / "weak_run_lowA.json").exists() and not (dirs / "out" / "weak_run.json").exists()
    run = __import__("json").loads((dirs / "out" / "weak_run_lowA.json").read_text())
    assert run["label"] == "lowA"
    assert list((dirs / "caps" / "lowA" / "qpsk").glob("A_r0_c0/cap_*.i2sf"))
    jobs = W.decode_jobs(run, False, 10.0, "lowA")
    assert jobs and all(str(dirs / "caps" / "lowA") in j[0] and j[8] == "lowA" and j[7] == str(dirs / "caps" / "lowA") and j[9] == "none" for j in jobs)


def test_pooled_delta_is_in_absolute_level_not_index():
    # state A swept around 0 dBFS (levels -1.5 .. +1.5, centre 0), states B swept 20 dB higher (centre 20): same level index, 20 dB apart in absolute level.
    mA = fake_man(4, 2)
    mA["levels_dbfs"] = [-1.5, -0.5, 0.5, 1.5]
    mB = fake_man(4, 2)
    mB["levels_dbfs"] = [18.5, 19.5, 20.5, 21.5]
    rows = [toy_row("a", "A", [50, 20, 5, 0]), toy_row("b", "B", [90, 50, 20, 5])]
    s = W.summarise(rows, {"a": {"qpsk": mA}, "b": {"qpsk": mB}}, {"a": {"lime_gain": 0, "lime_min_gain": 0, "pads_db": 40}, "b": {"lime_gain": 0, "lime_min_gain": 0, "pads_db": 40}})
    th = s["modes"]["qpsk"]["thresholds"]["cpp"]
    tA = -0.5 + (0.2 - 0.1) / 0.15                                              # between -0.5 (PER .2) and 0.5 (.05)
    tB = 20.5 + (0.2 - 0.1) / 0.15                                              # between 20.5 (.2) and 21.5 (.05)
    assert th["A"]["threshold"] == pytest.approx(tA) and th["B"]["threshold"] == pytest.approx(tB)
    d = s["modes"]["qpsk"]["delta"]["cpp"]["B"]
    assert d["delta_db"] == pytest.approx(tB - tA) and d["delta_db"] > 20          # by index it would be 0
    assert s["modes"]["qpsk"]["states"]["B"]["levels"][0]["j1_dbm"] == pytest.approx(18.5 - 101.68 + 12.0)


def test_lime_gain_enters_the_absolute_axis_and_labels_pool_at_equal_levels():
    m1, m2 = fake_man(4, 2), fake_man(4, 2)
    m1["levels_dbfs"] = [-10.0, -9.0, -8.0, -7.0]
    m2["levels_dbfs"] = [-20.0, -19.0, -18.0, -17.0]                              # + 10 dB of Lime gain: the same absolute levels
    runs = {"x": {"lime_gain": 0.0, "lime_min_gain": 0.0}, "y": {"lime_gain": 10.0, "lime_min_gain": 0.0}}
    rows = [toy_row("x", "A", [50, 20, 5, 0]), toy_row("y", "A", [50, 20, 5, 0], n=50)]
    s = W.summarise(rows, {"x": {"qpsk": m1}, "y": {"qpsk": m2}}, runs)
    lv = s["modes"]["qpsk"]["states"]["A"]["levels"]
    assert [r["level_abs_dbfs"] for r in lv] == [-10.0, -9.0, -8.0, -7.0]       # y's -20 .. -17 at +10 dB of gain: the same absolute levels, pooled
    assert lv[0]["sent"] == 150 and lv[0]["cpp_ok"] == 50 and lv[0]["cpp_per"] == pytest.approx(2 / 3)


# ---- the way out of run -----------------------------------------------------------------------------------------------------------------------------
class FakeRadio:
    def __init__(self):
        self.muted = self.closed = False

    def mute(self):
        self.muted = True

    def close(self):
        self.closed = True


class FakeStream:
    log = []

    def __init__(self, radio, x):
        FakeStream.log.append("start")

    def __exit__(self, *a):
        FakeStream.log.append("stop")


class FakeRunner:
    def __init__(self, tmp, fail=None, interrupt=False):
        self.ends, self.fail, self.interrupt, self.tmp = 0, fail, interrupt, tmp
        self.calls = []

    def setup_offset(self, res, rx, offset):
        self.calls.append(("setup", tuple(rx), offset))
        return 546

    def clear(self):
        pass

    def sync_file(self, rel):
        pass

    def rxfloor(self, args, timeout=120):
        self.calls.append(("rxfloor", tuple(args)))
        return (1, "FAIL x") if self.fail == "rxfloor" else (0, "Placement: fake\nPASS floor")

    def play(self, args, timeout):
        return 0, ["Placement: fake"]

    def fetch(self, dest):
        if self.interrupt:
            raise KeyboardInterrupt
        dest.mkdir(parents=True, exist_ok=True)
        import i2s_file
        rng = np.random.default_rng(0)
        for i in range(20):
            i2s_file.write_frames(str(dest / ("cap_%03d.i2sf" % i)), 0.01 * (rng.standard_normal(2000) + 1j * rng.standard_normal(2000)), W.RATE, order="iq", fmt="s32msb")
        return sorted(dest.glob("cap_*.i2sf"))

    def end(self, res):
        self.ends += 1
        return True


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(W, "OUT", tmp_path / "out")
    monkeypatch.setattr(W, "CAPS", tmp_path / "caps")
    monkeypatch.setattr(W, "start_stream", lambda radio, x: FakeStream(radio, x))
    FakeStream.log = []
    return tmp_path


def run_args():
    a = W.parse(["run", "--modes", "qpsk", "--states", "A", "--rounds", "1", "--bursts", "5", "--cabling-confirmed"])
    return a


def run_fake(dirs, runner, radio):
    mans = {"qpsk": (np.zeros(100, np.complex64), fake_man(8, 4))}
    a = run_args()
    return a, W.do_run(a, runner, lambda g: (radio, W.CORE_RATE, 0.0), mans)


def test_run_passes_and_cleans_up(dirs):
    r, radio = FakeRunner(dirs), FakeRadio()
    a, rc = run_fake(dirs, r, radio)
    assert rc == 0 and a.last_result["stop"] is None
    assert FakeStream.log == ["start", "stop"] and radio.muted and radio.closed and r.ends == 1
    assert r.calls[0] == ("setup", W.LO.RX_WEAK, 0) and r.calls[1][0] == "rxfloor"
    assert "--save" in r.calls[1][1] and "1" in r.calls[1][1]                 # the weak-signal gain (1, 15)
    assert (dirs / "out" / "weak_run.json").exists()


def test_stoprun_mutes_closes_and_ends(dirs):
    r, radio = FakeRunner(dirs, fail="rxfloor"), FakeRadio()
    a, rc = run_fake(dirs, r, radio)
    assert rc == 1 and "rxfloor" in a.last_result["stop"]
    assert FakeStream.log == ["start", "stop"] and radio.muted and radio.closed and r.ends == 1


def test_keyboard_interrupt_mutes_closes_and_ends(dirs):
    r, radio = FakeRunner(dirs, interrupt=True), FakeRadio()
    with pytest.raises(KeyboardInterrupt):
        run_fake(dirs, r, radio)
    assert FakeStream.log == ["start", "stop"] and radio.muted and radio.closed and r.ends == 1
    assert "interrupted" in __import__("json").loads((dirs / "out" / "weak_run.json").read_text())["stop"]


def test_wrong_lime_rate_and_clipping_stop(dirs):
    r, radio = FakeRunner(dirs), FakeRadio()
    mans = {"qpsk": (np.zeros(100, np.complex64), fake_man(8, 4))}
    a = run_args()
    rc = W.do_run(a, r, lambda g: (radio, 192000.0, 0.0), mans)
    assert rc == 1 and "192000" in a.last_result["stop"] and radio.closed and r.ends == 1
    assert FakeStream.log == []                                                  # no stream was started


# ---- decode / alignment smoke on a synthetic capture (C++ TX build -> 150 kS/s -> noise -> C++ receiver) -----------------------------
@pytest.mark.skipif(not HAVE_SERVER, reason="modem_native not built")
def test_decode_smoke_alignment_and_counts(tmp_path, monkeypatch):
    from scipy.signal import resample_poly
    from sim.iqloop import layer as S
    levels = [0.0, 3.0]
    with S.LayerServer(None, W.RATE, 4096, 10.0) as srv:
        x, man = W.build_mode(srv, "ack", {"ack": -12.0}, levels, 2)
        t_start = 0.337                                                           # capture starts here in the stream
        n = int(man["cycle_n"] * 3)
        cyc = np.tile(x, 4)[int(t_start * man["fs"]):int(t_start * man["fs"]) + n]
        y = resample_poly(cyc.astype(np.complex128), 375, 566)
        rng = np.random.default_rng(5)
        y = np.r_[np.zeros(3000), y, np.zeros(3000)]
        y = y + 0.0005 * (rng.standard_normal(len(y)) + 1j * rng.standard_normal(len(y)))
        with S.LayerServer(None, W.RATE, 4096, 10.0) as rx:
            ev = W.cpp_events(y, rx)
    hdr, got, stat = W.cpp_result(ev, man["n_levels"], man["mode_id"], man["user_bytes"])
    assert len(got) >= 10, stat
    got_py = W.py_result(y, man["n_levels"], man["mode_id"], man["user_bytes"])
    row = W.analyse_capture(y, man, hdr, got, got_py)
    assert row["align"] == "header"
    # capture time 0 = stream time t_start - 3000 / RATE, i.e. phase = t_start - 0.02 (mod cycle)
    want = (t_start - 3000 / W.RATE) % man["cycle_s"]
    d = (row["phase"] - want + man["cycle_s"] / 2) % man["cycle_s"] - man["cycle_s"] / 2
    assert abs(d) < 0.003
    assert sum(row["sent"]) >= 8 and row["cpp_ok"] == row["sent"]
    assert sum(row["py_ok"]) >= sum(row["sent"]) - 2             # the Python receiver may miss a burst at a capture edge
    p = {int(k): v for k, v in row["level_power"].items()}
    assert p[1][0] / p[1][1] > p[0][0] / p[0][1]                      # the +3 dB level is stronger (burst power per level)


def test_dc_block_variants():
    rng = np.random.default_rng(3)
    n = 30000
    sig = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) * 1e-3
    x = sig + 0.05 * np.exp(1j * 0.3) + 0.01 * np.linspace(0, 1, n)       # a line plus a slow wander
    assert np.array_equal(W.dc_block(x, "none"), x)
    assert abs(np.mean(W.dc_block(x, "mean"))) < 1e-12
    y = W.dc_block(x, "ma10")[3000:-3000]
    assert abs(np.mean(y)) < 1e-4 and abs(np.std(y) / np.std(sig) - 1) < 0.01

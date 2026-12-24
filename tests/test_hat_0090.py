# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0090 H1 (HAT group 6a, bench/hat_0090.py) without hardware: the limits and the scale, the board play step's file check, a fake board
whose 'chip' adds the leakage that the correction cancels, the fetch, the jump / clipping stops, the board `end` on every way out, and both
receivers on the fake captures."""
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from bench import hat_0090 as M

REPO = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not __import__("sim.iqloop.layer", fromlist=["x"]).available(), reason="modem_native not built")


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(M, "FILES", tmp_path / "files")
    monkeypatch.setattr(M, "CAPS", tmp_path / "caps")
    monkeypatch.setattr(M, "OUT", tmp_path / "out")
    return tmp_path


def args(cmd, *extra):
    return M.build_parser().parse_args([cmd, "--modes", "0,10", "--bursts", "4", "--starts", "2", "--fake-commit", "--no-write", *extra])


def test_plan_keeps_every_row_inside_the_j1_limit(dirs):
    a = args("plan")
    p = M.do_plan(a)
    assert p["rows"] and 0 < p["scale"] <= 1
    for r in p["rows"]:
        assert r["pred_j1_peak_dbm"] <= M.T.J1_LIMIT_DBM
        assert r["pred_j2_peak_dbm"] <= M.J2_TARGET_DBM + 1e-9
        assert r["rx_peak_dbfs"] <= M.H.RX_PEAK_TARGET_DBFS
    # the corrected working point is the binding row (c in phase with the leakage: the worst case)
    worst = max(p["rows"], key=lambda r: r["pred_j2_peak_dbm"])
    assert worst["condition"] == "corr"


def test_scale_respects_the_clip_and_the_limit():
    c0 = 0.4 - 0.35j
    s = M.choose_scale(c0, 0.6, 0.47)
    for cd in M.CONDITIONS:
        assert M.prediction(cd, c0, s * 0.6) <= M.J2_TARGET_DBM + 1e-6
        c = M.correction(cd, c0)
        assert s * 0.47 + max(abs(c.real), abs(c.imag)) <= M.CLIP_FS + 1e-9
    assert M.prediction("corr", c0, min(1.0, s * 1.01) * 0.6) > M.J2_TARGET_DBM - 0.2      # bisection lands on the limit


def test_built_file_passes_the_board_check(dirs):
    M.do_build(args("build", "--conditions", "corr,lowest"))
    sys.path.insert(0, str(REPO / "tools" / "raspi-board" / "hat0088"))
    import txcal_stream as S
    for cd in ("corr", "lowest"):
        for m in (0, 10):
            d = S.check_file(str(M.file_path(cd, m)))
            man = json.loads(M.manifest_path(cd, m).read_text())
            assert d["peak_comp_fs"] <= 0.98 and d["seconds"] <= 10
            assert abs(d["seconds"] - man["seconds"]) < 1e-9
    r = subprocess.run([sys.executable, str(REPO / "tools/raspi-board/hat0088/txcal_stream.py"), "--check", str(M.file_path("corr", 0))],
                       capture_output=True, text=True)
    assert r.returncode == 0 and json.loads(r.stdout)["frames"] > 0


def test_predict_raised_limit_needs_the_fsu_cabling():
    tool = str(REPO / "tools" / "sx1255_txcal.py")
    base = [sys.executable, tool, "predict", "--dac-gain", "3", "--mixer-gain", "4", "--tone-dbfs", "-3", "--pred-dbm", "15"]
    assert subprocess.run(base, capture_output=True).returncode == 2                                  # +15 dBm: above +10
    assert subprocess.run(base + ["--j2-limit-dbm", "20"], capture_output=True).returncode == 2       # without --fsu-cabling
    assert subprocess.run(base + ["--j2-limit-dbm", "20", "--fsu-cabling"], capture_output=True).returncode == 0
    assert subprocess.run(base + ["--j2-limit-dbm", "25", "--fsu-cabling"], capture_output=True).returncode == 2   # above +22


class FakeBoard:
    """The chip as the cable loop shows it: the stream minus nothing (the correction c is in the file) plus the leakage L (which c cancels in
    the corrected conditions), a fractional delay, a gain, the RX's own DC, noise, shifted up by the LO difference."""

    def __init__(self, c0, leak_scale=1.0, jump_at=None, clip=False, fail_play=False):
        self.c0, self.leak_scale, self.jump_at, self.clip, self.fail_play = c0, leak_scale, jump_at, clip, fail_play
        self.ends, self.played, self.setups = 0, [], 0
        self.rng = np.random.default_rng(3)

    def setup(self, res, rx):
        self.setups += 1
        res["delta_words"] = 546          # 20 kHz: 546 * 256 / 2^20 cycles per sample = 0.1333
        return True

    def sync_file(self, rel):
        pass

    def play(self, a, timeout):
        self.played.append(a)
        if self.fail_play:
            return 1, ["FAIL burst"]
        self.last = a
        return 0, ["Placement: fake", "PASS starts"]

    def fetch(self, dest):
        a = self.last
        f = a[a.index("--file") + 1]
        p = REPO / f if not os.path.isabs(f) else Path(f)
        p = M.FILES / Path(f).name
        hdr, w = M.I2SF.read_file(str(p))
        x = M.I2SF.to_complex(w, hdr)
        gain = (int(a[a.index("--dac-gain") + 1]), int(a[a.index("--mixer-gain") + 1]))
        leak = -M.H.c_at(self.c0, gain) * self.leak_scale         # what the corrected stream cancels
        mode = int(Path(f).stem.split("_m")[1])
        g = 0.5 * (4.0 if self.jump_at == mode else 1.0)
        y = g * (x + leak)
        n = 1 << int(math.ceil(math.log2(len(y) + 2000)))
        fr = np.fft.fftfreq(n)
        y = np.fft.ifft(np.fft.fft(y, n) * np.exp(-2j * np.pi * fr * 4.6))[:len(y) + 9000]
        k = np.arange(len(y))
        y = y * np.exp(2j * np.pi * M.H_fcyc(546) * k) + 0.002 + 1e-4 * (self.rng.standard_normal(len(y)) + 1j * self.rng.standard_normal(len(y)))
        if self.clip:
            y = y * 10
        dest.mkdir(parents=True, exist_ok=True)
        for i in range(int(a[a.index("--starts") + 1])):
            M.I2SF.write_frames(str(dest / ("cap_%03d.i2sf" % i)), np.clip(y.real, -0.999, 0.999) + 1j * np.clip(y.imag, -0.999, 0.999), M.RATE,
                                order="iq", fmt="s32msb")
        return sorted(dest.glob("cap_*.i2sf"))

    def end(self, res):
        self.ends += 1
        return True


def run_fake(dirs, board, conds="corr,uncorr"):
    M.do_build(args("build", "--conditions", conds))
    a = args("run", "--conditions", conds)
    rc = M.do_run(a, board)
    return rc, a.last_result


def test_run_plays_fetches_and_ends(dirs):
    b = FakeBoard(M.stored_c0(M.BOARD_ID))
    rc, res = run_fake(dirs, b)
    assert rc == 0 and res["stop"] is None
    assert b.setups == 2 and b.ends == 3                # one end per condition plus the final one
    for cd in ("corr", "uncorr"):
        for m in ("0", "10"):
            me = res["conditions"][cd]["modes"][m]
            assert me["captures"] == 2
            assert "--pred-dbm" in me["args"] and "--starts" in me["args"]
    a = [x for x in b.played if "--dac-gain" in x][0]
    assert float(a[a.index("--pred-dbm") + 1]) - 40 <= M.T.J1_LIMIT_DBM


def test_jump_and_clip_stop_the_run_and_end_runs(dirs):
    c0 = M.stored_c0(M.BOARD_ID)
    b = FakeBoard(c0, jump_at=10)
    rc, res = run_fake(dirs, b, "corr")
    assert rc == 1 and "rose" in res["stop"] and b.ends >= 1
    b = FakeBoard(c0, clip=True)
    rc, res = run_fake(dirs, b, "corr")
    assert rc == 1 and "clipped" in res["stop"] and b.ends >= 1
    b = FakeBoard(c0, fail_play=True)
    rc, res = run_fake(dirs, b, "corr")
    assert rc == 1 and "exit" in res["stop"] and b.ends >= 1



class FakeLoopBoard(FakeBoard):
    """Task 0092 H.2: the loop mode writes snapshots cap_sKKK.i2sf and one summary cap.json (snapshot 1 with an xrun inside)."""

    def fetch(self, dest):
        a = self.last
        assert "--loop-seconds" in a and "--starts" not in a
        b = list(a)
        self.last = b[:b.index("--loop-seconds")] + ["--starts", "3"]
        caps = FakeBoard.fetch(self, dest)
        self.last = a
        for i, p in enumerate(caps):
            p.rename(dest / ("cap_s%03d.i2sf" % i))
        snaps = [{"index": i, "start_frame": i * 1000, "cycle": i, "xrun_inside": i == 1, "written": True} for i in range(3)]
        d = {"exit": 0, "wall_s": 61.0, "cycles": 86, "mlock": 1, "fifo_ok": 1, "memory_mb": 40.0, "xruns_capture": 1, "xruns_playback": 0,
             "xrun_events_dropped": 0, "xrun_events": [{"frame": 1200, "kind": "capture", "time_ns": 1, "temp_c": 50.0}], "snapshots": snaps}
        (dest / "cap.json").write_text("i2s: setup line\n" + json.dumps(d) + "\n")
        return sorted(dest.glob("cap_*.i2sf"))


def test_loop_mode_one_start_snapshots_and_xruns(dirs):
    M.do_build(args("build", "--conditions", "corr"))
    a = args("run", "--conditions", "corr", "--loop-seconds", "60", "--starts", "50")
    b = FakeLoopBoard(M.stored_c0(M.BOARD_ID))
    assert M.do_run(a, b) == 0
    res = a.last_result
    assert res["stop"] is None
    for m in ("0", "10"):
        me = res["conditions"]["corr"]["modes"][m]
        assert me["args"][me["args"].index("--loop-seconds") + 1] == "60" and "--starts" not in me["args"] and "--xrun-continue" not in me["args"]
        assert me["xrun_snapshots"] == ["cap_s001.i2sf"] and me["loop"]["xruns_capture"] == 1 and len(me["loop"]["snapshots"]) == 3
        assert me["captures"] == 3 and "burst_mean_rx_dbfs" in me

def test_pads_below_40_refused(dirs):
    with pytest.raises(SystemExit):
        M.do_run(args("run", "--pads-db", "30"), FakeBoard(0j))


def test_decode_of_fake_captures(dirs):
    b = FakeBoard(M.stored_c0(M.BOARD_ID))
    rc, res = run_fake(dirs, b, "corr,uncorr")
    assert rc == 0
    M.OUT.mkdir(parents=True, exist_ok=True)
    (M.OUT / "h1_run.json").write_text(json.dumps(res, default=str))
    a = args("decode", "--jobs", "2")
    a.no_write = False
    assert M.do_decode(a) == 0
    summ = {(r["condition"], r["mode"]): r for r in json.loads((M.OUT / "h1_summary.json").read_text())}
    assert summ[("corr", 0)]["per_cpp"] == 0 and summ[("corr", 10)]["per_cpp"] == 0
    assert summ[("corr", 0)]["per_py"] == 0 and summ[("corr", 10)]["per_py"] == 0
    assert summ[("corr", 10)]["lo_below_mean_db"] > 50            # the correction cancels the fake leakage
    assert summ[("uncorr", 10)]["lo_below_mean_db"] < 10           # the leakage is close to the mean signal at this level
    assert summ[("uncorr", 10)]["per_py"] > 0.5                    # the Python receiver has no DC removal by default (rx_v1.DC_REMOVE off)
    # task 0092 A: the C++ receiver removes a DC line (the stage and the burst regressor, MODEM_DC on by default) and so gets part of the bursts through
    # the fake leak (PER 0.5 with it, > 0.5 with MODEM_DC=0); the test is about the leak hurting the uncorrected condition, not about a PER value
    assert summ[("uncorr", 10)]["per_cpp"] > summ[("corr", 10)]["per_cpp"]
    assert summ[("corr", 10)]["evm_stream_db"] < -35


def test_play_step_text():
    import re
    sh = (REPO / "tools/raspi-board/hat0088/txcal.sh").read_text()
    step = re.search(r"^play\)\n(.*?)^rxfloor\)", sh, re.M | re.S).group(1)
    assert step.index("--check") < step.index("predict") < step.index("run_burst")
    assert step.index("pre_state") < step.index("run_burst") and step.index("tx_off_check") < step.index("run_burst")
    assert step.rindex("tx_off_check") > step.rindex("run_burst") and step.rindex("pa_row1") > step.rindex("tx_off_check")
    assert "REFUSED: --fsu-cabling with --starts" in step and "TEMP_STOP_MC" in step
    assert step.rstrip().endswith("finish txcal_play ;;")
    assert "--allow-tx" not in step                     # the TX bits only inside _burst

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Pattern generator / checker of cpp-spike/src/i2s_duplex.cpp on an in-memory loop (task 0063 item 2, no ALSA, no hardware).

Runs `i2s_duplex --selftest` (delay search, bit-error count, re-acquisition after a restart and after a slip) with the
native binary, or the cross binary under qemu-arm in the docker image nanopi-spike-cross. Skipped when neither is built
(cpp-spike/build.sh native, or the cross build; see cpp-spike/README.md).
"""
import json
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NATIVE = os.path.join(ROOT, "cpp-spike", "build", "native", "bin", "i2s_duplex")
CROSS = os.path.join(ROOT, "cpp-spike", "build", "cross", "bin", "i2s_duplex")


def _native_runs():
    if not os.path.exists(NATIVE):
        return False
    try:
        r = subprocess.run([NATIVE, "--selftest"], capture_output=True, text=True, timeout=60)
    except OSError:
        return False
    return r.returncode in (0, 1)


def _qemu_cmd():
    if not os.path.exists(CROSS) or shutil.which("docker") is None:
        return None
    try:
        r = subprocess.run(["docker", "run", "--rm", "nanopi-spike-cross", "qemu-arm", "--version"],
                           capture_output=True, timeout=20)
    except (subprocess.SubprocessError, OSError):
        return None
    if r.returncode != 0:
        return None
    return ["docker", "run", "--rm", "-v", f"{ROOT}/cpp-spike:/work", "nanopi-spike-cross", "qemu-arm",
            "-L", "/usr/arm-linux-gnueabihf", "-E", "LD_LIBRARY_PATH=/usr/lib/arm-linux-gnueabihf",
            "build/cross/bin/i2s_duplex", "--selftest"]


def _selftest():
    if _native_runs():
        return subprocess.run([NATIVE, "--selftest"], capture_output=True, text=True, timeout=60)
    cmd = _qemu_cmd()
    if cmd is None:
        pytest.skip("i2s_duplex not built (cpp-spike/build.sh native, or cross + docker image with qemu-arm)")
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120)


def test_selftest_delay_errors_reacquire():
    r = _selftest()
    assert r.returncode == 0, r.stdout + r.stderr
    lines = [json.loads(x) for x in r.stdout.splitlines() if x.startswith("{")]
    lines = [ln for ln in lines if ln["variant"] == "selftest"]
    assert {ln["format"] for ln in lines} == {"S32_LE", "S24_LE"}
    for ln in lines:
        assert ln["pass"] == 1
        assert ln["swap_ok"] == 1 and ln["delay_slots"] == 26 * 2 + 1 and ln["acquisitions"] == 4 and ln["resyncs"] == 1


def test_selftest_marker_decoder():
    """Marker pattern (task 0064): slot phase, skipped frames, bit flips, gap-mode segment end."""
    r = _selftest()
    assert r.returncode == 0, r.stdout + r.stderr
    lines = [json.loads(x) for x in r.stdout.splitlines() if x.startswith("{")]
    lines = [ln for ln in lines if ln["variant"] == "selftest_marker"]
    assert {ln["format"] for ln in lines} == {"S32_LE", "S24_LE"}
    for ln in lines:
        assert ln["pass"] == 1
        assert ln["unshifted_ok"] == ln["shifted_ok"] == ln["ch3_ok"] == ln["flip_ok"] == 1
        assert ln["gap_end_ok"] == ln["gap_dropout_ok"] == 1


# ---- task 0092 H.2: loop mode of the file mode (sim devices, built here without ALSA) ----------------------------------------------------------
import sys  # noqa: E402

import numpy as np  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "tools"))
import i2s_file as F  # noqa: E402

NP, RATE, SLOTS = 2048, 192000, 6


@pytest.fixture(scope="module")
def duplex(tmp_path_factory):
    gxx = shutil.which("g++")
    if not gxx:
        pytest.skip("no g++")
    out = tmp_path_factory.mktemp("dup") / "i2s_duplex"
    src = os.path.join(ROOT, "cpp-spike", "src")
    r = subprocess.run([gxx, "-std=c++17", "-O1", "-Wall", "-Wextra", "-I" + src, "-I" + os.path.join(ROOT, "cpp", "src"), "-DI2S_NO_ALSA",
                        os.path.join(src, "i2s_duplex.cpp"), os.path.join(ROOT, "cpp", "src", "base", "check.cpp"), "-o", str(out)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return str(out)


@pytest.fixture()
def infile(tmp_path):
    """2048 frames, zeros at the start (1100) and the end (300): the cyclic tail and the zeros after a single play are the same."""
    w = np.random.default_rng(1).integers(-2**31, 2**31 - 1, (NP, 2), dtype=np.int32)
    w[:1100] = 0
    w[-300:] = 0
    F.write_words(tmp_path / "in.i2sf", w, RATE)
    return w


def _run(duplex, tmp_path, extra, play_dev=None, cap="loop:%d" % SLOTS):
    cmd = [duplex, "--play-file", str(tmp_path / "in.i2sf"), "--cap-file", str(tmp_path / "cap.i2sf"), "--play-device", play_dev or "null",
           "--cap-device", cap, "--tail-ms", "5", "--quiet", "--summary", str(tmp_path / "sum.json")] + extra
    r = subprocess.run(cmd, capture_output=True, text=True)
    s = json.loads((tmp_path / "sum.json").read_text()) if (tmp_path / "sum.json").exists() else None
    return r, s


def test_default_single_start_unchanged(duplex, tmp_path, infile):
    r, s = _run(duplex, tmp_path, [], play_dev="file:" + str(tmp_path / "p.raw"))
    assert r.returncode == 0 and "loop_seconds" not in s and "snapshots" not in s
    h, w = F.read_file(tmp_path / "cap.i2sf")
    flat = w.reshape(-1)
    assert np.array_equal(flat[SLOTS:SLOTS + infile.size], infile.reshape(-1)) and not flat[:SLOTS].any() and not flat[SLOTS + infile.size:].any()
    played = np.fromfile(tmp_path / "p.raw", dtype="<i4")
    assert np.array_equal(played[:infile.size], infile.reshape(-1)) and not played[infile.size:].any()
    # the new options need --loop-seconds
    r, _ = _run(duplex, tmp_path, ["--xrun-continue"])
    assert r.returncode == 2


def test_loop_plays_cyclically_and_snapshots_equal_single_start(duplex, tmp_path, infile):
    r, _ = _run(duplex, tmp_path, [])
    assert r.returncode == 0
    h1, single = F.read_file(tmp_path / "cap.i2sf")
    (tmp_path / "cap.i2sf").unlink()
    r, s = _run(duplex, tmp_path, ["--loop-seconds", "0.5", "--snap-every-s", "0.1"], play_dev="file:" + str(tmp_path / "p.raw"))
    assert r.returncode == 0, r.stderr
    assert s["exit"] == 0 and s["cycles"] == 47 and s["loop_seconds"] == 0.5 and s["xrun_events"] == [] and s["mlock"] in (0, 1) and s["memory_mb"] > 0
    assert [x["start_frame"] // NP for x in s["snapshots"]] == [0, 10, 19, 29, 38] and not any(x["xrun_inside"] for x in s["snapshots"])
    played = np.fromfile(tmp_path / "p.raw", dtype="<i4").reshape(-1, 2)
    assert len(played) >= 47 * NP and np.array_equal(played[:47 * NP], np.tile(infile, (47, 1)))
    for k in (0, 1, 3):
        h, w = F.read_file(tmp_path / ("cap_s%03d.i2sf" % k))
        assert w.shape == single.shape and np.array_equal(w, single) and h["start_time_ns"] > 0 and not (h["flags"] & 2 and k == 0)
    h0, w0 = F.read_file(tmp_path / "cap.i2sf")                        # the --cap-file path = snapshot 0
    assert np.array_equal(w0, single)


def test_provoked_xrun_counted_recovered_and_continues(duplex, tmp_path, infile):
    r, _ = _run(duplex, tmp_path, [])
    _, single = F.read_file(tmp_path / "cap.i2sf")
    args = ["--loop-seconds", "0.5", "--snap-every-s", "0.1", "--provoke-xrun-at-frame", "21000"]
    r, s = _run(duplex, tmp_path, args + ["--xrun-continue"])
    assert r.returncode == 0, r.stderr
    assert s["exit"] == 0 and s["xruns_capture"] == 1 and len(s["xrun_events"]) == 1
    ev = s["xrun_events"][0]
    assert ev["kind"] == "capture" and ev["frame"] == 21120 and ev["time_ns"] > 0 and "temp_c" in ev
    assert [x["xrun_inside"] for x in s["snapshots"]] == [False, True, False, False, False]
    for k in (0, 2, 4):                                                 # unbroken snapshots, also after the recovery, equal a single start
        assert np.array_equal(F.read_file(tmp_path / ("cap_s%03d.i2sf" % k))[1], single)
    assert F.read_file(tmp_path / "cap_s001.i2sf")[0]["flags"] & 2   # FLAG_GAPS
    r, s = _run(duplex, tmp_path, args + ["--provoke-xrun-kind", "playback", "--xrun-continue"])
    assert r.returncode == 0 and s["xruns_playback"] == 1 and s["xrun_events"][0]["kind"] == "playback"
    r, s = _run(duplex, tmp_path, args)                                 # without --xrun-continue the start ends
    assert r.returncode == 3 and s["exit"] == 3 and s["xruns_capture"] == 1


def test_loop_refused_above_max_lock_mb(duplex, tmp_path, infile):
    r, s = _run(duplex, tmp_path, ["--loop-seconds", "0.5", "--snap-every-s", "0.1", "--max-lock-mb", "0.05"])
    assert r.returncode == 2 and "max-lock-mb" in r.stderr and s is None
    r, s = _run(duplex, tmp_path, ["--loop-seconds", "0.5", "--snap-every-s", "0.1"])
    assert r.returncode == 0 and 0 < s["memory_mb"] < 120

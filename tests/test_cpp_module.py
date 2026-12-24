# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""C++ module tests through pytest (task 0070 item 1): runs `cpp/build.py test` (native, ASan + UBSan, every C++ unit test and
the vector runner) for MODEM_SIMD=vext and scalar, and the armhf NEON build under qemu-arm when the docker image exists.
Skips with a message when no C++ compiler (or docker / the image) is present. The committed C++ test vectors must equal
their generator's output."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parent.parent
BUILD = REPO / "cpp" / "build.py"
IMAGE = "nanopi-spike-cross"


def _have_compiler():
    return shutil.which(os.environ.get("CXX", "g++")) is not None


def _have_image():
    if shutil.which("docker") is None:
        return False
    try:
        r = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, timeout=20)
    except (subprocess.SubprocessError, OSError):
        return False
    return r.returncode == 0


def _run(*args, timeout=600):
    r = subprocess.run([sys.executable, str(BUILD), *args, "--jobs", "4"], cwd=REPO, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout + r.stderr


@pytest.fixture(scope="session")
def asan_build(tmp_path_factory):
    """Task 0092 T (candidates 1, 3, 4): one ASan + UBSan build and test run of `cpp/build.py test --simd S` per simd and session, in its own
    directory below the pytest base temp. test_cpp_unit_tests_under_sanitizers[S] asserts on its (code, output); test_test_framework_runner takes the
    binaries of the vext build instead of compiling the identical configuration (native-asan-vext) a second time. Returns get(simd) -> (code, output, bin dir)."""
    done = {}

    def get(simd):
        if simd not in done:
            build = tmp_path_factory.mktemp(f"asan_{simd}") / "build"
            code, out = _run("test", "--simd", simd, "--build-dir", str(build))
            done[simd] = (code, out, build / f"native-asan-{simd}" / "bin")
        return done[simd]
    return get


@pytest.mark.skipif(not _have_compiler(), reason="no C++ compiler (g++ or $CXX): the C++ tests of cpp/ are not run")
@pytest.mark.parametrize("simd", ["vext", "scalar"])
def test_cpp_unit_tests_under_sanitizers(simd, asan_build):
    code, out, _ = asan_build(simd)
    assert code == 0, out[-4000:]
    assert f"MODEM_SIMD={simd}: " in out and ", 0 failed" in out
    assert f"production kernel: {simd}" in out


@pytest.mark.skipif(not _have_image(), reason=f"docker or the image {IMAGE} (cross compiler, qemu-arm) is missing: NEON tests not run")
def test_cpp_neon_build_under_qemu():
    code, out = _run("cross-test", "--simd", "neon", timeout=2400)   # 785 s alone on an idle PC (task 0097, 2026-12-20); 1 h suite load made it exceed 900 s: 3 x the idle time
    assert code == 0, out[-4000:]
    assert "production kernel: neon" in out and "x 3 fast variants" in out


def test_cpp_viterbi_vectors_are_current():
    sys.path.insert(0, str(REPO / "tools"))
    import gen_cpp_viterbi_vectors as G
    assert G.main(["--check"]) == 0


def test_cpp_fec_vectors_are_current():
    """cpp/tests/vectors/fec_codewords.json and quantiser.json (task 0070 items 2, 3) equal their generator's output."""
    sys.path.insert(0, str(REPO / "tools"))
    import gen_cpp_fec_vectors as G
    assert G.main(["--check"]) == 0


def test_cpp_tx_frame_vectors_are_current():
    """cpp/tests/vectors/tx_frame.json (task 0072 items 5a-5c: scrambler, header, payload layout, integer TX chain) equals its generator's output."""
    sys.path.insert(0, str(REPO / "tools"))
    import gen_cpp_tx_vectors as G
    assert G.main(["--check"]) == 0


def test_cpp_tx_shape_vectors_are_current():
    """cpp/tests/vectors/tx_shape.json and the two burst_tx_*.cf32 files (task 0072 items 5d-5e: mapper, pilots, shaping, bursts) equal their generator's output."""
    sys.path.insert(0, str(REPO / "tools"))
    import gen_cpp_tx_shape_vectors as G
    assert G.main(["--check"]) == 0


def test_cpp_rx_vectors_are_current():
    """cpp/tests/vectors/fft.json (task 0073 item 5b: the FFT against np.fft) equals its generator's output."""
    sys.path.insert(0, str(REPO / "tools"))
    import gen_cpp_rx_vectors as G
    from analysis import rx_v1
    from sounder import frame_v1 as F
    ref = rx_v1._HDR_REF
    assert G.main(["--check"]) == 0
    # task 0079 item 1: the generators must leave the receiver's module state as they found it (a float32 header reference left behind made
    # the in-process decode of later tests differ in the last digits from the pool workers: test_field_check.py::test_jobs_equal)
    assert rx_v1._HDR_REF is ref and np.array_equal(ref, F.pilot_values(len(rx_v1._HDR_PIL), 2))


@pytest.mark.skipif(not _have_compiler(), reason="no C++ compiler (g++ or $CXX): the C++ tests of cpp/ are not run")
def test_test_framework_runner(asan_build):
    """Task 0081 items B5/B6 (cpp-style-guide.md 9.3): the framework's own failing example reports 11 failed with exit code 1 under --isolate,
    a program without tests fails ("no tests ran"), the framework program of the migrated tests passes with and without --isolate, and an
    unknown --suite is an error at start-up."""
    # task 0092 T: the build is the shared ASan + UBSan build of test_cpp_unit_tests_under_sanitizers[vext] (the same configuration, native-asan-vext);
    # it must have compiled and linked every program (a failing unit test of that build is reported by that test, not here)
    _, build_out, b = asan_build("vext")
    assert "programs in " in build_out and (b / "modem_tests").exists() and (b / "framework_failing").exists(), build_out[-4000:]
    # 900 s: the whole ASan modem_tests --skip slow takes 307 s at the end of task 0086 and 327 s after task 0087 on the PC (task 0087 E), above the former 300 s
    run = lambda *args: subprocess.run([str(a) for a in args], cwd=REPO, capture_output=True, text=True, timeout=900)
    f = run(b / "framework_failing", "--isolate")
    assert f.returncode == 1 and "0 passed, 11 failed" in f.stdout, f.stdout[-2000:]
    e = run(b / "framework_empty")
    assert e.returncode == 1 and "no tests ran" in e.stdout + e.stderr
    for args in ((), ("--isolate",)):
        m = run(b / "modem_tests", "--skip", "slow", *args)        # task 0086: the slow-tagged sweeps run by an explicit command, not here
        assert m.returncode == 0 and " 0 failed" in m.stdout, m.stdout[-2000:]
    assert run(b / "framework_selftest").returncode == 0
    assert run(b / "modem_tests", "--suite", "NoSuchSuite").returncode == 1
    # task 0083 item A1 (framework 3.1, tags): --only / --skip TAG, SKIP lines, every registered test counted, --list with tags,
    # exit 1 when no test ran, an unknown tag and a tag equal to a suite name are errors at start-up
    total = run(b / "framework_selftest")
    assert "13 passed, 0 failed, 0 skipped" in total.stdout, total.stdout[-1000:]
    only = run(b / "framework_selftest", "--only", "slow")
    assert only.returncode == 0 and "1 passed, 0 failed, 12 skipped" in only.stdout, only.stdout[-1000:]
    skip = run(b / "framework_selftest", "--skip", "slow")
    assert skip.returncode == 0 and "SKIP Tags/a tagged test (tag slow)" in skip.stdout and "12 passed, 0 failed, 1 skipped" in skip.stdout
    listed = run(b / "framework_selftest", "--list")
    assert listed.returncode == 0 and "Checks/abort is detected [debug]" in listed.stdout and "Tags/a tagged test [slow, example]" in listed.stdout
    # task 0085 item D2: --list names every selected test with its tags; a test a tag skips stays in the list, marked "(skipped)", so the list has the
    # same lines in every build of a family. This (debug) build skips nothing by itself; --skip debug stands for a build that does.
    assert "(skipped)" not in listed.stdout and "Checks/abort is detected [debug]\n" in listed.stdout, listed.stdout[-1000:]
    listed_skip = run(b / "framework_selftest", "--list", "--skip", "debug")
    assert listed_skip.returncode == 0 and "Checks/abort is detected [debug] (skipped)\n" in listed_skip.stdout, listed_skip.stdout[-1000:]
    assert listed_skip.stdout.count("(skipped)") == 1 and len(listed_skip.stdout.splitlines()) == len(listed.stdout.splitlines())
    assert [l.replace(" (skipped)", "") for l in listed_skip.stdout.splitlines()] == listed.stdout.splitlines()
    # a test left out by --skip SUITE or --only is not listed (it is outside the selection, not skipped by a tag)
    assert "Tags/" not in run(b / "framework_selftest", "--list", "--skip", "Tags").stdout
    none = run(b / "framework_selftest", "--only", "slow", "--skip", "slow")
    assert none.returncode == 1 and "0 passed, 0 failed, 13 skipped" in none.stdout and "no tests ran" in none.stdout + none.stderr
    assert run(b / "framework_selftest", "--only", "nosuchtag").returncode == 1
    bad = run(b / "framework_bad_tag")
    assert bad.returncode == 1 and "both a suite and a tag" in bad.stdout + bad.stderr
    # the debug tests of modem_tests are tagged, not #ifdef'd: a run that skips the tag counts them as skipped
    full, nodebug = run(b / "modem_tests", "--skip", "slow"), run(b / "modem_tests", "--skip", "slow", "--skip", "debug")
    count = lambda out, word: int(re.search(rf"^(\d+) passed, (\d+) failed, (\d+) skipped", out, re.M).group({"passed": 1, "skipped": 3}[word]))
    n_debug = count(nodebug.stdout, "skipped") - count(full.stdout, "skipped")  # the MODULE_ASSERT abort tests; the number is not pinned here
    assert n_debug >= 1 and count(nodebug.stdout, "passed") + n_debug == count(full.stdout, "passed")

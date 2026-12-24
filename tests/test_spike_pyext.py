# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0054 item 5a: the trivial CPython extension of cpp-spike/pyext (native build here; cross build needs the board's sysroot)."""
import glob
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPIKE = os.path.join(ROOT, "cpp-spike")
SYSROOT = os.path.join(SPIKE, "sysroot")


def _run(args, **kw):
    return subprocess.run(args, cwd=SPIKE, capture_output=True, text=True, **kw)


@pytest.mark.skipif(not (shutil.which("g++") and shutil.which("python3-config")), reason="g++ or python3-config missing")
def test_native_extension_builds_and_checks():
    py_h = subprocess.run(["python3-config", "--includes"], capture_output=True, text=True).stdout.split()[0][2:]
    if not os.path.exists(os.path.join(py_h, "Python.h")):
        pytest.skip("Python.h missing (python3-dev)")
    # build with the interpreter that python3-config belongs to; run the check with the same python3
    r = _run(["./build.sh", "ext-native"])
    assert r.returncode == 0, r.stdout + r.stderr
    assert "pyext ok" in r.stdout and "gil_released=True" in r.stdout


def _sysroot_present():
    return bool(glob.glob(os.path.join(SYSROOT, "usr", "include", "python3.*", "Python.h")))


@pytest.mark.skipif(
    not _sysroot_present(),
    reason="sysroot missing: copy the board's python3-dev files to cpp-spike/sysroot, see cpp-spike/README.md",
)
def test_cross_extension_builds_against_board_sysroot():
    if not shutil.which("arm-linux-gnueabihf-g++"):
        pytest.skip("arm-linux-gnueabihf-g++ missing (use the Docker image, cpp-spike/README.md)")
    r = _run(["./build.sh", "ext-cross"])
    assert r.returncode == 0, r.stdout + r.stderr
    assert glob.glob(os.path.join(SPIKE, "build", "ext-cross", "spikeext.cpython-3*-arm-linux-gnueabihf.so"))


def test_cross_step_stops_with_message_without_sysroot(tmp_path):
    r = subprocess.run(["./build.sh", "ext-cross"], cwd=SPIKE, capture_output=True, text=True,
                       env={**os.environ, "SYSROOT": str(tmp_path / "empty")})
    assert r.returncode == 3
    assert "sysroot missing: copy the board's python3-dev files to cpp-spike/sysroot, see cpp-spike/README.md" in r.stderr

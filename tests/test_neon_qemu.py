# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""NEON kernel checks on the PC under qemu-user in the cross-build container (task 0062 item 4c).

Runs `bench_viterbi --check` (1000-block bit-exact check of viterbi_i16_neon against viterbi_i16) and
`bench_pipeline --check` (accuracy of the NEON fused filter against the scalar one) as static armhf binaries
through `qemu-arm` inside the docker image `nanopi-spike-cross`. Skipped when docker, the image (with qemu-arm)
or the cross binaries are missing. Build: see cpp-spike/README.md (`./build.sh cross` in the image).
"""
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMAGE = "nanopi-spike-cross"
BIN = os.path.join(ROOT, "cpp-spike", "build", "cross", "bin")


def _have_docker_qemu():
    if shutil.which("docker") is None:
        return False
    try:
        r = subprocess.run(["docker", "run", "--rm", IMAGE, "qemu-arm", "--version"],
                           capture_output=True, timeout=20)
    except (subprocess.SubprocessError, OSError):
        return False
    return r.returncode == 0


pytestmark = pytest.mark.skipif(
    not (os.path.exists(os.path.join(BIN, "bench_viterbi")) and _have_docker_qemu()),
    reason="docker image nanopi-spike-cross with qemu-arm or the cross binaries are missing")


def _run(binary):
    cmd = ["docker", "run", "--rm", "-v", f"{ROOT}/cpp-spike:/work", "-u", f"{os.getuid()}:{os.getgid()}",
           IMAGE, "qemu-arm", f"build/cross/bin/{binary}", "--check"]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=60)


def test_viterbi_neon_bitexact_under_qemu():
    r = _run("bench_viterbi")
    assert r.returncode == 0, r.stdout + r.stderr
    assert '"value":0,' in r.stdout and "bitexact_mismatch_of_1000" in r.stdout


def test_fused_neon_accuracy_under_qemu():
    r = _run("bench_pipeline")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "(NEON)" in r.stderr  # the NEON path was compiled in, not the scalar fallback

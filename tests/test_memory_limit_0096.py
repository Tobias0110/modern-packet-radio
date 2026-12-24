# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Memory limit wrapper for test programs (task 0096 F2): command lines, clean failure of a planted over-allocation, normal pass."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import memlimit  # noqa: E402

LIMIT_GIB = 0.125   # 128 MiB
ALLOC = "x = bytearray(%d << 20); print('allocated')"


def test_default_and_env(monkeypatch):
    monkeypatch.delenv("MODEM_TEST_MEM_GIB", raising=False)
    assert memlimit.default_gib() == 4.0
    monkeypatch.setenv("MODEM_TEST_MEM_GIB", "2.5")
    assert memlimit.default_gib() == 2.5


def test_command_lines():
    cg = memlimit.wrap(["prog", "a"], 4, True, cgroup=True)
    assert cg[:4] == ["systemd-run", "--user", "--scope", "-q"] and f"MemoryMax={4 << 30}" in cg and "MemorySwapMax=0" in cg and cg[-2:] == ["prog", "a"]
    assert memlimit.mechanism(True, cgroup=False) == "none"          # ulimit -v would break ASan: never used for sanitizer builds
    assert memlimit.wrap(["prog"], 4, True, cgroup=False) == ["prog"]
    if memlimit.mechanism(False, cgroup=False) == "prlimit":
        assert memlimit.wrap(["prog"], 1, False, cgroup=False) == ["prlimit", f"--as={1 << 30}", "prog"]
    assert memlimit.docker_args(4) == [f"--memory={4 << 30}b", f"--memory-swap={4 << 30}b"]
    assert "NONE" in memlimit.describe(4, True, cgroup=False) and "cgroup" in memlimit.describe(4, True, cgroup=True)


SHOW_LIMITS = ("import pathlib; c = pathlib.Path('/sys/fs/cgroup') / pathlib.Path('/proc/self/cgroup').read_text().split('::')[1].strip().lstrip('/');"
               " print('max', (c / 'memory.max').read_text().strip(), 'swap', (c / 'memory.swap.max').read_text().strip())")


@pytest.mark.skipif(not memlimit.cgroup_available(), reason="no systemd user scope on this machine")
def test_scope_carries_the_limit(capfd):
    """The scope that wraps a program has MemoryMax = the limit and no swap. (Owner 2026-12: the real kill of a planted over-allocation made
    the desktop show 'process stopped for using too much memory' on every run; that kill is the opt-in test below.)"""
    rc = memlimit.run([sys.executable, "-c", SHOW_LIMITS], LIMIT_GIB, sanitizer=True, name="limit_probe")
    out = capfd.readouterr().out
    assert rc == 0 and f"max {memlimit.limit_bytes(LIMIT_GIB)} swap 0" in out


@pytest.mark.skipif(not memlimit.cgroup_available(), reason="no systemd user scope on this machine")
def test_killed_program_is_reported_cleanly(capfd):
    rc = memlimit.run([sys.executable, "-c", "import os; os.kill(os.getpid(), 9)"], LIMIT_GIB, sanitizer=True, name="planted_test")    # a SIGKILL as the cgroup kill gives it, without a kernel OOM event
    err = capfd.readouterr().err
    assert rc != 0
    assert "test program planted_test exceeded the memory limit of 0.125 GiB (killed)" in err


@pytest.mark.skipif(not memlimit.cgroup_available() or not os.environ.get("MODEM_TEST_PLANT_OOM"),
                    reason="real kernel OOM kill of a planted allocation: opt-in (MODEM_TEST_PLANT_OOM=1), it raises a desktop notice")
def test_planted_over_allocation_fails_cleanly(capfd):
    rc = memlimit.run([sys.executable, "-c", ALLOC % 384], LIMIT_GIB, sanitizer=True, name="planted_test")   # 3x the limit
    err = capfd.readouterr().err
    assert rc != 0
    assert "test program planted_test exceeded the memory limit of 0.125 GiB (killed)" in err


@pytest.mark.skipif(not memlimit.cgroup_available(), reason="no systemd user scope on this machine")
def test_normal_program_passes(capfd):
    rc = memlimit.run([sys.executable, "-c", ALLOC % 16], LIMIT_GIB, sanitizer=True, name="normal_test")
    out = capfd.readouterr()
    assert rc == 0 and "allocated" in out.out and "exceeded" not in out.err


def test_shell_string_form_and_prlimit_fallback(capfd):
    rc = memlimit.run("exit 3", LIMIT_GIB, sanitizer=False, shell=True)
    assert rc == 3
    if memlimit.mechanism(False, cgroup=False) == "prlimit":    # fallback path, forced: a Python MemoryError is a clean non-zero exit
        rc = memlimit.run([sys.executable, "-c", ALLOC % 384], LIMIT_GIB, sanitizer=False, cgroup=False)
        assert rc != 0

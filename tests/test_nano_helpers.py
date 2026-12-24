# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""nano-run / nano-sync-up / nano-sync-down (task 0060 item 1): dry-run checks without the board, one board test on request.

The board test runs only with NANO_BOARD_TEST=1 (needs `ssh nano`); it starts a tiny job below the work folder and removes its files.
"""
import os
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools" / "nano-board"


def _run(*args, dry=True, **env):
    e = dict(os.environ, NANO_DRYRUN="1" if dry else "0", **env)
    return subprocess.run([str(TOOLS / args[0]), *args[1:]], cwd=ROOT, env=e, capture_output=True, text=True, timeout=60)


def test_run_dry_writes_script_below_work():
    r = _run("nano-run", "--no-sync", "--cwd", "sub", "job1", "echo", "a 'b'")
    assert r.returncode == 0, r.stderr
    assert "cd /home/klaus/work/sub" in r.stdout
    assert "/home/klaus/work/job1.log" in r.stdout and "setsid nohup" in r.stdout
    assert "BatchMode=yes" in r.stdout and "ConnectTimeout=10" in r.stdout


def test_run_dry_default_syncs_build_output_if_present():
    r = _run("nano-run", "job2", "true")
    assert r.returncode == 0, r.stderr
    if (ROOT / "cpp-spike/build/cross/bin").is_dir():
        assert "rsync" in r.stdout and "cpp-spike/build/cross/bin" in r.stdout


@pytest.mark.parametrize("bad", ["/etc", "../x", "a/../../b", ".."])
def test_paths_outside_work_refused(bad):
    assert _run("nano-sync-down", bad).returncode == 2
    assert _run("nano-run", "--no-sync", "--cwd", bad, "j", "true").returncode == 2


def test_name_with_slash_refused():
    assert _run("nano-run", "--no-sync", "a/b", "true").returncode == 2


def test_sync_up_dry_and_missing_path():
    r = _run("nano-sync-up", "tools/nano-board")
    assert r.returncode == 0 and "nano:/home/klaus/work/tools/" in r.stdout
    assert _run("nano-sync-up", "no/such/path").returncode == 1


def test_work_override():
    r = _run("nano-sync-down", "x.log", NANO_WORK="/home/other/work", NANO_HOST="h")
    assert "h:/home/other/work/x.log" in r.stdout


@pytest.mark.skipif(os.environ.get("NANO_BOARD_TEST") != "1", reason="board test: set NANO_BOARD_TEST=1 (needs ssh nano)")
def test_board_roundtrip():
    name = f"pytest{os.getpid()}"
    r = _run("nano-run", "--no-sync", name, "uname", "-m", dry=False)
    assert r.returncode == 0 and "started" in r.stdout, r.stderr
    for _ in range(20):                      # bounded poll, no retry of a failed connection
        s = _run("nano-run", "--status", name, dry=False)
        assert s.returncode == 0, s.stderr
        if "finished" in s.stdout:
            break
        time.sleep(0.5)
    assert "exit 0" in s.stdout and "armv7l" in s.stdout
    subprocess.run(["ssh", "-o", "BatchMode=yes", "nano", f"rm -f /home/klaus/work/{name}.*"], timeout=30)

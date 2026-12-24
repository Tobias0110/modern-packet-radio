# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Sim-box sync leaves no stale files (task 0096 F1): the delete list logic and the shell part against a scratch directory acting as the box."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import sync_manifest as sm  # noqa: E402

SYNC = REPO / "tools" / "remote-sim" / "client" / "sim-sync-up"


def test_stale_is_old_minus_new_only():
    old = ["cpp/src/rx/burst_queue.h", "cpp/src/rx/burst_queue.cpp", "cpp/src/rx/keep.h", "tests/test_a.py"]
    new = ["cpp/src/rx/keep.h", "tests/test_a.py", "cpp/src/transceiver/burst_queue.h"]
    assert sm.stale_paths(old, new) == ["cpp/src/rx/burst_queue.cpp", "cpp/src/rx/burst_queue.h"]     # the task 0095 case


def test_outputs_and_outside_paths_never_listed():
    old = ["analysis/results/x/results.json", "cpp/build-x/obj/a.o", "cpp/build/bin/modem_tests", "sim/out.json", "tests/__pycache__/a.pyc",
           "logs/job.log", "x/y.log", "../etc/passwd", "/etc/passwd", "a/../../b", "", ".git/config", "cpp/build-asan/libmodem.a"]
    assert sm.stale_paths(old, []) == []
    assert sm.stale_paths(["sim/fec_sweep.py", "cpp/src/old.cpp"], []) == ["cpp/src/old.cpp", "sim/fec_sweep.py"]


def test_extra_on_box_ignores_protected_and_other_trees():
    box = ["cpp/src/rx/burst_queue.h", "cpp/src/rx/keep.h", "cpp/build-x/a.o", "tests/__pycache__/a.pyc", "sim/result.json", "analysis/results/a.json",
           "recordings/a.cf32", "bench/x.py", "docs/old.md"]
    have = {"cpp/src/rx/keep.h"}
    assert sm.extra_on_box(box, lambda p: p in have) == ["cpp/src/rx/burst_queue.h", "docs/old.md"]


needs_script = pytest.mark.skipif(not SYNC.exists() or shutil.which("rsync") is None, reason="tools/remote-sim is not tracked by git (private); or no rsync")


@pytest.fixture
def scratch(tmp_path):
    repo, box = tmp_path / "repo", tmp_path / "box"
    for d in ("modem", "cpp/src/rx", "tests", "analysis/results/r", "cpp/build-x"):
        (repo / d).mkdir(parents=True)
    (repo / "CLAUDE.md").write_text("x")
    (repo / "cpp/src/rx/burst_queue.h").write_text("old")
    (repo / "cpp/src/rx/keep.h").write_text("keep")
    (repo / "tests/test_a.py").write_text("x")
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)
    git("init", "-q"); git("config", "user.email", "a@b"); git("config", "user.name", "t")
    git("add", "-A"); git("commit", "-q", "-m", "x")
    box.mkdir()
    env = dict(os.environ, SIM_BOX_HOST="local", SIM_BOX_ROOT=str(box))
    run = lambda *a: subprocess.run([str(SYNC), *a, str(repo)], env=env, capture_output=True, text=True)
    return repo, box, git, run


@needs_script
def test_shell_sync_removes_moved_file_and_keeps_outputs(scratch):
    repo, box, git, run = scratch
    assert run().returncode == 0 and (box / "cpp/src/rx/burst_queue.h").exists() and (box / ".sync-manifest").exists()
    # outputs made on the box, in and next to the source trees
    (box / "analysis/results/r").mkdir(parents=True, exist_ok=True); (box / "analysis/results/r/res.json").write_text("r")
    (box / "cpp/build-x").mkdir(exist_ok=True); (box / "cpp/build-x/a.o").write_text("o")
    (box / "logs").mkdir(exist_ok=True); (box / "logs/job.log").write_text("l")
    (box / "tests/boxmade.txt").write_text("made on the box")      # not from here: never in a manifest, never deleted
    # git moves the file and deletes another, working tree and index
    (repo / "cpp/src/transceiver").mkdir()
    git("mv", "cpp/src/rx/burst_queue.h", "cpp/src/transceiver/burst_queue.h")
    git("rm", "-q", "tests/test_a.py")
    r = run()
    assert r.returncode == 0, r.stderr
    assert not (box / "cpp/src/rx/burst_queue.h").exists() and not (box / "tests/test_a.py").exists()
    assert (box / "cpp/src/transceiver/burst_queue.h").exists() and (box / "cpp/src/rx/keep.h").exists()
    for keep in ("analysis/results/r/res.json", "cpp/build-x/a.o", "logs/job.log", "tests/boxmade.txt"):
        assert (box / keep).exists(), keep


@needs_script
def test_check_mode_lists_stale_and_bootstrap_prunes(scratch):
    repo, box, git, run = scratch
    for f in ("cpp/src/rx/burst_queue.h", "cpp/src/rx/gone.cpp", "cpp/src/rx/keep.h"):     # a box from before the manifest existed
        (box / f).parent.mkdir(parents=True, exist_ok=True); (box / f).write_text("x")
    (box / "cpp/build-x").mkdir(parents=True); (box / "cpp/build-x/a.o").write_text("o")
    (repo / "cpp/src/rx/burst_queue.h").unlink()                                              # git deleted it
    git("rm", "-q", "--cached", "cpp/src/rx/burst_queue.h")
    r = run("--check")
    assert r.returncode == 1 and "gone.cpp" in r.stderr and "burst_queue.h" in r.stderr and "a.o" not in r.stderr
    assert run().returncode == 0                                                              # first sync: no manifest, prune
    assert not (box / "cpp/src/rx/gone.cpp").exists() and not (box / "cpp/src/rx/burst_queue.h").exists()
    assert (box / "cpp/build-x/a.o").exists()
    assert run("--check").returncode == 0

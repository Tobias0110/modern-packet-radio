# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Stamp logic of tools/test_stamp.py: clean / dirty / other tree (temporary git repo)."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import test_stamp as ts  # noqa: E402


def _git(repo, *a):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=repo, check=True, capture_output=True)


def _repo(tmp_path):
    _git(tmp_path, "init", "-q")
    (tmp_path / ".gitignore").write_text("sync/\nignored.txt\n")
    (tmp_path / "a.txt").write_text("a")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "one")
    return str(tmp_path)


def test_clean_same_tree_is_reused(tmp_path):
    r = _repo(tmp_path)
    assert ts.check_stamp(r) is None
    assert ts.write_stamp("5 passed in 1.00s", 1.0, r)
    (tmp_path / "ignored.txt").write_text("x")  # ignored files do not count
    d = ts.check_stamp(r)
    assert d and d["summary"] == "5 passed in 1.00s"


def test_dirty_tree_is_not_reused_and_not_stamped(tmp_path):
    r = _repo(tmp_path)
    ts.write_stamp("s", 1, r)
    (tmp_path / "a.txt").write_text("changed")
    assert ts.check_stamp(r) is None
    assert not ts.write_stamp("s", 1, r)
    (tmp_path / "a.txt").write_text("a")
    (tmp_path / "new.txt").write_text("untracked")
    assert ts.check_stamp(r) is None


def test_other_tree_is_not_reused(tmp_path):
    r = _repo(tmp_path)
    ts.write_stamp("s", 1, r)
    (tmp_path / "a.txt").write_text("b")
    _git(tmp_path, "commit", "-qam", "two")
    assert ts.check_stamp(r) is None


def test_stamp_records_the_host(tmp_path, capsys, monkeypatch):
    """Task 0092 T: the stamp names the machine of the run (a run on the sim-box is not mistaken for one of the PC); old stamps without the field still check."""
    r = _repo(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ts.socket, "gethostname", lambda: "boxy")
    assert ts.write_stamp("5 passed in 1.00s", 1.0, r)
    assert ts.check_stamp(r)["host"] == "boxy"
    assert ts.main(["x", "check"]) == 0 and "on host boxy" in capsys.readouterr().out
    import json
    f = tmp_path / ts.STAMP
    d = json.loads(f.read_text()); del d["host"]; f.write_text(json.dumps(d))
    assert ts.main(["x", "check"]) == 0 and "host" not in capsys.readouterr().out.split("\n")[0]

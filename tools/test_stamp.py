#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Reuse stamp of the full pytest run (task 0091 part T.1).

A passing full run writes ``sync/.test-stamp`` (git tree hash of HEAD, summary
line, duration, time). ``tools/sync-report.sh`` calls ``check``: same tree and a
clean working tree -> the stored result is reused, otherwise the suite runs.

  python3 tools/test_stamp.py run [pytest args]   run the FULL suite, write the stamp on success
  python3 tools/test_stamp.py write SUMMARY SECONDS   write a stamp by hand (after a clean pass)
  python3 tools/test_stamp.py check               exit 0 and print the reuse text, or exit 1

A tree is clean when ``git status --porcelain`` is empty (ignored files do not count).
A run is only stamped if the tree was clean and HEAD unchanged at start AND end.
"""
import json
import socket
import subprocess
import sys
import time
from pathlib import Path

STAMP = Path("sync") / ".test-stamp"


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()


def tree_hash(repo="."):
    return _git(repo, "rev-parse", "HEAD^{tree}")


def is_clean(repo="."):
    return _git(repo, "status", "--porcelain") == ""


def write_stamp(summary, seconds, repo=".", tree=None):
    """Write the stamp for the current tree; refuse (return False) on a dirty tree."""
    if not is_clean(repo):
        return False
    path = Path(repo) / STAMP
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"tree": tree or tree_hash(repo), "summary": summary, "seconds": round(float(seconds), 1),
            "time": time.strftime("%Y-%m-%d %H:%M:%S"), "host": socket.gethostname()}
    path.write_text(json.dumps(data, indent=1) + "\n")
    return True


def check_stamp(repo="."):
    """Return the stamp dict if the tree is clean and equals the stamped tree, else None."""
    path = Path(repo) / STAMP
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
    except ValueError:
        return None
    if not is_clean(repo) or data.get("tree") != tree_hash(repo):
        return None
    return data


def _summary_line(output):
    for line in reversed(output.splitlines()):
        if " passed" in line and " in " in line:
            return line.strip("= ").strip()
    return ""


def run_full(extra):
    repo = "."
    tree0, clean0 = tree_hash(repo), is_clean(repo)
    t0 = time.time()
    p = subprocess.Popen([sys.executable, "-m", "pytest", "-q", *extra], stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    out = []
    for line in p.stdout:
        sys.stdout.write(line)
        out.append(line)
    rc = p.wait()
    secs = time.time() - t0
    summary = _summary_line("".join(out))
    if rc != 0:
        print("test_stamp: run FAILED (exit %d), no stamp written" % rc)
        return rc
    if not (clean0 and is_clean(repo) and tree_hash(repo) == tree0):
        print("test_stamp: run passed but the tree was dirty or changed during the run, no stamp written")
        return 0
    write_stamp(summary, secs, repo, tree0)
    print("test_stamp: stamp written (%s)" % STAMP)
    return 0


def main(argv):
    if len(argv) < 2 or argv[1] not in ("run", "write", "check"):
        print(__doc__)
        return 2
    if argv[1] == "run":
        return run_full(argv[2:])
    if argv[1] == "write":
        return 0 if write_stamp(argv[2], argv[3]) else (print("dirty tree, no stamp") or 1)
    d = check_stamp()
    if d is None:
        return 1
    host = " on host %s" % d["host"] if d.get("host") else ""    # task 0092 T: the stamp of a run on the sim-box says so
    print("full test suite: reused from the full run of %s%s, same tree" % (d["time"], host))
    print(d["summary"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

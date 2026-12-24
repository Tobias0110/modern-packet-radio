#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Sim-box sync without stale files (task 0096 F1). Pure logic of tools/remote-sim/client/sim-sync-up.

rsync never deletes, so a file that git moved or deleted stayed on the box (task 0095: stale cpp/src/rx/burst_queue.* broke a box build).
The sync keeps a manifest of what it sent (``git ls-files`` plus untracked files that are not ignored) in /work/modern-packet-radio/.sync-manifest.
After the rsync it deletes exactly the paths that were in the OLD manifest and are not in the NEW one, so only files that once came from here
can go; results, logs, build directories and everything created on the box are never in the list, and a protected pattern list is a second guard.

  sync_manifest.py manifest REPO                 print the manifest of REPO (NUL separated, existing files only)
  sync_manifest.py stale OLD_FILE NEW_FILE       print the paths to delete (NUL separated)
  sync_manifest.py extra REPO < BOX_LISTING      box files (NUL separated, relative) in the source trees that REPO does not have (for --check)
"""
import os
import posixpath
import subprocess
import sys

SOURCE_TREES = ("cpp/src", "cpp/tools", "cpp/tests", "cpp/generated", "cpp/test_framework", "tests", "tnc", "modem", "sim", "apps", "tools", "docs")
PROTECTED_COMPONENTS = {".git", "__pycache__", ".pytest_cache", ".venv", "results", "logs", "recordings", "sync"}
PROTECTED_PREFIXES = ("analysis/results", "analysis/results_", "sim/results", "logs/", "recordings/", "sync/")
PROTECTED_SUFFIXES = (".log", ".pyc", ".cf32", ".cu8", ".sigmf-data")
SOURCE_SUFFIXES = (".cpp", ".h", ".hpp", ".c", ".py", ".sh", ".md", ".json", ".txt", ".yml", ".cfg", ".cs16", ".sigmf-meta", ".csv", ".npy")   # bootstrap prune only


def normalize(rel):
    """Clean relative POSIX path, or None for anything outside the repository root (absolute, '..', empty, NUL)."""
    if not isinstance(rel, str) or not rel or "\0" in rel or rel.startswith("/"):
        return None
    n = posixpath.normpath(rel)
    if n in (".", "..") or n.startswith("../") or n.startswith("/"):
        return None
    return n


def is_protected(rel):
    parts = rel.split("/")
    if any(p in PROTECTED_COMPONENTS for p in parts):
        return True
    if parts[0] == "cpp" and len(parts) > 1 and parts[1].startswith("build"):
        return True
    if any(p.startswith("build") for p in parts[:3]) and parts[0] == "cpp":
        return True
    if rel.startswith(PROTECTED_PREFIXES) or rel == "analysis/results":
        return True
    if rel.endswith(PROTECTED_SUFFIXES):
        return True
    if parts[0] == "sim" and not rel.endswith((".py", ".sh", ".md")):     # simulation outputs next to the scripts
        return True
    return False


def stale_paths(old, new):
    """Paths to delete: in the old manifest, not in the new one, inside the repository, not protected."""
    newset = {normalize(p) for p in new}
    out = set()
    for p in old:
        n = normalize(p)
        if n is None or n in newset or is_protected(n):
            continue
        out.add(n)
    return sorted(out)


def in_source_trees(rel):
    return any(rel == t or rel.startswith(t + "/") for t in SOURCE_TREES)


def extra_on_box(box_files, local_exists):
    """Box files in the source trees that do not exist here (so rsync did not send them) and are not protected: the stale files."""
    out = []
    for p in box_files:
        n = normalize(p)
        if n is None or not in_source_trees(n) or is_protected(n):
            continue
        if not local_exists(n):
            out.append(n)
    return sorted(set(out))


def local_manifest(repo):
    def ls(*args):
        r = subprocess.run(["git", "-C", repo, "ls-files", "-z", *args], capture_output=True, check=True)
        return [x.decode() for x in r.stdout.split(b"\0") if x]
    files = set(ls()) | set(ls("-o", "--exclude-standard"))
    return sorted(f for f in files if os.path.lexists(os.path.join(repo, f)))      # the index still lists files deleted in the working tree


def _read_nul(f):
    return [x for x in f.read().split("\0") if x]


def main(argv):
    if len(argv) >= 2 and argv[0] == "manifest":
        sys.stdout.write("".join(p + "\0" for p in local_manifest(argv[1])))
    elif len(argv) == 3 and argv[0] == "stale":
        with open(argv[1]) as a, open(argv[2]) as b:
            sys.stdout.write("".join(p + "\0" for p in stale_paths(_read_nul(a), _read_nul(b))))
    elif len(argv) == 2 and argv[0] == "extra":
        repo = argv[1]
        for p in extra_on_box(_read_nul(sys.stdin), lambda n: os.path.lexists(os.path.join(repo, n))):
            sys.stdout.write(p + "\0")
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

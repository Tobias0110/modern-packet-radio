#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Development loop only: run the pytest files that belong to the files touched since HEAD.

NOT an acceptance gate. The full suite (python3 tools/test_stamp.py run) stays the
acceptance gate of every task and is mandatory before a release. This script only
saves time while editing.

Mapping (git diff --name-only HEAD plus untracked files):
  tests/test_X.py touched                  -> that file
  any other .py module path/name.py        -> tests/test_<name>.py, plus every test file that
                                              imports the module name (import / from ... import)
  other files (docs, C++, ...)             -> nothing (listed as unmapped)
With --list only print the test files. Extra arguments after "--" go to pytest.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def touched():
    out = subprocess.run(["git", "diff", "--name-only", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout
    new = subprocess.run(["git", "ls-files", "--others", "--exclude-standard"], cwd=ROOT, capture_output=True,
                         text=True).stdout
    return sorted(set((out + new).split()))


def map_tests(files):
    tests = sorted((ROOT / "tests").glob("test_*.py"))
    texts = {t: t.read_text(errors="replace") for t in tests}
    chosen, unmapped = set(), []
    for f in files:
        p = Path(f)
        if p.suffix != ".py":
            unmapped.append(f)
            continue
        if p.parts[0] == "tests" and p.name.startswith("test_"):
            if (ROOT / f).exists():
                chosen.add(ROOT / f)
            continue
        name = p.stem
        hit = False
        cand = ROOT / "tests" / ("test_%s.py" % name)
        if cand.exists():
            chosen.add(cand)
            hit = True
        pat = re.compile(r"^\s*(?:from\s+[\w.]*\b%s\b[\w.]*\s+import|import\s+[\w., ]*\b%s\b|from\s+[\w.]+\s+import\s+[^\n]*\b%s\b)"
                         % ((re.escape(name),) * 3), re.M)
        for t, txt in texts.items():
            if pat.search(txt):
                chosen.add(t)
                hit = True
        if not hit:
            unmapped.append(f)
    return sorted(chosen), unmapped


def main(argv):
    extra = []
    if "--" in argv:
        i = argv.index("--")
        argv, extra = argv[:i], argv[i + 1:]
    files = touched()
    tests, unmapped = map_tests(files)
    print("touched: %d files; test files selected: %d; unmapped: %d" % (len(files), len(tests), len(unmapped)))
    for u in unmapped:
        print("  unmapped:", u)
    if "--list" in argv or not tests:
        for t in tests:
            print(t.relative_to(ROOT))
        return 0
    print("DEVELOPMENT LOOP ONLY: the full suite remains the acceptance gate.")
    return subprocess.call([sys.executable, "-m", "pytest", "-q", *extra, *map(str, tests)], cwd=ROOT)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Add an SPDX licence line and a copyright line to our source files (task 0074 item 2c).

Licence id and holder: the owner decisions of 2026-11-20 (docs/licensing.md points 1 and 2, ADR 0029), SPDX_ID and HOLDER below; applied by task 0075 item 5a.
New files carry the header; tests/test_spdx_headers.py runs --check in the normal test run.

    python3 tools/spdx_headers.py              # dry run: lists the files it would change
    python3 tools/spdx_headers.py --apply      # write the headers
    python3 tools/spdx_headers.py --check      # exit 1 if a file has no SPDX line

Files: tracked *.py *.cpp *.h *.sh *.c (git ls-files; outside a git repository every file below --root).
Skipped: any path with a third_party component, and generated files (first lines contain "GENERATED" and "DO NOT EDIT": the generator
has to emit the header itself, for example tools/gen_cpp_constants.py for cpp/generated/modem_constants.h).
Header placement: after a shebang line and after a Python encoding line, before the module docstring (a comment does not disturb it).
A file counts as having the header when "SPDX-License-Identifier" appears in its first 10 lines; such files are never changed.
The two lines are "SPDX-License-Identifier: ID" and "Copyright (C) HOLDER" (HOLDER is everything after "Copyright (C) ").
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

SPDX_ID = "GPL-3.0-or-later"                               # owner 2026-11-20
HOLDER = "2026 Tobias Ecker and Matthias Preymann"         # owner 2026-11-20 (Matthias to confirm, docs/licensing.md)
EXTS = {".py": "#", ".sh": "#", ".c": "//", ".cpp": "//", ".h": "//"}
ENCODING = re.compile(r"^[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+")


def list_files(root):
    """Candidate files: git ls-files when root is a git work tree, else a walk."""
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True).stdout
        paths = [root / p for p in out.decode().split("\0") if p]
    except (subprocess.CalledProcessError, FileNotFoundError):
        paths = [p for p in root.rglob("*") if p.is_file() and ".git" not in p.relative_to(root).parts]
    return sorted(p for p in paths if p.suffix in EXTS and p.is_file())


def skip_reason(root, path, lines):
    if "third_party" in path.relative_to(root).parts:
        return "third_party"
    head = "".join(lines[:3])
    if "GENERATED" in head and "DO NOT EDIT" in head:
        return "generated"
    return None


def has_header(lines):
    return any("SPDX-License-Identifier" in ln for ln in lines[:10])


def add_header(text, comment, spdx, holder):
    """Return text with the two header lines inserted after shebang / encoding line(s)."""
    lines = text.splitlines(keepends=True)
    i = 0
    if lines and lines[0].startswith("#!"):
        i = 1
    if comment == "#" and i < len(lines) and ENCODING.match(lines[i]):
        i += 1
    nl = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
    hdr = [f"{comment} SPDX-License-Identifier: {spdx}{nl}", f"{comment} Copyright (C) {holder}{nl}"]
    if i > 0 and i == len(lines) and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += nl
    return "".join(lines[:i] + hdr + lines[i:])


def run(root, spdx, holder, apply=False, check=False, out=print):
    """Returns (changes, skipped): lists of paths. With apply, writes the changed files."""
    changes, skipped = [], []
    for p in list_files(root):
        raw = p.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            skipped.append((p, "not utf-8"))
            continue
        lines = text.splitlines(keepends=True)
        why = skip_reason(root, p, lines)
        if why:
            skipped.append((p, why))
        elif not has_header(lines):
            changes.append(p)
            if apply:
                p.write_bytes(add_header(text, EXTS[p.suffix], spdx, holder).encode("utf-8"))
    return changes, skipped


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--spdx", default=SPDX_ID, help=f"SPDX licence identifier (default {SPDX_ID})")
    ap.add_argument("--holder", default=HOLDER, help=f"copyright holder text (default {HOLDER!r})")
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--apply", action="store_true", help="write the headers (default: dry run)")
    g.add_argument("--check", action="store_true", help="exit 1 if any file lacks the header")
    a = ap.parse_args(argv)
    root = a.root.resolve()
    changes, skipped = run(root, a.spdx, a.holder, apply=a.apply)
    for p in changes:
        print(("changed " if a.apply else "would change ") + str(p.relative_to(root)))
    for p, why in skipped:
        print(f"skipped {p.relative_to(root)} ({why})")
    print(f"{len(changes)} file(s) {'changed' if a.apply else 'without header'}, {len(skipped)} skipped")
    if a.check and changes:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

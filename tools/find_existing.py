#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Find existing docs, tasks, ADRs, scripts and reports by keyword before building something new (task 0053 item 1d). Read-only.

    python3 tools/find_existing.py combiner
    python3 tools/find_existing.py hackrf timing        # all keywords match -> ranked first; partial matches rank lower

Searches (case-insensitive; '-', '_' and '.' count as spaces) the file names and markdown headings of docs/**/*.md, tasks/*.md and the ADRs,
the first docstring line of every .py in bench/, analysis/, sounder/, tnc/, tools/ and the first line of every report.md under */results/**.
At most 15 hits, one line each: path[:line]  heading / first line. Ranking: number of matching keywords, then match in name > heading > path.
"""
import ast
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PY_DIRS = ["bench", "analysis", "sounder", "tnc", "tools"]
MAX_HITS = 15
MAX_PER_FILE = 2
WIDTH = 160
HEADING = re.compile(r"^#{1,6}\s+(.*\S)\s*$")


def _norm(s):
    return re.sub(r"[\s_.\-/]+", " ", s.lower()).strip()


def _md_entries(path, rel, headings=True):
    """(rel, line, text, kind): a file entry (first heading) and optionally one per heading."""
    out, first, fence = [], None, False
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return out
    for n, raw in enumerate(lines, 1):
        if raw.lstrip().startswith("```"):
            fence = not fence
            continue
        m = None if fence else HEADING.match(raw)
        if m:
            if first is None:
                first = (n, m.group(1))
            if headings:
                out.append((rel, n, m.group(1)))
    if first is None:
        first = (1, next((l.strip() for l in lines if l.strip()), ""))
    return [(rel, None, first[1])] + [e for e in out if e[1] != first[0]] if headings else [(rel, None, first[1])]


def _py_entry(path, rel):
    try:
        doc = ast.get_docstring(ast.parse(path.read_text(errors="replace"))) or ""
    except (SyntaxError, OSError, ValueError):
        doc = ""
    return (rel, None, doc.strip().splitlines()[0] if doc.strip() else "")


def collect(repo=REPO):
    entries = []
    for p in sorted((repo / "docs").rglob("*.md")):
        entries += _md_entries(p, p.relative_to(repo).as_posix())
    for p in sorted((repo / "tasks").glob("*.md")):
        entries += _md_entries(p, p.relative_to(repo).as_posix())
    for d in PY_DIRS:
        for p in sorted((repo / d).rglob("*.py")):
            entries.append(_py_entry(p, p.relative_to(repo).as_posix()))
    for p in sorted(repo.glob("*/results/**/report.md")):
        txt = ""
        try:
            txt = next((l.strip().lstrip("# ") for l in p.read_text(errors="replace").splitlines() if l.strip()), "")
        except OSError:
            pass
        entries.append((p.relative_to(repo).as_posix(), None, txt))
    return entries


def search(keywords, entries):
    kws = [_norm(k) for k in " ".join(keywords).split() if k.strip()]
    scored = []
    for path, line, text in entries:
        base = _norm(Path(path).stem if Path(path).name != "report.md" else Path(path).parent.name)
        head, pth = _norm(text), _norm(path)
        n = w = 0
        for k in kws:
            if k in base:
                n, w = n + 1, w + 3
            elif k in head:
                n, w = n + 1, w + 2
            elif k in pth:
                n, w = n + 1, w + 1
        if n:
            # file entries (line None) before heading entries on ties
            scored.append((-n, -w, line is not None, path, line or 0, text))
    scored.sort()
    hits, per = [], {}
    for s in scored:
        if per.get(s[3], 0) >= MAX_PER_FILE:
            continue
        per[s[3]] = per.get(s[3], 0) + 1
        hits.append(s)
        if len(hits) == MAX_HITS:
            break
    return hits


def fmt(hit):
    _, _, _, path, line, text = hit
    where = f"{path}:{line}" if line else path
    s = f"{where}  {text}"
    return s if len(s) <= WIDTH else s[:WIDTH - 3] + "..."


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    hits = search(argv, collect())
    for h in hits:
        print(fmt(h))
    if not hits:
        print("(no hits)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

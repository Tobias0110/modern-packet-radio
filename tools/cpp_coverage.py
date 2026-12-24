#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Line and branch coverage of cpp/src from the unit tests (task 0086 C).

    python3 tools/cpp_coverage.py --label before --jobs 2             build (cpp/build.py coverage), run modem_tests, report
    python3 tools/cpp_coverage.py --label after --jobs 2              the same after new tests
    python3 tools/cpp_coverage.py --label after --no-build            only the report from the existing .gcda files

The build is `cpp/build.py coverage` (plain -O0 --coverage vext build, MODULE_DEBUG; abort() dumps the gcov counters first so the children of
assert_aborts count). The tests are bin/modem_tests --skip slow (the default sets; the slow-tagged sweeps would need hours at -O0). Counted: cpp/src/*/*.cpp and *.h without tests;
branches without the exception edges. Writes <out>/<label>.md and <out>/<label>.json. Uncovered lines are grouped by a rule of thumb on the
source text (error paths, other) plus the list <out>/unreachable.json ([file, first line, last line, reason]) written by hand after reading
the code. Files that the vext build does not compile (NEON, other SIMD, scalar-only kernels) are listed separately.
"""
import argparse
import json
import re
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "cpp" / "src"
OUT = REPO / "analysis" / "results" / "coverage_0086"
ERR_RE = re.compile(r"\bError\b|ErrorCode|fatal\(|MODULE_ASSERT|return Err|make_error|\bstatus\b|\bfailed\b|too (many|large|small)|invalid|overflow", re.I)


def run_gcov(build):
    """{file: {line: count}}, {file: {line: {branch index: count}}} merged over every object file (headers appear in many)."""
    lines = defaultdict(lambda: defaultdict(int))
    branches = defaultdict(lambda: defaultdict(dict))
    for gcda in sorted(build.rglob("*.gcda")):
        r = subprocess.run(["gcov", "-b", "-j", "-t", str(gcda)], cwd=gcda.parent, capture_output=True, text=True)
        for chunk in r.stdout.splitlines():
            if not chunk.startswith("{"):
                continue
            doc = json.loads(chunk)
            for f in doc["files"]:
                p = Path(f["file"])
                if not p.is_absolute():
                    p = (gcda.parent / p).resolve()
                try:
                    rel = p.relative_to(SRC)
                except ValueError:
                    continue
                if rel.name.endswith(".test.cpp"):
                    continue
                key = str(rel)
                for ln in f["lines"]:
                    n = ln["line_number"]
                    lines[key][n] += ln["count"]
                    for i, b in enumerate([b for b in ln.get("branches", []) if not b.get("throw")]):
                        branches[key][n][i] = branches[key][n].get(i, 0) + b["count"]
    return lines, branches


def source_files():
    return sorted(str(p.relative_to(SRC)) for p in SRC.glob("*/*") if p.suffix in (".cpp", ".h") and not p.name.endswith(".test.cpp"))


PROPAGATE_RE = re.compile(r"return Error\{\w+\.error\(\)\};")
OOM_RE = re.compile(r"OUT_OF_MEMORY|out of memory")
CATEGORIES = ("kernel", "propagation", "unreachable", "error", "other")


def classify(rel, n, text, unreach):
    """kernel: variant code of another SIMD build; propagation / unreachable: no input reaches it (reason in unreachable.json or the rule);
    error: an error or abort path by the text, not yet tested; other."""
    for f, a, b, why in unreach:
        if f == rel and a <= n <= b:
            return "kernel" if why.startswith("kernel variant") else "unreachable"
    if PROPAGATE_RE.search(text) or OOM_RE.search(text):
        return "propagation"
    return "error" if ERR_RE.search(text) else "other"


def build_report(build):
    lines, branches = run_gcov(build)
    up = OUT / "unreachable.json"
    unreach = json.loads(up.read_text()) if up.exists() else []
    rows, not_compiled = [], []
    for rel in source_files():
        if rel not in lines:
            not_compiled.append(rel)
            continue
        text = (SRC / rel).read_text().splitlines()
        ls = lines[rel]
        hit = sum(1 for c in ls.values() if c > 0)
        bt = sum(len(v) for v in branches[rel].values())
        bh = sum(1 for v in branches[rel].values() for c in v.values() if c > 0)
        unc = defaultdict(list)
        for n in sorted(k for k, c in ls.items() if c == 0):
            unc[classify(rel, n, text[n - 1] if n <= len(text) else "", unreach)].append(n)
        ub = sorted(n for n, v in branches[rel].items() if any(c == 0 for c in v.values()) and ls.get(n, 0) > 0)
        rows.append(dict(file=rel, lines_hit=hit, lines_total=len(ls), branches_hit=bh, branches_total=bt, uncovered=dict(unc), partial_branch_lines=ub))
    return rows, not_compiled


def ranges(ns):
    out, i = [], 0
    while i < len(ns):
        j = i
        while j + 1 < len(ns) and ns[j + 1] <= ns[j] + 2:
            j += 1
        out.append(str(ns[i]) if i == j else f"{ns[i]}-{ns[j]}")
        i = j + 1
    return ",".join(out)


def pct(a, b):
    return "-" if b == 0 else f"{100 * a / b:.1f}"


def write(rows, not_compiled, out, label):
    tl = sum(r["lines_total"] for r in rows)
    th = sum(r["lines_hit"] for r in rows)
    tb = sum(r["branches_total"] for r in rows)
    bh = sum(r["branches_hit"] for r in rows)
    md = [f"# Coverage of cpp/src ({label}), task 0086 C", "",
          f"Build: `cpp/build.py coverage` (vext, -O0, gcov); tests: `bin/modem_tests` default sets (no slow). Total: lines {th}/{tl} ({pct(th, tl)} %), "
          f"branches {bh}/{tb} ({pct(bh, tb)} %), exception edges excluded. Uncovered columns are line numbers (error = rule of thumb on the text).", "",
          "| file | lines hit/total | % | branches hit/total | % | uncovered: error paths | other | propagation of a callee error (allocation failure) | unreachable by construction | kernel variant |", "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        u = r["uncovered"]
        md.append(f"| {r['file']} | {r['lines_hit']}/{r['lines_total']} | {pct(r['lines_hit'], r['lines_total'])} | {r['branches_hit']}/{r['branches_total']} | "
                  f"{pct(r['branches_hit'], r['branches_total'])} | {ranges(u.get('error', []))} | {ranges(u.get('other', []))} | {ranges(u.get('propagation', []))} | "
                  f"{ranges(u.get('unreachable', []))} | {ranges(u.get('kernel', []))} |")
    heads = [f for f in not_compiled if f.endswith(".h")]
    srcs = [f for f in not_compiled if f.endswith(".cpp")]
    why = lambda f: ("NEON kernel or NEON selector (needs an ARM build: cpp/build.py cross / cross-a64, qemu)" if "neon" in f else
                     "scalar selector (the --simd scalar build)" if "_select_scalar" in f else "not compiled in this build")
    md += ["", "## Not compiled in the vext build (reported separately)", ""] + [f"- {f}: {why(f)}" for f in srcs]
    md += ["", f"Headers without executable lines (declarations, constants only): {len(heads)} files: " + ", ".join(heads)]
    (out / f"{label}.md").write_text("\n".join(md) + "\n")
    (out / f"{label}.json").write_text(json.dumps(dict(label=label, total=dict(lines_hit=th, lines_total=tl, branches_hit=bh, branches_total=tb),
                                                        files=rows, not_compiled=not_compiled), indent=1) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--label", default="after")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--build-dir", default=str(REPO / "cpp" / "build-cov"))
    ap.add_argument("--reclassify", metavar="LABEL", help="re-group the uncovered lines of <out>/LABEL.json with the present rules (no gcov data needed), write it as --label")
    ap.add_argument("--no-build", action="store_true", help="only report from the existing .gcda files")
    a = ap.parse_args()
    build = Path(a.build_dir)
    OUT.mkdir(parents=True, exist_ok=True)
    if a.reclassify:
        doc = json.loads((OUT / f"{a.reclassify}.json").read_text())
        up = OUT / "unreachable.json"
        unreach = json.loads(up.read_text()) if up.exists() else []
        for r in doc["files"]:
            text = (SRC / r["file"]).read_text().splitlines()
            unc = defaultdict(list)
            for n in sorted(sum(r["uncovered"].values(), [])):
                unc[classify(r["file"], n, text[n - 1] if n <= len(text) else "", unreach)].append(n)
            r["uncovered"] = dict(unc)
        write(doc["files"], doc["not_compiled"], OUT, a.label)
        return 0
    if not a.no_build:
        for g in build.rglob("*.gcda"):
            g.unlink()
        t0 = time.time()
        r = subprocess.run([sys.executable, str(REPO / "cpp" / "build.py"), "coverage", "--jobs", str(a.jobs), "--build-dir", str(build)])
        print(f"build + tests: {time.time() - t0:.0f} s, rc {r.returncode}")
        if r.returncode != 0:
            return r.returncode
    rows, nc = build_report(build)
    write(rows, nc, OUT, a.label)
    return 0


if __name__ == "__main__":
    sys.exit(main())

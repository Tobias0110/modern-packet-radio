#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Mechanical migration of the CHECK test programs (cpp/tests/test.h) to the test framework (cpp/test_framework, style guide 9.3).
Task 0082 (update 70). Kept in the repository so that the review can see exactly what was rewritten and how.

What it does to one `name.test.cpp`:
  * `main()` with its RUN_TEST(f) / modem_test::run_test("text", f) lines is replaced by one `static TestSuite` whose `it(...)`s hold the old test
    functions in the old order (the function body moves into the lambda; comment lines directly above the function move with it);
  * CHECK(c)            -> expect_true("c", c)
    CHECK_EQ(a, b)      -> expect_equals("a", b, a)       (expected is the second argument of the old macro by convention; the failure text
                                                          prints both values, so a swapped pair only swaps two words)
    CHECK_NEAR(a, b, t) -> expect_near("a", b, a, t)
    The description of a check is the text of its first expression. They are placeholders for sentences that the next pass of the owner or
    Matthias may improve; the old macros stringified the same text.
  * `#include "test.h"` -> `#include "test_framework.h"` and `using namespace test_framework;`.
Descriptions of the `it`s come from NAMES (below, edited by hand) or from the function name.
"""
import re
import sys
from pathlib import Path

NAMES = {}   # (file basename, function) -> sentence; filled from tools/migrate_cpp_tests_names.txt when present


def skip_literal(s, i):
    """s[i] starts a string, char literal or comment: index after it, else i."""
    c = s[i]
    if c in "\"'":
        j = i + 1
        while j < len(s):
            if s[j] == "\\":
                j += 2
                continue
            if s[j] == c:
                return j + 1
            j += 1
        return j
    if s.startswith("//", i):
        j = s.find("\n", i)
        return len(s) if j < 0 else j
    if s.startswith("/*", i):
        j = s.find("*/", i + 2)
        return len(s) if j < 0 else j + 2
    return i


def match_close(s, i, open_c, close_c):
    depth = 0
    j = i
    while j < len(s):
        k = skip_literal(s, j)
        if k != j:
            j = k
            continue
        if s[j] == open_c:
            depth += 1
        elif s[j] == close_c:
            depth -= 1
            if depth == 0:
                return j
        j += 1
    raise ValueError("unbalanced")


def split_args(s):
    args, depth, cur, j = [], 0, [], 0
    while j < len(s):
        k = skip_literal(s, j)
        if k != j:
            cur.append(s[j:k])
            j = k
            continue
        c = s[j]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        if c == "," and depth == 0:
            args.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        j += 1
    args.append("".join(cur))
    return [a.strip() for a in args]


def literal(text):
    t = re.sub(r"\s+", " ", text.strip())
    return '"' + t.replace("\\", "\\\\").replace('"', '\\"') + '"'


def convert_checks(src):
    out, i = [], 0
    pat = re.compile(r"\bCHECK(_EQ|_NEAR)?\(")
    while True:
        m = None
        j = i
        while True:   # find the next macro use outside literals and comments
            m = pat.search(src, j)
            if m is None:
                break
            # inside a comment or string? re-scan from i
            k, inside = i, False
            while k < m.start():
                e = skip_literal(src, k)
                if e != k:
                    if e > m.start():
                        inside = True
                        break
                    k = e
                else:
                    k += 1
            if not inside:
                break
            j = m.end()
        if m is None:
            out.append(src[i:])
            break
        out.append(src[i:m.start()])
        open_i = m.end() - 1
        close_i = match_close(src, open_i, "(", ")")
        args = split_args(src[open_i + 1:close_i])
        kind = m.group(1)
        if kind is None:
            assert len(args) == 1, args
            out.append(f"expect_true({literal(args[0])}, {args[0]})")
        elif kind == "_EQ":
            assert len(args) == 2, args
            out.append(f"expect_equals({literal(args[0])}, {args[1]}, {args[0]})")
        else:
            assert len(args) == 3, args
            out.append(f"expect_near({literal(args[0])}, {args[1]}, {args[0]}, {args[2]})")
        i = close_i + 1
    return "".join(out)


def camel(name):
    return "".join(p.capitalize() for p in re.split(r"[_.]", name) if p and p != "test")


def sentence(fn):
    t = fn[5:] if fn.startswith("test_") else fn
    return t.replace("_", " ")


def indent(block, n=4):
    return "\n".join((" " * n + l if l.strip() and not l.startswith("#") else l) for l in block.split("\n"))


def migrate(path):
    src = path.read_text()
    base = path.name[:-len(".test.cpp")]
    m = re.search(r"^int main\(\)\s*\{(.*?)^\}\s*$", src, re.S | re.M)
    if m is None:
        raise SystemExit(f"{path}: no main()")
    main_body = m.group(1)
    head = src[:m.start()]
    entries = []   # ("it", function, text) or ("pp", line)
    for line in main_body.split("\n"):
        s = line.strip()
        r = re.match(r"RUN_TEST\((\w+)\);", s)
        r2 = re.match(r'modem_test::run_test\("([^"]*)",\s*(\w+)\);', s)
        if r:
            entries.append(("it", r.group(1), None))
        elif r2:
            entries.append(("it", r2.group(2), r2.group(1)))
        elif s.startswith("#"):
            entries.append(("pp", s))
        elif s.startswith("return modem_test::test_exit_code") or not s:
            continue
        else:
            raise SystemExit(f"{path}: unexpected main line: {s}")
    funcs = {e[1] for e in entries if e[0] == "it"}
    bodies = {}
    for fn in funcs:
        fm = re.search(rf"^(?:static )?void {fn}\(\)\s*\{{", head, re.M)
        if fm is None:
            raise SystemExit(f"{path}: function {fn} not found")
        open_i = fm.end() - 1
        close_i = match_close(head, open_i, "{", "}")
        # comment lines directly above
        start = fm.start()
        lines_above = head[:start].split("\n")
        # lines_above[-1] is '' (start is at a line start)
        k = len(lines_above) - 2
        comments = []
        while k >= 0 and lines_above[k].startswith("//"):
            comments.insert(0, lines_above[k])
            k -= 1
        cstart = start - sum(len(c) + 1 for c in comments)
        bodies[fn] = (cstart, close_i + 1, head[open_i + 1:close_i], comments)
    # remove the functions (back to front)
    for fn, (a, b, _, _) in sorted(bodies.items(), key=lambda kv: -kv[1][0]):
        end = b
        while end < len(head) and head[end] == "\n":
            end += 1
            if head[a - 1:a] == "\n" and head[end - 2:end] == "\n\n":
                break
        head = head[:a] + head[end:]
    # empty #ifdef / #endif pairs left behind
    head = re.sub(r"^#if(?:def|ndef)? [^\n]*\n(?:\s*\n)*#endif[^\n]*\n", "", head, flags=re.M)
    head = re.sub(r"\n{3,}", "\n\n", head)
    head = head.replace('#include "test.h"', '#include "test_framework.h"')
    head = re.sub(r"^(using namespace modem;\n)", r"\1using namespace test_framework;\n", head, count=1, flags=re.M)
    if "using namespace test_framework;" not in head:
        raise SystemExit(f"{path}: no 'using namespace modem;' to hook the framework namespace on")
    # the suite
    out = [f"static TestSuite {base}_suite(\"{camel(base)}\", [](Tester& it) {{"]
    for e in entries:
        if e[0] == "pp":
            out.append(e[1])
            continue
        fn, label = e[1], e[2]
        a, b, body, comments = bodies[fn]
        text = NAMES.get((base, fn)) or label or sentence(fn)
        out.append(f"    it(\"{text}\", [] {{")
        for c in comments:
            out.append("        " + c)
        out.append(indent(body.strip("\n"), 4))
        out.append("    });")
    out.append("});")
    text = head.rstrip("\n") + "\n\n" + "\n".join(out) + "\n"
    text = convert_checks(text)
    path.write_text(text)
    return [(fn, NAMES.get((base, fn)) or next((e[2] for e in entries if e[0] == "it" and e[1] == fn and e[2]), None) or sentence(fn)) for fn in funcs]


if __name__ == "__main__":
    names_file = Path(__file__).with_name("migrate_cpp_tests_names.txt")
    if names_file.exists():
        for l in names_file.read_text().splitlines():
            if l.strip() and not l.startswith("#"):
                key, text = l.split("|", 1)
                b, fn = key.split(":")
                NAMES[(b, fn)] = text
    for p in sys.argv[1:]:
        migrate(Path(p))
        print("migrated", p)

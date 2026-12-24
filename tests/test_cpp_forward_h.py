# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Completeness scan of cpp/src/forward.h (task 0089 A.4, cpp-style-guide.md 3.4 section 6.1): every class, struct and `enum class` of the library
(declared at namespace `modem` scope in a library header: cpp/src/*/*.h, cpp/generated/*.h) is listed in forward.h with the right kind, enum underlying
type and template parameter list, in alphabetical order (case-insensitive, ties by the plain character order), and forward.h holds nothing else; no other
file of cpp/ (library, tests, tools, test framework) and no I2S tool of cpp-spike/ forward-declares a library type. The negative tests show that the scan
reports a missing entry, a wrong kind, a wrong underlying type, a wrong order, an extra line and a stray forward declaration."""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CPP = REPO / "cpp"
FORWARD = CPP / "src" / "forward.h"


def strip_code(text):
    """The text with comments and string / character literals blanked (line breaks kept, so that line numbers stay)."""
    out, i, n = [], 0, len(text)
    while i < n:
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            out.append("\n" * text.count("\n", i, j))
            i = j + 2
        elif text[i] in "\"'":
            q, j = text[i], i + 1
            while text[j] != q:
                j += 2 if text[j] == "\\" else 1
            out.append(q + q)
            i = j + 1
        elif text[i] == "#":   # preprocessor lines with their continuations (an #include <...> or a macro body is no declaration)
            j = text.find("\n", i)
            while j > 0 and text[j - 1] == "\\":
                out.append("\n")
                j = text.find("\n", j + 1)
            i = n if j < 0 else j
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


DECL = re.compile(r"(?:template\s*<(?P<tp>[^{};<>]*(?:<[^{};<>]*>[^{};<>]*)*)>\s*)?\b(?P<kind>enum\s+class|class|struct)\s+(?:\[\[\w+\]\]\s*)?"
                  r"(?P<name>[A-Za-z_]\w*)\s*(?::\s*(?P<ut>[\w:]+)\s*)?(?P<end>[{;])")
SCOPE = re.compile(r"namespace\s*(\w*)\s*\{|[{}]")


def norm(s):
    return " ".join((s or "").replace("<", " < ").replace(">", " > ").replace(",", " , ").split())


def declarations(text):
    """Every class / struct / enum class declaration at namespace scope: (namespace path, kind, name, template parameters, underlying type,
    'definition' or 'forward', line)."""
    t = strip_code(text)
    scopes = [(m.start(), m.group(0), m.group(1)) for m in SCOPE.finditer(t)]
    out, stack, k = [], [], 0
    for m in DECL.finditer(t):
        while k < len(scopes) and scopes[k][0] < m.start():
            _, tok, ns = scopes[k]
            if tok == "}":
                stack.pop()
            elif tok == "{":
                stack.append(None)
            else:
                stack.append(ns or "<anonymous>")
            k += 1
        if any(s is None for s in stack):
            continue   # nested type or a local one: not listed (style guide 6.1)
        kind = "enum class" if m.group("kind").startswith("enum") else m.group("kind")
        out.append(("::".join(stack), kind, m.group("name"), norm(m.group("tp")), m.group("ut") or "",
                    "definition" if m.group("end") == "{" else "forward", t.count("\n", 0, m.start()) + 1))
    return out


def library_headers():
    return sorted(CPP.glob("src/*/*.h")) + sorted(CPP.glob("generated/*.h"))


def library_types(texts):
    """name -> (kind, template parameters, underlying type, file) of the definitions at namespace modem scope."""
    types = {}
    for path, text in texts.items():
        for ns, kind, name, tp, ut, what, _ in declarations(text):
            if ns == "modem" and what == "definition":
                assert name not in types or types[name][3] == path, f"{name} defined in {types[name][3]} and {path}"
                types[name] = (kind, tp, ut, path)
    return types


def sort_key(name):
    return (name.lower(), name)


ALIAS = re.compile(r"using\s+(?P<name>\w+)\s*=\s*(?P<tmpl>Id|SampleIndex|SampleCount)\s*<(?P<args>[^;<>]*)>\s*;")


def closed_block(forward_text):
    """The closed-type block of forward.h (style guide 3.8 sections 5.11 and 6.1, task 0095 D): (tags, aliases) with tags = [(name, line)] of the
    struct declarations named as the first template argument of an alias, aliases = [(name, template, first argument, line)]."""
    t = strip_code(forward_text)
    aliases = [(m.group("name"), m.group("tmpl"), m.group("args").split(",")[0].strip(), t.count("\n", 0, m.start()) + 1) for m in ALIAS.finditer(t)]
    used = {a[2] for a in aliases}
    tags = [(d[2], d[6]) for d in declarations(forward_text) if d[2] in used and d[1] == "struct" and d[5] == "forward"]
    return tags, aliases


def check_forward(forward_text, types):
    """Problems of forward.h against the library types (an empty list when it is right)."""
    problems = []
    tags, aliases = closed_block(forward_text)
    tag_names = {name for name, _ in tags}
    entries = [d for d in declarations(forward_text) if d[2] not in tag_names]
    # the closed-type block: after the list, the tags (declared only, never defined), then the aliases, each alphabetical
    last_entry = max((e[6] for e in entries), default=0)
    for name, line in tags:
        if name in types:
            problems.append(f"forward.h:{line}: the tag {name} is defined by the library (a tag is declared only)")
        if line < last_entry:
            problems.append(f"forward.h:{line}: the tag {name} is not after the list of library types")
    if [n for n, _ in tags] != sorted((n for n, _ in tags), key=sort_key):
        problems.append("the tags of the closed types are not in alphabetical order")
    if [a[0] for a in aliases] != sorted((a[0] for a in aliases), key=sort_key):
        problems.append("the aliases of the closed types are not in alphabetical order")
    last_tag = max((line for _, line in tags), default=0)
    for name, tmpl, tag, line in aliases:
        if line < last_tag or line < last_entry:
            problems.append(f"forward.h:{line}: the alias {name} is not after the tags")
        if tmpl not in types:
            problems.append(f"forward.h:{line}: the alias {name} names {tmpl}, which the library does not define")
    for ns, kind, name, tp, ut, what, line in entries:
        if ns != "modem" or what != "forward":
            problems.append(f"forward.h:{line}: {kind} {name} is not a forward declaration in namespace modem")
    names = [e[2] for e in entries]
    listed = {e[2]: e for e in entries}
    for name, (kind, tp, ut, path) in sorted(types.items()):
        if name not in listed:
            problems.append(f"missing: {kind} {name} ({path})")
            continue
        _, fkind, _, ftp, fut, _, line = listed[name]
        if fkind != kind:
            problems.append(f"forward.h:{line}: {name} is declared as {fkind}, the library defines a {kind}")
        if ftp != tp:
            problems.append(f"forward.h:{line}: {name} has the template parameters <{ftp}>, the library <{tp}>")
        if fut != ut:
            problems.append(f"forward.h:{line}: {name} has the underlying type '{fut}', the library '{ut}'")
    for name in names:
        if name not in types:
            problems.append(f"forward.h lists {name}, which the library does not define")
    if len(set(names)) != len(names):
        problems.append("forward.h lists a name twice")
    if names != sorted(names, key=sort_key):
        problems.append("forward.h is not in alphabetical order")
    # nothing else: outside comments and preprocessor lines, only the declarations, `namespace modem {` and its closing brace
    rest = ALIAS.sub("", DECL.sub("", strip_code(forward_text)))
    rest = re.sub(r"namespace\s+modem\s*\{", "", rest, count=1)
    rest = rest.replace("}", "", 1)
    if rest.strip():
        problems.append(f"forward.h holds more than the declarations: {rest.strip()[:80]!r}")
    return problems


def stray_forward_declarations(texts, types, tags=()):
    """Forward declarations of a library type or of a closed-type tag in namespace modem outside forward.h."""
    out = []
    for path, text in texts.items():
        for ns, kind, name, tp, ut, what, line in declarations(text):
            if what == "forward" and ns == "modem" and (name in types or name in tags):
                out.append(f"{path}:{line}: {kind} {name}")
    return out


def other_files():
    files = []
    for pattern in ("src/*/*.h", "src/*/*.cpp", "generated/*", "tests/*.h", "tests/*.cpp", "tools/*.h", "tools/*.cpp", "test_framework/*.h",
                    "test_framework/*.cpp", "test_framework/selftest/*"):
        files += [p for p in CPP.glob(pattern) if p.suffix in (".h", ".cpp")]
    files += [p for p in (REPO / "cpp-spike" / "src").glob("i2s_*.cpp")]   # the spike tools built against cpp/src (porting guide 9)
    return sorted(files)


def _texts(paths):
    return {str(p.relative_to(REPO)): p.read_text() for p in paths}


def _library():
    return library_types(_texts(library_headers()))


# ---------------------------------------------------------------- the scan of the repository

def test_every_library_type_is_listed_with_its_kind_in_alphabetical_order():
    types = _library()
    assert len(types) > 80   # the scan finds the library (88 types at task 0089)
    problems = check_forward(FORWARD.read_text(), types)
    assert not problems, "\n".join(problems)


def _tags():
    return {name for name, _ in closed_block(FORWARD.read_text())[0]}


def test_no_other_file_forward_declares_a_library_type():
    stray = stray_forward_declarations(_texts(other_files()), _library(), _tags())
    assert not stray, "forward declarations of library types outside forward.h:\n" + "\n".join(stray)


def test_third_party_and_tool_types_keep_their_own_declarations():
    """PFFFT_Setup (global namespace, dsp/fft_kernel.h), JsonDocument (tests) and WorkerCtx (a1_bench) are not library types."""
    types = _library()
    for name in ("PFFFT_Setup", "JsonDocument", "WorkerCtx"):
        assert name not in types
        assert f" {name};" not in FORWARD.read_text()


# ---------------------------------------------------------------- the scan reports what it must (negative demonstrations)

def _without_line(text, needle):
    lines = text.splitlines(keepends=True)
    hit = [i for i, l in enumerate(lines) if needle in l]
    assert len(hit) == 1
    return "".join(lines[:hit[0]] + lines[hit[0] + 1:])


def test_a_missing_entry_is_reported():
    text = _without_line(FORWARD.read_text(), "class Demodulator;")
    problems = check_forward(text, _library())
    assert any(p.startswith("missing: class Demodulator") for p in problems), problems


def test_a_wrong_kind_is_reported():
    text = FORWARD.read_text().replace("struct BurstResult;", "class BurstResult;")
    assert text != FORWARD.read_text()
    problems = check_forward(text, _library())
    assert any("BurstResult is declared as class, the library defines a struct" in p for p in problems), problems


def test_a_wrong_underlying_type_or_template_list_is_reported():
    text = FORWARD.read_text().replace("enum class DemodStatus : uint8_t;", "enum class DemodStatus : int32_t;")
    text = text.replace("template <typename T> class Span;", "template <typename T, typename U> class Span;")
    problems = check_forward(text, _library())
    assert any("DemodStatus has the underlying type 'int32_t'" in p for p in problems), problems
    assert any("Span has the template parameters" in p for p in problems), problems


def test_a_wrong_order_and_an_extra_line_are_reported():
    text = FORWARD.read_text()
    a, b = "struct AdaptiveTrack;", "class Blanker;"
    swapped = text.replace(a, "@@").replace(b, a).replace("@@", b)
    assert "forward.h is not in alphabetical order" in check_forward(swapped, _library())
    extra = text.replace("namespace modem {", "namespace modem {\nusing Bytes = Span<uint8_t>;")
    assert any("holds more than the declarations" in p for p in check_forward(extra, _library()))


def test_a_stray_forward_declaration_is_reported():
    texts = _texts(other_files())
    texts["cpp/src/rx/fake.h"] = "#pragma once\nnamespace modem {\nstruct SearchCandidate;   // stray\nnamespace {\nstruct Local;\n}\n}\nstruct Header;\n"
    stray = stray_forward_declarations(texts, _library())
    assert stray == ["cpp/src/rx/fake.h:3: struct SearchCandidate"], stray   # the global Header and the local type are other types


# ---------------------------------------------------------------- the closed-type block (task 0095 D, style guide 3.8 sections 5.11 and 6.1)

def test_the_closed_type_block_holds_the_project_tags_and_aliases():
    tags, aliases = closed_block(FORWARD.read_text())
    assert [n for n, _ in tags] == ["AddressHashTag", "CoreClock", "DeviceClock", "SsidCodeTag"]
    assert {(a[0], a[1], a[2]) for a in aliases} == {("AddressHash", "Id", "AddressHashTag"), ("SsidCode", "Id", "SsidCodeTag"),
                                                     ("DeviceSample", "SampleIndex", "DeviceClock"), ("DeviceSampleCount", "SampleCount", "DeviceClock"),
                                                     ("CoreSample", "SampleIndex", "CoreClock"), ("CoreSampleCount", "SampleCount", "CoreClock")}


def test_a_wrong_order_in_the_closed_type_block_is_reported():
    text = FORWARD.read_text()
    a, b = "struct CoreClock;", "struct DeviceClock;"
    swapped = text.replace(a, "@@").replace(b, a).replace("@@", b)
    assert "the tags of the closed types are not in alphabetical order" in check_forward(swapped, _library())
    a, b = "using CoreSample = SampleIndex<CoreClock>;", "using SsidCode = Id<SsidCodeTag, uint8_t>;"
    swapped = text.replace(a, "@@").replace(b, a).replace("@@", b)
    assert "the aliases of the closed types are not in alphabetical order" in check_forward(swapped, _library())


def test_a_tag_inside_the_list_or_defined_by_the_library_and_a_stray_tag_are_reported():
    text = FORWARD.read_text()
    moved = _without_line(text, "struct SsidCodeTag;").replace("struct AckCandidate;", "struct AckCandidate;\nstruct SsidCodeTag;")
    assert any("the tag SsidCodeTag is not after the list" in p for p in check_forward(moved, _library()))
    types = dict(_library())
    types["DeviceClock"] = ("struct", "", "", "cpp/src/base/fake.h")
    assert any("the tag DeviceClock is defined by the library" in p for p in check_forward(text, types))
    texts = {"cpp/src/rx/fake.h": "namespace modem {\nstruct DeviceClock;\n}\n"}
    assert stray_forward_declarations(texts, _library(), _tags()) == ["cpp/src/rx/fake.h:2: struct DeviceClock"]

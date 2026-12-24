#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Check every `python -m ...` command of the field documents against the code (task 0043 part 3). Nothing radiates.

    python3 tools/check_field_commands.py            # fast: module exists, every --flag exists in the live argparse parser, choices valid
    python3 tools/check_field_commands.py --run      # also run the non-radiating ones in a scratch directory (about a minute)
    python3 tools/check_field_commands.py --docs FILE ...   # other documents

Extraction: code blocks (backslash continuations joined) and inline `backtick` spans of the documents. Placeholders (<x>, ..., [optional],
a|b) are skipped. The parser is taken from the live module without running main: build_parser() if there is one, else parse_args([]) or
main([]) with ArgumentParser.parse_args patched to hand over the parser. Exit code 1 on any problem.

--run never passes --transmit or --conducted and never opens a device: on-air sounder.tx commands of the documents are run as dry runs
(--transmit, --path and --duration removed, a small --frames, --out in the scratch directory); field_check / threshold_check run on the
I/Q file of that dry run (the receivers' own file input).
"""
import argparse
import importlib
import importlib.util
import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DOCS = ["docs/field-day-plan.md", "docs/field-runbook.md", "docs/onair-test-procedure.md", "analysis/README.md", "sounder/README.md"]
CMD = re.compile(r"\bpython3? -m\s+([A-Za-z_][\w.]*)")
SHELL_END = re.compile(r"\s(?:\||\|\||&&|;|\d?>>?)\s")
PLACEHOLDER = re.compile(r"<[^>]*>|\.\.\.|…|[|{}]")
FLAG = re.compile(r"^(--[A-Za-z][\w-]*)(?:=(.*))?$")
DRY_FRAMES = 40


@dataclass
class Cmd:
    doc: str
    line: int
    text: str
    module: str = ""
    argv: tuple = ()
    problems: tuple = ()

    @property
    def where(self):
        return f"{self.doc}:{self.line}"


def _logical_lines(text):
    """(line number, text, in_fence): code lines with backslash continuations joined, prose lines with an inline `span`
    that is wrapped over several lines joined (a line with an odd number of backticks takes the next lines)."""
    fence, buf, start, span = False, None, 0, None
    for n, raw in enumerate(text.splitlines(), 1):
        if raw.lstrip().startswith("```"):
            fence = not fence
            continue
        if fence:
            if buf is None:
                buf, start = "", n
            if raw.rstrip().endswith("\\"):
                buf += raw.rstrip()[:-1] + " "
                continue
            yield start, buf + raw, True
            buf = None
        elif span is not None:
            span = (span[0], span[1] + " " + raw.strip())
            if span[1].count("`") % 2 == 0 or not raw.strip():
                yield span[0], span[1], False
                span = None
        elif raw.count("`") % 2 == 1:
            span = (n, raw)
        else:
            yield n, raw, False
    if span is not None:
        yield span[0], span[1], False


def _cut(cmd):
    """Command text from `python -m` to the end of the shell command (comment, pipe, redirect, && removed)."""
    cmd = re.sub(r"\s+#\s.*$", "", cmd)
    return SHELL_END.split(cmd)[0].strip()


def extract(path):
    """All python -m commands of one document: ([Cmd], [error text]); an error for a line with the pattern but no command."""
    text = Path(path).read_text()
    rel = str(Path(path).resolve().relative_to(REPO)) if Path(path).resolve().is_relative_to(REPO) else str(path)
    out, errors = [], []
    for n, line, in_fence in _logical_lines(text):
        found = []
        if in_fence:
            m = CMD.search(line)
            if m:
                found.append(_cut(line[m.start():]))
        else:
            for span in re.findall(r"`([^`\n]+)`", line):
                m = CMD.search(span)
                if m:
                    found.append(_cut(span[m.start():]))
        if CMD.search(line) and not found:
            errors.append(f"{rel}:{n}: python -m outside a code block or backticks (not checked): {line.strip()[:80]}")
        out += [Cmd(rel, n, f) for f in found]
    for c in out:
        c.module = CMD.match(c.text).group(1)
        rest = c.text[CMD.match(c.text).end():]
        try:
            toks = shlex.split(rest)
        except ValueError:
            toks = rest.split()
        c.argv = tuple(toks)
    return out, errors


class _Captured(Exception):
    def __init__(self, parser):
        super().__init__("parser")
        self.parser = parser


def get_parser(module):
    """The argparse parser of a module (without running anything), or None."""
    import argparse as ap
    mod = importlib.import_module(module)
    names = ("build_parser", "make_parser")
    for n in names:
        if callable(getattr(mod, n, None)):
            return getattr(mod, n)()
    saved = ap.ArgumentParser.parse_args, ap.ArgumentParser.parse_known_args

    def grab(self, *a, **k):
        raise _Captured(self)
    ap.ArgumentParser.parse_args = ap.ArgumentParser.parse_known_args = grab
    try:
        for n in ("parse_args", "main"):
            fn = getattr(mod, n, None)
            if callable(fn):
                try:
                    fn([])
                except _Captured as c:
                    return c.parser
                except SystemExit:
                    pass
    finally:
        ap.ArgumentParser.parse_args, ap.ArgumentParser.parse_known_args = saved
    return None


def _actions(parser):
    """{option string: action} of the parser and of all its sub-parsers."""
    import argparse as ap
    found = {}
    for act in parser._actions:
        for o in act.option_strings:
            found.setdefault(o, act)
        if isinstance(act, ap._SubParsersAction):
            for sub in act.choices.values():
                for o, a in _actions(sub).items():
                    found.setdefault(o, a)
    return found


def _skip(tok):
    return bool(PLACEHOLDER.search(tok)) or tok in ("[", "]")


def check(cmd, parsers):
    """Problems of one command: module missing, no main guard, unknown flag, value not in choices."""
    probs = []
    top = cmd.module.split(".")[0]
    try:
        spec = importlib.util.find_spec(cmd.module)
    except (ImportError, ValueError):
        spec = None
    if spec is None:
        return (f"module {cmd.module} not found",)
    if not (REPO / top).is_dir():
        return ()                      # external module (pytest ...): only its existence is checked
    if spec.origin and spec.origin.endswith(".py") and spec.submodule_search_locations is None \
            and "__main__" not in Path(spec.origin).read_text():
        probs.append(f"{cmd.module} has no __main__ guard (python -m does nothing)")
    if cmd.module not in parsers:
        try:
            parsers[cmd.module] = get_parser(cmd.module)
        except Exception as e:                        # noqa: BLE001
            parsers[cmd.module] = None
            probs.append(f"import of {cmd.module} failed: {type(e).__name__}: {e}")
    parser = parsers[cmd.module]
    if parser is None:
        return tuple(probs) or ((f"no argparse parser found in {cmd.module}",) if any(t.startswith("--") for t in cmd.argv) else ())
    acts = _actions(parser)
    toks = [t.strip("[]") for t in cmd.argv]
    for i, tok in enumerate(toks):
        m = FLAG.match(tok)
        if not m or _skip(tok.split("=")[0]):
            continue
        flag, val = m.groups()
        act = acts.get(flag)
        if act is None:
            probs.append(f"unknown flag {flag}")
            continue
        if val is None and act.nargs in (None, 1) and act.choices and i + 1 < len(toks) and not toks[i + 1].startswith("--"):
            val = toks[i + 1]
        if val is not None and act.choices and not _skip(val) and val:
            try:
                v = act.type(val) if act.type else val
            except (TypeError, ValueError):
                v = val
            if v not in act.choices:
                probs.append(f"{flag} {val}: not one of {list(act.choices)}")
    return tuple(probs)


def check_docs(docs=DOCS):
    parsers, cmds, errors = {}, [], []
    for d in docs:
        found, errs = extract(REPO / d)
        cmds += found
        errors += errs
    for c in cmds:
        c.problems = check(c, parsers)
    return cmds, errors


# ---- --run: the non-radiating commands ----------------------------------------------------------------------------------

def dry_variant(cmd):
    """Argv (after `-m sounder.tx`) of the dry run of a sounder.tx command of the documents, or None.
    On-air commands: --transmit, --path X, --duration X removed, --frames and --out added. Never --transmit / --conducted."""
    toks = list(cmd.argv)
    out, i = [], 0
    while i < len(toks):
        t = toks[i]
        if t in ("--transmit", "--conducted"):
            i += 1
        elif t in ("--path", "--duration"):
            i += 2
        elif t.startswith(("--path=", "--duration=")):
            i += 1
        else:
            out.append(t)
            i += 1
    if any(_skip(t) for t in out if t.startswith("--") or not t.startswith("-")):
        return None
    return out


def _payload_bytes(argv):
    try:
        return int(argv[argv.index("--payload-bytes") + 1])
    except (ValueError, IndexError):
        return 0


LONG_SNR_DB = 25.0


def _long_burst_check(out, nbytes, tmp, rows):
    """Long-burst field test (task 0044 item 4): the largest dry run with white noise at 25 dB SNR (34 kHz) through field_check:
    every burst decodes and the SNR line is within 2 dB (the transmitter is on air > 90 % of the time; field_check's noise
    estimate failed there before 2026-10-31)."""
    import json
    import numpy as np
    x = np.fromfile(out.with_suffix(".cf32"), np.complex64)
    on = np.abs(x) > 1e-4
    pn = np.mean(np.abs(x[on]) ** 2) / 10 ** (LONG_SNR_DB / 10) * 226.4 / 34.0
    rng = np.random.default_rng(1)
    noisy = tmp / f"{out.name}_noise"
    (x + np.sqrt(pn / 2) * (rng.standard_normal(len(x)) + 1j * rng.standard_normal(len(x)))).astype(np.complex64).tofile(noisy.with_suffix(".cf32"))
    noisy.with_suffix(".sigmf-meta").write_text(out.with_suffix(".sigmf-meta").read_text())
    res = tmp / "field_long"
    label = f"analysis.field_check on {nbytes}-byte bursts at {LONG_SNR_DB:g} dB"
    r = _run(["analysis.field_check", str(noisy.with_suffix(".cf32")), "--no-gps", "--no-compare", "--site-card", str(tmp / "card_long.csv"),
              "--out", str(res)], label, rows)
    if r.returncode != 0:
        return
    d = json.loads((res / "field_check.json").read_text())
    m = d["modes"]
    ok = len(m) == 1 and m[0]["per"] == 0 and abs(d["snr_db_34k_median"] - LONG_SNR_DB) < 2.0
    rows.append((f"long bursts {nbytes} B: PER and SNR line", "ok" if ok else "FAIL",
                 f"{m[0]['mode'] if m else '-'} PER {m[0]['per'] if m else '-'}, SNR {d['snr_db_34k_median']:.1f} dB (duty {np.mean(on):.2f})"))


def _run(argv, label, rows, timeout=600):
    assert "--transmit" not in argv and "--conducted" not in argv, "the checker never radiates"
    r = subprocess.run([sys.executable, "-m", *argv], cwd=REPO, capture_output=True, text=True, timeout=timeout)
    ok = r.returncode == 0
    last = (r.stdout.strip().splitlines() or r.stderr.strip().splitlines() or [""])[-1][:90]
    rows.append((label, "ok" if ok else f"FAIL rc={r.returncode}", last if ok else (r.stderr.strip().splitlines() or [last])[-1][:90]))
    return r


def run_checks(cmds, frames=DRY_FRAMES, keep=False):
    """Dry runs of the on-air sounder.tx commands and the receiver tools on their I/Q. Returns [(label, status, detail)]."""
    rows = []
    tmp = Path(tempfile.mkdtemp(prefix="check_field_"))
    seen, ladder_out, long_out = set(), None, None
    for c in cmds:
        if c.module != "sounder.tx" or "--transmit" not in c.argv:
            continue
        v = dry_variant(c)
        if v is None:
            rows.append((c.where + " dry", "skip", "placeholder in the command"))
            continue
        key = " ".join(v)
        if key in seen:
            continue
        seen.add(key)
        out = tmp / f"rec_dry{len(seen)}_20260101T0000{len(seen):02d}Z"   # name pattern the threshold tool wants
        # a ladder cycle is 330 bursts at three rates: enough bursts for the cycle events of the Kaiser option
        n = frames if "--alternate-rrc-window" not in v else 335
        r = _run(["sounder.tx", *v, "--frames", str(n), "--out", str(out)], f"{c.where} sounder.tx dry run", rows)
        if r.returncode == 0 and "ladder" in key and "--alternate-rrc-window" in key:
            ladder_out = out
        nb = _payload_bytes(v)
        if r.returncode == 0 and nb >= 4096 and (long_out is None or nb > long_out[1]):
            long_out = (out, nb)
    if ladder_out is None:
        ladder_out = tmp / "rec_dry0_20260101T000000Z"
        _run(["sounder.tx", "--mode", "packets", "--frame", "v1", "--payload-mode", "ladder", "--payload-bytes", "250",
              "--ladder-rates", "28300", "--bursts-per-mode", "2", "--frames", "22", "--out", str(ladder_out)], "fallback ladder dry run", rows)
    cf32 = ladder_out.with_suffix(".cf32")
    if cf32.exists():
        res = tmp / "field"
        _run(["analysis.field_check", str(cf32), "--no-gps", "--no-compare", "--site-card", str(tmp / "card.csv"), "--out", str(res)],
             "analysis.field_check on the dry-run I/Q", rows)
        _run(["analysis.field_check", "--noise-only", str(cf32), "--no-gps", "--out", str(tmp / "noise")],
             "analysis.field_check --noise-only on the dry-run I/Q", rows)
        _run(["analysis.power_trace", str(cf32), "--out", str(tmp / "trace.json")], "analysis.power_trace on the dry-run I/Q", rows)
        if (res / "bursts.csv").exists():
            _run(["analysis.threshold_check", f"dry={res / 'bursts.csv'}", "--out", str(tmp / "thr")], "analysis.threshold_check on its bursts", rows)
            log = _synthetic_log(ladder_out, tmp / "onair.jsonl")
            if log:
                _run(["analysis.threshold_check", f"dry={res / 'bursts.csv'}", "--split-by-shaping", str(log), "--out", str(tmp / "split")],
                     "analysis.threshold_check --split-by-shaping (synthetic log)", rows)
                _split_semantics(tmp / "split" / "split_by_shaping.json", rows)
    if long_out is not None:
        _long_burst_check(*long_out, tmp, rows)
    if keep:
        rows.append(("scratch directory (kept)", "info", str(tmp)))
    else:
        shutil.rmtree(tmp, ignore_errors=True)
    return rows


def _split_semantics(js, rows):
    """The cycle lines written by sounder.tx must be what threshold_check reads: every burst of the dry run gets a cycle."""
    try:
        d = json.loads(Path(js).read_text())
        r = d["runs"]["dry"]
        ok = d["cycles"] >= 1 and r["assigned"] > 0 and d["unassigned"] == 0
        rows.append(("log lines (sounder.tx) match threshold_check", "ok" if ok else "FAIL mismatch",
                     f"{d['cycles']} cycles, {r['assigned']} bursts assigned, {d['unassigned']} not ({r['start_utc_source']})"))
    except (OSError, KeyError, ValueError) as e:
        rows.append(("log lines (sounder.tx) match threshold_check", "FAIL", f"{type(e).__name__}: {e}"))


def _synthetic_log(base, log):
    """logs/onair.jsonl lines as sounder.tx writes them (events, end record), built from the dry run's metadata."""
    meta = json.loads(base.with_suffix(".sigmf-meta").read_text())
    start = meta["captures"][0]["core:datetime"]
    evs = list(meta["global"].get("sounder:events", []))
    if not evs:
        return None
    lines = [{"event_utc": start, "start_utc": start, "callsign": "TEST", **e} for e in evs]
    end = {"start_utc": start, "tx_start_utc": start, "callsign": "TEST", "status": "ok"}
    if any(str(e.get("shaping", "")).startswith("kaiser") for e in evs):
        end["alternate_rrc_window"] = 6.0
    lines.append(end)
    log.write_text("".join(json.dumps(d) + "\n" for d in lines))
    return log


def table(rows, head):
    w = [max(len(str(r[i])) for r in rows + [head]) for i in range(len(head))]
    for r in [head, tuple("-" * x for x in w)] + rows:
        print("  ".join(str(c).ljust(w[i]) for i, c in enumerate(r)).rstrip())


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--docs", nargs="+", default=DOCS, help="documents to check (default: the field documents)")
    p.add_argument("--run", action="store_true", help="also run the non-radiating commands (dry runs, receiver tools on the dry-run I/Q)")
    p.add_argument("--keep", action="store_true", help="--run: keep the scratch directory (I/Q, logs, results) and print its path")
    p.add_argument("--quiet", action="store_true", help="print only problems")
    a = p.parse_args(argv)
    sys.path.insert(0, str(REPO))
    cmds, errors = check_docs(a.docs)
    rows = [(c.where, c.module, f"{sum(t.startswith('--') for t in c.argv)} flags", "ok" if not c.problems else "; ".join(c.problems)) for c in cmds]
    bad = [r for r in rows if r[3] != "ok"]
    if not a.quiet:
        table(rows, ("where", "module", "flags", "result"))
    else:
        table(bad, ("where", "module", "flags", "result")) if bad else None
    for e in errors:
        print("ERROR", e)
    n_bad = len(bad) + len(errors)
    if a.run:
        print("\n--run (dry runs, nothing radiates):")
        run_rows = run_checks(cmds, keep=a.keep)
        table(run_rows, ("step", "status", "detail"))
        n_bad += sum(r[1].startswith("FAIL") for r in run_rows)
    print(f"\n{len(cmds)} commands in {len(a.docs)} documents, {n_bad} problem(s)")
    return 1 if n_bad else 0


if __name__ == "__main__":
    sys.exit(main())

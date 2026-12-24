# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""tools/check_field_commands.py (task 0043 part 3): extraction and flag checks (fast); the dry runs are slow."""
import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("check_field_commands", REPO / "tools" / "check_field_commands.py")
cfc = importlib.util.module_from_spec(spec)
sys.modules["check_field_commands"] = cfc
spec.loader.exec_module(cfc)

DOC = """# Title
Text with `python3 -m analysis.field_check --noise-only --device rtlsdr --site "A B"` inline, and a prose mention of `pytest`.
A wrapped span: `python3 -m analysis.field_check --duration 120
--site NAME [--gps-udp PORT]` goes on.
```
python -m sounder.tx --transmit --path direct --callsign OE3TEC \\
  --mode packets --frame v1 --payload-mode ladder \\
  --power-schedule "-10:600,-15:600"   # comment --not-a-flag
MODEM_JOBS=4 python3 -m analysis.threshold_check LABEL=<rec>_bursts.csv ... --out <dir> | tee x.log
```
"""


def _doc(tmp_path, text=DOC):
    p = tmp_path / "doc.md"
    p.write_text(text)
    return p


def test_extract_blocks_inline_wrapped(tmp_path):
    cmds, errors = cfc.extract(_doc(tmp_path))
    assert errors == []
    assert [c.module for c in cmds] == ["analysis.field_check", "analysis.field_check", "sounder.tx", "analysis.threshold_check"]
    assert cmds[1].line == 3 and "[--gps-udp" in cmds[1].argv                      # span wrapped over two lines
    tx = cmds[2]
    assert "--payload-mode" in tx.argv and "--not-a-flag" not in tx.argv           # continuations joined, comment cut
    assert "tee" not in cmds[3].argv                                               # cut at the pipe
    assert tx.argv[tx.argv.index("--power-schedule") + 1] == "-10:600,-15:600"


def test_flags_and_choices_checked_against_live_parser(tmp_path):
    cmds, _ = cfc.extract(_doc(tmp_path))
    parsers = {}
    assert [cfc.check(c, parsers) for c in cmds] == [(), (), (), ()]            # placeholders skipped, all flags exist
    bad = cfc.Cmd("x.md", 1, "", "sounder.tx", ("--transmit", "--path", "nowhere", "--no-such-flag", "--ladder-rates=1"))
    probs = cfc.check(bad, parsers)
    assert any("unknown flag --no-such-flag" in p for p in probs)
    assert any("--path nowhere" in p for p in probs)
    assert cfc.check(cfc.Cmd("x.md", 1, "", "sounder.nonexistent", ()), parsers) == ("module sounder.nonexistent not found",)
    assert cfc.check(cfc.Cmd("x.md", 1, "", "pytest", ("--whatever",)), parsers) == ()   # external module: existence only


def test_subparser_flags_and_build_parser():
    parsers = {}
    c = cfc.Cmd("x.md", 1, "", "analysis.rx_calibration", ("chain", "--conducted", "--tx-gains", "30:56:2"))
    assert cfc.check(c, parsers) == ()
    assert cfc.check(cfc.Cmd("x.md", 1, "", "analysis.rx_calibration", ("chain", "--bogus")), parsers) == ("unknown flag --bogus",)


def test_a_command_outside_code_is_reported(tmp_path):
    cmds, errors = cfc.extract(_doc(tmp_path, "run python -m analysis.field_check --foo now\n"))
    assert cmds == [] and len(errors) == 1


def test_field_documents_are_consistent_with_the_code():
    cmds, errors = cfc.check_docs()
    assert len(cmds) > 40 and errors == []
    assert [(c.where, c.problems) for c in cmds if c.problems] == []


def test_dry_variant_never_transmits():
    c = cfc.Cmd("x.md", 1, "", "sounder.tx", ("--transmit", "--path", "direct", "--conducted", "--duration", "60", "--mode", "sounder"))
    assert cfc.dry_variant(c) == ["--mode", "sounder"]
    with pytest.raises(AssertionError):
        cfc._run(["sounder.tx", "--transmit"], "x", [])


@pytest.mark.slow
def test_dry_runs_of_the_field_commands():
    cmds, _ = cfc.check_docs()
    rows = cfc.run_checks(cmds)
    assert [r for r in rows if r[1].startswith("FAIL")] == []
    assert any(r[0].startswith("log lines") and r[1] == "ok" for r in rows)

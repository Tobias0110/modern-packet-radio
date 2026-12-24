# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0094 B: `--ack-margin-ms` of tools/loop_table.py reaches every case, and the worker's profile (`sim.iqloop.run.case_hw`) carries it."""
from sim.iqloop import run
from tnc import hwprofile
from tools import loop_table


def test_case_hw_applies_the_margin_override_only_when_given():
    base = hwprofile.PRESETS["pi4_hat150"]
    assert run.case_hw(dict(run.DEFAULTS, hw="pi4_hat150")) == base
    h = run.case_hw(dict(run.DEFAULTS, hw="pi4_hat150", ack_margin_ms=12.5))
    assert h.ack_ready_margin_s == 0.0125 and h.ack_margin_total_s == 0.0125 and h.name == "pi4_hat150"
    assert h.decode_c0_s == base.decode_c0_s and h.ack_ready_k == base.ack_ready_k          # nothing else changes
    assert abs(h.ack_timeout_s - base.ack_timeout_s - (0.0125 - base.ack_margin_total_s)) < 1e-12


def test_option_reaches_the_cases_and_the_workers(monkeypatch, tmp_path):
    seen = []

    def fake_pmap(fn, cases, jobs=None):
        seen.extend(cases)
        raise SystemExit
    monkeypatch.setattr(loop_table.parallel, "pmap", fake_pmap)
    for arg, want in (([], None), (["--ack-margin-ms", "12.5"], 12.5)):
        seen.clear()
        try:
            loop_table.main(["--hw", "pi4_hat150", "--sizes", "1", "--no-scan-table", "--out", str(tmp_path), *arg])
        except SystemExit:
            pass
        assert seen and {c.get("ack_margin_ms") for c in seen} == {want}
        assert len({loop_table.key(c) for c in seen}) == len(seen)          # the row keys are those of the default table

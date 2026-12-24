# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0079 item 4: the Pi decode model of results.json is the fit of the Pi log (NEON), and rule A on it gives the reported count."""
import json

import pytest

from analysis import decode_model_pi_0079 as P
from analysis import decode_model_0076 as M

RES = P.OUT / "results.json"
pytestmark = pytest.mark.skipif(not (P.LOG.exists() and RES.exists()), reason="Pi board log or results.json of task 0079 not present")


def test_neon_fit_and_rule_a_match_results_json():
    res = json.loads(RES.read_text())
    rows = P.pi_rows()["neon"]
    assert len(rows) == 198
    f, hw = P.pi_profiles({"neon": rows})["neon"]
    r = res["fit"]["neon"]
    assert f["c0"] == pytest.approx(r["c0_fit"], rel=1e-9) and f["c1"] == pytest.approx(r["c1"], rel=1e-9)
    assert list(f["c2"]) == pytest.approx(r["c2"], rel=1e-9) and f["rms"] == pytest.approx(r["rms"], rel=1e-9)
    s = M.rule_a_summary(M.rule_a(hw, rows))
    assert s["rows"] == 198 and s["too_short"] == res["rule_a"]["neon"]["pi"]["too_short"] == 0

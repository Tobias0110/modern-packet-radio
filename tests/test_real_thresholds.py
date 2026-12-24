# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0032 item 1: measured thresholds as an option (sim/real_thresholds.json); defaults unchanged."""
import json
import sys

import numpy as np
import pytest

from analysis import onair_report as O

REPO = O.REPO
sys.path.insert(0, str(REPO / "sim"))
import impulse_sim as IS  # noqa: E402

PAIRS = [("QPSK 1/2", "28.3k"), ("16-QAM 3/4", "14.15k"), ("64-QAM 5/6", "7.08k")]


def test_defaults_unchanged():
    # values computed before task 0032
    assert O.predicted_per("QPSK 1/2", "28.3k", 254, None, 8.0, 7075.0) == pytest.approx(0.7036796511013437, abs=1e-12)
    assert O.predicted_per("16-QAM 3/4", "14.15k", 254, None, 14.0, 7075.0) == pytest.approx(0.9701589498954354, abs=1e-12)
    assert O.predicted_per("64-QAM 5/6", "7.08k", 254, None, 18.0, 7075.0) == pytest.approx(0.9995990381948728, abs=1e-12)
    assert O.predicted_per("QPSK 1/2", "28.3k", 254, None, 8.0, 7075.0, real=False) == O.predicted_per("QPSK 1/2", "28.3k", 254, None, 8.0, 7075.0)
    assert [IS.threshold_db(m, r) for m, r in PAIRS] == [4.75, 10.25, 15.0]
    assert [IS.threshold_db(m, r, real=False) for m, r in PAIRS] == [4.75, 10.25, 15.0]


def test_json_matches_results_file():
    j = json.loads((REPO / "sim" / "real_thresholds.json").read_text())
    d = json.loads((REPO / "analysis" / "results" / "real_threshold_20261028" / "results.json").read_text())
    assert j["source"] and len(j["thresholds"]) == len(d["thresholds"]) == 33
    for a, b in zip(j["thresholds"], d["thresholds"]):
        assert (a["mode"], a["rate"]) == (b["mode"], b["rate"])
        assert a["abstraction_db"] == b["abstraction_db"] and a["real_db"] == pytest.approx(b["real_db"], abs=1e-3)


@pytest.mark.parametrize("mode,rate", PAIRS)
def test_real_threshold_db(mode, rate):
    j = next(t for t in json.loads((REPO / "sim" / "real_thresholds.json").read_text())["thresholds"] if (t["mode"], t["rate"]) == (mode, rate))
    assert IS.threshold_db(mode, rate, real=True) == j["real_db"] != IS.threshold_db(mode, rate)


@pytest.mark.parametrize("mode,rate", PAIRS)
def test_real_predicted_per_ten_percent_at_json_value(mode, rate):
    _, rc = O._sim_modules()
    mod = next(m["mod"] for m in rc.LAD if O._norm_mode(m["name"]) == O._norm_mode(mode))
    off = -10 * np.log10(34e3 / 28300) + rc.PAPR[mod]            # SNR34 -> peak-referenced
    real = IS.threshold_db(mode, rate, real=True)
    f = lambda s: O.predicted_per(mode, rate, 254, None, s + off, 7075.0, real=True)  # noqa: E731
    assert f(real) == pytest.approx(0.1, abs=0.01)
    lo, hi = real - 1.0, real + 1.0
    for _ in range(30):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if f(mid) > 0.1 else (lo, mid)
    assert abs((lo + hi) / 2 - real) < 0.05
    assert f(real - 2) > f(real) > f(real + 2)
    # trace path shifts the same way: a trace dict at the flat SNR gives the flat result for g = ones
    tr = {"_g": np.ones(3000), "_snr_peak": real + off}
    assert O.predicted_per(mode, rate, 254, tr, None, 7075.0, real=True) == pytest.approx(f(real), abs=1e-9)

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0032 item 4: analysis.threshold_check on synthetic bursts (known threshold shift recovered, bounds, loader)."""
import csv

import numpy as np
import pytest

from analysis import threshold_check as T

MODE, RATE = "16-QAM 2/3", "28.3k"


def synth(delta_abs, n=600, seed=1):
    rng = np.random.default_rng(seed)
    snr = rng.uniform(8.0, 16.0, n)
    ok = rng.random(n) >= T.pred(MODE, RATE, snr, delta_abs)
    return snr, ok


def test_fit_recovers_shift():
    snr, ok = synth(1.5)
    f = T.fit_shift(MODE, RATE, snr, ok)
    assert f["status"] == "point" and f["lo"] <= 1.5 <= f["hi"] and abs(f["delta_abs"] - 1.5) < 0.6


def test_real_is_abstraction_shifted():
    snr, ok = synth(0.0)
    f = T.with_real(T.fit_shift(MODE, RATE, snr, ok), MODE, RATE)
    s = T.shift_real(MODE, RATE)
    assert s < 0 and f["real_delta"] == pytest.approx(f["delta_abs"] - s)
    assert T.pred_real(MODE, RATE, 11.0) == pytest.approx(T.pred(MODE, RATE, 11.0 - s))   # curve moved to lower SNR
    assert T.pred_real(MODE, RATE, 10.376) == pytest.approx(0.1, abs=0.03)                 # real 10 % point


def test_all_pass_far_above_is_upper_bound():
    f = T.fit_shift(MODE, RATE, np.full(100, 20.0), np.ones(100, bool))
    assert f["status"] == "upper" and f["delta_abs"] is None and f["hi"] > 5
    assert T.fmt_fit(f).startswith("<=")


def test_load_and_analyse(tmp_path):
    snr, ok = synth(1.0, n=300)
    p = tmp_path / "x_bursts.csv"
    with open(p, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["mode", "rate", "status", "snr_db", "hdr_ok", "pay_ok", "impulse", "truncated"])
        for i, (s, o) in enumerate(zip(snr, ok)):
            w.writerow([MODE, RATE, "found", f"{s:.2f}", True, bool(o), i % 10 == 0, False])
        w.writerow([MODE, RATE, "lost", "", False, "", False, False])
    bursts, skip = T.load_run(p)
    assert len(bursts) == 300 and skip["not_found"] == 1
    res = T.analyse({"synthetic": p}, min_bursts=20)
    assert res["runs"]["synthetic"]["impulse_bursts_excluded"] == 30 and res["summary"][0]["n"] == 270
    assert res["summary"][0]["status"] == "point" and res["per_vs_snr"]
    assert "delta vs real" in T.report(res)

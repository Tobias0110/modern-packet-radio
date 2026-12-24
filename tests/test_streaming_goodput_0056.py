# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0056 item 4: streaming loss in goodput terms (small, reads the committed thresholds; no simulation)."""
from analysis import streaming_goodput_0056 as G


def _toy():
    return {("x", 1024): {"QPSK 1/2": {"thr": 5.0, "grow": 0.5, "causal": None, "ppm0": False},
                          "QPSK 3/4": {"thr": 8.0, "grow": None, "causal": 2.0, "ppm0": False}}}


def test_fill_losses_marks_assumptions():
    g = G.fill_losses(_toy())
    m = g[("x", 1024)]
    assert m["QPSK 3/4"]["grow"] == 0.5 and m["QPSK 3/4"]["grow_src"] == "assumed: size"
    assert m["QPSK 1/2"]["causal"] == 2.0 and m["QPSK 1/2"]["causal_src"] == "assumed: size"
    assert m["QPSK 1/2"]["grow_src"] == "measured"


def test_best_goodput_steps_and_columns():
    thr = {"QPSK 1/2": 5.0, "QPSK 3/4": 8.0}
    assert G.best_goodput(thr, 1024, 4.9, "conservative") == (0.0, None)
    g5, m5 = G.best_goodput(thr, 1024, 6.0, "conservative")
    g8, m8 = G.best_goodput(thr, 1024, 8.0, "conservative")
    assert m5 == "QPSK 1/2" and m8 == "QPSK 3/4" and g8 > g5
    assert G.best_goodput(thr, 1024, 8.0, "protocol")[0] > g8      # smaller overhead, higher goodput


def test_curves_streaming_never_better_than_batch_on_real_thresholds():
    groups = G.fill_losses(G.pick(G.load()))
    rows, summary = G.curves(groups)
    assert {s["channel"] for s in summary} >= {"awgn", "rice13", "rice5", "ray5", "ray13"}
    for r in rows:
        for rc in G.RECEIVERS:
            assert r[f"{rc}_conservative_kbps"] <= r["batch_conservative_kbps"] + 1e-6
    for s in summary:
        assert s["grow_conservative"]["mean_pct"] <= s["causal_conservative"]["mean_pct"] + 1e-6 or s["channel"] == "ray5"

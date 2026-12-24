# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0089 B.4 (b): the tracking study runs, is deterministic and orders the variants on a fast-fading channel."""
import numpy as np

from analysis import tracking_0089 as T


def test_run_one_deterministic_and_ordered():
    case = ("STRESS", 25.0, 5.0, 4, 200, 16, True, 3)
    a, b = T.run_one(case), T.run_one(case)
    assert a == b
    sinr = lambda v, k: -10 * np.log10(a["res"][v][k]["e2"])   # noqa: E731
    assert sinr("V5", "10.0") > sinr("V3b", "10.0") > sinr("V2", "0") + 3.0      # the pilot-aided window beats the receiver's one retraining
    assert sinr("V2", "0") > sinr("V0", "0")


def test_static_channel_variants_agree():
    r = T.run_one(("STRESS", 25.0, 0.0, 4, 100, 16, True, 1))["res"]
    s = {v: -10 * np.log10(r[v][k]["e2"]) for v, k in (("V2", "0"), ("V3b", "20.0"), ("V5", "20.0"))}
    assert abs(s["V5"] - s["V2"]) < 3.0

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0053 item 8: the grid functions of analysis.clock_grid_0053 (as specified in docs/cpp-handoff.md)."""
import numpy as np
import pytest

from analysis import clock_grid_0053 as C
from analysis import rx_v1, synth_v1
from sounder import frame_v1 as F


@pytest.fixture(autouse=True)
def _restore_receiver():
    """The study installs its own sample_clock and sets the grid; restore both (task 0054 made the default selectable)."""
    grid, sc = rx_v1.SFO_GRID, rx_v1.sample_clock
    yield
    rx_v1.SFO_GRID, rx_v1.sample_clock = grid, sc


def parab(true):
    return lambda e: 1.0 + 1e-3 * (e - true) ** 2


def test_evaluation_counts_and_skip():
    for v, n in (("full", 13), ("proposal", 5), ("refine7", 7)):
        eps, ev = C.grid_search(v, parab(18.0), 5000)
        assert ev == n
        assert abs(eps - 18.0) < 1e-6          # a parabolic cost is recovered exactly
    assert C.grid_search("proposal", parab(18.0), 999) == (0.0, 0)
    assert C.grid_search("refine7", parab(18.0), 999) == (0.0, 0)
    assert C.grid_search("full", parab(18.0), 999)[1] == 13   # full has no length rule (the 30-pilot rule is in the caller)


def test_edge_behaviour():
    # a minimum at +50 lies between the points +30 and +60: proposal parabola; refine7 reaches it also at the edge point
    eps, _ = C.grid_search("refine7", parab(50.0), 5000)
    assert abs(eps - 50.0) < 1e-6
    # a minimum outside the 5 points (+75): proposal stops at the edge (60), refine7 moves one half step further (75)
    assert C.grid_search("proposal", parab(75.0), 5000)[0] == 60.0
    assert C.grid_search("refine7", parab(75.0), 5000)[0] == 75.0


def test_full_matches_receiver_function():
    b = F.build_burst(F.Header(source="OE3TEC", seq=3), F.test_payload(3, 1024), "16-QAM 3/4", 28300)
    y, _ = synth_v1.recording([b], 30.0, sfo_ppm=30.0, seed=2)
    rx_v1.SFO_GRID = "full"
    orig = rx_v1.sample_clock
    try:
        C._STATE["n_sym"] = lambda p: 10 ** 5
        calls = []
        rx_v1.sample_clock = lambda *a, **k: calls.append(orig(*a, **k)) or calls[-1]
        rx_v1.receive(y)
        ref = list(calls)
        C.install("full", 30.0)
        rx_v1.receive(y)
        got = [e for e, _, _ in C._STATE["log"]]
    finally:
        rx_v1.sample_clock = orig
    assert ref and np.allclose(ref, got)

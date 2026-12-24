# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis/block_independence_0053.py on tiny inputs (task 0053 item 6a): the experiment's verdicts are what the interface document relies on."""
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from analysis import block_independence_0053 as B  # noqa: E402


def test_random_blocks_partition_the_input():
    bl = B.random_blocks(5000, 1, 64, 1024)
    assert bl[0][0] == 0 and bl[-1][1] == 5000 and all(b[1] == c[0] for b, c in zip(bl, bl[1:]))


def test_filter_streaming_is_exact_and_naive_is_not():
    rng = np.random.default_rng(3)
    x = rng.standard_normal(3000) + 1j * rng.standard_normal(3000)
    r = B.run_filter(x, 2)
    assert r["verdict_streaming"] == "identical" and r["verdict_naive"] == "differs"
    assert all(v < 1e-9 for v in r["tiny_block_streaming"].values())


def test_search_on_a_short_vector():
    y = B.load_cf32(B.VEC / "search" / "clean.cf32")
    r = B.run_search(y, 1)
    assert r["candidates_whole"] == 1
    assert r["verdict_streaming"] == "identical" and r["min_lookahead_identical"] is not None
    text = B.report([("search/clean", r)])
    assert "## search" in text and "search/clean" in text

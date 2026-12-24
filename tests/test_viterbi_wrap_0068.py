# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0068 item 1: wrapping 16-bit Viterbi metrics (fast version with a fixed small seed set; the 1.1e7 run is
analysis/viterbi_wrap_0068.py, results in analysis/results/viterbi_wrap_0068/)."""
import ctypes
import os
import sys

import numpy as np
import pytest

from analysis import viterbi_wrap_0068 as vw
from modem import fec

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sim"))
import viterbi_int as vi  # noqa: E402


@pytest.fixture(scope="module")
def lib():
    return vw.build_lib()


def _ptr(a):
    return a.ctypes.data_as(ctypes.c_void_p)


def test_bound_table():
    b = {md["name"]: vw.mode_bound(md) for md in fec.MODES}
    assert b["QPSK 1/2"]["spread_bound"] == 6 * 508          # (K-1) x B_max, B_max = 2 (127 + 127)
    assert b["QPSK 5/6"]["spread_bound"] == 8 * 254
    assert b["QPSK 2/3"]["spread_bound"] == 9 * 254
    for v in b.values():
        assert v["cmp_bound_early"] < 2 ** 15 and v["margin_vs_2^15"] > 1.5
        assert v["bits_needed_signed_late"] == 13


def test_c_chain_matches_python(lib):
    rng = np.random.default_rng(5)
    info = rng.integers(0, 2, vw.K_INFO).astype(np.uint8)
    coded = np.zeros(vw.NLLR, np.uint8)
    lib.vw_encode(_ptr(info), _ptr(coded))
    assert np.array_equal(coded, fec.conv_encode(info))
    perm = np.zeros(4000, np.int32)
    lib.vw_interleaver(4000, _ptr(perm))
    assert np.array_equal(perm, fec.interleaver(4000))
    # reference decoder against the NumPy integer model (decisions, traceback from state 0), noisy inputs at the threshold
    for mode in (0, 5, 10):
        q = np.zeros(vw.NLLR, np.int8)
        lib.vw_noise_llr(mode, vw.THR_DB[mode], 77 + mode, _ptr(coded), _ptr(q))
        assert np.abs(q.astype(int)).max() <= 127
        ref = vi.viterbi_int(q.astype(np.int16), vw.K_INFO)
        outs = {}
        for var in range(4):
            bits = np.zeros(vw.NSTEP, np.uint8)
            lib.vw_decode(_ptr(q), var, _ptr(bits), 0)
            outs[var] = bits[:vw.K_INFO]
        for var in range(4):
            assert np.array_equal(outs[var], ref), (mode, var)


def test_small_fixed_seed_run_zero_mismatches():
    agg = vw.run(codewords_per_cell=6, chunk=6, seed=68001, jobs=2)
    res = vw.summarise(agg, {"init_pen": vw.INIT_PEN}, 0.0)
    assert res["total_codewords"] == 6 * 110
    assert res["mismatches_total"] == {"w": 0, "n1": 0, "n32": 0}
    assert res["totals"]["sat_n1"] == 0 and res["totals"]["sat_n32"] == 0
    for r in res["modes"]:
        assert r["totals"]["spread_max"] <= r["bound"]["spread_bound"]
        assert r["totals"]["cmp_all"] < 2 ** 15
        assert r["classes"]["right"]["ref_err"] == 0          # correct maximum-magnitude input decodes
    assert res["pass"]


def test_harness_detects_a_violated_bound(lib):
    """A start penalty of 32000 breaks the 16-bit difference compare: the harness must see mismatches (teeth)."""
    lib.vw_set_init_pen(32000)
    try:
        st = np.zeros(len(vw.STATS), np.int64)
        lib.vw_run_cell(0, vw.CLASSES.index("segment"), 60, 1, _ptr(st))
        assert st[vw.STATS.index("dec_w")] > 0
    finally:
        lib.vw_set_init_pen(vw.INIT_PEN)

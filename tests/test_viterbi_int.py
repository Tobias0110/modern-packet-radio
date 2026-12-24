# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Tests of the integer Viterbi model sim/viterbi_int.py against modem.fec."""
import os
import sys
import numpy as np
import pytest

from modem import fec

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sim"))
import viterbi_int as vi  # noqa: E402

K = 200


def _llr_frames(md, snr_db, n, seed):
    rng = np.random.default_rng(seed)
    info = rng.integers(0, 2, (n, K))
    syms = np.stack([fec.encode_block(i, md) for i in info])
    nv = 10 ** (-snr_db / 10)
    y = syms + np.sqrt(nv / 2) * (rng.standard_normal(syms.shape) + 1j * rng.standard_normal(syms.shape))
    n_tx = fec.coded_bits(K, md["rate"])
    llr = fec.soft_demap(y, nv, md["bits_per_symbol"])[:, :n_tx]
    return info, fec.depuncture(fec.deinterleave(llr), md["rate"], 2 * (K + 6))


@pytest.mark.parametrize("md", fec.MODES, ids=lambda m: m["name"])
def test_noiseless(md):
    info, full = _llr_frames(md, 60.0, 4, 1)
    for bits, sc in ((8, "adaptive"), (6, "adaptive"), (8, "fixed")):
        out = vi.make_decoder(bits, sc, 0.5 if sc == "adaptive" else 16)(full, K)
        assert np.array_equal(out, info)


def test_agreement_with_float_high_resolution():
    md = fec.mode("16-QAM 3/4")
    info, full = _llr_frames(md, 12.0, 60, 2)
    ref = fec.viterbi(full, K)
    dec = vi.make_decoder(10, "adaptive", 0.25)(full, K)
    agree = np.mean(np.all(ref == dec, axis=1))
    assert agree >= 0.98          # measured 1.0 on this seed; allow rounding-induced differences on a few frames
    assert np.mean(ref != info) > 0   # the test point is noisy enough to be meaningful


def test_no_saturation_normal_use():
    for md in (fec.mode("QPSK 1/2"), fec.mode("64-QAM 5/6")):
        _, full = _llr_frames(md, 8.0, 20, 3)
        st = {}
        vi.make_decoder(8, "adaptive", 0.5, stats=st)(full, K)
        assert st["sat_events"] == 0
        assert st["max_spread"] < 4096          # far from the int16 limit of 32768
        assert st["max_bm"] <= 2 * 127


def test_quantise_edges():
    q = vi.quantise(np.array([0.5, 1.5, 2.5, -0.5, -2.5, 1e9, -1e9, 0.0]), 8, 1.0)
    assert q.dtype == np.int16
    assert q.tolist() == [0, 2, 2, 0, -2, 127, -127, 0]            # half to even, saturating, symmetric
    assert vi.quantise(np.array([1e9, -1e9]), 6, 1.0).tolist() == [31, -31]
    s = vi.adaptive_scale(np.array([[0, 2.0, -4.0, 0], [0, 0, 0, 0]]), 8, 0.5)
    assert np.allclose(s, [0.5 * 127 / 3.0, 1.0])


def test_pm_saturation_is_counted():
    q = np.full((1, 2 * (K + 6)), 127, np.int16)
    _, st = vi.viterbi_int(q, K, pm_bits=8, return_stats=True)     # 8-bit path metrics must clip
    assert st["sat_events"] > 0
    _, st = vi.viterbi_int(q, K, return_stats=True)
    assert st["sat_events"] == 0


def test_tie_rule_and_shape():
    out = vi.viterbi_int(np.zeros(2 * (K + 6), np.int16), K)
    assert out.shape == (K,) and out.sum() == 0                    # all ties: lower predecessor wins, like fec.viterbi
    assert np.array_equal(out, fec.viterbi(np.zeros(2 * (K + 6)), K))

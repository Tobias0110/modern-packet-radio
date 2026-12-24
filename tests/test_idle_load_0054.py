# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis.idle_load_0054 (task 0054 item 2): exact variants equal the receiver's path, own detect equals rx_v1_search, gates are subsets, model helpers."""
import sys
from pathlib import Path

import numpy as np
import pytest

from analysis import channel_filter as CF, idle_load_0054 as I, rx_v1_search as RS
from sounder import frame_v1 as F

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "sim"))


@pytest.fixture(scope="module")
def burst():
    import search_study as SS
    x, seq, n0, cfo = SS.signal({"mode": "QPSK 1/2", "rate": "7.08k", "snr_db": 3.0}, 5)
    return x, n0


def test_folded_filters_equal_plain():
    x = I.noise(0.6, 1)
    f = I.fir_sym(x, I.H_C)
    assert np.max(np.abs(f - CF.apply(x, I.H_C))) < 1e-12
    z = I.dec_sym(f, I.H_D)
    assert np.max(np.abs(z - RS.decimate(f))[100:-100]) < 1e-12
    assert len(z) == len(RS.decimate(f))


def test_composite_equals_cascade_inside():
    x = I.noise(0.6, 2)
    zb = I.FRONT_ENDS["base"](x)
    for fe in ("comp", "comp_sym"):
        assert len(I.FRONT_ENDS[fe](x)) == len(zb)
        assert np.max(np.abs(I.FRONT_ENDS[fe](x) - zb)[100:-100]) < 1e-12


def test_fused_close_to_cascade():
    x = I.noise(0.6, 3)
    zb, zf = I.FRONT_ENDS["base"](x), I.FRONT_ENDS["fused"](x)
    d = (zf - zb)[100:-100]
    assert np.mean(np.abs(d) ** 2) < 1e-5 * np.mean(np.abs(zb) ** 2)
    assert np.max(np.abs(I.FRONT_ENDS["fused_sym"](x) - zf)) < 1e-12        # folded and plain form agree, ends included


def test_own_detect_equals_rx_v1_search_and_gate_is_subset(burst):
    x, n0 = burst
    z = I.FRONT_ENDS["base"](x)
    ref = RS.detect(None, z=z)
    mine = I.detect(z)
    key = lambda c: [(g["cells"][0]["n0"], g["cells"][0]["cfo_hz"], g["cells"][0]["rho"]) for g in c]  # noqa: E731
    assert key(ref) == key(mine) and len(ref) >= 1
    cnt = I.Counters()
    gated = I.detect(z, I.GATES["B"], cnt=cnt)
    assert set(g["edge"] for g in gated) <= set(g["edge"] for g in ref)
    assert any(abs(c["cells"][0]["n0"] - n0) <= 64 for c in gated)       # 3 dB SNR: the burst passes the gate
    assert cnt["gate_calls"] >= 1


def test_gate_blocks_noise_edges():
    z = I.FRONT_ENDS["base"](I.noise(6.0, 4))
    c_all, c_gate = I.Counters(), I.Counters()
    I.detect(z, None, cnt=c_all)
    I.detect(z, I.GATES["B"], cnt=c_gate)
    assert c_gate["coarse_calls"] < c_all["coarse_calls"]


def test_op_model():
    assert I.fir_mult(125, 1, False) == 250 and I.fir_mult(125, 1, True) == 126
    assert I.fir_flop(125, 1, True) / I.fir_flop(125, 1) == pytest.approx(0.75, abs=0.01)
    rows = I.frontend_ops("fused")
    assert rows[0]["mult_plain"] == pytest.approx(125 * 2 * I.FS / 4)
    b = I.idle_budget("base", {"rank_fft_points": 0, "fft_points": 0, "mf_macs": 0}, None, False)
    assert b["channel filter 125 taps, 226.4 kS/s"] == pytest.approx(113.2, abs=0.2)     # budget: 113 Mflop/s


def test_paired_loss_sign():
    snrs = [-6, -5, -4, -3]
    base = [[1] * 60 + [0] * 140, [1] * 100 + [0] * 100, [1] * 140 + [0] * 60, [1] * 180 + [0] * 20]
    worse = [[1] * 40 + [0] * 160, [1] * 80 + [0] * 120, [1] * 120 + [0] * 80, [1] * 170 + [0] * 30]
    r = I.paired_loss_db(snrs, base, worse)
    assert r["loss_db"] > 0.2


def test_tail_fit_recovers_known_law():
    rng = np.random.default_rng(0)
    pk = rng.beta(1, F.PREAMBLE_LEN - 1, size=(40000, 300)).max(1)       # peak of 300 independent Beta(1, L-1) cells (one noise edge)
    t = I.tail_fit(pk)
    assert t["fit_slope_b"] == pytest.approx(-1.0, abs=0.15)
    true = 1 - (1 - 0.7 ** 63) ** 300
    assert t["p_edge_at_thr"] == pytest.approx(true, rel=0.6)

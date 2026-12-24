# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0063 item 4(c)-(e): blanker order study, fast checks (< 30 s)."""
import numpy as np

from analysis import blanker_order_0063 as B
from analysis import impulse_blanker as IB


def test_pair_counts_and_ci():
    a = [1, 1, 0, 0, 1, 0]
    b = [1, 0, 1, 0, 1, 1]
    assert B.pair_counts(a, b) == (2, 1, 2, 1)
    d, lo, hi = B.diff_ci(1, 2, 6)        # A ok only 1, B ok only 2: PER(A) - PER(B) = +1/6
    assert abs(d - 1 / 6) < 1e-12 and lo < d < hi
    d0, lo0, hi0 = B.diff_ci(0, 0, 100)
    assert (d0, lo0, hi0) == (0.0, 0.0, 0.0)


def test_mask_to_core_delay_and_dilation():
    m = np.zeros(2400, bool)
    m[1000:1008] = True
    out = B.mask_to_core(m, 2400 * 283 // 240)
    idx = np.flatnonzero(out)
    centre = (1004 * 283 + B.RX_DELAY_UP) / 240          # input index -> output index through the adapter (delay included)
    assert abs(idx.mean() - centre) < 3
    assert 8 * 283 / 240 <= len(idx) <= 8 * 283 / 240 + 4


def test_stage1_filter_flat_in_detector_band():
    h = B.stage1_taps()
    n = 1 << 18
    H = np.abs(np.fft.rfft(h, n)) / B.STAGE1_UP
    f = np.arange(len(H)) * B.FS_REC * B.STAGE1_UP / n
    for hz in (1e3, 17e3, 37.5e3):
        assert abs(20 * np.log10(H[np.argmin(abs(f - hz))])) < 0.1
    x = np.exp(2j * np.pi * 0.01 * np.arange(12500))
    y = B.to_192(x)
    assert len(y) == 12500 * 96 // 125 and abs(abs(y[len(y) // 2]) - 1) < 0.01


def test_detect_at_192_uses_microseconds():
    rng = np.random.default_rng(1)
    x = (rng.standard_normal(40000) + 1j * rng.standard_normal(40000)) / np.sqrt(2)
    x[20000] += 30
    ev, _ = IB.detect(x, B.FS_IO, 0.0, B.P_O0)
    assert len(ev) == 1 and ev[0][0] <= 20000 < ev[0][1]
    # guard 40 us = 8 samples at 192 k, block 40 us = 8 samples: window of a few blocks, not hundreds of samples
    assert ev[0][1] - ev[0][0] < 60
    assert B.P_O0.thr == IB.Params().thr and B.P_O0.guard_us == IB.Params().guard_us


def test_one_burst_runs():
    e = np.array([300.0, 1000.0, 3000.0])
    cell = B.cells(rates=(50,), widths=(1,), modes=[("QPSK 1/2", 250)])[0]
    r = B.one_burst((cell, 7, e))
    assert set(r) >= {"ok0", "okA", "okB", "blA", "blB_io", "blB_core", "imp", "hitA", "hitB"}
    assert r["imp"] >= 1 and all(r[k] in (0, 1) for k in ("ok0", "okA", "okB"))


def test_goodput_uses_exchange_overhead():
    g0 = B.e2e_goodput_kbps("64-QAM 5/6", 250, 0.0)
    g1 = B.e2e_goodput_kbps("64-QAM 5/6", 250, 0.1)
    assert abs(g1 - 0.9 * g0) < 1e-9
    assert g0 < 8 * 250 / B.burst_air_s("64-QAM 5/6", 250) / 1e3      # burst-only goodput is higher than end-to-end

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0066 item 4: slot-phase detector model (sim/slotphase_check.py)."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sim"))
import slotphase_check as sp  # noqa: E402


def test_slot_shift_pairs_and_closed_form():
    rng = np.random.default_rng(1)
    x = rng.standard_normal(64) + 1j * rng.standard_normal(64)
    z = sp.slot_shift(x, 1)
    assert np.allclose(z[1:], x.imag[:-1] + 1j * x.real[1:])  # (Q[n-1], I[n])
    assert np.allclose(z[1:], 1j * np.conj(x.real[1:] + 1j * x.imag[:-1]))
    # two shifts = one frame = pure delay of one sample
    assert np.allclose(sp.slot_shift(z, 1)[2:], x[1:-1])


def test_tone_mirror_and_residual():
    n, f = 4096, 18000.0
    t = np.arange(n)
    x = np.exp(2j * np.pi * f / sp.FS * t)
    z = sp.slot_shift(x, 1)[32:]
    tt = t[32:]
    w = 2 * np.pi * f / sp.FS
    main, resid, ratio_db = sp.shift_gains(f)
    # exact: z = j (A* conj(x) + B* x), A = (1 + e^-jw)/2, B = (1 - e^jw)/2 with the 1-sample delay on the Q component
    a = (1 + np.exp(-1j * w)) / 2
    b = (1 - np.exp(1j * w)) / 2
    ref = 1j * (np.conj(a) * np.conj(x[32:]) + np.conj(b) * x[32:])
    assert np.allclose(z, ref, atol=1e-12)
    c_minus = np.mean(z * np.exp(2j * np.pi * f / sp.FS * tt))
    c_plus = np.mean(z * np.exp(-2j * np.pi * f / sp.FS * tt))
    assert abs(abs(c_minus) - main) < 1e-9 and abs(abs(c_plus) - resid) < 1e-9
    assert abs(ratio_db - 20 * np.log10(np.tan(np.pi * f / sp.FS))) < 1e-9


def test_marker_pattern_matches_shift():
    r = sp.marker_phase_check()
    assert r["phase_unshifted"] == 0 and r["phase_shifted"] == 1
    assert r["pairs_equal_slot_shift"] and r["pairs_equal_closed_form"]


def test_detectors_decide_right_at_high_snr():
    rng = np.random.default_rng(2)
    n = 1024
    for det in (1, 2):
        phi, _ = sp.worst_amplitudes(det, n, 24)
        for st in (0, 1):
            z = sp.clean_signal(det, n, st, 24, phi, dc_db=40)
            sg = np.sqrt(sp.sigma_s2(40) / 2)
            z = z + sg * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
            assert int(sp.decide(z)) == st


def test_analytic_matches_monte_carlo():
    det, n, irr, tnr = 1, 1024, 24, 8.0
    phi, amp = sp.worst_amplitudes(det, n, irr)
    p_an = sp.p_wrong(amp[1][1], amp[1][0], n, tnr)
    assert 0.01 < p_an < 0.3
    pm, w, tot = sp.mc_p(det, n, 1, tnr, irr, phi, 6000, jobs=1, per_task=3000)
    sd = np.sqrt(p_an * (1 - p_an) / tot)
    assert abs(pm - p_an) < 4 * sd
    # closed form (Marcum) against numerical integration of the chi-square densities for K = 1
    assert abs(p_an - sp.p_wrong(amp[1][1], amp[1][0], n, tnr, k=1)) < 1e-12
    from scipy import integrate, stats
    a2 = n * amp[1][1] ** 2 * 2 / sp.sigma_s2(tnr)
    b2 = n * amp[1][0] ** 2 * 2 / sp.sigma_s2(tnr)
    big, small = stats.ncx2(2, a2), stats.ncx2(2, b2)
    v, _ = integrate.quad(lambda x: small.pdf(x) * big.cdf(x), 0, small.ppf(1 - 1e-12), epsabs=0, epsrel=1e-9)
    assert abs(v - p_an) < 1e-6 * max(p_an, 1e-3)


def test_double_shift_evm_depends_on_phase():
    e0 = sp.evm_chain(0.0, 1, 1, n_sym=120)
    e90 = sp.evm_chain(np.pi / 2, 1, 1, n_sym=120)
    assert e0 < -40 and e90 > e0 + 10

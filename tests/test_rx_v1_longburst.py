# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Long bursts under fast fading (task 0013): phase unwrapping in the pilot interpolation, oracle hook, study tool."""
import numpy as np
import pytest

from analysis import rx_v1
from analysis import rx_v1_eq as EQ

POS = 17 + 16 * np.arange(300)
REF = np.exp(1j * np.pi / 4) * np.where(np.arange(300) % 3 == 0, -1.0, 1.0)


def test_interpolation_survives_phase_near_pi():
    """A gain whose phase (relative to the ramp) sits near +-pi at some pilots must be interpolated along the short way: without the
    unwrapping the symbols between two such pilots got the opposite sign (14 % codeword PER of 2 kB bursts at fd 13.4 Hz)."""
    n = np.arange(POS[-1] + 20)
    gain = 0.9 * np.exp(1j * (np.pi + 0.02 * np.sin(n / 400.0) + 3e-5 * n))     # phase wanders across the +-pi cut
    z = np.zeros(len(n), complex)
    rng = np.random.default_rng(1)
    z[POS] = gain[POS] * REF + 0.01 * (rng.standard_normal(len(POS)) + 1j * rng.standard_normal(len(POS)))
    g = EQ.track(z, POS, REF, 3)
    assert np.max(np.abs(g[POS[0]:POS[-1]] - gain[POS[0]:POS[-1]])) < 0.05
    EQ.PHASE_UNWRAP = False
    try:
        bad = EQ.track(z, POS, REF, 3)
    finally:
        EQ.PHASE_UNWRAP = True
    assert np.max(np.abs(bad[POS[0]:POS[-1]] - gain[POS[0]:POS[-1]])) > 0.5          # the old behaviour: some intervals are flipped


def test_fast_rayleigh_gain_tracked_at_good_snr():
    from sounder.channel_emu import Emulator
    err = []
    for seed in range(10):
        gs = Emulator(28300.0, 13.4, seed).gain_at(np.arange(POS[-1] + 20) / 28300.0)[:, 0]
        rng = np.random.default_rng(seed)
        z = np.zeros(len(gs), complex)
        z[POS] = gs[POS] * REF + 0.02 * (rng.standard_normal(len(POS)) + 1j * rng.standard_normal(len(POS)))
        g, _, _, _ = EQ.track_adaptive(z, POS, REF, (1, 2, 3, 5, 8, 12), rx_v1.ADAPT_TOL)
        err.append(np.mean(np.abs(g[POS[0]:POS[-1]] - gs[POS[0]:POS[-1]]) ** 2) / np.mean(np.abs(gs) ** 2))
    assert 10 * np.log10(np.max(err)) < -25


def test_oracle_hook_off_by_default_and_fit():
    assert rx_v1.ORACLE is None
    rng = np.random.default_rng(2)
    pil = POS - 17
    gt = (rng.standard_normal(len(pil)) + 1j * rng.standard_normal(len(pil)))
    c0, rho0 = 0.7 * np.exp(0.4j), 3e-4
    z = c0 * np.exp(1j * rho0 * pil) * gt * REF + 0.001 * rng.standard_normal(len(pil))
    c, rho = rx_v1.fit_const_ramp(gt, REF, z, pil.astype(float))
    assert abs(c - c0) < 0.01 and abs(rho - rho0) < 2e-5


def test_study_chunk_runs_and_leaves_hook_off():
    from analysis import long_burst_study as L
    out = {}
    for name, fl in (("after", {}), ("oracle", {"_oracle": True})):
        r = L.chunk(("16-QAM 1/2", 512, 28300.0, 13.4, 30.0, 3, 5, fl, (0, False)))
        s = L.summarize({**r, "variant": name, "name": "x", "bytes": 512, "fd": 13.4, "snr34": 30, "bursts": 3, "ncw": r["ncw"]})
        out[name] = s
        assert s["codewords"] >= 4 and len(s["per_by_cw"]) == 2
    L.set_flags({})
    assert rx_v1.ORACLE is None
    assert out["oracle"]["per"] <= 0.5

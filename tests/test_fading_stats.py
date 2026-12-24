# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Rician K-factor and LCR / AFD against Rayleigh theory (analysis/fading_stats.py)."""
import numpy as np
import pytest

from analysis import fading_stats as FS
from sounder.channel_emu import Emulator


def rician(k_db, n, seed):
    rng = np.random.default_rng(seed)
    k = 10 ** (k_db / 10)
    return np.sqrt(k / (k + 1)) + (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2 * (k + 1))


@pytest.mark.parametrize("k_db", [3.0, 10.0])
def test_k_factor_rician(k_db):
    est = np.mean([FS.k_factor_db(np.abs(rician(k_db, 5000, s)) ** 2) for s in range(5)])
    assert est == pytest.approx(k_db, abs=1.0)


def test_k_factor_rayleigh_and_static():
    k = np.mean([FS.k_factor(np.abs(rician(-200.0, 5000, s)) ** 2) for s in range(5)])
    assert k < 0.1                                           # Rayleigh: K close to 0 (clipped at 0 for gamma >= 1)
    assert FS.k_factor(np.ones(100)) > 1e3 and FS.k_factor_db(np.ones(100)) == FS.K_MAX_DB   # static channel: capped


def test_theory_formulas():
    fd = 10.0
    rho = 10 ** (-10 / 20)
    assert FS.rayleigh_lcr(-10.0, fd) == pytest.approx(np.sqrt(2 * np.pi) * fd * rho * np.exp(-rho ** 2))
    # AFD = P(below) / LCR
    assert FS.rayleigh_afd(-10.0, fd) == pytest.approx(FS.rayleigh_cdf(-10.0) / FS.rayleigh_lcr(-10.0, fd))
    assert FS.fd_from_rms_spread(10 / np.sqrt(2)) == pytest.approx(10.0)


@pytest.mark.parametrize("fd", [3.0, 8.0])
def test_jakes_lcr_afd_vs_theory(fd):
    """Jakes series (channel emulator) sampled at the 50 Hz frame rate, band-limited interpolation, RMS Doppler spread fd / sqrt(2)."""
    e = Emulator(1000.0, fd, seed=3)
    t = np.arange(0, 400, 0.02)
    h = e.gain_at(t)[:, 0]
    tg, hg = FS.upsample_complex(t, h)
    cmp = FS.compare_with_rayleigh(tg, np.abs(hg) ** 2, fd / np.sqrt(2))
    assert cmp["fd_hz"] == pytest.approx(fd)
    for r in cmp["rows"][:2]:                                 # -10 and -20 dB: enough crossings
        assert r["lcr_emp"] == pytest.approx(r["lcr_theory"], rel=0.2)
        assert r["afd_emp_s"] == pytest.approx(r["afd_theory_s"], rel=0.25)
    # the same series left at 50 Hz misses fast crossings of the 8 Hz channel: the interpolation matters
    if fd == 8.0:
        raw = FS.empirical_lcr_afd(t, np.abs(h) ** 2)[-10.0]["lcr_per_s"]
        assert raw < 0.8 * cmp["rows"][0]["lcr_theory"]


def test_median_reference_differs_from_rms():
    p = np.random.default_rng(1).exponential(size=20000)
    t = np.arange(len(p)) * 1e-3
    a = FS.empirical_lcr_afd(t, p, (-10.0,), ref="rms")[-10.0]["fraction_below"]
    b = FS.empirical_lcr_afd(t, p, (-10.0,), ref="median")[-10.0]["fraction_below"]
    assert a == pytest.approx(FS.rayleigh_cdf(-10.0), abs=0.01) and b < a   # median is 1.6 dB below the mean

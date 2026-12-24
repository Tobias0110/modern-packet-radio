# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Doppler-adaptive pilot tracking of the frame v1 receiver (task 0011): window choice, hat-matrix bookkeeping, noise variance."""
import numpy as np
import pytest

from analysis import rx_v1
from analysis import rx_v1_eq as EQ

POS = 17 + 16 * np.arange(130)
REF = np.exp(1j * np.pi / 4) * np.where(np.arange(130) % 3 == 0, -1.0, 1.0)
HALVES = (1, 2, 3, 5, 8, 12)


def pilots(gain, sigma, seed):
    rng = np.random.default_rng(seed)
    z = np.zeros(POS[-1] + 20, complex)
    z[POS] = gain(POS) * REF + sigma * (rng.standard_normal(len(POS)) + 1j * rng.standard_normal(len(POS))) / np.sqrt(2)
    return z


def test_hat_diagonal_matches_explicit_regression():
    rng = np.random.default_rng(1)
    q = rng.standard_normal(30) + 1j * rng.standard_normal(30)
    pos = 16 * np.arange(30)
    a, h = EQ._local_fit(q, pos, 3)
    i = 2                                   # pilot near the start (window kept at its width, so not centred): response to a unit impulse
    imp = np.zeros(30, complex)
    imp[i] = 1.0
    a1, _ = EQ._local_fit(imp, pos, 3)
    assert h[i] == pytest.approx(a1[i].real) and 1 / 7 < h[i] < 0.5 and h[15] == pytest.approx(1 / 7)


def test_static_channel_keeps_longest_window():
    chosen = []
    for seed in range(40):
        z = pilots(lambda p: 0.9 * np.exp(0.3j + 1j * 2e-4 * p), 0.25, seed)
        _, half, nv, _ = EQ.track_adaptive(z, POS, REF, HALVES, rx_v1.ADAPT_TOL)
        chosen.append(half)
        assert nv == pytest.approx(0.25 ** 2, rel=0.35)      # unbiased noise variance of the pilots (|ref| = 1)
    assert np.mean(np.array(chosen) == 12) > 0.9


def test_fast_fading_shortens_window_and_lowers_error():
    from sounder.channel_emu import Emulator
    gain = lambda p, seed: Emulator(28300.0, 13.4, seed).gain_at(p / 28300.0)[:, 0]   # noqa: E731
    err = {}
    halves = []
    for seed in range(20):
        gs = gain(POS, seed)
        z = pilots(lambda p: gs, 0.03, seed)
        g, half, nv, _ = EQ.track_adaptive(z, POS, REF, HALVES, rx_v1.ADAPT_TOL)
        g12 = EQ.track(z, POS, REF, 12)
        truth = gs
        err.setdefault("adaptive", []).append(np.mean(np.abs(g[POS] - truth) ** 2))
        err.setdefault("long", []).append(np.mean(np.abs(g12[POS] - truth) ** 2))
        halves.append(half)
    assert np.mean(halves) < 8 and np.mean(err["adaptive"]) < 0.7 * np.mean(err["long"]), (halves, err)


def test_noise_variance_is_per_burst_and_scaled_per_symbol():
    """pay_track returns one variance in equalizer-output units: with a fade the per-symbol variance is that value over |g|^2
    (the max-log decoder is blind to the common scale; the SINR report is not)."""
    z = pilots(lambda p: 0.2 + 0.8 * np.abs(np.sin(p / 900.0)), 0.1, 3)
    g, nv = rx_v1.pay_track(z, POS, REF, 12, 1.0)
    assert np.isscalar(nv) or np.ndim(nv) == 0
    assert nv == pytest.approx(0.1 ** 2, rel=0.4)

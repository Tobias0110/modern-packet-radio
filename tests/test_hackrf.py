# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""sounder.hackrf: the block interpolator (no device needed)."""
import numpy as np
from scipy.signal import freqz

from sounder.hackrf import INTERP, Interpolator


def test_block_interpolation_is_seamless():
    rng = np.random.default_rng(0)
    x = rng.standard_normal(5000) + 1j * rng.standard_normal(5000)
    whole = Interpolator()(x)
    it, parts, i = Interpolator(), [], 0
    while i < len(x):
        k = int(rng.integers(1, 700))
        parts.append(it(x[i:i + k]))
        i += k
    blocks = np.concatenate(parts)
    assert len(blocks) == INTERP * len(x) and np.abs(blocks - whole).max() < 1e-5


def test_passband_flat_and_images_rejected():
    fs_in = 226.4e3
    w, h = freqz(Interpolator().h / INTERP, worN=16384, fs=fs_in * INTERP)
    g = 20 * np.log10(np.abs(h) + 1e-30)
    assert np.abs(g[w <= 80e3]).max() < 0.05
    assert g[w >= fs_in - 17e3].max() < -90

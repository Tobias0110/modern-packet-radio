# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Square Gray-coded QAM, unit average energy. First half of each symbol's bits -> I, second half -> Q, MSB first."""
import numpy as np


def _axis_levels(m):
    k = 1 << m
    return (2 * np.arange(k) - (k - 1)).astype(float), np.sqrt(2 * (k * k - 1) / 3)


def _gray_decode(bits):
    """bits (..., m) Gray code MSB first -> integer index."""
    b = np.bitwise_xor.accumulate(bits, axis=-1)
    weights = 1 << np.arange(bits.shape[-1] - 1, -1, -1)
    return b @ weights


def qam_map(bits, bits_per_symbol):
    bits = np.asarray(bits, np.int64).reshape(-1, bits_per_symbol)
    m = bits_per_symbol // 2
    lv, norm = _axis_levels(m)
    return (lv[_gray_decode(bits[:, :m])] + 1j * lv[_gray_decode(bits[:, m:])]) / norm


def qam_demap(symbols, bits_per_symbol):
    """Hard decision, inverse of qam_map."""
    m = bits_per_symbol // 2
    lv, norm = _axis_levels(m)
    k = 1 << m

    def axis(x):
        idx = np.clip(np.round((x * norm + (k - 1)) / 2), 0, k - 1).astype(np.int64)
        gray = idx ^ (idx >> 1)
        return (gray[:, None] >> np.arange(m - 1, -1, -1)) & 1

    s = np.asarray(symbols)
    return np.hstack([axis(s.real), axis(s.imag)]).astype(np.uint8).ravel()


def corner_amplitude(bits_per_symbol):
    """Magnitude of the constellation corner point (largest symbol magnitude)."""
    lv, norm = _axis_levels(bits_per_symbol // 2)
    return np.sqrt(2) * lv[-1] / norm

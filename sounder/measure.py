# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Waveform figures used by the tests and reported by the transmit tool."""
import numpy as np
from scipy.signal import welch


def papr_db(x):
    """Peak-to-mean power ratio: max |x|^2 over mean |x|^2."""
    p = np.abs(x) ** 2
    return 10 * np.log10(p.max() / p.mean())


def dbfs(x):
    """(RMS, peak) in dBFS, full scale |x| = 1."""
    p = np.abs(x) ** 2
    return 10 * np.log10(p.mean()), 10 * np.log10(p.max())


def occupied_bw(x, fs, fraction=0.99, nperseg=8192):
    """Bandwidth containing `fraction` of the power, (1-fraction)/2 cut on each side (Welch PSD)."""
    f, p = welch(x, fs, nperseg=min(nperseg, len(x)), return_onesided=False, scaling="spectrum")
    order = np.argsort(f)
    f, c = f[order], np.cumsum(p[order]) / p.sum()
    lo = np.interp((1 - fraction) / 2, c, f)
    hi = np.interp(1 - (1 - fraction) / 2, c, f)
    return hi - lo


def acf_sidelobe_db(x):
    """Peak aperiodic autocorrelation sidelobe relative to the main lobe."""
    c = np.abs(np.correlate(x, x, "full"))
    main = c[len(x) - 1]
    c[len(x) - 1] = 0
    return 20 * np.log10(c.max() / main)

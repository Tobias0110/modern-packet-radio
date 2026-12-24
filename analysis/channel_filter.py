# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Channel-select filter at the processing rate (task 0027 item 3; proposal, not used by rx_v1 by default).
Linear-phase low-pass FIR (Kaiser window) for the complex baseband at 226.4 kS/s with the channel at 0 Hz: flat to +-17 kHz (the
RRC occupied band of 28.3 ksym/s, alpha 0.2), stopband from +-25 kHz. Real taps, odd length, applied centred ("same"), so there is
no delay to compensate. The blanker's side-band detector (analysis.impulse_blanker) must run before this filter.
    h = taps()                 # default: 70 dB from 25 kHz, 125 taps, passband ripple 0.0055 dB
    y = apply(y)               # or apply(y, h)
"""
import functools

import numpy as np
from scipy import signal

from sounder import frame_v1 as F

PASS_HZ, STOP_HZ, ATT_DB = 17e3, 25e3, 70.0


@functools.lru_cache(maxsize=8)
def taps(att_db=ATT_DB, stop_hz=STOP_HZ, pass_hz=PASS_HZ, fs=F.FS):
    n, beta = signal.kaiserord(att_db, (stop_hz - pass_hz) / (fs / 2))
    return signal.firwin(n | 1, (pass_hz + stop_hz) / 2, window=("kaiser", beta), fs=fs)


def apply(y, h=None):
    h = taps() if h is None else h
    return signal.oaconvolve(y, h, mode="same")


def response(h=None, fs=F.FS, n=8192):
    """(f Hz, gain dB) of the filter."""
    w, H = signal.freqz(taps() if h is None else h, worN=n, fs=fs)
    return w, 20 * np.log10(np.abs(H) + 1e-15)

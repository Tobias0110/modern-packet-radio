# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""ADC overload flag (task 0030 part 1): samples with I or Q at the converter limit, per burst and as time intervals.

Recordings are scaled from the device's integer codes. RTL-SDR .cf32 files (SoapySDR, checked on the 2026-10-26 recordings): codes
0 and 255 are -0.9953125 and +0.996875 ((u8 - 127.4) / 128); .cu8 read by field_check.read_window as (u8 - 127.5) / 127.5 gives
+-1.0. Both are caught by the limits below (codes 1 and 254 are inside them in both scalings). HackRF int8 / 128: limits -1.0 and
127/128 (the processed HackRF .cf32 files seen so far are not on the integer grid, so no clipping can be detected there). Unknown device: |I| or |Q| >= 1 - 1e-6 counts as clipped.
A burst with more than OVERLOAD_FRAC clipped samples is "overloaded". Overload events: 1 ms blocks with more than 1 % clipped
samples, gaps shorter than EVENT_GAP_S merged.
"""
import numpy as np

TOL = 1e-6
OVERLOAD_FRAC = 0.01
BLOCK_S, BLOCK_FRAC, EVENT_GAP_S = 1e-3, 0.01, 0.05
LIMITS = {"rtlsdr": (-0.9953125, 0.996875), "hackrf": (-1.0, 127 / 128)}   # lowest and highest value of I or Q


def clip_mask(x, device=None):
    """Boolean per sample: I or Q at the ADC limit of `device` (tolerance 1e-6)."""
    lo, hi = LIMITS.get(device, (-1.0, 1.0))
    if device not in LIMITS:
        lo, hi = -1.0, 1.0
    out = np.zeros(len(x), bool)
    for c in (x.real, x.imag):
        out |= (c <= lo + TOL) | (c >= hi - TOL)
    return out


def clip_intervals(mask, fs, t0=0.0, block_s=BLOCK_S, frac=BLOCK_FRAC, gap_s=EVENT_GAP_S):
    """Clipped stretches of a mask (starting at absolute time t0 s): [t_start, t_end] lists, blocks of block_s with more than
    `frac` clipped samples, gaps shorter than gap_s merged."""
    n = max(int(round(block_s * fs)), 1)
    nb = len(mask) // n
    if not nb:
        return []
    f = mask[:nb * n].reshape(nb, n).mean(axis=1)
    idx = np.flatnonzero(f > frac)
    return merge_intervals([[t0 + i * n / fs, t0 + (i + 1) * n / fs] for i in idx], gap_s)


def merge_intervals(iv, gap_s=EVENT_GAP_S):
    """Sort and merge intervals [a, b] whose gap is shorter than gap_s."""
    out = []
    for a, b in sorted((list(x) for x in iv)):
        if out and a - out[-1][1] < gap_s:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def events_summary(iv):
    """(list of {"start_s", "end_s", "duration_s"}, total duration s) of merged intervals."""
    ev = [{"start_s": float(a), "end_s": float(b), "duration_s": float(b - a)} for a, b in iv]
    return ev, float(sum(e["duration_s"] for e in ev))


def clip_frac(cum, a, b):
    """Fraction of clipped samples in [a, b) of the input signal, cum = np.r_[0, cumsum(mask)]. NaN for an empty range."""
    a, b = max(int(a), 0), min(int(b), len(cum) - 1)
    return float((cum[b] - cum[a]) / (b - a)) if b > a else float("nan")


def is_overloaded(frac):
    return bool(frac is not None and np.isfinite(frac) and frac > OVERLOAD_FRAC)

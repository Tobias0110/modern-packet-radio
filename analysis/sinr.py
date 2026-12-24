# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""SINR of one received frame, defined exactly as sim/cmp2.py:sc_sinr (task 0002, step 4).

Matched-filter output, best of four sampling phases within T/2, then either a single complex gain (single-tap
receiver) or a 15-tap T/2 ridge-regularised LS equalizer, both trained on the first 64 symbols (the preamble);
SINR = signal / error power on all remaining symbols after a final gain fit. The ridge weight is the noise variance
per symbol relative to unit symbol power, as in the simulation.
"""
import numpy as np

from sounder import common as C

NTRAIN, NTAPS = 64, 15


def frame_sinr(mf, start, symbols, noise_per_sample, sps=C.SPS, eq=True, ntrain=NTRAIN, ntaps=NTAPS):
    """mf: matched-filter output (CFO removed), `start`: index where symbol 0 peaks, symbols: the known frame.
    noise_per_sample: white-noise variance of the raw samples (the unit-energy matched filter keeps it)."""
    r = frame_symbols_out(mf, start, symbols, noise_per_sample, sps, eq, ntrain, ntaps)
    return None if r is None else r[0]


def frame_symbols_out(mf, start, symbols, noise_per_sample, sps=C.SPS, eq=True, ntrain=NTRAIN, ntaps=NTAPS):
    """As frame_sinr, but returns (SINR dB, receiver output for symbols ntrain.. scaled to unit gain) so hard
    decisions can be counted (task 0007)."""
    s = symbols
    n = len(s)
    step = sps // 2
    best = None
    for off in range(-step // 2, step // 2):
        idx = start + off + np.arange(n) * sps
        if idx[0] - (ntaps // 2) * step < 0 or idx[-1] + (ntaps // 2) * step >= len(mf):
            continue
        g0 = np.vdot(s[:ntrain], mf[idx[:ntrain]]) / np.vdot(s[:ntrain], s[:ntrain])
        r = mf / g0  # unit symbol gain, so the ridge weight is the relative noise variance
        sigma2 = noise_per_sample / np.abs(g0) ** 2
        if eq:
            F = r[idx[:, None] + (np.arange(ntaps)[None, :] - ntaps // 2) * step]
            A, b = F[:ntrain], s[:ntrain]
            w = np.linalg.solve(A.conj().T @ A + sigma2 * np.eye(ntaps), A.conj().T @ b)
            cost = np.mean(np.abs(A @ w - b) ** 2)
            z = F[ntrain:] @ w
        else:
            z = r[idx]
            g = np.vdot(s[:ntrain], z[:ntrain]) / np.vdot(s[:ntrain], s[:ntrain])
            cost = np.mean(np.abs(z[:ntrain] - g * s[:ntrain]) ** 2)
            z = z[ntrain:]
        if best is None or cost < best[0]:
            best = (cost, z)
    if best is None:
        return None
    z, ss = best[1], s[ntrain:]
    g = np.vdot(ss, z) / np.vdot(ss, ss)
    e = z - g * ss
    return float(10 * np.log10(np.mean(np.abs(g * ss) ** 2) / np.mean(np.abs(e) ** 2))), z / g


def genie_sinr(mf, start, symbols, sps=C.SPS, ntaps=NTAPS):
    """Reference Es/N0 of a frame (task 0007): the same 15-tap T/2 equalizer, but trained on all symbols of the
    frame (no estimation loss worth mentioning, ISI from the sampling phase removed). Returns (signal power, error
    power, unbiased) summed over the frame, the error corrected for the ntaps degrees of freedom of the in-sample fit."""
    s, n, step = symbols, len(symbols), sps // 2
    best = None
    for off in range(-step // 2, step // 2):
        idx = start + off + np.arange(n) * sps
        if idx[0] - (ntaps // 2) * step < 0 or idx[-1] + (ntaps // 2) * step >= len(mf):
            continue
        F = mf[idx[:, None] + (np.arange(ntaps)[None, :] - ntaps // 2) * step]
        z = F @ np.linalg.lstsq(F, s, rcond=None)[0]
        if best is None or np.sum(np.abs(z - s) ** 2) < best[0]:
            best = (np.sum(np.abs(z - s) ** 2), z)
    if best is None:
        return None
    z = best[1]
    g = np.vdot(s, z) / np.vdot(s, s)  # unbiased: the MMSE solution shrinks the output by SINR / (1 + SINR)
    return float(np.abs(g) ** 2 * np.sum(np.abs(s) ** 2)), float(np.sum(np.abs(z - g * s) ** 2)) * n / (n - ntaps)

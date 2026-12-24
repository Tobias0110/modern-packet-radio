# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Synchronisation for recordings of the sounder waveform (frame definition: sounder.common).

to_baseband   shift the signal to 0 Hz and resample to SPS samples per symbol (any recording rate)
detect        frame regions from a differential preamble correlation, then timing and coarse CFO from a coherent
              time-frequency search around each region (unambiguous within +-Rs/2 = +-14.15 kHz at 28.3 ksym/s)
refine        per frame: coherent preamble timing after coarse CFO removal, fine CFO from preamble + pilot phases

Sample convention: `mf` is the matched-filter output aligned with the raw samples (filter delay removed), so a
symbol that peaks at raw index n peaks at mf index n too.
"""
from fractions import Fraction

import numpy as np
from scipy.signal import resample_poly

from sounder import common as C
from sounder.frame import frame_symbols
from sounder.pulse import rrc


def to_baseband(x, fs, offset, symbol_rate=C.SYMBOL_RATE, sps=C.SPS):
    """Remove the recorder's DC offset (mean per 0.1 s block) when the signal sits away from DC, shift by -offset
    and resample to sps*symbol_rate. Returns (y, fs_out). The DC offset (HackRF: -26 dBFS) would otherwise land in the
    sample band next to the signal and inflate the channel estimator's noise figure."""
    x = x.astype(np.complex128)
    if abs(offset) > 20e3:
        blk = max(int(0.1 * fs), 1)
        m = len(x) // blk * blk
        x[:m] -= x[:m].reshape(-1, blk).mean(1).repeat(blk)
        x[m:] -= x[m:].mean() if m < len(x) else 0
    n = np.arange(len(x))
    y = x * np.exp(-2j * np.pi * offset * n / fs)
    fs_out = symbol_rate * sps
    ratio = Fraction(fs_out / fs).limit_denominator(5000)
    if ratio != 1:
        y = resample_poly(y, ratio.numerator, ratio.denominator)
    return y, fs_out


def matched_filter(y, sps=C.SPS):
    h = rrc(sps=sps)
    return np.convolve(y, h)[len(h) // 2:len(h) // 2 + len(y)]


def derotate(y, cfo, fs, n0=0):
    return y * np.exp(-2j * np.pi * cfo * (np.arange(len(y)) + n0) / fs)


def detect(mf, cfg, sps=C.SPS, threshold=0.4, search=12, nfft=512):
    """Frame candidates: list of (index of preamble symbol 0 in mf, coarse CFO in Hz, metric).

    1. Regions: differential correlation d[n] = mf[n] conj(mf[n-sps]) against q[k] = p[k] conj(p[k-1]) (a carrier
       offset only rotates it). Metric = |sum| / sum|d|, peaks at least about one frame apart. The Frank preamble's
       differential sequence is constant within each row, so this peak is broad: it locates the frame only roughly.
    2. Timing and coarse CFO: around each region, for every sample offset within +-search symbols, the preamble
       modulation is removed and the 64 symbols are Fourier transformed; the strongest (offset, frequency) cell wins.
       Unambiguous over +-Rs/2 (+-14.15 kHz at 28.3 ksym/s), resolution Rs/nfft (55 Hz), refined later."""
    from scipy.signal import find_peaks
    p = C.PREAMBLE_SYMBOLS
    q = p[1:] * np.conj(p[:-1])
    d = np.zeros(len(mf), complex)
    d[sps:] = mf[sps:] * np.conj(mf[:-sps])
    ref = np.zeros((len(q) - 1) * sps + 1, complex)
    ref[::sps] = q
    mask = np.zeros_like(ref, float)
    mask[::sps] = 1.0
    c = np.correlate(d, ref, "valid")
    norm = np.correlate(np.abs(d), mask, "valid")
    metric = np.abs(c) / np.maximum(norm, 1e-12 * norm.max())
    flen = C.frame_layout(cfg).length * sps
    peaks, _ = find_peaks(metric, height=threshold, distance=flen - 32 * sps)
    out = []
    k = np.arange(C.PREAMBLE_LEN) * sps
    f = np.fft.fftfreq(nfft, 1 / cfg.symbol_rate)
    for j in peaks:
        n = np.arange(j - sps - search * sps, j - sps + search * sps + 1)
        n = n[(n >= 0) & (n + k[-1] < len(mf))]
        if not len(n):
            continue
        Z = np.abs(np.fft.fft(mf[n[:, None] + k[None, :]] * np.conj(p)[None, :], nfft, axis=1))
        i, b = np.unravel_index(np.argmax(Z), Z.shape)
        out.append((int(n[i]), float(f[b]), float(metric[j])))
    return out


def refine(y, start, cfo, fs, cfg, sps=C.SPS, search=3):
    """Fine timing and CFO for one frame. y: baseband samples at sps.

    Timing: coherent preamble correlation within +-search symbols after removing the coarse CFO. CFO: linear fit of
    the phases of the preamble halves and the pilots (sampled at the strongest path) added to the coarse value.
    Returns (start, cfo, fractional start) or None near the edges."""
    lay = C.frame_layout(cfg)
    lo = start - search * sps
    hi = start + (lay.length + search) * sps + len(rrc(sps=sps))
    if lo < 0 or hi > len(y):
        return None
    seg = matched_filter(derotate(y[lo:hi], cfo, fs, lo), sps)
    ref = np.zeros((C.PREAMBLE_LEN - 1) * sps + 1, complex)
    ref[::sps] = C.PREAMBLE_SYMBOLS
    c = np.abs(np.correlate(seg[:(2 * search + C.PREAMBLE_LEN) * sps], ref, "valid"))
    n0 = int(np.argmax(c[:2 * search * sps + 1]))
    frac = 0.0
    if 0 < n0 < len(c) - 1:  # parabolic interpolation of the correlation peak (sub-sample timing for the SFO)
        a, b, e = c[n0 - 1], c[n0], c[n0 + 1]
        frac = 0.5 * (a - e) / (a - 2 * b + e) if (a - 2 * b + e) != 0 else 0.0
    z = seg[n0 + sps * np.arange(lay.length)]
    known = frame_symbols(cfg, 0)  # preamble and pilots do not depend on the counter
    pre, pil = lay.positions(C.PREAMBLE), lay.positions(C.PILOT)
    half = C.PREAMBLE_LEN // 2
    pos = np.r_[pre[:half].mean(), pre[half:].mean(), pil]
    ph = np.unwrap(np.angle(np.r_[np.vdot(known[pre[:half]], z[pre[:half]]), np.vdot(known[pre[half:]], z[pre[half:]]),
                                  z[pil] * np.conj(known[pil])]))
    slope = np.polyfit(pos, ph, 1)[0]
    return lo + n0, cfo + slope * cfg.symbol_rate / (2 * np.pi), lo + n0 + frac


def frame_grid(starts, cfos, sps=C.SPS, tol_symbols=2.0):
    """Robust fit of frame start = a + b k to the refined candidates (outliers: timing locked to a wrong
    time-frequency cell). Returns (a, b, k of each candidate or None for outliers, CFO as a function of time index)."""
    s = np.asarray(starts, float)
    period = np.median(np.diff(np.sort(s)))
    k = np.round((s - s[0]) / period)
    good = np.ones(len(s), bool)
    for _ in range(5):
        b, a = np.polyfit(k[good], s[good], 1)
        res = s - (a + b * k)
        new = np.abs(res) <= tol_symbols * sps
        if (new == good).all():
            break
        good = new
    cf = np.asarray(cfos)[good]
    order = np.argsort(s[good])
    # the CFO drifts slowly: running median of the good candidates, interpolated over time
    med = np.array([np.median(cf[order][max(0, i - 4):i + 5]) for i in range(len(order))])
    cfo_at = lambda n: float(np.interp(n, s[good][order], med))  # noqa: E731
    return a, b, [int(x) if g else None for x, g in zip(k, good)], cfo_at

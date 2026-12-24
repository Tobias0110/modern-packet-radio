# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Least-squares channel estimate on T/2-spaced taps from a whole known frame (task 0002, step 3).

Model: y[n] = sum_m h[m] t[n - m*sps/2] + noise, t = the known transmitted waveform (RRC shaped, neighbouring frames
included) aligned so that tap m = 0 is the path the frame timing locked to. Taps run from -PRE to +POST half-symbols.
Ridge regularisation keeps the out-of-band part of the solution small (the signal only fills +-17 kHz of the
+-28.3 kHz that T/2 taps can describe).

Delay figures at 34 kHz resolution: the estimate of a single path is itself spread over a few taps (`kernel`); its
second central moment is subtracted from the measured one, so a single path gives an RMS delay spread of 0.
Taps count only if their power is above the noise threshold (NOISE_FACTOR x the per-tap noise variance) and within
DYN_RANGE_DB of the strongest tap.
"""
from functools import lru_cache

import numpy as np

from sounder import common as C
from sounder.frame import frame_symbols
from sounder.pulse import shape

PRE, POST = 6, 24  # taps before / after the timing reference: 31 taps, -106 .. +424 us at 28.3 ksym/s
NOISE_FACTOR = 4.0
DYN_RANGE_DB = 25.0
RIDGE = 1e-3  # relative to the mean diagonal of A^H A


def known_waveform(cfg, counter, sps=C.SPS):
    """Shaped symbols of frames counter-1, counter, counter+1; returns (waveform, index of the peak of symbol 0 of
    frame `counter`)."""
    syms = np.concatenate([frame_symbols(cfg, c) for c in (counter - 1, counter, counter + 1)])
    w = shape(syms, sps)
    return w, C.frame_layout(cfg).length * sps + C.RRC_SPAN * sps // 2


def estimate(y, start, cfg, counter, sps=C.SPS, pre=PRE, post=POST):
    """y: CFO-corrected baseband at sps, `start` = index where symbol 0 of the frame peaks (from sync.refine).
    Returns dict with taps h (complex), tap delays (s), per-tap noise variance, SNR (dB, in-band)."""
    step = sps // 2
    w, p0 = known_waveform(cfg, counter, sps)
    n_frame = C.frame_layout(cfg).length * sps
    rows = np.arange(start, start + n_frame)
    if rows[0] - post * step < 0 or rows[-1] + pre * step >= len(y):
        return None
    lags = np.arange(-pre, post + 1) * step
    idx = (rows - start + p0)[:, None] - lags[None, :]  # waveform index for each row and tap
    # last column: a constant offset (the transmitter's residual LO leakage sits at the signal centre, i.e. at 0 Hz
    # once the CFO is removed); it is estimated jointly and reported, not counted as channel or noise
    A = np.hstack([w[idx], np.ones((len(rows), 1))])
    b = y[rows]
    G = A.conj().T @ A
    lam = RIDGE * np.real(np.trace(G[:-1, :-1])) / len(lags)
    reg = lam * np.eye(len(lags) + 1)
    reg[-1, -1] = 0.0
    Ginv = np.linalg.inv(G + reg)
    sol = Ginv @ (A.conj().T @ b)
    res = b - A @ sol
    h, dc = sol[:-1], sol[-1]
    A, G, Ginv = A[:, :-1], G[:-1, :-1], Ginv[:-1, :-1]
    # residual: white noise over the full sample band; per-tap estimate variance from the LS covariance
    n0 = np.real(np.vdot(res, res)) / (len(b) - len(lags))
    cov = n0 * (Ginv @ G @ Ginv)  # covariance of the tap estimates (white noise)
    var = np.real(np.diag(cov))
    sig = np.real(np.vdot(A @ h, A @ h)) / len(b)
    snr_inband = 10 * np.log10(sig / (n0 / sps * (1 + C.RRC_ALPHA)))  # noise in the signal band only
    return {"h": h, "dc": dc, "dc_db": float(20 * np.log10(np.abs(dc) / np.sqrt(np.sum(np.abs(h) ** 2)) + 1e-12)),
            "delay_s": lags / (sps * cfg.symbol_rate), "noise_var": var, "noise_cov": cov, "noise_per_sample": n0,
            "snr_db": float(snr_inband), "power_db": float(10 * np.log10(np.sum(np.abs(h) ** 2)))}


@lru_cache(maxsize=None)
def kernel_moment(cfg, sps=C.SPS):
    """Second central moment (s^2) of |h|^2 when the channel is a single noise-free path: the estimator's own width."""
    w, p0 = known_waveform(cfg, 1000, sps)
    pad = 64 * sps
    y = np.r_[np.zeros(pad), w, np.zeros(pad)]
    est = estimate(y, pad + p0, cfg, 1000, sps)
    p = np.abs(est["h"]) ** 2
    p = np.where(p > p.max() * 10 ** (-DYN_RANGE_DB / 10), p, 0.0)  # same dynamic-range rule as the measurement
    return _moments(p, est["delay_s"])[1]


def _moments(p, d):
    m1 = np.sum(p * d) / np.sum(p)
    return m1, np.sum(p * (d - m1) ** 2) / np.sum(p)


def significant(p, noise_var, factor=NOISE_FACTOR, dyn_db=DYN_RANGE_DB):
    return (p > factor * noise_var) & (p > p.max() * 10 ** (-dyn_db / 10))


def delay_figures(est, cfg):
    """RMS delay spread (kernel-corrected) and mean excess delay relative to the first significant tap, in s."""
    p = np.abs(est["h"]) ** 2
    keep = significant(p, est["noise_var"])
    d = est["delay_s"]
    if not keep.any():  # deep fade: no tap above the noise threshold
        return {"rms_delay_s": float("nan"), "rms_delay_raw_s": float("nan"), "mean_excess_s": float("nan"),
                "taps_used": 0}
    m1, m2 = _moments(np.where(keep, p, 0.0), d)
    rms = np.sqrt(max(m2 - kernel_moment(cfg), 0.0))
    return {"rms_delay_s": float(rms), "rms_delay_raw_s": float(np.sqrt(m2)),
            "mean_excess_s": float(m1 - d[keep][0]), "taps_used": int(keep.sum())}


def average_profile(estimates, cfg):
    """Average power delay profile over frames with the noise variance subtracted, and its kernel-corrected RMS
    delay spread (the cross terms between paths average out over independent fades)."""
    p = np.mean([np.abs(e["h"]) ** 2 - e["noise_var"] for e in estimates], axis=0)
    p = np.clip(p, 0, None)
    d = estimates[0]["delay_s"]
    keep = p > p.max() * 10 ** (-DYN_RANGE_DB / 10)
    m1, m2 = _moments(np.where(keep, p, 0.0), d)
    return {"pdp": p, "delay_s": d, "rms_delay_s": float(np.sqrt(max(m2 - kernel_moment(cfg), 0.0))),
            "rms_delay_raw_s": float(np.sqrt(m2))}


COHERENCE_BAND_HZ = 13e3  # inside the flat part of the RRC passband, (1 - alpha) Rs / 2 = 11.3 kHz plus some roll-off
COHERENCE_STEP_HZ = 250.0
PDP_GRID_S = np.arange(-40e-6, 300e-6, 2e-6)


def coherence_rms_delay(estimates, band=COHERENCE_BAND_HZ, step=COHERENCE_STEP_HZ, grid=PDP_GRID_S):
    """Run-level RMS delay spread from the frequency correlation R(df) = E[H(f + df) H*(f)] of the per-frame channel
    responses within +-band, every frame referenced to the fitted frame grid (its own timing locks to whichever path is
    strongest). The part of R caused by estimation noise is known from the LS covariance and subtracted. A non-negative
    power delay profile on a 2 us grid is fitted to R(df), df > 0 (NNLS); bins more than DYN_RANGE_DB below the
    strongest are dropped, and the RMS width of the rest is the result. This resolves
    spreads well below the 29 us resolution of the 34 kHz signal for compact profiles, but it is a model fit:
    see analysis/README.md for its accuracy on the ALPINE / STRESS test channels."""
    from scipy.optimize import nnls
    f = np.arange(-band, band + step / 2, step)
    d = estimates[0]["delay_s"]
    E = np.exp(-2j * np.pi * f[:, None] * d[None, :])
    H = np.array([(E @ e["h"]) * np.exp(-2j * np.pi * f * e.get("grid_offset_s", 0.0)) for e in estimates])
    C_noise = np.mean([e["noise_cov"] for e in estimates], axis=0)
    Hn = E @ C_noise @ E.conj().T  # noise covariance of H between frequencies
    lags = np.arange(1, len(f) - 1)
    R = np.array([np.mean(H[:, l:] * np.conj(H[:, :len(f) - l])) - np.mean(np.diagonal(Hn, -l)) for l in lags])
    df = lags * step
    M = np.exp(-2j * np.pi * df[:, None] * grid[None, :])
    A = np.vstack([M.real, M.imag])
    b = np.r_[R.real, R.imag]
    s = np.abs(b).max()
    P, _ = nnls(A / s, b / s)
    P = P / P.max()
    P = np.where(P > 10 ** (-DYN_RANGE_DB / 10), P, 0.0)  # tiny far-out NNLS components would dominate the moment
    m1, m2 = _moments(P, grid)
    first = grid[np.nonzero(P)[0][0]]
    return {"rms_delay_s": float(np.sqrt(m2)), "mean_excess_s": float(m1 - first), "pdp_grid_s": grid.tolist(),
            "pdp": P.tolist(),
            "df_hz": df.tolist(), "corr": (np.abs(R) / np.abs(R[0])).tolist()}

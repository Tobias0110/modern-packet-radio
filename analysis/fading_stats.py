# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Fading statistics for the on-air report (task 0014 part 3): Rician K-factor, LCR / AFD against Rayleigh theory.

Rician K-factor, moment method. For a Rician channel with power ratio K (specular / scattered power) the power
P = |h|^2 has mean E and variance Var with  gamma = Var(P) / E(P)^2 = (2K + 1) / (K + 1)^2  (K = 0: gamma = 1, Rayleigh;
K -> infinity: gamma -> 0). Solving for K:  K = sqrt(1 - gamma) / (1 - sqrt(1 - gamma)),  gamma >= 1 gives K = 0 (clipped).
Reference: the second / fourth moment estimator of Greenstein, Michelson, Erceg, "Moment-method estimation of the Ricean
K-factor", IEEE Commun. Lett. 3(6), 1999 (and Abdi, Tepedelenlioglu, Kaveh, Lett. 2001). Limits: measurement noise on h adds
to the variance and biases K low at low SNR; successive frames are correlated (about 50 per second), so a run of a few
seconds has few independent samples; a static channel (loopback) gives K -> infinity, reported capped at K_MAX_DB.

Level crossing rate and average fade duration of a Rayleigh channel with maximum Doppler shift fd (Jakes), rho = threshold
amplitude / RMS amplitude (threshold power relative to the MEAN power, not the median):
    N_R = sqrt(2 pi) fd rho exp(-rho^2)             downward crossings per second
    AFD = (exp(rho^2) - 1) / (rho fd sqrt(2 pi))    seconds
The RMS Doppler spread of the Jakes spectrum is fd / sqrt(2), so fd = sqrt(2) x RMS spread.
"""
import numpy as np

K_MAX_DB = 40.0
THRESHOLDS_DB = (-10.0, -20.0, -30.0)


def k_factor(power):
    """Rician K (linear) from samples of the power |h|^2 of the main tap (moment method, see module docstring)."""
    p = np.asarray(power, float)
    p = p[np.isfinite(p)]
    if len(p) < 8 or p.mean() <= 0:
        return float("nan")
    gamma = p.var() / p.mean() ** 2
    if gamma >= 1.0:
        return 0.0
    s = np.sqrt(1.0 - gamma)
    return float(s / (1.0 - s)) if s < 1.0 else float(10 ** (K_MAX_DB / 10))


def k_factor_db(power):
    """K in dB, capped at K_MAX_DB; -inf for K = 0 is reported as nan-free floor of -30 dB."""
    k = k_factor(power)
    if not np.isfinite(k):
        return float("nan")
    return float(np.clip(10 * np.log10(max(k, 1e-3)), -30.0, K_MAX_DB))


def fd_from_rms_spread(rms_doppler_hz):
    """Maximum Doppler shift of a Jakes spectrum from its RMS spread."""
    return float(np.sqrt(2.0) * rms_doppler_hz)


def rayleigh_lcr(threshold_db, fd_hz):
    """Downward level crossings per second of a Rayleigh channel; threshold_db relative to the mean (RMS) power."""
    rho = 10 ** (np.asarray(threshold_db, float) / 20)
    return np.sqrt(2 * np.pi) * fd_hz * rho * np.exp(-rho ** 2)


def rayleigh_afd(threshold_db, fd_hz):
    """Average fade duration (s) of a Rayleigh channel; threshold_db relative to the mean (RMS) power."""
    rho = 10 ** (np.asarray(threshold_db, float) / 20)
    return (np.exp(rho ** 2) - 1) / (rho * fd_hz * np.sqrt(2 * np.pi))


def rayleigh_cdf(rel_db):
    """P(power < x) of a Rayleigh channel, x in dB relative to the mean power."""
    return 1.0 - np.exp(-10 ** (np.asarray(rel_db, float) / 10))


def empirical_lcr_afd(t, power, thresholds_db=THRESHOLDS_DB, ref="rms"):
    """Empirical downward-crossing rate and AFD of a sampled power series t (s), power (linear).

    ref = "rms": thresholds relative to the mean power (the RMS-amplitude convention of the Rayleigh formulas; this is
    what rayleigh_lcr expects). ref = "median": relative to the median power as analysis.metrics.fading does; the
    Rayleigh median is 1.6 dB below the mean (ln 2 = 0.693), so the same dB number means different levels.
    Returns {threshold_db: {"lcr_per_s", "afd_s", "fraction_below", "crossings"}}."""
    t = np.asarray(t, float)
    p = np.asarray(power, float)
    dur = t[-1] - t[0] if len(t) > 1 else 0.0
    base = p.mean() if ref == "rms" else np.median(p)
    rel_db = 10 * np.log10(np.maximum(p, 1e-30) / base)
    out = {}
    for th in thresholds_db:
        below = rel_db < th
        down = int(np.sum(below[1:] & ~below[:-1]))
        lcr = down / dur if dur > 0 else float("nan")
        frac = float(below.mean())
        out[float(th)] = {"lcr_per_s": float(lcr), "crossings": down, "fraction_below": frac,
                          "afd_s": float(frac / lcr) if lcr and lcr > 0 else None}
    return out


def compare_with_rayleigh(t, power, rms_doppler_hz, thresholds_db=THRESHOLDS_DB):
    """Empirical LCR / AFD (thresholds relative to the mean power) next to the Rayleigh values at fd = sqrt(2) x RMS spread."""
    fd = fd_from_rms_spread(rms_doppler_hz)
    emp = empirical_lcr_afd(t, power, thresholds_db)
    rows = []
    for th, e in emp.items():
        rows.append({"threshold_db": th, "lcr_emp": e["lcr_per_s"], "afd_emp_s": e["afd_s"], "crossings": e["crossings"],
                     "fraction_below": e["fraction_below"],
                     "lcr_theory": float(rayleigh_lcr(th, fd)) if fd > 0 else None,
                     "afd_theory_s": float(rayleigh_afd(th, fd)) if fd > 0 else None,
                     "fraction_theory": float(rayleigh_cdf(th))})
    return {"fd_hz": fd, "rows": rows}


def fade_depth_percentiles(power, probs=(1, 5, 10)):
    """Fade depth (dB, positive) below the median power exceeded for the given percentages of the time."""
    rel = 10 * np.log10(np.maximum(np.asarray(power, float), 1e-30) / np.median(power))
    return {int(p): float(-np.percentile(rel, p)) for p in probs}


def upsample_complex(t, h, fs_out=1000.0):
    """Complex series h(t) of (nearly) uniform frames -> uniform grid at fs_out by band-limited (polyphase) interpolation.
    Missing frames are bridged linearly in the complex plane. A 50 Hz frame series samples the crossings of a 10-20 Hz
    Doppler channel too coarsely (a fade shorter than one frame is missed or counted as one frame); the interpolation
    restores the crossings as long as the Doppler stays below half the frame rate. Returns (t_grid, h_grid)."""
    from scipy.signal import resample_poly
    t = np.asarray(t, float)
    h = np.asarray(h, complex)
    tf = float(np.median(np.diff(t)))
    n = int(round((t[-1] - t[0]) / tf)) + 1
    grid = t[0] + tf * np.arange(n)
    hu = np.interp(grid, t, h.real) + 1j * np.interp(grid, t, h.imag)
    up = max(1, int(round(tf * fs_out)))
    hh = resample_poly(hu, up, 1)
    return t[0] + (tf / up) * np.arange(len(hh)), hh

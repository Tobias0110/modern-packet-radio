# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Building blocks of the frame v1 receiver: fractional sampling, ridge LS equalizer with noise estimate, pilot tracking.

Sampling positions are float sample indices of the matched-filter output; values in between come from a 4-point
Lagrange (cubic) interpolation. All symbols are in the unit-energy constellation scale: the equalizer is trained on
the unit-amplitude training sequence, so its output has the scale of the constellation whatever the transmit level.
"""
import numpy as np
import scipy.fft

from modem import precision as PR

PHASE_UNWRAP = True  # unwrap the tracked phase before the linear interpolation between pilots (task 0013; False = earlier behaviour, study only)
KAPPA = 4.0  # ridge weight in units of the noise variance estimate
CONST_TOL = 0.1  # the constant (offset) regressor must lower the leave-one-out error by this fraction to be used
TAP_COUNTS = (1, 3, 5, 9)  # candidate T/2 equalizer lengths (centred); the leave-one-out error picks one


def lagrange(m, pos):
    """m sampled at float positions pos (any shape); needs pos in [1, len(m) - 3]."""
    i = np.floor(pos).astype(np.int64)
    f = PR.r(pos - i, "eq")
    w = np.stack([-f * (f - 1) * (f - 2) / 6, (f + 1) * (f - 1) * (f - 2) / 2,
                  -(f + 1) * f * (f - 2) / 2, (f + 1) * f * (f - 1) / 6], -1)
    return (m[i[..., None] + np.arange(-1, 3)] * w).sum(-1)


def regressors(m, pos, step, ntaps):
    """(n, ntaps) matrix of T/2-spaced samples around each symbol position (taps `step` samples apart)."""
    offs = (np.arange(ntaps) - ntaps // 2) * step
    if PR.on("pos"):   # float32 study (modem.precision): positions stay in float32
        return lagrange(PR.c(m, "eq"), np.asarray(pos, np.float32)[:, None] + offs.astype(np.float32)[None, :])
    return lagrange(PR.c(m, "eq"), np.asarray(pos, float)[:, None] + offs[None, :])


def train(F, b, kappa=None, const=False):
    """Ridge LS equalizer: weights w with F @ w ~ b for the known unit-amplitude symbols b, regressors F (n, p).

    The columns are first scaled by the centre-tap gain; the ridge weight is kappa times the noise variance estimated
    from the residual (two passes). Returns (w for the unscaled F, nv, press): nv is the estimated out-of-sample
    error variance (what a new symbol of the same channel will see), press the leave-one-out prediction error
    sum (predicted residual sum of squares) used to compare equalizer lengths.
    const: the last column of F is a constant regressor (offset term, not scaled by the centre-tap gain, centre tap = middle of the others);
    its weight is the last element of w."""
    kappa = KAPPA if kappa is None else kappa
    F, b = PR.c(F, "eq"), PR.c(b, "eq")
    n, p = F.shape
    q = p - 1 if const else p
    g0 = np.vdot(b, F[:, q // 2]) / np.vdot(b, b)
    Fn = F / g0
    if const:
        Fn[:, -1] = F[:, -1]
    A = Fn.conj().T @ Fn
    ev = np.maximum(np.linalg.eigvalsh(A), 0)
    lam = 1e-3 * n
    for _ in range(2):
        Ai = np.linalg.inv(A + lam * np.eye(p, dtype=A.real.dtype))
        w = Ai @ (Fn.conj().T @ b)
        res = Fn @ w - b
        p1, p2 = np.sum(ev / (ev + lam)), np.sum(ev ** 2 / (ev + lam) ** 2)
        s2 = float(np.mean(np.abs(res) ** 2)) * n / max(n - 2 * p1 + p2, 1.0)  # unbiased noise variance
        nv = s2 * (1 + p2 / n)
        lam = kappa * s2
    h = np.real(np.sum((Fn @ Ai) * np.conj(Fn), axis=1))
    w = w / g0
    if const:
        w[-1] *= g0
    return PR.out(w, "eq"), nv, float(np.sum(np.abs(res) ** 2 / (1 - np.minimum(h, 0.95)) ** 2))


def press(F, b, taps, const=None):
    """Leave-one-out error sum of the centred `taps` columns of F (see train); const: constant regressor column, see train_select."""
    o = F.shape[1] // 2 - taps // 2
    return train(F[:, o:o + taps] if const is None else np.c_[F[:, o:o + taps], const], b, const=const is not None)[2]


def train_select(R, b, counts=None, const=None, const_tol=None):
    """train() on the centred column subsets of R with the given tap counts; the one with the smallest leave-one-out
    error wins. Returns (weights for all columns of R, nv, taps). const: vector of the constant regressor (all ones: rows are
    normalised by the tracked gain, so the offset is a constant in the symbol domain); every tap count is then tried with and without it
    (the leave-one-out error charges the extra parameter: a clean channel keeps the offset at 0) and the weights have one more element,
    the offset (see apply). const_tol: the fraction the constant must lower the leave-one-out error by (None: CONST_TOL; task 0092 A (b): the DC
    column's own value, rx_v1.DC_FIT_TOL)."""
    p = R.shape[1]
    tol = CONST_TOL if const_tol is None else const_tol
    best = None
    for c in counts or TAP_COUNTS:
        if c > p:
            continue
        o = p // 2 - c // 2
        for k in ((False,) if const is None else (False, True)):
            w, nv, press = train(np.c_[R[:, o:o + c], const] if k else R[:, o:o + c], b, const=k)
            press *= 1 + tol if k else 1.0
            if best is None or press < best[0]:
                best = (press, c, o, w, nv, k)
    _, c, o, w, nv, k = best
    full = np.zeros(p if const is None else p + 1, complex)
    full[o:o + c] = w[:c]
    if k:
        full[p] = w[c]
    return full, nv, c


def apply(R, w):
    """(R @ w[:p], offset): output of the taps and the offset weight of train_select with a constant regressor (0 without)."""
    p = R.shape[1]
    return PR.out(PR.c(R, "eq") @ PR.c(w[:p], "eq"), "eq"), (w[p] if len(w) > p else 0.0)


def _ramp(r, step):
    """Phase ramp (rad per symbol) of the complex values r spaced `step` symbols apart: maximum likelihood frequency
    (peak of the zero-padded spectrum with parabolic interpolation), no phase unwrapping."""
    nfft = 1 << int(np.ceil(np.log2(8 * len(r))))
    X = np.abs((scipy.fft.fft if PR.on("track") else np.fft.fft)(r, nfft))   # NumPy < 2 computes np.fft in double
    k = int(np.argmax(X))
    a, b, c = X[k - 1], X[k], X[(k + 1) % nfft]
    d = 0.5 * (a - c) / (a - 2 * b + c) if a - 2 * b + c != 0 else 0.0
    f = (k + d) / nfft
    f -= round(f)
    return 2 * np.pi * f / step


def _local_fit(q, pos, half):
    """Local linear regression of the complex values q (at pilot positions pos) over 2*half + 1 pilots around each pilot (the
    window keeps its width at the ends). Returns (a, h): fitted value at every pilot and the diagonal of the hat matrix
    (weight of a pilot in its own fit, 1/w + (x - mean x)^2 / S_xx)."""
    m = len(q)
    w = min(m, 2 * half + 1)
    a0 = np.clip(np.arange(m) - half, 0, m - w)
    idx = a0[:, None] + np.arange(w)[None, :]
    x = (pos[idx] - pos[:, None]).astype(q.real.dtype)
    y = q[idx]
    sx, sxx, sy, sxy = x.sum(1), (x * x).sum(1), y.sum(1), (x * y).sum(1)
    den = w * sxx - sx * sx
    ok = den > 0
    a = np.where(ok, (sy * sxx - sx * sxy) / np.where(ok, den, 1), sy / w)
    # x = 0 at the pilot itself: weight of the pilot in the intercept is (sxx - 0) / den
    h = np.where(ok, sxx / np.where(ok, den, 1), 1.0 / w)
    return a, h


def _ramp_and_q(z, pos, ref):
    r = PR.c(z[pos] / ref, "track")
    rho = _ramp(r[:-1], np.median(np.diff(pos))) if len(r) > 4 else 0.0  # the closing pilot is not on the grid
    if PR.on("track"):
        rho = np.float32(rho)
        return r * np.exp(np.complex64(-1j) * (rho * pos.astype(np.float32))), rho
    return r * np.exp(-1j * rho * pos), rho


def _expand(z, pos, a, rho):
    """Gain at every index from the smoothed pilot gains a (at pos): amplitude and phase relative to the ramp, each interpolated linearly.
    The phase must be unwrapped first: without it a phase near +-pi at two neighbouring pilots (a jump of 2 pi - small) is interpolated
    the long way through 0, which turns the gain of the 15 symbols in between upside down (task 0013: 14 % codeword PER of 2 kB bursts at
    fd 13.4 Hz instead of 0.7 %; the chance per pilot interval grows with the burst length)."""
    n = np.arange(len(z))
    amp = np.maximum(np.interp(n, pos, np.abs(a)), 1e-3)
    ph = np.interp(n, pos, np.unwrap(np.angle(a)) if PHASE_UNWRAP else np.angle(a))
    if PR.on("track"):   # np.interp works in double: its inputs are float32 values, its result is rounded to float32
        f = np.float32
        return PR.out(amp.astype(f) * np.exp(np.complex64(1j) * (f(rho) * n.astype(f) + ph.astype(f))), "track")
    return amp * np.exp(1j * (rho * n + ph))


def track(z, pos, ref, half=4):
    """Complex gain at every index of z from the known symbols ref at indices pos.

    Gain estimates at the pilots, r = z / ref, are freed from a linear phase ramp (residual carrier offset, maximum
    likelihood from the pilot spectrum, immune to wrapping), then smoothed by a local linear
    regression of the complex values over 2*half + 1 pilots (the window keeps its width at the ends) and interpolated
    linearly between pilots (amplitude, and phase relative to the ramp)."""
    pos = np.asarray(pos)
    q, rho = _ramp_and_q(z, pos, ref)
    a, _ = _local_fit(q, pos, half)
    return _expand(z, pos, a, rho)


def track_adaptive(z, pos, ref, halves, tol=0.0):
    """track() with the half window chosen per burst among `halves` (pilots) by the leave-one-out error of the local
    regression, mean |e_i / (1 - H_ii)|^2 (H_ii: weight of pilot i in its own fit), so that a short window wins only when the
    gain varies fast enough (Doppler) to pay for its larger noise: static or slow channels keep the longest window.
    The longest window within a factor 1 + tol of the smallest error is taken. Returns (gain, half, noise variance of the pilots
    in the units of z, i.e. mean |e|^2 / mean(1 - H_ii): the expected residual power of white noise of that variance, and the
    squared residuals |e|^2 at the pilots)."""
    pos = np.asarray(pos)
    q, rho = _ramp_and_q(z, pos, ref)
    res = []
    for half in sorted(set(halves)):
        a, h = _local_fit(q, pos, half)
        e = np.abs(q - a) ** 2
        res.append((half, float(np.mean(e / (1 - h) ** 2)) if len(q) > 6 else 0.0, a, float(np.mean(e) / np.mean(1 - h)), e))
    best = min(r[1] for r in res)
    half, _, a, nv, e = [r for r in res if r[1] <= best * (1 + tol)][-1]
    return _expand(z, pos, a, rho), half, nv, e


def track_global(z, pos, ref, anchor_pos, anchor_weight):
    """Gain of a static channel with a residual carrier offset: constant complex gain times a linear phase ramp.
    The equalizer's unit gain at the training block (an anchor of weight anchor_weight symbols at index anchor_pos)
    and the pilots give a maximum likelihood ramp (grid search over +-0.1 rad/symbol) and the gain; for short blocks."""
    pos = np.asarray(pos, float)
    x = PR.r(np.r_[anchor_pos, pos], "track")
    r = PR.c(np.r_[1.0, z[pos.astype(int)] / ref], "track")
    wt = PR.r(np.r_[anchor_weight, np.ones(len(pos))], "track")
    rho = PR.r(np.linspace(-0.1, 0.1, 2001), "track")
    j = PR.c(1j, "track")[()] if PR.on("track") else 1j
    X = np.abs(np.exp(-j * rho[:, None] * x[None, :]) @ (wt * r))
    rho = rho[int(np.argmax(X))]
    a = np.sum(wt * r * np.exp(-j * rho * x)) / wt.sum()
    return PR.out(a * np.exp(j * rho * np.arange(len(z), dtype=x.dtype)), "track")


# ---------------------------------------------------------------------------------------------------------------------------------
# V3b (task 0090 R2, specification docs/cpp-port/v3b-specification.md, study analysis/tracking_0089.py `windowed`): taps re-estimated at every
# pilot by a ridge least squares over the known symbols (training + pilots) inside a window around the pilot, ridge towards the burst-average
# taps, taps interpolated linearly between the pilots. Off by default (analysis.rx_v1.EQ_V3B).
V3B_KAPPA = 1.0   # ridge weight in units of the noise power of a regressor element (study: kappa = 1)


def v3b_solve(R, d, t, tu, H, mu, wref):
    """Ridge LS taps at the update times tu: for every u the known rows i with |t_i - u| <= H (regressors R (m, p), targets d, times t) give
    (sum r^H r + mu I) w = sum r^H d + mu wref. Returns (W (len(tu), p), h (len(tu),)): h = r_u^H A^-1 r_u of the row at time u itself (its
    leverage; 0 when no row sits at u), used for the leave-one-out error and the noise estimate. Explicit sums per update time (the C++ port
    may keep running sums: the same numbers up to rounding)."""
    p = R.shape[1]
    W = np.empty((len(tu), p), complex)
    h = np.zeros(len(tu))
    for k, u in enumerate(tu):
        sel = np.flatnonzero(np.abs(t - u) <= H)
        Rs = R[sel]
        A = Rs.conj().T @ Rs + mu * np.eye(p)
        W[k] = np.linalg.solve(A, Rs.conj().T @ d[sel] + mu * wref[:p])
        own = np.flatnonzero(t[sel] == u)
        if len(own):
            r = Rs[own[0]]
            h[k] = float(np.real(r.conj() @ np.linalg.solve(A, r)))
    return W, h


def v3b_interp(R, tu, W):
    """Equaliser output of the rows of R (index = time) with the taps interpolated linearly between the update times tu (clamped outside)."""
    t = np.arange(len(R))
    k = np.clip(np.searchsorted(tu, t, "right") - 1, 0, len(tu) - 2)
    a = np.clip((t - tu[k]) / (tu[k + 1] - tu[k]), 0.0, 1.0)
    return (1 - a) * np.einsum("ij,ij->i", R, W[k]) + a * np.einsum("ij,ij->i", R, W[k + 1])


def v3b_ramp(z, pil, ref, n0, n):
    """Phase ramp exp(j rho (i - n0)) over the n rows of a block (the training rows i < n0 included) with the residual carrier offset rho (rad per symbol)
    of the equaliser output z at the payload pilots (maximum likelihood on the pilot spectrum, as track): V3b divides the rows by it so that the
    window LS does not have to follow a carrier rotation (without it 10 Hz of residual offset cost 5 dB of the 9 dB gain)."""
    _, rho = _ramp_and_q(z, np.asarray(pil), ref)
    return np.exp(1j * rho * (np.arange(n) - n0))


def v3b(R, n0, train, pil, ref, wref, nv_train, windows_ms, rate_sym, kappa=None, taps=None, gain=None):
    """V3b equalisation of a block. R: (n0 + n_pay, p) regressors, the first n0 rows the training (known symbols `train`); pil: pilot indices inside
    the payload (known symbols ref); wref: burst-average taps (the ridge prior); nv_train: noise variance estimate in equaliser-output units
    (training residual); windows_ms: candidate half windows in ms (the one with the smallest error estimate wins, see below); rate_sym: symbol rate in Hz; taps: use only that many centred columns (None: all); gain: complex factor per row (v3b_ramp: the carrier phase ramp), the rows are divided by it.
    The ridge weight mu = kappa * nv_train / |wref|^2 (noise power of one regressor element; the regressor scale is arbitrary).
    Returns (z at the payload symbols, noise variance estimate of the chosen window in the units of z, chosen half window in ms, estimate per window, taps W at the update times (first row: the training, then one per pilot))."""
    kappa = V3B_KAPPA if kappa is None else kappa
    p = R.shape[1]
    if taps is not None and taps < p:   # the centred `taps` columns only (the tap count of the retraining pass)
        o = p // 2 - taps // 2
        return v3b(R[:, o:o + taps], n0, train, pil, ref, wref[o:o + taps], nv_train, windows_ms, rate_sym, kappa, None, gain)   # W has `taps` columns
    if gain is not None:   # the rows are divided by the carrier phase ramp: the taps follow the channel only
        R = R / np.asarray(gain)[:, None]
    pil = np.asarray(pil)
    known = np.r_[np.arange(n0), n0 + pil]
    d = np.r_[train, ref]
    tu = np.r_[n0 // 2, n0 + pil].astype(float)
    mu = kappa * nv_train / max(float(np.real(np.vdot(wref[:p], wref[:p]))), 1e-30)
    out, scores = None, []
    for ms in windows_ms:
        W, h = v3b_solve(R[known], d, known.astype(float), tu, ms * 1e-3 * rate_sym, mu, wref)
        e = (R[n0 + pil] * W[1:]).sum(1) - ref        # residual of every pilot with the taps solved at that pilot
        hh = np.minimum(h[1:], 0.95)
        # error power of the window: pilot residual power divided by the mean of (1 - leverage) = the unbiased noise estimate plus the lack of fit
        # at the pilots; a short window fits noise (small residual, large leverage), a long one misses the channel (large residual)
        nv = float(np.mean(np.abs(e) ** 2) / np.mean(1 - hh)) if len(pil) >= 6 else nv_train
        scores.append(nv)
        if out is None or nv < out[0]:
            out = (nv, ms, W)
    nv, ms, W = out
    return v3b_interp(R, tu, W)[n0:], nv, ms, scores, W

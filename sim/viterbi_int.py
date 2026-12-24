# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Quantised soft Viterbi decoder: bit-exact NumPy model for a later C++ integer implementation (task 0034 item 3).

Same code and conventions as modem.fec.viterbi (K=7, (133,171), 64 states, terminated in state 0, LLR > 0 means bit 0,
punctured positions are 0, trellis tables fec._P0/_P1/_O0/_O1, strict tie rule: the upper predecessor wins only if c1 > c0).

Integer arithmetic (no float in the trellis):
  quantise     q = clip(rint(llr * scale), -qmax, qmax), qmax = 2^(bits-1) - 1, np.rint = round half to even, int16 result.
               Per-codeword adaptive scale: scale = target * qmax / mean(|llr| over non-zero entries)  (one divide per
               codeword, one multiply per LLR in C++); 0 if all LLRs are 0 -> scale 1.
  branch metric  bm[o] for output index o = 2A+B:  (a+b, a-b, b-a, -a-b) = 2 x the float metric (int32 here; |bm| <= 2*qmax
               <= 2*127 = 254 for 8 bit, so it fits int16 with room).
  path metric  pm: int16 (pm_bits=16; int32 held, range pm_bits). Per step: c0 = pm[P0] + bm[O0], c1 = pm[P1] + bm[O1]
               (sums fit int32 / int16 headroom, no wrap), sel = c1 > c0, new = max(c0, c1), then normalisation: subtract the
               per-step maximum (so max = 0, all metrics <= 0) and saturate at PM_MIN = -2^(pm_bits-1) (a saturation event is
               counted for every state that would fall below PM_MIN). Start: pm[0] = 0, others PM_MIN/2 (instead of -1e9).
  traceback    one decision bit per state and step, identical to fec.viterbi.
Stats (dict): sat_events (path-metric clips), max_spread (largest max-min path metric seen after step 6, when every state is
reachable, in units of 2 x float metric), max_bm (largest |branch metric|).

    make_decoder(llr_bits, scale_mode, target, pm_bits=16) -> f(llr, K) -> bits   (same call as fec.viterbi)
"""
import numpy as np

from modem import fec


def qmax_of(bits):
    return (1 << (bits - 1)) - 1


def adaptive_scale(llr, bits, target):
    """Per-codeword scale (B,): target * qmax / mean|llr| over the non-zero entries (1.0 for an all-zero codeword)."""
    llr = np.atleast_2d(np.asarray(llr, float))
    a = np.abs(llr)
    nz = (a > 0).sum(axis=1)
    mean = a.sum(axis=1) / np.maximum(nz, 1)
    return np.where(mean > 0, target * qmax_of(bits) / np.where(mean > 0, mean, 1.0), 1.0)


def quantise(llr, bits, scale):
    """llr float (..., N) -> int16 in [-qmax, qmax]; scale: scalar or (B,) array (one per row of a 2-D llr).
    Round half to even, saturating."""
    llr = np.asarray(llr, float)
    scale = np.asarray(scale, float)
    if scale.ndim == 1 and llr.ndim == 2:
        scale = scale[:, None]
    qm = qmax_of(bits)
    return np.clip(np.rint(llr * scale), -qm, qm).astype(np.int16)


def viterbi_int(q, K, pm_bits=16, return_stats=False):
    """q int (B, 2*(K+6)) or (2*(K+6),) quantised LLRs -> uint8 info bits (B, K) (and a stats dict if asked)."""
    q = np.asarray(q)
    single = q.ndim == 1
    q = np.atleast_2d(q).astype(np.int32)
    B, N = q.shape
    T = N // 2
    pm_min = -(1 << (pm_bits - 1))
    a, b = q[:, 0::2].T, q[:, 1::2].T
    bm = np.stack([a + b, a - b, b - a, -a - b], axis=-1)            # (T, B, 4), 2 x float metric
    pm = np.full((B, 64), pm_min // 2, np.int32)
    pm[:, 0] = 0
    dec = np.empty((T, B, 64), bool)
    sat, spread = 0, 0
    for t in range(T):
        c0 = pm[:, fec._P0] + bm[t][:, fec._O0]
        c1 = pm[:, fec._P1] + bm[t][:, fec._O1]
        sel = c1 > c0
        dec[t] = sel
        new = np.where(sel, c1, c0)
        new -= new.max(axis=1, keepdims=True)
        low = new < pm_min
        if low.any():
            if t >= 6:
                sat += int(low.sum())
            new = np.maximum(new, pm_min)
        pm = new
        if t >= 6:
            spread = max(spread, int(-pm.min()))
    state = np.zeros(B, np.int64)
    bits = np.empty((B, T), np.uint8)
    idx = np.arange(B)
    for t in range(T - 1, -1, -1):
        bits[:, t] = state >> 5
        state = ((state & 31) << 1) | dec[t][idx, state]
    bits = bits[:, :K]
    out = bits[0] if single else bits
    if return_stats:
        return out, {"sat_events": sat, "max_spread": spread, "max_bm": int(np.abs(bm).max())}
    return out


def make_decoder(llr_bits=8, scale_mode="adaptive", target=0.5, pm_bits=16, stats=None):
    """Decoder with the signature of fec.viterbi: f(llr, K) -> bits.
    scale_mode 'adaptive': per codeword, mean|llr| (non-zero entries) -> target * full scale (target in (0, 1]).
    scale_mode 'fixed': llr value `target` maps to full scale (scale = qmax / target), the same for every codeword.
    scale_mode 'float': plain fec.viterbi (reference). stats: optional dict that accumulates sat_events / max_spread / max_bm."""
    if scale_mode == "float":
        return fec.viterbi

    def decode(llr, K):
        llr = np.asarray(llr, float)
        single = llr.ndim == 1
        l2 = np.atleast_2d(llr)
        sc = adaptive_scale(l2, llr_bits, target) if scale_mode == "adaptive" else qmax_of(llr_bits) / float(target)
        bits, st = viterbi_int(quantise(l2, llr_bits, sc), K, pm_bits, True)
        if stats is not None:
            stats["sat_events"] = stats.get("sat_events", 0) + st["sat_events"]
            stats["max_spread"] = max(stats.get("max_spread", 0), st["max_spread"])
            stats["max_bm"] = max(stats.get("max_bm", 0), st["max_bm"])
        return bits[0] if single else bits
    return decode

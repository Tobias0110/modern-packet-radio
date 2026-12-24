# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Frame v1 receiver (ADR 0014 / 0015 / 0019, definition in docs/frame-v1.md): dual-rate parser for recordings of sounder.frame_v1.

    python3 -m analysis.rx_v1 recording.cf32 [--offset HZ] [--out DIR] [--no-test-payload]

Reads <file>.sigmf-meta (sample rate, nominal offset, frame_v1 parameters) when present, resamples to 226.4 kS/s and
processes every burst in four steps.
1 Sync (analysis.rx_v1_sync): power edges, coherent preamble search with CFO hypotheses (3 kHz grid, +-12 kHz), fine timing / CFO;
  Frank-code ambiguity cells are tried when the header CRC fails.
2 Header: T/2 ridge LS equalizer (length chosen from 1/3/5/9 taps by leave-one-out error) trained on the preamble, then
  on preamble + pilots; static gain / phase ramp from the pilots anchored at the preamble; soft demapping, batched
  Viterbi, CRC-16.
3 Payload (header OK): matched filter at the payload rate, boundary from the header, sample-clock offset of long bursts
  (grid search on the pilots), equalizer trained on the training sequence and then on training + pilots (with a constant offset term
  when the leave-one-out error asks for it: TX LO line at the signal centre, task 0019), pilot gain
  tracking (local regression, half window chosen per burst among 1..12 pilots by the leave-one-out error: Doppler adaptive;
  header: static gain unless the pilots show a time-varying one), per-symbol noise variance = one value per burst from the
  pilot residuals of the local fit (training residual with fewer than 6 pilots) divided by the tracked gain squared.
4 All codewords of all bursts decoded in batches (modem.fec.decode_blocks), descrambler, CRC-32 per codeword (cw_ok;
  ack_for_burst builds the ACK header with the bitmap and the SINR report).
Per burst: header fields, SINR from the training residual and from known symbols (header: re-encoded header; payload:
re-encoded payload after a CRC pass, pilots otherwise), bit errors against the test payload of the sequence number.
Results: bursts.csv and summary.json in analysis/results/<name>/.
"""
import argparse
import csv
import json
import os
from collections import Counter
from pathlib import Path

import numpy as np

from modem import fec
from modem import precision as PR
from sounder import frame_v1 as F
from sounder.coding import bytes_to_bits, bits_to_bytes

from . import rx_v1_eq as EQ
from . import rx_v1_sync as S
from . import sync

REPO = Path(__file__).resolve().parent.parent
NT_HDR, NT_PAY = 9, 9          # regressor columns (T/2 spaced taps) offered to the equalizer selection, header and payload
SFO_TRACK = True               # estimate the sample-clock offset of long bursts
SFO_RANGE, SFO_STEP, SFO_MIN_PILOTS = 90.0, 15.0, 30
CLOCK_GRIDS = ("rec", "full", "proposal")
# Sample-clock grid (docs/cpp-handoff.md "Clock grid"). Default "full" = 13 points +-SFO_RANGE step SFO_STEP. Task 0054 item 1 was to make "rec" the
# default; its acceptance criterion (c) failed (field recordings: payload CRC counts differ by 1-2 bursts on some recordings), so "full" stays
# the default and "rec" is selectable. "rec": N >= SFO_REC_FULL_FROM symbols (training +
# payload) -> the full grid; otherwise 5 points +-SFO_PROP_RANGE step SFO_PROP_STEP plus a 2-point refinement at the best +-SFO_STEP (the edge refined
# to +-75), parabola clipped to the refined interval; no length skip. "proposal" = task 0039
# item 4 (skip below SFO_PROP_SKIP symbols, else 5 points; not recommended: 4096 B at +-50 ppm lose 0.6-1.2 dB). Environment MODEM_CLOCK_GRID selects it.
SFO_GRID = os.environ.get("MODEM_CLOCK_GRID", "full")
if SFO_GRID not in CLOCK_GRIDS:
    raise ValueError(f"MODEM_CLOCK_GRID={SFO_GRID!r}: choose one of {', '.join(CLOCK_GRIDS)}")
SFO_REC_FULL_FROM = 20000
SFO_PROP_RANGE, SFO_PROP_STEP, SFO_PROP_SKIP = 60.0, 30.0, 1000
SFO_HALF = None                # half window (pilots) of the gain tracker inside the sample-clock search; None: half_window(sps) (task 0013 study)
OFFSET_LS = False              # OFF by default (owner's decision 2026-10-23, ADR 0021: the fix is on the TX side, skipCal); True = constant complex offset (TX LO line, task 0019): constant regressor in the equalizer training (rows divided by the tracked gain: column 1), False = no offset term
OFFSET_POST = False            # (off with OFFSET_LS) refine a detected offset (payload) from the pilots with the gain re-tracked; the post-hoc estimate alone (False + OFFSET_LS False) fails: the line corrupts the training
PILOT_PASS = True             # retrain the equalizer on training + pilots
HDR_HALF, HDR_LOCAL_RATIO = 2, 0.8   # header gain tracking under Doppler (see header_gain)
TRACK_MS = 10.0                # payload pilot tracking: local regression over +-10 ms around each pilot (the longest window)
HDR_DOPPLER = True             # header gain from the local regression when the pilots show a time-varying gain (header_gain)
ADAPT_TRACK = True             # payload: half window per burst by leave-one-out error among TRACK_HALVES (Doppler adaptive)
TRACK_HALVES = (1, 2, 3, 5, 8, 12)   # candidate half windows, pilots (those above half_window(sps) are dropped)
ADAPT_TOL = 0.10               # the longest window within 1 + ADAPT_TOL of the smallest leave-one-out error wins
NV_RAW = True                  # noise variance in equalizer-output units, divided by the local gain squared per symbol
EQ_V3B = False                 # OFF by default (task 0090 R2, docs/cpp-port/v3b-specification.md): payload taps re-estimated at every pilot by a windowed ridge LS over the known symbols (training + pilots), interpolated between the pilots; replaces the gain tracking of the payload (gain 1)
V3B_WINDOWS_MS = (10.0, 20.0, 40.0, 1000.0)   # V3b half windows in ms, one chosen per burst by the smallest error estimate (pilot residual power / mean (1 - leverage)); 1000 ms = the whole burst (static taps: AWGN and static channels). Study (task 0090): fixed 10 ms +9.2 dB against V2 over the 12 conditions but 0.7-1 dB worse on AWGN; this set +9.3 dB and no AWGN loss
DC_REMOVE = False              # task 0092 A (a): receiver DC removal before detection (analysis/rx_dc.py, the reference of cpp/src/rx/dc_remover.h): a slow estimate of the constant over
                               # the samples no burst covers, subtracted from the stream; batch form: a first pass on the start-up estimate gives the burst ranges (receive())
DC_FIT = False                 # task 0092 A (b): the residual DC inside a burst: one complex regressor (the DC after the derotation, exp(-j 2 pi cfo t / FS)) in the payload
                               # retraining (train_select with the leave-one-out choice); when chosen, the regressor rows are cleaned of it before the tracking / V3b
DC_FIT_TOL = 0.0               # the fraction the DC column must lower the leave-one-out error by to be chosen (rx_v1_eq.CONST_TOL's 10 % at first; analysis/results/update80_0092/dc_removal.md)
ORACLE = None                  # study hook (task 0013), off by default: callable(y sample positions) -> true complex channel gain there
PAD = 700                      # samples around a segment for the filters and the equalizer reach
_HDR_MASK = F.pilot_mask(F.HEADER_SYMBOLS)
_HDR_PIL = np.flatnonzero(_HDR_MASK)
_HDR_REF = F.pilot_values(len(_HDR_PIL), 2)


def db(x):
    return float(10 * np.log10(x)) if x and x > 0 and np.isfinite(x) else float("nan")


def half_window(sps):
    """Pilot tracking half window (pilots) for TRACK_MS milliseconds each side of a pilot at samples/symbol sps."""
    return int(np.clip(round(TRACK_MS * 1e-3 * F.FS / (sps * F.PILOT_SPACING)), 2, 12))


def pilot_noise(zt, pil, ref, half, fallback):
    """Noise variance from the tracked pilot errors (corrected for the pilot's own weight in the local regression);
    the training-residual estimate when there are fewer than 6 pilots."""
    if len(pil) < 6:
        return fallback
    w = min(len(pil), 2 * half + 1)
    return float(np.mean(np.abs(zt[pil] - ref) ** 2) / (1 - 1 / w) ** 2)


def header_gain(z, nv_train):
    """Gain of the header block: the static model (constant gain times a phase ramp, anchored at the preamble) unless the pilots
    show a gain that varies in time (Doppler, task 0011: without this 8 % of the headers are lost at fd 13.4 Hz at any SNR):
    then the local regression of the payload tracker (HDR_HALF pilots each side). Chosen when its pilot residual (corrected for
    its own weight) is below HDR_LOCAL_RATIO times that of the static model (ratio 0.5: 3.0 % of the headers lost at fd 13.4 Hz and 16-QAM 3/4 at 21.6 dB, 0.8: 1.5 %, 1.0: 1.3 % but static ACK headers at 1.5 dB 48.0 instead of 47.3 % lost);
    on static channels the result is the static one (ACK header loss 5.3 / 5.4 % at 3 dB for ratio 0 / 0.8)."""
    g = EQ.track_global(z, _HDR_PIL, _HDR_REF, -(F.PREAMBLE_LEN + 1) / 2, F.PREAMBLE_LEN)
    gl = EQ.track(z, _HDR_PIL, _HDR_REF, HDR_HALF)
    w = min(len(_HDR_PIL), 2 * HDR_HALF + 1)
    vg = pilot_noise(z / g, _HDR_PIL, _HDR_REF, 1e9, nv_train)
    vl = float(np.mean(np.abs(z[_HDR_PIL] / gl[_HDR_PIL] - _HDR_REF) ** 2) / (1 - 1 / w) ** 2)
    return gl if HDR_DOPPLER and vl < HDR_LOCAL_RATIO * vg else g


def pay_track3(z, pil, ref, half, nv_train):
    """Payload gain and noise variance. Doppler adaptive: the half window is chosen per burst among TRACK_HALVES (<= half) by the
    leave-one-out error of the pilot regression. The noise variance is returned in the units of z (equalizer output; the caller
    divides it by the squared gain of every symbol): a single value per burst, from the pilot residuals of the local fit. The
    previous variant (NV_RAW off) averaged the errors of the normalised pilots, which weights deep fades by 1/|g|^2 and
    overestimates the variance of a burst with a fade; with fewer than 6 pilots the training residual is used."""
    halves = [h for h in TRACK_HALVES if h < half] + [half] if ADAPT_TRACK else [half]
    g, hw, nv, _ = EQ.track_adaptive(z, pil, ref, halves, ADAPT_TOL)
    if len(pil) < 6:
        return g, nv_train, hw
    nv *= float(np.mean(np.abs(ref) ** 2))
    return g, nv, hw


def fit_const_ramp(gt, ref, z, x, span=0.06, n=4801):
    """Complex constant c and phase ramp rho (rad per symbol, the residual carrier offset of the derotation) with z ~ c exp(j rho x) gt ref
    at the indices x: maximum likelihood on a grid (+-span) with a parabolic refinement. Returns (c, rho)."""
    a = gt * ref
    rho = np.linspace(-span, span, n)
    X = np.abs(np.exp(-1j * rho[:, None] * x[None, :]) @ (np.conj(a) * z))
    k = int(np.argmax(X))
    r = rho[k]
    if 0 < k < n - 1:
        d = X[k - 1] - 2 * X[k] + X[k + 1]
        r += 0.5 * (X[k - 1] - X[k + 1]) / d * (rho[1] - rho[0]) if d != 0 else 0.0
    c = np.sum(np.conj(a) * z * np.exp(-1j * r * x)) / np.sum(np.abs(a) ** 2)
    return c, float(r)


def pay_track(z, pil, ref, half, nv_train):
    """pay_track3 without the chosen half window: (gain, noise variance)."""
    return pay_track3(z, pil, ref, half, nv_train)[:2]


def oracle_track(z, gt, pil, ref):
    """Study hook (ORACLE): gain = c exp(j rho n) * true gain, c and rho fitted on the pilots (equalizer scale, residual carrier offset of
    the receiver's CFO estimate); noise variance from the pilot residuals (equalizer units)."""
    c, rho = fit_const_ramp(gt[pil], ref, z[pil], pil.astype(float))
    g = c * np.exp(1j * rho * np.arange(len(z))) * gt
    return g, float(np.mean(np.abs(z[pil] - g[pil] * ref) ** 2)), 0


def tracked_offset(z, d, pil, ref, half, track, refine=True, iters=4):
    """Gain tracking with a constant complex offset in the symbol domain (TX LO line: it is at the carrier, so after equalisation and gain
    division it is a constant d whatever the channel does): the equalizer output z = g (s - d) with the symbols s = z / g + d. d comes from
    the equalizer training (OFFSET_LS) or is 0 and is refined from the known symbols (pilots): d <- d - mean(z / g + d - ref) with the gain
    re-tracked on z + d g each time (the local gain fit absorbs a share 1 / window of the offset, hence the iterations). The iterations use
    the fixed window `half` (the adaptive window choice reacts to the offset: it takes short windows that absorb it); the final gain is
    track(z + d g), track(z) -> (g, ...). Returns (d, track(...))."""
    g = EQ.track(z, pil, ref, half)
    for _ in range(iters if d != 0 else 0):
        if OFFSET_POST and refine:
            d = d - np.mean((z / g + d)[pil] - ref)
        g = EQ.track(z + d * g, pil, ref, half)
    return d, track(z + d * g)


def header_stage(y, start_f, cfo):
    """Equalize preamble + header block: returns tracked header symbols, noise variances, SINR from the training."""
    s = int(start_f)
    lo, hi = s - PAD, s + S.HEADER_TOTAL * F.BASE_SPS + PAD
    if lo < 0 or hi > len(y):
        return None
    mf = S.matched_filter(S.derotate(y[lo:hi], cfo, lo))
    pos = PR.positions(start_f - lo, F.BASE_SPS, np.arange(S.HEADER_TOTAL))
    R = EQ.regressors(mf, pos, F.BASE_SPS // 2, NT_HDR)
    n0, half = F.PREAMBLE_LEN, half_window(F.BASE_SPS)
    one = np.ones(n0) if OFFSET_LS else None
    w, nv_train, taps = EQ.train_select(R[:n0], F.PREAMBLE, const=one)
    z, d = EQ.apply(R, w)
    z = z[n0:]
    if PILOT_PASS:  # second pass: the pilots (normalised by their tracked gain) join the training
        g = EQ.track_global(z, _HDR_PIL, _HDR_REF, -(F.PREAMBLE_LEN + 1) / 2, F.PREAMBLE_LEN)
        cs = None if one is None else np.ones(n0 + len(_HDR_PIL))
        w, _, taps = EQ.train_select(np.r_[R[:n0], R[n0 + _HDR_PIL] / g[_HDR_PIL, None]], np.r_[F.PREAMBLE, _HDR_REF], const=cs)
        z, d = EQ.apply(R, w)
        z = z[n0:]
    d, (g,) = tracked_offset(z, d, _HDR_PIL, _HDR_REF, half, lambda q: (header_gain(q, nv_train),), not OFFSET_LS)   # 14 pilots: the LS offset is not refined
    z = z + d * g
    zt = z / g
    nv = pilot_noise(zt, _HDR_PIL, _HDR_REF, 1e9, nv_train)
    if NV_RAW and len(_HDR_PIL) >= 6:   # noise in equalizer-output units (not weighted by 1 / |g|^2 of the pilots), see pay_track
        nv = float(np.mean(np.abs(z[_HDR_PIL] - g[_HDR_PIL] * _HDR_REF) ** 2) / (1 - 1 / len(_HDR_PIL)) ** 2)
    return {"z": zt, "nv": nv / np.abs(g) ** 2, "sinr_train_db": db(1 / nv_train), "taps": taps}


def _parab(a, b, d, centre, step):
    return float(centre + 0.5 * (a - d) / (a - 2 * b + d) * step) if a - 2 * b + d > 0 else float(centre)


def clock_grid_search(grid, cost, n_sym):
    """Sample-clock search of one burst (docs/cpp-handoff.md "Clock grid"): returns (eps ppm, cost evaluations). cost(eps) = leave-one-out
    error; n_sym = training + payload symbols. The pilot rule (fewer than SFO_MIN_PILOTS pilots: no search) is the caller's."""
    if grid == "rec":
        grid = "full" if n_sym >= SFO_REC_FULL_FROM else "refine7"
    if grid == "full":
        g = np.arange(-SFO_RANGE, SFO_RANGE + 1, SFO_STEP, dtype=float)
        c = np.array([cost(e) for e in g])
        i = int(np.argmin(c))
        return (_parab(c[i - 1], c[i], c[i + 1], g[i], SFO_STEP) if 0 < i < len(g) - 1 else float(g[i])), len(g)
    if grid == "proposal" and n_sym < SFO_PROP_SKIP:
        return 0.0, 0
    g = np.arange(-SFO_PROP_RANGE, SFO_PROP_RANGE + 1, SFO_PROP_STEP, dtype=float)
    c = np.array([cost(e) for e in g])
    i = int(np.argmin(c))
    if grid == "proposal":
        return (_parab(c[i - 1], c[i], c[i + 1], g[i], SFO_PROP_STEP) if 0 < i < len(g) - 1 else float(g[i])), len(g)
    if grid == "refine7":   # 5 points + 2-point refinement at the best +-SFO_STEP (the edge point too), parabola limited to the refined interval
        m = float(g[i])
        t = [cost(m - SFO_STEP), c[i], cost(m + SFO_STEP)]
        if t[0] - 2 * t[1] + t[2] > 0:
            return float(np.clip(_parab(t[0], t[1], t[2], m, SFO_STEP), m - SFO_STEP, m + SFO_STEP)), len(g) + 2
        return m + SFO_STEP * (int(np.argmin(t)) - 1), len(g) + 2
    raise ValueError(f"unknown clock grid {grid!r}")


def sample_clock(mf, p0, sp, pil, ref, half, n_sym=None):
    """Sample-clock offset of a burst in ppm (positive: receiver clock fast): the value for which one equalizer fits the
    training symbols and all pilots best (leave-one-out error, grid over +-SFO_RANGE ppm, parabolic refinement).
    A constant offset makes the symbol positions drift linearly over the burst; the equalizer can absorb a fixed delay
    only. Returns 0 for bursts too short to matter (fewer than SFO_MIN_PILOTS pilots)."""
    if len(pil) < SFO_MIN_PILOTS:
        return 0.0
    n0 = F.TRAIN_LEN
    rows = np.r_[np.arange(n0), n0 + pil]
    zz = np.zeros(n0 + int(pil[-1]) + 1, complex)
    one = np.ones(n0) if OFFSET_LS else None

    def cost(eps):
        R = EQ.regressors(mf, PR.positions(p0, sp * (1 + eps * 1e-6), rows), sp // 2, NT_PAY)
        w, _, _ = EQ.train_select(R[:n0], F.TRAINING, (1, 3), const=one)
        zz[pil] = EQ.apply(R[n0:], w)[0]
        g = EQ.track(zz, pil, ref, half)[pil]
        return EQ.press(np.r_[R[:n0], R[n0:] / g[:, None]], np.r_[F.TRAINING, ref], 3, None if one is None else np.ones(n0 + len(pil)))

    if n_sym is None:
        n_sym = n0 + int(pil[-1]) + 1
    return clock_grid_search(SFO_GRID, cost, n_sym)[0]


def payload_stage(y, rec, h, md):
    """Equalize the training + payload block of a burst with a valid header. None if the recording ends first."""
    sp = F.PAYLOAD_SPS[h.rate]
    lay = F.payload_layout(h.length, md)
    mask = F.pilot_mask(lay["n_data"])
    p0 = rec["start_f"] + S.HEADER_TOTAL * F.BASE_SPS            # first training symbol
    n = F.TRAIN_LEN + len(mask)
    lo, hi = int(p0) - PAD, int(p0 + n * sp * (1 + 1e-4)) + PAD
    if lo < 0 or hi > len(y):
        return None
    mf = S.matched_filter(S.derotate(y[lo:hi], rec["cfo_hz"], lo), sp)
    n0, half = F.TRAIN_LEN, half_window(sp)
    pil = np.flatnonzero(mask)
    ref = F.pilot_values(len(pil), md["bits_per_symbol"])
    search = SFO_TRACK and not (SFO_GRID == "proposal" and n < SFO_PROP_SKIP)
    eps = sample_clock(mf, p0 - lo, sp, pil, ref, SFO_HALF or half, n_sym=n) if search else 0.0
    R = EQ.regressors(mf, PR.positions(p0 - lo, sp * (1 + eps * 1e-6), np.arange(n)), sp // 2, NT_PAY)
    one = np.ones(n0) if OFFSET_LS else None
    w, nv_train, taps = EQ.train_select(R[:n0], F.TRAINING, (1, 3), const=one)
    z, d = EQ.apply(R, w)
    z = z[n0:]
    track = lambda z: pay_track3(z, pil, ref, half, nv_train)   # noqa: E731
    if ORACLE is not None:   # oracle: true gain series times one complex constant fitted on the pilots (equalizer scale), study only
        gt = ORACLE(p0 + sp * np.arange(n))[n0:]
        track = lambda z: oracle_track(z, gt, pil, ref)   # noqa: E731
    d, (g, nv, hw) = tracked_offset(z, d, pil, ref, half, track)
    if PILOT_PASS:  # second pass: all pilots (normalised by their tracked gain) join the training
        cs = None if one is None else np.ones(n0 + len(pil))
        dc = DC_FIT and one is None and ORACLE is None
        if dc:   # task 0092 A (b): the DC regressor (row i: exp(-j w pos_i), divided by the tracked gain like the pilot rows)
            pos, wdc = p0 - lo + sp * (1 + eps * 1e-6) * np.arange(n), 2 * np.pi * rec["cfo_hz"] / F.FS
            u = np.exp(-1j * wdc * pos)
            cs = np.r_[u[:n0], u[n0 + pil] / g[pil]]
        w, _, taps = EQ.train_select(np.r_[R[:n0], R[n0 + pil] / g[pil, None]], np.r_[F.TRAINING, ref], const=cs, const_tol=DC_FIT_TOL if dc else None)
        if dc:
            R, w = dc_clean_rows(R, w, pos, wdc, sp // 2)
        z, d = EQ.apply(R, w)
        z = z[n0:]
        g, nv, hw = track(z)
    if EQ_V3B and ORACLE is None and not OFFSET_LS:   # V3b: the retrained taps are the ridge prior (burst average); the output has unit gain
        z, nv, ms, _, _ = EQ.v3b(R, n0, F.TRAINING, pil, ref, w, nv_train, V3B_WINDOWS_MS, F.FS / sp, taps=taps, gain=EQ.v3b_ramp(z, pil, ref, n0, n))
        g, hw = np.ones(len(z)), int(round(ms * 1e-3 * F.FS / (sp * F.PILOT_SPACING)))
    elif ORACLE is None:
        d, (g, nv, hw) = tracked_offset(z, d, pil, ref, half, track)
        z = z + d * g
    zt = z / g
    if not NV_RAW:
        nv = pilot_noise(zt, pil, ref, half, nv_train)
    return {"z": zt, "nv": nv / np.abs(g) ** 2, "mask": mask, "layout": lay, "sinr_train_db": db(1 / nv_train),
            "sinr_pilot_db": db(np.mean(np.abs(g[pil]) ** 2) / np.mean(nv)) if NV_RAW else db(1 / nv), "taps": taps, "sfo_ppm": eps,
            "g": g, "z_raw": z, "nv0": nv, "p0": p0, "half": hw}


def dc_clean_rows(R, w, pos, wdc, step):
    """Task 0092 A (b): the retraining's DC weight d (w[p], 0 when the leave-one-out choice did not take the regressor) -> the DC in the matched-filter
    domain c = -d / beta, beta = sum_k w_k exp(-j wdc tau_k) (tau_k = (k - p // 2) step: the tap offsets; R w + d u = (R - c U) w with U[i, k] =
    exp(-j wdc (pos_i + tau_k))), subtracted from every regressor row. Returns (R cleaned, the p tap weights)."""
    p = R.shape[1]
    d = w[p] if len(w) > p else 0.0
    w = w[:p]
    if d == 0:
        return R, w
    tau = (np.arange(p) - p // 2) * step
    beta = np.sum(w * np.exp(-1j * wdc * tau))
    if beta == 0:
        return R, w
    c = -d / beta
    return R - c * np.exp(-1j * wdc * (pos[:, None] + tau[None, :])), w


def burst_samples(h):
    """Samples from the first preamble peak to the last payload (or header) symbol peak of a burst with header h."""
    n = S.HEADER_TOTAL * F.BASE_SPS
    if h.has_payload:
        n += (F.TRAIN_LEN + len(F.pilot_mask(F.payload_layout(h.length, fec.mode(h.mode))["n_data"]))) * F.PAYLOAD_SPS[h.rate]
    return n


def _sinr(z, s):
    """Signal to error power of the equalizer output z against the known symbols s after a gain fit (unbiased by scaling)."""
    g = np.vdot(s, z) / np.vdot(s, s)
    return db(np.abs(g) ** 2 * np.mean(np.abs(s) ** 2) / np.mean(np.abs(z - g * s) ** 2))


ERASE_NV = 1e6                 # noise variance given to erased symbols (task 0024): soft values about 0, the decoder treats them as erasures
ERASE_SPAN = 2                 # symbols on each side of an erased sample that are erased too (RRC main lobe)


def erased_symbols(erase, pos, sps):
    """Symbols whose sample position (float, in y) lies within ERASE_SPAN symbols of a True sample of the mask `erase`."""
    if erase is None:
        return None
    c = np.r_[0, np.cumsum(erase, dtype=np.int64)]
    lo = np.clip(np.floor(pos - ERASE_SPAN * sps).astype(np.int64), 0, len(erase))
    hi = np.clip(np.ceil(pos + ERASE_SPAN * sps).astype(np.int64) + 1, 0, len(erase))
    return c[hi] - c[lo] > 0


IC_THR, IC_DILATE, IC_RUN_MAX, IC_MAX_FRAC = 10.0, 1, 6, 0.05   # in-channel outlier detector (task 0025), see outlier_symbols


def outlier_symbols(z, nv, mask, ref, bps):
    """In-channel impulse detector (task 0025): data symbols to erase. Error power of every symbol against its hard decision
    (data, per-axis nearest level) or its known value (pilots), divided by the tracked noise variance; symbols above IC_THR
    (10 = 10 dB, a Gaussian symbol exceeds it with probability 4.5e-5) are flagged and widened by IC_DILATE symbols; runs longer
    than IC_RUN_MAX symbols are not impulses and are dropped; with more than IC_MAX_FRAC of the symbols flagged nothing is flagged.
    Returns a boolean array over the data symbols (z without the pilots). Limit: a hard decision bounds the error of a point inside
    the grid by half the decision distance, so for 16/64-QAM only points pushed outside the grid and the pilots can show."""
    lv, _ = fec._axis(bps // 2)
    zz = np.asarray(z)
    hard = lambda c: lv[np.argmin(np.abs(c[:, None] - lv[None, :]), axis=1)]   # noqa: E731
    dec = hard(zz.real) + 1j * hard(zz.imag)
    dec[mask] = ref
    e = np.abs(zz - dec) ** 2 / np.broadcast_to(nv, zz.shape)
    f = e > IC_THR
    if IC_DILATE:
        f = np.convolve(f.astype(int), np.ones(2 * IC_DILATE + 1, int), mode="same") > 0
    idx = np.flatnonzero(f)
    if len(idx):
        cut = np.flatnonzero(np.diff(idx) > 1) + 1
        for a, b in zip(np.r_[0, cut], np.r_[cut, len(idx)]):
            if b - a > IC_RUN_MAX:
                f[idx[a:b]] = False
    if f.mean() > IC_MAX_FRAC:
        f[:] = False
    return f[~mask]


def _finish(rec, bits, test_payload):
    h = rec["header"]
    md = fec.mode(h.mode)
    user, cw_ok = F.descramble(bits, h.seq)
    ok = all(cw_ok)
    rec["pay_ok"], rec["payload"], rec["cw_ok"], rec["cw_bitmap"] = ok, user, cw_ok, F.ack_bitmap(cw_ok)
    rec["n_bits"] = len(bits)
    if test_payload:
        ref = F.test_payload(h.seq, F.user_length(h.length))
        exp = bytes_to_bits(F.frame_payload(ref)) ^ F.scrambler_bits(h.seq, len(bits))
        rec["bit_errors"] = int(np.sum(exp != bits))
        rec["is_test"] = bool(ok and user == ref)
    if ok:  # SINR on all payload symbols: re-encode the decoded bits
        data = np.concatenate([fec.encode_block(b, md) for b in np.split(bits, np.cumsum([8 * s for s in rec["pay"]["layout"]["bytes"]])[:-1])])
        known = F.insert_pilots(data, md["bits_per_symbol"])
        rec["sinr_pay_db"] = _sinr(rec["pay"]["z"], known)


def _decode_jobs(jobs):
    decoded = {}
    for (mid, K), items in jobs.items():
        out = fec.decode_blocks(np.stack([it[2] for it in items]), np.stack([it[3] for it in items]), K, mid)
        for it, bits in zip(items, out):
            decoded[(it[0], it[1])] = bits
    return decoded


def _cw_jobs(jobs, k, md, ps, data, nv):
    i = 0
    for cw, (nb, ns) in enumerate(zip(ps["layout"]["bytes"], ps["layout"]["symbols"])):
        jobs.setdefault((md["id"], 8 * nb), []).append((k, cw, data[i:i + ns], nv[i:i + ns]))
        i += ns


def receive(y, test_payload=True, detect_kwargs=None, erase=None, inchannel=None):
    """Find and decode all bursts in y (see _receive). With DC_REMOVE (task 0092 A (a)) the receiver DC is removed first in the batch form of the streaming
    stage (rx_dc.remove_batch): a first pass on y minus the start-up estimate (rx_dc.startup_estimate) gives what the streaming chain knows when its frontier
    passes (every detect() edge: [edge - DC_GUARD, edge + DC_EDGE_HOLD); every burst with a header: [start - DC_GUARD, start + burst_samples + DC_GUARD), a failed
    header [start - DC_GUARD, start + DC_EDGE_HOLD)); the second pass decodes the stream with the gated estimate subtracted."""
    if not DC_REMOVE:
        return _receive(y, test_payload, detect_kwargs, erase, inchannel)
    from . import rx_dc as DC
    y = np.asarray(y)
    first = _receive((y - DC.startup_estimate(y)).astype(np.complex64), test_payload, detect_kwargs, erase, inchannel)
    ex = [(e - DC.DC_GUARD, e + DC.DC_EDGE_HOLD) for e in _LAST_EDGES]
    for rec in first:
        h = rec.get("header")
        end = rec["start"] + (burst_samples(h) if h is not None else DC.DC_EDGE_HOLD)
        ex.append((rec["start"] - DC.DC_GUARD, end + DC.DC_GUARD))
    yc, _ = DC.remove_batch(y, ex)
    return _receive(yc, test_payload, detect_kwargs, erase, inchannel)


_LAST_EDGES = []   # edges of the groups of the last _receive call (DC_REMOVE's first pass)


def _receive(y, test_payload=True, detect_kwargs=None, erase=None, inchannel=None):
    """Find and decode all bursts in y (complex baseband at 226.4 kS/s, signal near 0 Hz). Returns a list of dicts.
    erase (task 0024, prototype): optional boolean mask over y (impulse windows); the header and payload symbols near a True
    sample get the noise variance ERASE_NV (erasures for the Viterbi decoder). None: unchanged receiver.
    inchannel (task 0025, prototype): None (off), "always" (payload symbols flagged by outlier_symbols are erased before decoding)
    or "retry" (bursts whose payload fails are decoded a second time with the flagged symbols erased; a codeword is replaced only
    when its CRC passes in the second attempt). rec["ic_flagged"] counts the flagged symbols."""
    groups = S.detect(y, **(detect_kwargs or {}))
    _LAST_EDGES[:] = [int(g["edge"]) for g in groups]
    final = [None] * len(groups)           # (rec, header stage, header bits, Header) per group
    todo = [(g, 0) for g in range(len(groups))]
    for rnd in range(S.AMBIGUITY_CELLS):    # round 0: best cell of every candidate; later: alternatives of the failures
        todo = [(g, c) for g, c in todo if c < len(groups[g]["cells"])]
        stage = []
        for g, c in todo:
            cell = groups[g]["cells"][c]
            r = S.refine(y, cell["n0"], cell["cfo_hz"])
            hs = None if r is None else header_stage(y, r[1], r[2])
            if hs is not None:
                stage.append((g, {"start": r[0], "start_f": r[1], "cfo_hz": r[2], "rho": cell["rho"], "metric": groups[g]["edge"]}, hs))
        if stage:
            zd = np.stack([hs["z"][~_HDR_MASK] for _, _, hs in stage])
            nvd = np.stack([hs["nv"][~_HDR_MASK] for _, _, hs in stage])
            if erase is not None:
                for j, (_, rec, _) in enumerate(stage):
                    nvd[j] = np.broadcast_to(nvd[j], zd[j].shape).copy()
                    pos = rec["start_f"] + F.BASE_SPS * (F.PREAMBLE_LEN + np.flatnonzero(~_HDR_MASK))
                    nvd[j][erased_symbols(erase, pos, F.BASE_SPS)] = ERASE_NV
            hb = fec.decode_blocks(zd, nvd, 8 * F.HEADER_BYTES, F.HEADER_MODE)
            for (g, rec, hs), bits in zip(stage, hb):
                h = F.Header.unpack(bits_to_bytes(bits))
                if final[g] is None or (h.crc_ok and not final[g][3].crc_ok):
                    final[g] = (rec, hs, bits, h)
        todo = [(g, rnd + 1) for g in range(len(groups)) if final[g] is None or not (final[g][3].crc_ok and final[g][3].version == F.VERSION)]
        if not todo:
            break
    entries = [f for f in final if f is not None]
    bursts, busy = [], -1
    for rec, hs, bits, h in entries:
        if rec["start"] < busy:
            continue
        ok = h.crc_ok and h.version == F.VERSION
        rec |= {"t_s": rec["start_f"] / F.FS, "hdr_ok": ok, "header": h if ok else None, "status": "ok" if ok else "header",
                "sinr_hdr_train_db": hs["sinr_train_db"], "sinr_hdr_db": float("nan"), "pay_ok": None, "bit_errors": None,
                "n_bits": None, "sinr_pay_train_db": float("nan"), "sinr_pay_pilot_db": float("nan"),
                "sinr_pay_db": float("nan")}
        if ok:
            known = F.insert_pilots(fec.encode_block(bits, F.HEADER_MODE), 2)
            rec["sinr_hdr_db"] = _sinr(hs["z"], known)
            busy = rec["start"] + burst_samples(h)
        bursts.append(rec)
    # payloads
    jobs = {}
    for k, rec in enumerate(bursts):
        h = rec["header"]
        if h is None or not h.has_payload:
            continue
        md = fec.mode(h.mode)
        ps = payload_stage(y, rec, h, md)
        if ps is None:
            rec["status"], rec["pay_ok"] = "truncated", None
            continue
        rec["pay"] = ps
        rec["sinr_pay_train_db"], rec["sinr_pay_pilot_db"] = ps["sinr_train_db"], ps["sinr_pilot_db"]
        data, nv = ps["z"][~ps["mask"]], ps["nv"][~ps["mask"]]
        if erase is not None:
            sp = F.PAYLOAD_SPS[h.rate]
            pos = ps["p0"] + sp * (1 + ps["sfo_ppm"] * 1e-6) * (F.TRAIN_LEN + np.flatnonzero(~ps["mask"]))
            nv = np.broadcast_to(nv, data.shape).copy()
            nv[erased_symbols(erase, pos, sp)] = ERASE_NV
            rec["erased_symbols"] = int(np.sum(nv == ERASE_NV))
        if inchannel is not None:
            pil = ps["mask"]
            fl = outlier_symbols(ps["z"], ps["nv"], pil, F.pilot_values(int(pil.sum()), md["bits_per_symbol"]), md["bits_per_symbol"])
            rec["ic_flagged"] = int(fl.sum())
            nv_ic = np.broadcast_to(nv, data.shape).copy()
            nv_ic[fl] = ERASE_NV
            if inchannel == "always":
                nv = nv_ic
            else:
                rec["_ic"] = (data, nv_ic)
        _cw_jobs(jobs, k, md, ps, data, nv)
    decoded = _decode_jobs(jobs)
    bits_of = {}
    for k, rec in enumerate(bursts):
        if "pay" not in rec:
            continue
        bits_of[k] = [decoded[(k, c)] for c in range(len(rec["pay"]["layout"]["bytes"]))]
        _finish(rec, np.concatenate(bits_of[k]), test_payload)
    if inchannel == "retry":
        jobs2 = {}
        for k, rec in enumerate(bursts):
            ic = rec.pop("_ic", None)
            if ic is not None and not rec["pay_ok"] and rec["ic_flagged"]:
                _cw_jobs(jobs2, k, fec.mode(rec["header"].mode), rec["pay"], *ic)
        decoded2 = _decode_jobs(jobs2)
        for k in sorted({kk for kk, _ in decoded2}):
            rec = bursts[k]
            n_cw = len(bits_of[k])
            _, cw2 = F.descramble(np.concatenate([decoded2[(k, c)] for c in range(n_cw)]), rec["header"].seq)
            new = [decoded2[(k, c)] if cw2[c] and not rec["cw_ok"][c] else bits_of[k][c] for c in range(n_cw)]
            rec["ic_retry"] = True
            _finish(rec, np.concatenate(new), test_payload)
    return bursts


COLUMNS = ["t_s", "start", "cfo_hz", "rho", "hdr_ok", "status", "type", "version", "source", "dest", "seq", "mode_name", "rate",
           "length", "ack", "sinr_report_db", "src_ssid", "sinr_hdr_train_db", "sinr_hdr_db", "sinr_pay_train_db",
           "sinr_pay_pilot_db", "sinr_pay_db", "pay_ok", "cw_bitmap", "bit_errors", "n_bits", "is_test", "clip_frac"]


ACK_REFUSED = Counter()     # cause -> number of bursts for which ack_for_burst refused an ACK (air data; the names are the C++ AckStatus causes, lower case)


def ack_refusal(rec):
    """Why no ACK can be built for a burst record of receive(), or None. Air data reaches every one of these, none may raise (the C++ rule of
    cpp/src/exchange/ack_decision.cpp `decide_ack`, rule 2, same causes and same order): no_header (none or failed), ssid_invalid (byte 19 above 41,
    task 0093 A.2), source_not_ascii (a source byte above 0x7F: the ACK's destination, the hash of the full source call, cannot be formed),
    payload_invalid (task 0095 B, C++ NO_PAYLOAD_INVALID: the burst is not header-only, i.e. its payload mode id is not 15, but the header names no
    payload either: mode id 11 .. 14, or a length of 4 = CRC_BYTES or less; mode id 15 is header-only whatever its length, as in the C++),
    payload_over_capacity (the length needs more than 16 codewords: the ACK bitmap has 16 bits)."""
    h = rec["header"]
    if h is None:
        return "no_header"
    if not h.address_ok:
        return "ssid_invalid"
    if any(ord(c) > 0x7F for c in h.source):
        return "source_not_ascii"
    if h.mode != F.NO_PAYLOAD and not h.has_payload:
        return "payload_invalid"
    if h.has_payload and len(F.codeword_sizes(h.length)) > F.MAX_CODEWORDS:
        return "payload_over_capacity"
    return None


def ack_for_burst(rec, source=F.CALLSIGN):
    """Header of the ACK frame (sounder.frame_v1.ack_for) for a burst record of receive(): per-codeword CRC results as
    bitmap, SINR report = payload SINR of the burst (re-encoded payload, else the pilot SINR), the header SINR for a
    burst without payload. `source`: the local call that was addressed (full call, task 0093: its base in the source field, its SSID in byte 19).
    None (no ACK, counted in ACK_REFUSED by cause) if `ack_refusal` names a cause; never raises on air data (task 0094 F.1)."""
    cause = ack_refusal(rec)
    if cause is not None:
        ACK_REFUSED[cause] += 1
        return None
    h = rec["header"]
    if h.has_payload:
        if "cw_ok" not in rec:   # payload not decoded (truncated recording): nothing acknowledged
            return F.ack_for(h, [False] * len(F.codeword_sizes(h.length)), source, None)
        sinr = next((rec[k] for k in ("sinr_pay_db", "sinr_pay_pilot_db") if np.isfinite(rec[k])), None)
        return F.ack_for(h, rec["cw_ok"], source, sinr)
    return F.ack_for(h, [], source, rec["sinr_hdr_db"] if np.isfinite(rec["sinr_hdr_db"]) else None)


def row(rec):
    h = rec["header"]
    d = {k: rec.get(k, "") for k in COLUMNS}
    if h is not None:
        d |= {"type": h.type, "version": h.version, "source": h.source, "dest": h.dest, "seq": h.seq,
              "mode_name": fec.MODES[h.mode]["name"] if h.has_payload else "", "rate": F.RATE_LABELS[h.rate] if h.has_payload else "",
              "length": h.length, "ack": h.ack, "sinr_report_db": "" if h.sinr_db is None else h.sinr_db, "src_ssid": h.src_ssid}
    return d


def summarize(bursts):
    med = lambda k: float(np.median(v)) if (v := [b[k] for b in bursts if np.isfinite(b[k])]) else float("nan")  # noqa: E731
    ok = [b for b in bursts if b["hdr_ok"]]
    pay = [b for b in ok if b["pay_ok"] is not None]
    seqs = sorted({b["header"].seq for b in ok})
    return {"bursts_found": len(bursts), "header_ok": len(ok),
            "header_decode_rate": len(ok) / len(bursts) if bursts else None, "payload_bursts": len(pay),
            "payload_ok": sum(b["pay_ok"] for b in pay),
            "codewords": sum(len(b["cw_ok"]) for b in pay if "cw_ok" in b),
            "codewords_ok": sum(sum(b["cw_ok"]) for b in pay if "cw_ok" in b),
            "per": 1 - sum(b["pay_ok"] for b in pay) / len(pay) if pay else None,
            "median_sinr_hdr_db": med("sinr_hdr_db"), "median_sinr_hdr_train_db": med("sinr_hdr_train_db"),
            "median_sinr_pay_db": med("sinr_pay_db"), "median_sinr_pay_pilot_db": med("sinr_pay_pilot_db"),
            "median_cfo_hz": med("cfo_hz"), "seq_first": seqs[0] if seqs else None, "seq_last": seqs[-1] if seqs else None,
            "seq_missing_in_range": (seqs[-1] - seqs[0] + 1 - len(seqs)) if seqs and seqs[-1] - seqs[0] < 1 << 15 else None,
            "bit_errors": sum(b["bit_errors"] for b in pay if b["bit_errors"] is not None),
            "sources": sorted({b["header"].source for b in ok})}


def load(path, offset=None):
    """Recording -> (baseband at 226.4 kS/s, parameters dict)."""
    meta = Path(path).with_suffix(".sigmf-meta")
    g = json.loads(meta.read_text())["global"] if meta.exists() else {}
    fs = g.get("core:sample_rate", F.FS)
    if offset is None:
        offset = g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0))
    if g.get("core:datatype", "cf32_le") == "cf32_le":
        x = np.fromfile(path, np.complex64)
    else:
        raw = np.fromfile(path, np.uint8).astype(np.float32) - 127.5
        x = (raw[0::2] + 1j * raw[1::2]) / 127.5
    y, _ = sync.to_baseband(x, fs, offset, F.PAYLOAD_RATES[0], 8)
    return y, {"sample_rate_in": fs, "offset_hz": offset, "frame_v1": g.get("sounder:frame_v1")}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path, nargs="?", help="recording (.cf32/.cu8 with .sigmf-meta); omit with --device")
    p.add_argument("--offset", type=float, help="signal offset from the recording centre, Hz (default: metadata)")
    p.add_argument("--out", type=Path)
    p.add_argument("--no-test-payload", action="store_true", help="do not compare payloads with test_payload(seq)")
    p.add_argument("--clock-grid", choices=list(CLOCK_GRIDS), default=None,
                   help="sample-clock grid (default full; rec = 5 points + refinement, docs/cpp-handoff.md 'Clock grid'); environment MODEM_CLOCK_GRID")
    g = p.add_argument_group("record first, then decode (analysis.record, receive only)")
    g.add_argument("--device", choices=["hackrf", "rtlsdr"], help="record with this receiver instead of reading a file")
    g.add_argument("--freq", type=float, default=144.88e6, help="channel centre, Hz")
    g.add_argument("--duration", type=float, default=30.0)
    g.add_argument("--gain-elements", help="e.g. LNA=16,VGA=20 (HackRF); default: the recorder's --gain")
    g.add_argument("--ppm", type=float, default=None, help="recorder frequency correction (default: recorder default per device, 30 for the RTL-SDR, 0 for the HackRF)")
    a = p.parse_args(argv)
    global SFO_GRID
    if a.clock_grid:
        SFO_GRID = a.clock_grid
    if a.device:
        from . import record
        argv_rec = ["--device", a.device, "--freq", str(a.freq), "--duration", str(a.duration)]
        if a.ppm is not None:
            argv_rec += ["--ppm", str(a.ppm)]
        if a.gain_elements:
            argv_rec += ["--gain-elements", a.gain_elements]
        a.file = record.main(argv_rec).with_suffix(".cf32")
    elif a.file is None:
        p.error("give a recording or --device")
    y, par = load(a.file, a.offset)
    bursts = receive(y, test_payload=not a.no_test_payload)
    out = a.out or REPO / "analysis" / "results" / a.file.stem
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "bursts.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, COLUMNS)
        w.writeheader()
        w.writerows(row(b) for b in bursts)
    summary = summarize(bursts) | {"recording": a.file.name, "clock_grid": SFO_GRID} | par
    (out / "summary.json").write_text(json.dumps(summary, indent=1, default=float))
    keys = ("bursts_found", "header_ok", "header_decode_rate", "payload_bursts", "payload_ok", "per", "median_sinr_hdr_db",
            "median_sinr_pay_db", "median_cfo_hz", "bit_errors")
    print(json.dumps({k: summary[k] for k in keys}, indent=1))
    print("results in", out)
    return summary


if __name__ == "__main__":
    main()

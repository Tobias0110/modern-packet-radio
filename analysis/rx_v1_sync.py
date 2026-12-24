# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Frame v1 synchronisation at the base rate (7.075 ksym/s, 32 samples/symbol at 226.4 kS/s), carrier offset up to about +-12 kHz.

detect   power edges (energy_steps) mark possible bursts; around each the coherent time-frequency search over the 64
         preamble symbols (coherent_search) runs for CFO hypotheses 0, +-3, +-6, +-9, +-12 kHz (matched filter after
         derotation; the preamble is only about 8.5 kHz wide, so the hypotheses are 3 kHz apart: at most 1.5 kHz of
         residual offset), resolution 6.9 Hz. The differential preamble correlation of frame v0 (sync.detect) is not used: its noise
         floor (peaks up to 0.5) is too high for Es/N0 of a few dB, and at high SNR it saturates for wrong CFO hypotheses.
refine   per candidate: coherent preamble timing with parabolic interpolation (fraction of a sample) and fine CFO from
         the preamble halves and the header pilots.
Sample convention: a symbol that peaks at raw index n peaks at matched-filter index n.
"""
import numpy as np
import scipy.fft
from scipy.signal import fftconvolve, find_peaks, resample_poly

from modem import precision as PR

from sounder import frame_v1 as F
from sounder.frame_v1 import BASE_RATE, BASE_SPS, FS, PREAMBLE, PREAMBLE_LEN

AMBIGUITY_CELLS = 3
METHOD = "v2"      # burst search: "v2" (alias "fast"; analysis.rx_v1_search, default since ADR 0025 addendum 2026-10-30) or "v1" (the earlier search)
RRC_DELAY = 16 * BASE_SPS // 2  # first preamble peak after the burst start
HYPOTHESES = (0.0, 3e3, -3e3, 6e3, -6e3, 9e3, -9e3, 12e3, -12e3)  # 3 kHz grid, covers about +-13.5 kHz
HEADER_TOTAL = PREAMBLE_LEN + len(F.pilot_mask(F.HEADER_SYMBOLS))  # preamble + header block symbols (260)
_HDR_PIL = PREAMBLE_LEN + np.flatnonzero(F.pilot_mask(F.HEADER_SYMBOLS))
_HDR_PIL_REF = F.pilot_values(len(_HDR_PIL), 2)


def matched_filter(y, sps=BASE_SPS):
    if PR.on("mf"):   # float32 study (modem.precision)
        return PR.out(fftconvolve(PR.c(y, "mf"), F._rrc(sps).astype(np.float32), "same"), "mf")
    return fftconvolve(y, F._rrc(sps), "same")


def derotate(y, cfo, n0=0, fs=FS):
    if PR.CFO != "float64":   # float32 study (modem.precision)
        return y * PR.rotator(len(y), cfo, n0, fs)
    return y * np.exp(-2j * np.pi * cfo * (np.arange(len(y)) + n0) / fs)


def energy_steps(y, win_ms=8.0, ratio=1.15):
    """Rising power edges: sample indices where the mean power of the next win_ms (in a +-28 kHz band, after decimation
    by 4) exceeds that of the previous win_ms by `ratio`. Constant mean power inside a burst (frame v1 equal-power
    segments) means no edges but the first one. Noise alone gives a ratio with about 7 % spread for 8 ms."""
    z = resample_poly(PR.c(y, "edges"), 1, 4)
    P = np.abs(z) ** 2
    W = int(win_ms * 1e-3 * FS / 4)
    if len(P) < 3 * W:
        return []
    cs = np.concatenate([np.zeros(1, np.float32), np.cumsum(P, dtype=np.float32)]) if PR.on("edges") else np.r_[0.0, np.cumsum(P)]
    t = np.arange(W, len(P) - W)
    after, before = (cs[t + W] - cs[t]) / W, (cs[t] - cs[t - W]) / W
    r = PR.out(after / np.maximum(before, 1e-12 * max(after.max(), 1e-30)), "edges")
    pk, _ = find_peaks(r, height=ratio, distance=W)
    return [int(4 * t[i]) for i in pk]


def coherent_search(y, center, f_h, search=60, step=BASE_SPS // 4, nfft=256):
    """Coherent timing / frequency search for the preamble around `center` (sample index) with the CFO hypothesis f_h:
    coarse over +-search symbols (60 symbols = 8.5 ms: the power edge of a narrow burst at a few dB Es/N0 is located worse than at 14.15 k, 30 symbols lost 10 % of the headers at 2 dB) in `step` samples (a quarter
    symbol) and nfft frequency bins (+-Rs/2), then every strong cell on a fine
    grid (all samples +-step, 1024 bins). Returns [(preamble start index, cfo, rho), ...] best first: at most
    AMBIGUITY_CELLS cells of at least 0.6 of the best rho at different timing (rho = coherent energy fraction in
    [0, 1]); None near the recording ends. The Frank code is ambiguous along a time-frequency ridge (+-1 symbol and
    +-Rs/64 = 110 Hz give almost the same rho), so noise can put the maximum on a neighbour of the true cell: the
    receiver tries the alternatives."""
    sps, k = BASE_SPS, np.arange(PREAMBLE_LEN) * BASE_SPS
    n = center + np.arange(-search * sps, search * sps + 1, step)
    lo, hi = n[0] - RRC_DELAY - 8, n[-1] + k[-1] + RRC_DELAY + 8
    if lo < 0 or hi > len(y):
        return None
    mf = PR.c(matched_filter(derotate(y[lo:hi], f_h, lo)), "sync")
    pre = PR.c(np.conj(PREAMBLE), "sync")
    fft = scipy.fft.fft if PR.on("sync") else np.fft.fft   # NumPy < 2 computes np.fft in double

    def rho_of(nn, nf):
        M = mf[(nn - lo)[:, None] + k[None, :]]
        Z = np.abs(fft(M * pre[None, :], nf, axis=1)) ** 2
        return PR.out(Z / (PREAMBLE_LEN * np.maximum(np.sum(np.abs(M) ** 2, 1), 1e-30)[:, None]), "sync")

    work = rho_of(n, nfft)
    peak = work.max(1)
    cells = []
    for _ in range(AMBIGUITY_CELLS):
        i = int(np.argmax(peak))
        if peak[i] <= 0 or (cells and peak[i] < 0.6 * cells[0][2]):
            break
        nn = n[i] + np.arange(-step, step + 1)
        r = rho_of(nn, 1024)
        i2, b = np.unravel_index(np.argmax(r), r.shape)
        cells.append((int(nn[i2]), float(f_h + np.fft.fftfreq(1024, 1 / BASE_RATE)[b]), float(r[i2, b])))
        peak[max(0, i - 3):i + 4] = 0  # the next cell must be a different timing (the ambiguity is +-1 symbol = 4 steps)
    cells.sort(key=lambda c: -c[2])
    return cells


def detect(y, hypotheses=HYPOTHESES, ratio=1.15, win_ms=8.0, coh_threshold=0.3, search=60, accept=0.85, method=None):
    """Burst candidates: list of dicts (cells: [{n0: index of preamble symbol 0, cfo_hz, rho}, ...] best first, edge),
    sorted in time.

    Power edges (energy_steps) mark possible bursts; around each the coherent preamble search runs for the CFO
    hypotheses in order, stopping at the first cell with rho >= accept. The candidate keeps the cells of the
    hypothesis with the highest rho and is dropped below coh_threshold (about 1/64 for noise alone; the maximum over
    the search cells stays below 0.2). Candidates that resolve to the same preamble are merged.
    method: None = METHOD; "v2" / "fast" = search v2 (analysis.rx_v1_search.detect, same output; hypotheses and accept do not apply);
    "v1" = the search below."""
    if (method or METHOD) in ("v2", "fast"):
        from analysis import rx_v1_search
        return rx_v1_search.detect(y, ratio=ratio, win_ms=win_ms, coh_threshold=coh_threshold, search=search)
    out = []
    for edge in energy_steps(y, win_ms, ratio):
        best = None
        for f in hypotheses:
            r = coherent_search(y, edge + RRC_DELAY, f, search)
            if r and (best is None or r[0][2] > best[0][2]):
                best = r
            if best and best[0][2] >= accept:
                break
        if best and best[0][2] >= coh_threshold:
            if out and abs(out[-1]["cells"][0]["n0"] - best[0][0]) < 64 * BASE_SPS:
                if out[-1]["cells"][0]["rho"] >= best[0][2]:
                    continue
                out.pop()
            out.append({"cells": [{"n0": c[0], "cfo_hz": c[1], "rho": c[2]} for c in best], "edge": edge})
    return out


def refine(y, n0, cfo, search=3):
    """Fine timing and CFO of a candidate. Returns (start index, fractional start, cfo) or None near the edges."""
    sps = BASE_SPS
    lo, hi = n0 - (search + 10) * sps, n0 + (HEADER_TOTAL + search + 10) * sps
    if lo < 0 or hi > len(y):
        return None
    mf = PR.c(matched_filter(derotate(y[lo:hi], cfo, lo)), "sync")
    pre, hdr_ref = PR.c(PREAMBLE, "sync"), PR.c(_HDR_PIL_REF, "sync")
    offs = np.arange(-search * sps, search * sps + 1)
    M = mf[(n0 - lo + offs)[:, None] + np.arange(PREAMBLE_LEN)[None, :] * sps]
    c = np.abs(M @ np.conj(pre))
    i = int(np.argmax(c))
    frac = 0.0
    if 0 < i < len(c) - 1:
        a, b, e = c[i - 1], c[i], c[i + 1]
        frac = float(np.clip(0.5 * (a - e) / (a - 2 * b + e), -1, 1)) if (a - 2 * b + e) != 0 else 0.0
    start = n0 + int(offs[i])
    z = mf[start - lo + sps * np.arange(HEADER_TOTAL)]
    h = PREAMBLE_LEN // 2
    q = np.r_[np.vdot(pre[:h], z[:h]), np.vdot(pre[h:], z[h:PREAMBLE_LEN]), z[_HDR_PIL] * np.conj(hdr_ref)]
    ph = np.unwrap(np.angle(PR.c(q, "sync")))
    pos = PR.r(np.r_[(h - 1) / 2, h + (h - 1) / 2, _HDR_PIL], "sync")
    w = PR.r(np.r_[np.sqrt(h) * np.ones(2), np.ones(len(_HDR_PIL))], "sync")
    slope = np.polyfit(pos, ph, 1, w=w)[0]
    corr = float(np.clip(slope * BASE_RATE / (2 * np.pi), -150, 150))
    return start, start + frac, cfo + corr

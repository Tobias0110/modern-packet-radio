# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Burst search v2 of the frame v1 receiver (task 0036, proposed; analysis.rx_v1_sync.detect(search="fast")). Default unchanged.

Same job and output as rx_v1_sync.detect (candidates with up to AMBIGUITY_CELLS cells: preamble start n0 at 226.4 kS/s, cfo_hz, rho),
formulated for a continuous stream and about 10x cheaper on noise:
1. one shared decimation by 4 (the FIR of resample_poly(., 1, 4), 81 taps; 56.6 kS/s, 8 samples per base symbol, flat to +-24 kHz,
   enough for the preamble (+-4.25 kHz) at a CFO up to +-13.5 kHz); the power edges and every search read this stream.
2. power edges as rx_v1_sync.energy_steps but with window sums (exact sum over W samples, no cumulative sum over the input) and the
   same peak selection (find_peaks with distance W; task 0039 replaced a stricter local-maximum rule that dropped edges).
3. per edge: CFO hypothesis ranking by band power. Periodograms of the decimated stream over RANK_AFTER samples (36 ms) after and
   RANK_BEFORE (18 ms) before the edge, weighted with |RRC|^2 at each of the 9 hypotheses; score = after / before (power per sample).
   The window after the edge must be long: the Frank preamble is a stepped-frequency sequence (row a is a tone at a Rs / 8), so a
   9 ms window that sees only part of it has a skewed spectrum and ranked the wrong band first in 18 % of the bursts near threshold;
   36 ms covers the header, whose spectrum is flat. Only the TOP_K best hypotheses get the coherent search
   (a new burst raises the power in its own band; stationary interferers raise both windows), plus the band with the most power
   after the edge if it is not among them (a burst that follows another one at the same CFO within the before window, e.g. 21 ms
   apart on the HackRF recordings of 2026-10-24, gives its band a ratio near 1).
   Options (task 0039 item 2, defaults unchanged): rank_after / rank_before (window lengths in decimated samples) and progressive
   = (early_after, accept_rho): rank first with early_after samples, search those hypotheses, accept when the best coarse rho reaches
   accept_rho, otherwise rank again with rank_after and search the hypotheses not searched yet; the larger coarse peak wins.
4. coherent search per kept hypothesis on the decimated stream: derotation by a block rotator (phase anchored in double at int64
   stream positions every ROT_BLOCK samples), matched filter (RRC at 8 sps, 129 taps) evaluated only on the quarter-symbol grid
   (polyphase, step 2), +-SEARCH symbols in quarter symbols, NFFT bins over +-Rs/2. The hypothesis with the largest coarse peak wins.
5. fine stage for the cells (up to AMBIGUITY_CELLS, >= 0.6 of the best, different timing) of the hypothesis with the largest coarse peak
   and of every hypothesis within FINE_RATIO of it (the best fine rho wins, as in v1; task 0039): matched filter at the
   decimated samples -1, 0, +1 around the coarse cell, 1024 bins; n0 = 4 x the best decimated sample (1/8 symbol; refine() then
   finds the timing at 226.4 kS/s within +-3 symbols, as today).
Absolute sample positions are int64 stream indices; the whole-array functions here are what a block-wise implementation computes
(Decimator shows the block form). OPS counts the work (FFT points, matched-filter MACs) for analysis.rx_opcount.
"""
import numpy as np
import scipy.fft
from scipy.signal import firwin, find_peaks, upfirdn

from sounder import frame_v1 as F
from sounder.frame_v1 import BASE_RATE, BASE_SPS, FS, PREAMBLE, PREAMBLE_LEN

D = 4                                   # decimation of the search stream
FSD = FS / D                            # 56.6 kS/s
SPSD = BASE_SPS // D                    # 8 samples per base symbol
HYPOTHESES = (0.0, 3e3, -3e3, 6e3, -6e3, 9e3, -9e3, 12e3, -12e3)
TOP_K = 2
NFFT = 128
NPSD = 2048                             # FFT of the ranking periodograms
RANK_AFTER, RANK_BEFORE = 2048, 1024    # decimated samples after / before the edge (36 / 18 ms)
SEARCH = 60
ROT_BLOCK = 1024
AMBIGUITY_CELLS = 3
FINE_RATIO = 0.85                       # hypotheses whose coarse peak is >= FINE_RATIO x the best also get the fine stage
RRC_DELAY = 16 * BASE_SPS // 2
OPS = {}


def _count(key, v):
    OPS[key] = OPS.get(key, 0) + v


def decimator_taps():
    """The FIR of scipy.signal.resample_poly(x, 1, 4) (Kaiser 5.0, half length 40): 81 taps, delay 40 input samples."""
    h = firwin(2 * 10 * D + 1, 1.0 / D, window=("kaiser", 5.0))
    return h


_H_DEC = decimator_taps()
_H_MF = F._rrc(SPSD)                    # 129 taps, centred at 64
_L_MF = len(_H_MF) // 2


def decimate(y):
    """z[m] = sum_k h[k] y[4m + 40 - k] (zeros outside y): the decimated stream, sample m at input index 4m."""
    _count("decim_macs", 2 * len(_H_DEC) * ((len(y) + D - 1) // D))
    return upfirdn(_H_DEC, y, 1, D)[10:10 + (len(y) + D - 1) // D]


class Decimator:
    """Block form of decimate(): feed consecutive input blocks (any lengths), get the decimated samples that are complete.
    Output sample m (input index 4m) is emitted once input 4m + 40 has arrived."""

    def __init__(self):
        self.buf = np.zeros(2 * 10 * D, complex)     # last 80 input samples (zeros before the stream)
        self.n_in = 0                                # input samples consumed
        self.m_out = 0                               # next output index

    def process(self, x):
        x = np.asarray(x, complex)
        buf = np.r_[self.buf, x]                     # buf[j] is input index n_in - 80 + j
        self.n_in += len(x)
        last = (self.n_in - 1 - 40) // D             # last m with 4m + 40 <= n_in - 1
        out = []
        base = self.n_in - len(buf)
        for m in range(self.m_out, last + 1):
            i = 4 * m + 40 - base                    # buf index of input 4m + 40
            out.append(np.dot(_H_DEC, buf[i - np.arange(len(_H_DEC))]))
        self.m_out = max(self.m_out, last + 1)
        self.buf = buf[-2 * 10 * D:]
        return np.array(out, complex)


def rotator(n, f, m0, fs=FSD, block=ROT_BLOCK):
    """exp(-2j pi f (m0 + k) / fs), k < n: phase anchored at the int64 position of every block start (exactly, (f m) mod fs in
    integers, for integer f and fs as the hypotheses), recursive rotation inside the block."""
    w = -2 * np.pi * f / fs
    starts = np.int64(m0) + np.arange(0, n, block, dtype=np.int64)
    if float(f).is_integer() and float(fs).is_integer():
        anchor = np.exp(-2j * np.pi * ((np.int64(f) * starts) % np.int64(fs)).astype(np.float64) / fs)
    else:
        anchor = np.exp(1j * np.mod(w * starts.astype(np.float64), 2 * np.pi))
    steps = np.full(block, np.exp(1j * w))
    steps[0] = 1
    return (anchor[:, None] * np.cumprod(steps)[None, :]).ravel()[:n]


def window_edges(z, win_ms=8.0, ratio=1.15):
    """Rising power edges (input sample indices 4t): r[t] = sum P[t, t+W) / sum P[t-W, t) >= ratio, P = |z|^2 of the decimated
    stream, W = win_ms; peaks selected as in rx_v1_sync.energy_steps (scipy find_peaks with distance W: local maxima of r, a
    higher peak removes the lower ones within W - 1 samples, a removed peak removes nothing). Task 0039: the earlier rule (r[t]
    the largest r within +-(W-1)) also compared against the falling flank of a stronger edge less than W away and dropped 25 of
    the edges v1 keeps in the field-day recordings (14 header losses on the HackRF run 201823Z). Streaming form: the decision
    for a peak depends only on peaks within W of it and, through removed peaks, on chains of falling peak heights; a block
    implementation with an overlap of a few W gives the same edges (docs/cpp-handoff.md)."""
    P = np.abs(z) ** 2
    W = int(win_ms * 1e-3 * FSD)
    if len(P) < 3 * W:
        return []
    s = np.convolve(P, np.ones(W), "valid")      # s[i] = sum P[i, i+W): exact window sums
    t = np.arange(W, len(P) - W)
    after, before = s[t], s[t - W]
    r = after / np.maximum(before, 1e-12 * max(after.max(), 1e-30))
    pk, _ = find_peaks(r, height=ratio, distance=W)
    return [int(D * t[i]) for i in pk]


def _band_weights():
    f = np.fft.fftfreq(NPSD, 1 / FSD)
    w = []
    for h in HYPOTHESES:
        g = np.abs(np.fft.fft(_H_MF * np.exp(2j * np.pi * h * (np.arange(len(_H_MF)) - _L_MF) / FSD), NPSD)) ** 2
        w.append(g / g.sum())
    return np.array(w), f


_W_BAND, _ = _band_weights()


def rank_hypotheses(z, z0, e, after=None, before=None):
    """(hypothesis indices best first, scores, index of the band with the most power after the edge) by the band-power rise at
    decimated index e: after [e, e + after) (default RANK_AFTER; shortened to what exists, at least after / 4) against before
    [e - before, e) (default RANK_BEFORE; shortened at the stream start, at least before / 4); None near the ends."""
    after = RANK_AFTER if after is None else after
    before = RANK_BEFORE if before is None else before
    a, b = max(e - before - z0, 0), min(e + after - z0, len(z))
    if (e - z0) - a < before // 4 or b - (e - z0) < after // 4:
        return None
    A = np.abs(scipy.fft.fft(z[e - z0:b], NPSD)) ** 2 / (b - (e - z0))
    B = np.abs(scipy.fft.fft(z[a:e - z0], NPSD)) ** 2 / ((e - z0) - a)
    _count("fft_points", 2 * NPSD)
    pa = _W_BAND @ A
    score = pa / np.maximum(_W_BAND @ B, 1e-30)
    order = list(np.argsort(-score, kind="stable"))
    return order, score, int(np.argmax(pa))


def mf_grid(z, z0, f_h, start, count, step=2):
    """Matched filter (after derotation by f_h) at decimated indices start + step*j, j < count; None near the ends."""
    lo, hi = start - _L_MF, start + step * (count - 1) + _L_MF + 1
    if lo < z0 or hi > z0 + len(z):
        return None
    seg = z[lo - z0:hi - z0] * rotator(hi - lo, f_h, lo)
    _count("mf_macs", 2 * len(_H_MF) * count)
    _count("rot_samples", hi - lo)
    return upfirdn(_H_MF, seg, 1, step)[_L_MF:_L_MF + count] if step == 2 else upfirdn(_H_MF, seg, 1, step)[2 * _L_MF // step:2 * _L_MF // step + count]


def mf_at(z, z0, f_h, idx):
    """Matched filter after derotation by f_h at arbitrary decimated indices idx (array)."""
    idx = np.asarray(idx, np.int64)
    lo = int(idx.min()) - _L_MF
    hi = int(idx.max()) + _L_MF + 1
    seg = z[lo - z0:hi - z0] * rotator(hi - lo, f_h, lo)
    win = seg[(idx - _L_MF - lo)[..., None] + np.arange(len(_H_MF))]
    _count("mf_macs", 2 * len(_H_MF) * idx.size)
    return win @ _H_MF[::-1]


_PRE_C = np.conj(PREAMBLE)
_K = np.arange(PREAMBLE_LEN)


def _rho(M, nfft):
    Z = np.abs(scipy.fft.fft(M * _PRE_C[None, :], nfft, axis=1)) ** 2
    _count("fft_points", M.shape[0] * nfft)
    return Z / (PREAMBLE_LEN * np.maximum(np.sum(np.abs(M) ** 2, 1), 1e-30)[:, None])


def coarse(z, z0, c, f_h, search=SEARCH, nfft=NFFT):
    """Coarse map around decimated centre c: (positions, rho[positions, nfft]) or None."""
    q = SPSD // 4                                  # quarter symbol = 2 decimated samples
    npos = 2 * search * 4 + 1
    start = c - search * SPSD
    m = mf_grid(z, z0, f_h, start, npos + 4 * (PREAMBLE_LEN - 1), q)
    if m is None:
        return None
    _count("searches", 1)
    M = m[np.arange(npos)[:, None] + 4 * _K[None, :]]
    return start + q * np.arange(npos), _rho(M, nfft)


def fine(z, z0, n, f_h):
    """Fine cell around decimated n: (decimated index, cfo, rho) at n-1, n, n+1 and 1024 bins."""
    nn = n + np.arange(-1, 2)
    M = mf_at(z, z0, f_h, nn[:, None] + SPSD * _K[None, :])
    r = _rho(M, 1024)
    i, b = np.unravel_index(np.argmax(r), r.shape)
    return int(nn[i]), float(f_h + np.fft.fftfreq(1024, 1 / BASE_RATE)[b]), float(r[i, b])


def search_edge(z, z0, edge, top_k=TOP_K, search=SEARCH, nfft=NFFT, n_fine=AMBIGUITY_CELLS, rank_after=None, rank_before=None,
                progressive=None, info=None):
    """Cells [(n0 at 226.4 kS/s, cfo, rho), ...] best first for the power edge at input index `edge`, or None near the ends.
    info (dict): receives "stage" (1 = decided with the early ranking of `progressive`, 2 = with the full window) and "searched"."""
    c = int(round((edge + RRC_DELAY) / D))
    e = int(round(edge / D))
    best, done, maps = None, set(), []

    def run(rk):
        nonlocal best
        for hi in dict.fromkeys(rk[0][:top_k] + [rk[2]]):
            if hi in done:
                continue
            done.add(hi)
            r = coarse(z, z0, c, HYPOTHESES[hi], search, nfft)
            if r is not None:
                maps.append((HYPOTHESES[hi],) + r)
                if best is None or r[1].max() > best[2].max():
                    best = maps[-1]

    stage = 2
    if progressive is not None:
        rk = rank_hypotheses(z, z0, e, progressive[0], rank_before)
        if rk is not None:
            run(rk)
            if best is not None and best[2].max() >= progressive[1]:
                stage = 1
    if stage == 2:
        rk = rank_hypotheses(z, z0, e, rank_after, rank_before)
        if rk is None and best is None:
            return None
        if rk is not None:
            run(rk)
    if info is not None:
        info.update(stage=stage, searched=len(done))
    if best is None:
        return None
    # fine stage for every hypothesis whose coarse peak is close to the best one; the best fine rho wins, as in v1 (which compares
    # hypotheses after its fine stage). Task 0039: a burst between two hypotheses (-30 Hz, between 0 and +3 kHz) gave the +3 kHz map
    # a higher coarse peak on the Frank ambiguity ridge (-2..-3 ms, +5.3 kHz), and the true cell was never refined (4 field headers).
    out = None
    for f_h, pos, rho in maps:
        if rho.max() < FINE_RATIO * best[2].max():
            continue
        cells = _cells(z, z0, f_h, pos, rho, n_fine)
        if cells and (out is None or cells[0][2] > out[0][2]):
            out = cells
    return out if out is not None else []


def _cells(z, z0, f_h, pos, rho, n_fine):
    """Fine cells of one coarse map, best first (at most AMBIGUITY_CELLS of at least 0.6 of the best)."""
    peak = rho.max(1).copy()
    cells = []
    for _ in range(n_fine):
        i = int(np.argmax(peak))
        if peak[i] <= 0 or (cells and peak[i] < 0.6 * cells[0][2]):
            break
        if pos[i] - 1 - _L_MF < z0 or pos[i] + 1 + SPSD * (PREAMBLE_LEN - 1) + _L_MF + 1 > z0 + len(z):
            peak[i] = 0
            continue
        nd, f, rr = fine(z, z0, int(pos[i]), f_h)
        cells.append((D * nd, f, rr))
        peak[max(0, i - 3):i + 4] = 0
    cells.sort(key=lambda x: -x[2])
    return [c for c in cells if c[2] >= 0.6 * cells[0][2]][:AMBIGUITY_CELLS] if cells else cells


def detect(y, ratio=1.15, win_ms=8.0, coh_threshold=0.3, search=SEARCH, top_k=TOP_K, nfft=NFFT, n_fine=AMBIGUITY_CELLS, z=None,
           rank_after=None, rank_before=None, progressive=None):
    """Same output as rx_v1_sync.detect (list of {"cells": [{n0, cfo_hz, rho}, ...], "edge"}), search v2. Every candidate also
    carries "stage" (see search_edge)."""
    if z is None:
        z = decimate(y)
    out = []
    edges = window_edges(z, win_ms, ratio)
    _count("edges", len(edges))
    for edge in edges:
        info = {}
        best = search_edge(z, 0, edge, top_k, search, nfft, n_fine, rank_after, rank_before, progressive, info)
        if best and best[0][2] >= coh_threshold:
            if out and abs(out[-1]["cells"][0]["n0"] - best[0][0]) < 64 * BASE_SPS:
                if out[-1]["cells"][0]["rho"] >= best[0][2]:
                    continue
                out.pop()
            out.append({"cells": [{"n0": c[0], "cfo_hz": c[1], "rho": c[2]} for c in best], "edge": edge, "stage": info.get("stage")})
    _count("candidates", len(out))
    return out

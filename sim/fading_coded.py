# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""
fading_coded.py : coded link over flat Rayleigh fading with Doppler (Jakes sum of sinusoids), pilot-aided channel estimation.
Frame: pilot (BPSK, corner amplitude of the constellation) before every 16 data symbols plus a closing pilot; noisy pilot estimates are
smoothed over W pilots and linearly interpolated; coherent detection with CSI-weighted soft demapping; K=7 BCC with random interleaver.
Es is the average symbol energy of the data symbols; es_n0_db is the AVERAGE Es/N0 over the fading.
"""
import numpy as np
from fec_bcc import encode, puncture_mask, viterbi, map_bits, demap_llr, MODS, RATE, get_perm

CORNER = {"QPSK": 1.0, "16QAM": 1.342, "64QAM": 1.528}   # largest symbol magnitude (Es = 1)

def jakes(rng, fd, t, B, M=32):
    th = rng.uniform(0, 2 * np.pi, (B, M, 1)); ph = rng.uniform(0, 2 * np.pi, (B, M, 1))
    arg = 2 * np.pi * fd * np.cos(th) * t[None, None, :] + ph
    return np.exp(1j * arg).sum(1) / np.sqrt(M)

def per_fading(rng, K, mod, rate, esn0_db, fd, Rs, B=150, W=1, perm_cache={}):
    esn0 = 10 ** (esn0_db / 10)
    bits = rng.integers(0, 2, (B, K)); coded = encode(bits); N = coded.shape[1]
    mask = puncture_mask(N, rate); tx = coded[:, mask]; n_tx = tx.shape[1]
    perm = get_perm(n_tx); inter = tx[:, perm]
    m2 = 2 * MODS[mod]; pad = (-n_tx) % m2
    sym = map_bits(np.concatenate([inter, rng.integers(0, 2, (B, pad))], 1), mod)
    n = sym.shape[1]
    npil = (n + 15) // 16 + 1
    # frame layout: P d*16 P d*16 ... P (closing)
    pos_p = np.arange(npil) * 17
    n_tot = pos_p[-1] + 1
    is_p = np.zeros(n_tot, bool); is_p[pos_p] = True
    x = np.zeros((B, n_tot), complex); x[:, ~is_p][:, :0]
    data_idx = np.where(~is_p)[0][:n]
    x[:, data_idx] = sym; a = CORNER[mod]; x[:, pos_p] = a
    t = np.arange(n_tot) / Rs
    h = jakes(rng, fd, t, B)
    sig = np.sqrt(1.0 / esn0 / 2)
    y = h * x + sig * (rng.standard_normal(x.shape) + 1j * rng.standard_normal(x.shape))
    hp = y[:, pos_p] / a                                            # pilot estimates
    if W > 1:
        k = np.ones(W) / W
        pad_w = W // 2
        hp_pad = np.pad(hp, ((0, 0), (pad_w, pad_w)), mode="edge")
        hp = np.stack([np.convolve(hp_pad[b], k, mode="valid") for b in range(B)])
    tp = pos_p.astype(float); td = data_idx.astype(float)
    hest = np.empty((B, n), complex)
    for b in range(B):
        hest[b] = np.interp(td, tp, hp[b].real) + 1j * np.interp(td, tp, hp[b].imag)
    z = y[:, data_idx] / hest
    wgt = (np.abs(hest) ** 2) * esn0
    llr = demap_llr(z, mod, 1.0).reshape(B, n, 2 * MODS[mod]) * wgt[:, :, None]
    llr = llr.reshape(B, n * 2 * MODS[mod])[:, :n_tx]
    deint = np.zeros_like(llr); deint[:, perm] = llr
    full = np.zeros((B, N)); full[:, mask] = deint
    dec = viterbi(full, K)
    return (dec != bits).any(axis=1), n_tot, h, data_idx

def fading_point(arg):
    """One Es/N0 point (work function for modem.parallel.pmap): batches*150 packets with its own seed. Returns (esn0_db, PER, n_tot)."""
    K, mod, rate, e, fd, Rs, W, batches, seed = arg
    rng = np.random.default_rng(seed); ne = 0; np_ = 0
    for _ in range(batches):
        er, n_tot, _, _ = per_fading(rng, K, mod, rate, e, fd, Rs, 150, W); ne += er.sum(); np_ += 150
    return e, ne / np_, n_tot

def point_grid(start, step=1.0, maxdb=24):
    """The Es/N0 points of the sweep, e = start, start+step, ... < start+maxdb."""
    return [start + i * step for i in range(int(np.ceil(maxdb / step - 1e-9)))]

def threshold_from_points(res, target=(0.1, 0.01), batches=4):
    """res = [(e, per, n_tot), ...] in ascending e (output of fading_point over point_grid). The sweep stops after two error-free points in a
    row (the later points are discarded, as the former sequential loop never ran them). Returns (thresholds for target, pts, n_tot)."""
    pts = []; zeros = 0; n_tot = res[0][2]
    for e, per, n_tot in res:
        pts.append((e, per)); zeros = zeros + 1 if per == 0 else 0
        if zeros >= 2: break
    np_ = 150 * batches; out = []
    for tg in target:
        c = None
        for (e1, p1), (e2, p2) in zip(pts[:-1], pts[1:]):
            if p1 >= tg > p2:
                p2c = max(p2, 0.3 / np_); c = e1 + (e2 - e1) * (np.log(p1) - np.log(tg)) / (np.log(p1) - np.log(p2c)); break
        out.append(c)
    return out, pts, n_tot

def threshold(rng, K, mod, rate, fd, Rs, start, W=1, step=1.0, target=(0.1, 0.01), batches=4, maxdb=24):
    """Serial version (one rng for all points); the scripts use fading_point / threshold_from_points in parallel instead."""
    res = [fading_point((K, mod, rate, e, fd, Rs, W, batches, int(rng.integers(2**62)))) for e in point_grid(start, step, maxdb)]
    return threshold_from_points(res, target, batches)

if __name__ == "__main__":
    import time
    rng = np.random.default_rng(3)
    # sanity: very low Doppler, high SNR -> good; compare AWGN-like behaviour with fd=0 and big Es/N0
    t0 = time.time()
    for e in (6, 10, 14):
        er, n_tot, h, di = per_fading(rng, 2000, "QPSK", "1/2", e, 13.4, 28300.0, 150)
        print(f"QPSK 1/2 fd=13.4 Es/N0avg={e}: PER={er.mean():.3f} frame symbols={n_tot} ({n_tot/28300*1e3:.1f} ms) mean|h|^2={np.mean(abs(h)**2):.2f}  [{time.time()-t0:.1f}s]")

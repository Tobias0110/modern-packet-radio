# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0089 B.4 (b): equaliser tracking inside a burst on a time-varying multipath channel (Python only, no receiver change).

    python3 -m analysis.tracking_0089 --smoke                      # small grid, PC
    python3 -m analysis.tracking_0089 --run --jobs 54 --out analysis/results/tracking_0089   # the full grid (sim-box)
    python3 -m analysis.tracking_0089 --report --out analysis/results/tracking_0089         # tables / figure from raw.json.gz

One burst = 36 training symbols (frame v1 Frank code) + a payload block with pilots every P symbols (sounder.frame_v1.pilot_mask / pilot_values),
28.3 ksym/s, RRC 0.2 at 8 samples per symbol (sim/cmp.py), through a `sounder.channel_emu` realisation (ADR 0005 ALPINE / STRESS, every tap a Jakes
process at fd) with the total tap power normalised at every instant (`varying_norm` of sim/iqloop/chip.py, VaryingPaths) or with the Rayleigh power
fades (`varying`), AWGN at Es/N0, T/2 matched-filter taps (9, as the receiver's NT_PAY), perfect carrier and symbol-rate sampling (timing offset
chosen by the training cost), so that only the equaliser and the pilot use are being compared.

Variants (z = equaliser output at every symbol; error e = z - s at the data symbols, SINR = 1 / mean|e|^2 with Es = 1):
  V0  per-burst training only: taps from the 36 training symbols (analysis.rx_v1_eq.train_select, counts 1 / 3 as the receiver's first pass), nothing else
  V1g V0 + one complex gain and phase ramp for the whole burst from the pilots (EQ.track_global: "common gain and phase, static")
  V1  V0 + the local gain regression of the receiver over the pilots (EQ.track_adaptive, half windows 1..12 pilots by leave-one-out error)
  V2  what the receiver does (analysis/rx_v1.py payload_stage, C++ cpp/src/rx/demodulator.cpp, clock_grid.cpp, tracking.cpp):
      V1, then the taps are re-trained ONCE on training + all pilots (pilots divided by their tracked gain), then the gain is tracked again
  V3a taps updated by RLS at the pilots, causal, forgetting factor per pilot f (data symbols use the latest taps)
  V3b taps re-estimated at every pilot by ridge LS over the known symbols (training + pilots) within +-Th ms (prior = the V2 taps), linear
      interpolation of the taps between the pilots (non-causal, the burst is buffered)
  V4  decision-directed: the same windowed ridge LS, but over ALL symbols of the window (known symbols and the hard decisions of the previous pass),
      two passes starting from the output of V3b (10 ms); V4r: the same starting from V2's output (the receiver's own decisions)
  V5  genie: V4 with the true symbols as decisions (bound of any decision-directed scheme)
Goodput: the SINR of every codeword window goes through a logistic PER curve around the design threshold of the mode (modem/olla.py DESIGN_DB = the
ladder's SINR-to-rate map, Es/N0 convention, PER 10 % at the threshold, 0.35 dB per e-fold), the burst time is the exact frame time (tnc.airtime:
header 36.75 ms, training, pilots, tails) + the exchange overhead 53.21 ms; the mode is the best one of its constellation per condition (an oracle
choice, equal for every variant). It is a proxy, not the loop: the acceptance measure of a later change is the published table with the time-varying rows.
"""
import argparse
import gzip
import json
import time
from pathlib import Path

import numpy as np

from analysis import rx_v1_eq as EQ
from modem import fec, olla
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
from sim.cmp import rrc
from sounder import frame_v1 as F
from tnc import airtime as AT

RS = 28300.0
SPS = 8
FS = RS * SPS                       # 226.4 kS/s
HR = rrc(0.2, SPS, 12)
NT = 9
NTRAIN = F.TRAIN_LEN
PAD = 48                            # silent symbols around the burst
LOGI_TAU = 0.35                     # dB per e-fold of the logistic PER curve
NBINS = 16
MAX_CW = F.MAX_CODEWORDS
CW_BITS = 8 * F.MAX_CW_BYTES        # 4000 bits on the air per full codeword
VARIANTS = ["V0", "V1g", "V1", "V2", "V3a", "V3b", "V4", "V4r", "V5"]
TH_MS = (5.0, 10.0, 20.0, 40.0)     # windows of V3b / V4 (+- ms); the table keeps the best one per condition and the fixed 20 ms
RLS_F = (0.8, 0.9, 0.95)            # forgetting factor per pilot of V3a
BASE_SEED = 890004

# ------------------------------------------------------------------ constellation


def qam_scale(bps):
    k = int(round(np.sqrt(2 ** bps)))
    return k, np.sqrt(2 * (k * k - 1) / 3)


def qam_random(rng, n, bps):
    k, sc = qam_scale(bps)
    lv = np.arange(-(k - 1), k, 2)
    return (rng.choice(lv, n) + 1j * rng.choice(lv, n)) / sc


def slicer(z, bps):
    k, sc = qam_scale(bps)
    f = lambda x: np.clip(np.round((x * sc + (k - 1)) / 2), 0, k - 1) * 2 - (k - 1)   # noqa: E731
    return (f(z.real) + 1j * f(z.imag)) / sc


# ------------------------------------------------------------------ one burst through the channel


def half_window_p(P):
    """Receiver's rule (analysis.rx_v1.half_window) for another pilot spacing: +-10 ms of pilots, clipped to 2 .. 12."""
    return int(np.clip(round(10e-3 * RS / P), 2, 12))


def make_burst(rng, bps, n_data, P):
    mask = F.pilot_mask(n_data, P)
    block = np.empty(len(mask), complex)
    block[mask] = F.pilot_values(int(mask.sum()), bps)
    block[~mask] = qam_random(rng, n_data, bps)
    return np.r_[F.TRAINING, block], mask


def channel_rx(rng, s, profile, fd, emu_seed, esn0_db, norm, t0):
    """Matched-filter output r (and the symbol 0 sample position) of the burst s through the channel, AWGN at Es/N0 (cmp2 convention)."""
    from sim.iqloop.chip import VaryingPaths
    up = np.zeros((len(s) + 2 * PAD) * SPS, complex)
    up[PAD * SPS:(PAD + len(s)) * SPS:SPS] = s
    tx = np.convolve(up, HR)
    vp = VaryingPaths(profile, fd, emu_seed, norm, FS)
    y = vp.apply(tx, FS, t0)
    y = y[:len(tx) + 64]
    sig2 = 10 ** (-esn0_db / 10)
    y = y + np.sqrt(sig2 / 2) * (rng.standard_normal(len(y)) + 1j * rng.standard_normal(len(y)))
    r = np.convolve(y, HR)
    return r, len(HR) - 1 + PAD * SPS, sig2


def regressors(r, base, n, off):
    idx = base + off + np.arange(n) * SPS
    II = idx[:, None] + (np.arange(NT)[None, :] - NT // 2) * (SPS // 2)
    return r[np.clip(II, 0, len(r) - 1)]


def best_timing(r, base, s, sig2):
    best = None
    for off in range(-3, 5):
        R = regressors(r, base, NTRAIN, off)
        A = R.conj().T @ R + sig2 * np.eye(NT)
        w = np.linalg.solve(A, R.conj().T @ s[:NTRAIN])
        c = np.mean(np.abs(R @ w - s[:NTRAIN]) ** 2)
        if best is None or c < best[0]:
            best = (c, off)
    return best[1]


# ------------------------------------------------------------------ the variants


def v0(R, T):
    w, nv, taps = EQ.train_select(R[:NTRAIN], T, (1, 3))
    return w, R @ w[:R.shape[1]]


def receiver(R, s, mask, bps, P):
    """V0, V1g, V1, V2 exactly in the order of analysis/rx_v1.py payload_stage (no offset term, no clock search)."""
    pil = np.flatnonzero(mask)
    ref = s[NTRAIN:][mask]
    half = half_window_p(P)
    halves = [h for h in (1, 2, 3, 5, 8, 12) if h < half] + [half]
    w0, z0 = v0(R, F.TRAINING)
    z = z0[NTRAIN:]
    out = {"V0": z0[NTRAIN:]}
    out["V1g"] = z / EQ.track_global(z, pil, ref, -(NTRAIN + 1) / 2, NTRAIN)
    g, hw, nv, _ = EQ.track_adaptive(z, pil, ref, halves, 0.10)
    out["V1"] = z / g
    w2, _, _ = EQ.train_select(np.r_[R[:NTRAIN], R[NTRAIN + pil] / g[pil, None]], np.r_[F.TRAINING, ref])
    z2 = (R @ w2)[NTRAIN:]
    g2, hw2, _, _ = EQ.track_adaptive(z2, pil, ref, halves, 0.10)
    out["V2"] = z2 / g2
    return out, w2, w0, hw2


def rls_pilots(R, s, mask, w0, f):
    """V3a: RLS over training (batch start) then one update per pilot; data symbols use the taps after the latest pilot."""
    p = R.shape[1]
    Rt = R[:NTRAIN]
    sig = 1e-3
    P = np.linalg.inv(Rt.conj().T @ Rt + sig * np.eye(p))
    w = P @ (Rt.conj().T @ F.TRAINING)
    pil = NTRAIN + np.flatnonzero(mask)
    z = np.zeros(len(s), complex)
    last = 0
    for k, i in enumerate(pil):
        z[last:i] = R[last:i] @ w
        x = R[i]
        Px = P @ x.conj()
        den = f + (x @ Px)
        K = Px / den
        w = w + K * (s[i] - x @ w)
        P = (P - np.outer(K, x @ P)) / f
        last = i
    z[last:] = R[last:] @ w
    return z[NTRAIN:]


def window_ls(R, d, t, tu, H, mu, wref):
    """Ridge LS taps at the times tu from the rows (R[i], d[i]) with times t (sorted) inside +-H: (A + mu I) w = b + mu wref."""
    p = R.shape[1]
    G = np.einsum("ni,nj->nij", R.conj(), R)
    G = np.concatenate([np.zeros((1, p, p), complex), np.cumsum(G, 0)])
    b = np.concatenate([np.zeros((1, p), complex), np.cumsum(R.conj() * d[:, None], 0)])
    lo = np.searchsorted(t, tu - H, "left")
    hi = np.searchsorted(t, tu + H, "right")
    A = G[hi] - G[lo] + mu * np.eye(p)[None]
    rhs = (b[hi] - b[lo]) + mu * wref[None, :p]
    return np.linalg.solve(A, rhs[..., None])[..., 0]


def interp_taps(R, W, tu, n):
    """Output with linearly interpolated taps between the update times tu (rows of W) for the rows 0..n-1."""
    t = np.arange(n)
    k = np.clip(np.searchsorted(tu, t, "right") - 1, 0, len(tu) - 2)
    a = np.clip((t - tu[k]) / (tu[k + 1] - tu[k]), 0.0, 1.0)
    return (1 - a) * np.einsum("ij,ij->i", R, W[k]) + a * np.einsum("ij,ij->i", R, W[k + 1])


def windowed(R, s, mask, wref, Th_ms, sig2, kappa, bps, z_dec=None, genie=False, passes=2):
    """V3b (z_dec None, genie False: known symbols only) / V4 (decisions of z_dec on the data symbols) / V5 (genie)."""
    n = len(s)
    H = Th_ms * 1e-3 * RS
    known = np.zeros(n, bool)
    known[:NTRAIN] = True
    known[NTRAIN:] = mask
    pil = NTRAIN + np.flatnonzero(mask)
    tu = np.r_[NTRAIN // 2, pil].astype(float)
    t = np.arange(n, dtype=float)
    mu = kappa * sig2
    if z_dec is None and not genie:
        W = window_ls(R[known], s[known], t[known], tu, H, mu, wref)
        return interp_taps(R, W, tu, n)[NTRAIN:]
    zc = z_dec
    for _ in range(passes):
        if genie:
            d = s
        else:
            d = s.copy()
            dd = slicer(zc, bps)
            d[NTRAIN:][~mask] = dd[~mask]
        W = window_ls(R, d, t, tu, H, mu, wref)
        zc_full = interp_taps(R, W, tu, n)
        zc = zc_full[NTRAIN:]
        if genie:
            break
    return zc


# ------------------------------------------------------------------ SINR -> goodput


def logi_fail(sinr_db, thr_db):
    return 1.0 / (1.0 + np.exp((sinr_db - thr_db) / LOGI_TAU + np.log(9.0)))


def n_data_for(L_s, P, rate_idx=0):
    n_block = int((L_s - AT.HEADER_S - AT.tail_s(rate_idx)) * RS) - NTRAIN
    return max(int((n_block - 1) * (P - 1) / P), 16)


def mode_goodputs(e2, mask, bps, P):
    """kbit/s of every mode of this constellation from the error power per data symbol e2 (n_data,)."""
    out = {}
    n_data = len(e2)
    for md in fec.MODES:
        if md["bits_per_symbol"] != bps:
            continue
        rate = {"1/2": 1 / 2, "2/3": 2 / 3, "3/4": 3 / 4, "5/6": 5 / 6}[md["rate"]]
        thr = olla.DESIGN_DB[md["name"]]
        nd = min(n_data, int(MAX_CW * CW_BITS / (bps * rate)))
        ncw = int(np.ceil(nd * bps * rate / CW_BITS))
        edges = np.round(np.linspace(0, nd, ncw + 1)).astype(int)
        c = np.r_[0.0, np.cumsum(e2[:nd])]
        sinr = -10 * np.log10(np.maximum((c[edges[1:]] - c[edges[:-1]]) / np.maximum(np.diff(edges), 1), 1e-12))
        ok = 1 - logi_fail(sinr, thr)
        user = nd * bps * rate - ncw * (32 + 6)
        nblk = nd + int(np.ceil(nd / (P - 1))) + 1
        t_ex = AT.HEADER_S + (NTRAIN + nblk) / RS + AT.tail_s(0) + AT.EXCHANGE_OVERHEAD_S
        out[md["name"]] = float(user * np.mean(ok) / t_ex / 1e3)
    return out


def run_one(args):
    prof, esn0, fd, bps, L_ms, P, norm, sid = args
    n_data = n_data_for(L_ms * 1e-3, P)
    rng = np.random.default_rng(np.random.SeedSequence([BASE_SEED, sid, bps, int(L_ms), P]))
    s, mask = make_burst(rng, bps, n_data, P)
    trng = np.random.default_rng(np.random.SeedSequence([BASE_SEED, sid, 7]))
    t0 = float(trng.uniform(0, 60))
    r, base, sig2 = channel_rx(rng, s, prof, fd, 1000 + sid, esn0, norm, t0)
    off = best_timing(r, base, s, sig2)
    R = regressors(r, base, len(s), off)
    out, w2, w0, hw = receiver(R, s, mask, bps, P)
    zb = {"V0": out["V0"], "V1g": out["V1g"], "V1": out["V1"], "V2": out["V2"]}
    # V3a (best forgetting factor of the grid is kept per run: reported as V3a with the factor in the aggregate)
    zb["V3a"] = {f: rls_pilots(R, s, mask, w0, f) for f in RLS_F}
    zb["V3b"] = {th: windowed(R, s, mask, w2, th, sig2, 1.0, bps) for th in TH_MS}
    zb["V4"] = {th: windowed(R, s, mask, w2, th, sig2, 1.0, bps, z_dec=zb["V3b"][10.0]) for th in TH_MS}      # decisions of the pilot-aided V3b (10 ms)
    zb["V4r"] = {20.0: windowed(R, s, mask, w2, 20.0, sig2, 1.0, bps, z_dec=out["V2"])}                       # decisions of the receiver's own output
    zb["V5"] = {th: windowed(R, s, mask, w2, th, sig2, 1.0, bps, genie=True) for th in TH_MS}
    sd = s[NTRAIN:]
    data = ~mask
    res = {"hw": int(hw), "n_data": int(n_data), "n_pilots": int(mask.sum())}
    for v, zz in zb.items():
        items = zz.items() if isinstance(zz, dict) else [(0, zz)]
        res[v] = {}
        for key, z in items:
            e2 = np.abs(z - sd) ** 2
            e2d = e2[data]
            edges = np.round(np.linspace(0, len(e2d), NBINS + 1)).astype(int)
            c = np.r_[0.0, np.cumsum(e2d)]
            bins = ((c[edges[1:]] - c[edges[:-1]]) / np.maximum(np.diff(edges), 1)).tolist()
            res[v][str(key)] = {"e2": float(np.mean(e2d)), "bins": bins, "gp": mode_goodputs(e2d, mask, bps, P)}
    return {"case": [prof, esn0, fd, bps, L_ms, P, norm, sid], "res": res}


# ------------------------------------------------------------------ grids


def grid(kind):
    cases = []
    if kind == "smoke":
        for prof, esn0 in (("STRESS", 25.0),):
            for fd in (0.0, 5.0):
                for bps in (4,):
                    for L in (100, 400):
                        for P in (16,):
                            for sid in range(2):
                                cases.append((prof, esn0, fd, bps, L, P, True, sid))
        return cases
    seeds = 24
    for prof, snrs in (("ALPINE", (20.0, 30.0)), ("STRESS", (25.0, 35.0))):
        for esn0 in snrs:
            for fd in (0.0, 1.0, 2.0, 5.0):
                for bps in (2, 4, 6):
                    for L in (50, 100, 200, 500, 1000):
                        for P in (8, 16, 32):
                            if fd == 0.0 and (P != 16 or L != 200):
                                continue
                            for sid in range(seeds):
                                cases.append((prof, esn0, fd, bps, L, P, True, sid))
    # power fades (Rayleigh, `varying`): the receiver at pilot spacing 16 only
    for prof, snrs in (("ALPINE", (20.0, 30.0)), ("STRESS", (25.0, 35.0))):
        for esn0 in snrs:
            for fd in (1.0, 2.0, 5.0):
                for bps in (2, 4, 6):
                    for L in (100, 200, 500):
                        for sid in range(seeds):
                            cases.append((prof, esn0, fd, bps, L, 16, False, sid))
    return cases


def run(kind, jobs, out):
    cases = grid(kind)
    t = time.time()
    res = pmap(run_one, cases, jobs=jobs)
    out.mkdir(parents=True, exist_ok=True)
    with gzip.open(out / "raw.json.gz", "wt") as f:
        json.dump(res, f)
    print("cases", len(cases), "seconds", round(time.time() - t, 1))
    return res


def load(out):
    with gzip.open(out / "raw.json.gz", "rt") as f:
        return json.load(f)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--out", default="analysis/results/tracking_0089")
    add_jobs_argument(ap)
    a = ap.parse_args()
    out = Path(a.out if not a.smoke else "analysis/results/tracking_0089_smoke")
    if a.smoke or a.run:
        run("smoke" if a.smoke else "full", a.jobs, out)
    if a.smoke or a.report or a.run:
        from analysis import tracking_0089_report as REP
        REP.report(load(out), out)

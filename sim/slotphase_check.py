# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0066 item 4: slot-phase detectors for the SX1255 I2S link (design and simulation, no hardware).
    python3 sim/slotphase_check.py [--jobs N] [--out analysis/results/slotphase_check_0066/results.json] [--mc-trials 200000]

A one-word shift of the interleaved stream I0 Q0 I1 Q1 ... turns the pairs into (Q[n-1], I[n]) (`slot_shift`). Derivation in
docs/cpp-port/slotphase-detector-notes.md: z = j (H_A conj(x) + H_B x), H_A = (1 + z^-1)/2, H_B = (1 - z^-1)/2; a tone at +f goes to -f with
gain cos(pi f/fs) and leaves a residual at +f with gain sin(pi f/fs) (image ratio tan^2(pi f/fs)).

Detector 1 (RX absolute reference): TX LO offset by Delta, TX sends zeros, RF loopback; the LO leakage tone sits at +Delta in a correct RX.
Detector 2 (TX phase, RX known): the H3 sends a known tone at +f0 (TX LO = RX LO); a TX shift moves it to -f0.
Both decide by the two matched-DFT bins at +f and -f: correct if |b(+f)|^2 > |b(-f)|^2. The error probability is computed by the
Rician statistics (closed form with the Marcum Q function for one block, numerical integration of the non-central chi-square
for K averaged blocks) and verified by Monte Carlo (`--jobs`, modem/parallel.py).

Tone-to-noise ratio TNR (dB): power of the (undistorted) tone divided by the noise power in 100 Hz at the 192 kS/s stream,
TNR = P_tone / (N0 * 100 Hz); C/N0 = TNR + 20 dB-Hz. Per-sample complex noise variance = P_tone * fs / (100 Hz * TNR_lin).

Reused: modem/parallel.py (pmap, spawn_seeds, add_jobs_argument). New: IQ imbalance (x + eps e^{j phi} conj x), LO leakage / DC tone and the
slot shift model (no IQ-imbalance model exists in sim/, analysis/, modem/).
"""
import argparse
import json
import os
import sys

import numpy as np
from scipy import integrate, optimize, special, stats

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from modem.parallel import add_jobs_argument, pmap, spawn_seeds  # noqa: E402

FS = 192000.0
DELTA = 569 * 36.864e6 / 2 ** 20  # 20 005 Hz: 569 steps of the SX1255 synthesiser


# ---------------------------------------------------------------- (a) the shift
def slot_shift(iq, k=1):
    """Shift of the interleaved I/Q word stream by k words (k = +1: pairs (Q[n-1], I[n]); k = -1: pairs (Q[n], I[n+1])).
    iq: complex array x = I + jQ (length N); returns z = out_I + j out_Q, same length, edge words zero. Same operator for the
    RX stream (capture shifted) and for the TX stream (the chip reads the words shifted)."""
    x = np.asarray(iq)
    n = len(x)
    flat = np.empty(2 * n, dtype=float)
    flat[0::2] = x.real
    flat[1::2] = x.imag
    out = np.zeros_like(flat)
    if k == 0:
        out = flat
    elif k > 0:
        out[k:] = flat[:-k]
    else:
        out[:k] = flat[-k:]
    return out[0::2] + 1j * out[1::2]


def shift_gains(f, fs=FS):
    """Tone at +f (|f| < fs/2) after slot_shift(k=+1): amplitude at -f (main) and at +f (residual), and the image ratio in dB."""
    w = 2 * np.pi * np.asarray(f, float) / fs
    main, resid = np.abs(np.cos(w / 2)), np.abs(np.sin(w / 2))
    return main, resid, 20 * np.log10(np.maximum(resid, 1e-300) / main)


def marker_phase_check():
    """Python port of the i2s_duplex marker pattern (mk_of, pat_marker, phase = (v % ch - c) % ch of the first slot with a marker)
    and the proof that a phase-1 stream is slot_shift(k=+1) of the ideal pairs (I = channel 0 word, Q = channel 1 word)."""
    mk = {0: 0xA5, 1: 0x5A}
    frames = 64
    def word(n, c):
        return (mk[c] << 16) | (n & 0xFFFF)
    def phase_of(words):
        for slot, v in enumerate(words):
            if v == 0:
                continue
            for c in (0, 1):
                if (v >> 16) & 0xFF == mk[c]:
                    return (slot % 2 - c) % 2
        return -1
    ideal = np.array([word(n, c) for n in range(frames) for c in (0, 1)], dtype=np.int64)
    shifted = np.concatenate([[0], ideal])  # selftest: build(2, 0, shift=1): one stray zero word before the pattern
    x = ideal[0::2].astype(float) + 1j * ideal[1::2].astype(float)  # I = ch0 word, Q = ch1 word
    z = slot_shift(x, +1)
    rx_pairs = shifted[:2 * frames]  # the words the decoder reads as frame n = (words[2n], words[2n+1])
    zr = rx_pairs[0::2].astype(float) + 1j * rx_pairs[1::2].astype(float)
    return {"phase_unshifted": phase_of(ideal), "phase_shifted": phase_of(shifted),
            "pairs_equal_slot_shift": bool(np.array_equal(zr, z)),
            "pairs_equal_closed_form": bool(np.allclose(z[1:], x.imag[:-1] + 1j * x.real[1:]))}


# ---------------------------------------------------------------- impairments
def iq_imbalance(x, irr_db, phi):
    """y = x + eps e^{j phi} conj(x), eps = 10^(-IRR/20): the image of every component appears at the opposite frequency."""
    return x + 10 ** (-irr_db / 20.0) * np.exp(1j * phi) * np.conj(x)


def clean_signal(det, n, state, irr_db, phi, f=DELTA, dc_db=None, fs=FS):
    """Noise-free stream as the H3 reads it, tone amplitude 1 before the impairments.
    det 1: leakage tone at +f (TX LO offset), RX image rejection irr_db (RX imbalance on the tone), RX shift (state 1) after it;
           dc_db: RX DC offset in dB relative to the tone (added in the ADC, before the shift).
    det 2: tone at +f, TX shift (state 1) first, then TX and RX imbalance (each irr_db, same worst-case phase), leakage / DC at 0 Hz
           (dc_db relative to the tone) added in the RF part, after the TX shift."""
    t = np.arange(n)
    tone = np.exp(2j * np.pi * f / fs * t)
    dc = 0.0 if dc_db is None else 10 ** (dc_db / 20.0)
    if det == 1:
        x = iq_imbalance(tone, irr_db, phi) + dc
        return slot_shift(x, 1) if state else x
    x = slot_shift(tone, 1) if state else tone
    x = iq_imbalance(x, irr_db, phi) + dc  # TX image + leakage
    return iq_imbalance(x, irr_db, phi)  # RX image (the DC term is imaged to DC, harmless)


# ---------------------------------------------------------------- detector
def bins(z, f=DELTA, fs=FS, remove_mean=True, window=None):
    """Matched DFT at +f and -f, normalised by N: a unit tone at +f gives b_plus = 1. Mean removal kills a DC offset exactly."""
    z = np.asarray(z)
    z2 = z - z.mean(axis=-1, keepdims=True) if remove_mean else z
    n = z.shape[-1]
    t = np.arange(n)
    w = np.ones(n) if window is None else window
    kp = np.exp(-2j * np.pi * f / fs * t) * w
    km = np.exp(+2j * np.pi * f / fs * t) * w
    s = w.sum()
    return (z2 @ kp) / s, (z2 @ km) / s


def decide(z, **kw):
    """0 = stream in place, 1 = shifted (mirrored)."""
    bp, bm = bins(z, **kw)
    return (np.abs(bm) > np.abs(bp)).astype(int)


def worst_amplitudes(det, n, irr_db, f=DELTA, dc_db=None, remove_mean=True, grid=72):
    """Noise-free bin amplitudes (|b(+f)|, |b(-f)|) per state for the image phase that makes the shifted state hardest
    (largest small/big ratio); the correct state uses the same phase."""
    best = None
    for phi in np.linspace(0, 2 * np.pi, grid, endpoint=False):
        amp = {}
        for st in (0, 1):
            bp, bm = bins(clean_signal(det, n, st, irr_db, phi, f, dc_db), f, remove_mean=remove_mean)
            amp[st] = (abs(bp), abs(bm))
        a1 = amp[1]
        ratio = a1[0] / a1[1]  # shifted: wanted big is b(-f)
        a0 = amp[0]
        ratio0 = a0[1] / a0[0]
        score = max(ratio, ratio0)
        if best is None or score > best[0]:
            best = (score, phi, amp)
    return best[1], best[2]


# ---------------------------------------------------------------- analytic error probability
def sigma_s2(tnr_db, fs=FS):
    """per-sample complex noise variance for unit tone power (see module docstring)."""
    return fs / (100.0 * 10 ** (tnr_db / 10.0))


def p_wrong(nu_big, nu_small, n, tnr_db, k=1, fs=FS):
    """P(sum of K |bin_small|^2 > sum of K |bin_big|^2): bins of amplitude nu (noise-free, unit tone = 1) over n samples, noise
    var sigma_s2 per sample, K independent blocks added non-coherently. k = 1: Marcum Q function; k > 1: integration."""
    sr2 = sigma_s2(tnr_db, fs) / (2.0 * n)  # bins are normalised by N: noise var per component = sigma_s2 / (2 N)
    a, b = nu_big / np.sqrt(sr2), nu_small / np.sqrt(sr2)
    if k == 1:  # Marcum arguments are nu / (sqrt(2) sigma_r) (Stein), checked against integration and Monte Carlo
        a1, b1 = a / np.sqrt(2), b / np.sqrt(2)
        return float(stats.ncx2.sf(a1 * a1, 2, b1 * b1) - 0.5 * np.exp(-0.5 * (a1 - b1) ** 2) * special.i0e(a1 * b1))
    big = stats.ncx2(2 * k, k * a * a)
    small = stats.ncx2(2 * k, k * b * b)
    lo, hi = small.ppf(1e-12), small.ppf(1 - 1e-12)
    val, _ = integrate.quad(lambda x: small.pdf(x) * big.cdf(x), max(lo, 0), hi, epsabs=0, epsrel=1e-8, limit=400)
    return float(val)


def cell_p(det, n, tnr_db, irr_db, k=1, f=DELTA, dc_db=None, remove_mean=True):
    """P_wrong for both states and the max of them. Uses the worst image phase."""
    phi, amp = worst_amplitudes(det, n, irr_db, f, dc_db, remove_mean)
    p0 = p_wrong(amp[0][0], amp[0][1], n, tnr_db, k)
    p1 = p_wrong(amp[1][1], amp[1][0], n, tnr_db, k)
    return {"p_correct_state": p0, "p_shifted_state": p1, "p_wrong": max(p0, p1), "phi": float(phi),
            "amp_in_place": [float(v) for v in amp[0]], "amp_shifted": [float(v) for v in amp[1]]}


def tnr_for(det, n, irr_db, target=1e-6, k=1):
    """smallest TNR (dB, 0.1 dB resolution) with P_wrong < target."""
    phi, amp = worst_amplitudes(det, n, irr_db)
    def f(t):
        return max(p_wrong(amp[0][0], amp[0][1], n, t, k), p_wrong(amp[1][1], amp[1][0], n, t, k))
    g = lambda t: np.log10(max(f(t), 1e-300)) - np.log10(target)
    t = optimize.brentq(g, -40, 60, xtol=0.01)
    return float(np.ceil(t * 10) / 10)


# ---------------------------------------------------------------- Monte Carlo
def mc_task(args):
    det, n, state, tnr_db, irr_db, phi, trials, seed, dc_db, remove_mean = args
    rng = np.random.default_rng(seed)
    clean = clean_signal(det, n, state, irr_db, phi, DELTA, dc_db)
    sg = np.sqrt(sigma_s2(tnr_db) / 2.0)
    wrong, done = 0, 0
    chunk = max(1, min(trials, 2 ** 21 // n))
    while done < trials:
        m = min(chunk, trials - done)
        z = clean + sg * (rng.standard_normal((m, n)) + 1j * rng.standard_normal((m, n)))
        wrong += int(np.sum(decide(z, remove_mean=remove_mean) != state))
        done += m
    return wrong, trials


def mc_p(det, n, state, tnr_db, irr_db, phi, trials, jobs, seed=1, dc_db=None, remove_mean=True, per_task=20000):
    nt = max(1, trials // per_task)
    seeds = spawn_seeds(seed, nt)
    res = pmap(mc_task, [(det, n, state, tnr_db, irr_db, phi, per_task, s, dc_db, remove_mean) for s in seeds], jobs=jobs)
    w = sum(r[0] for r in res)
    tot = sum(r[1] for r in res)
    return w / tot, w, tot


# ---------------------------------------------------------------- (e) own bursts: EVM floor of the double shift
def rrc_t(t, alpha=0.2):
    """Root-raised-cosine pulse in units of T (t = time / T), unit energy not enforced."""
    t = np.asarray(t, float)
    out = np.empty_like(t)
    eps = 1e-9
    z0 = np.abs(t) < eps
    z1 = np.abs(np.abs(t) - 1 / (4 * alpha)) < 1e-7
    ok = ~(z0 | z1)
    tt = t[ok]
    out[ok] = (np.sin(np.pi * tt * (1 - alpha)) + 4 * alpha * tt * np.cos(np.pi * tt * (1 + alpha))) / (
        np.pi * tt * (1 - (4 * alpha * tt) ** 2))
    out[z0] = 1 + alpha * (4 / np.pi - 1)
    out[z1] = alpha / np.sqrt(2) * ((1 + 2 / np.pi) * np.sin(np.pi / (4 * alpha)) + (1 - 2 / np.pi) * np.cos(np.pi / (4 * alpha)))
    return out


def burst(m_qam, n_sym, fs, rs, alpha, rng):
    lv = np.array({4: [-1, 1], 16: [-3, -1, 1, 3], 64: [-7, -5, -3, -1, 1, 3, 5, 7]}[m_qam], float)
    a = rng.choice(lv, n_sym) + 1j * rng.choice(lv, n_sym)
    a /= np.sqrt(np.mean(np.abs(a) ** 2))
    t = np.arange(int((n_sym + 40) * fs / rs)) / fs  # sample times; symbol k at (k + 20) T
    span = 16
    x = np.zeros(len(t), complex)
    for k in range(n_sym):  # pulse truncated to +-span symbols
        tk = (k + 20) / rs
        i0 = max(0, int((tk - span / rs) * fs))
        i1 = min(len(t), int((tk + span / rs) * fs) + 1)
        x[i0:i1] += a[k] * rrc_t((t[i0:i1] - tk) * rs, alpha)
    return a, x, t


def matched(r, t, n_sym, fs, rs, alpha, tau):
    """matched filter output at symbol k sampled at (k + 20) T + tau (tau = receive timing, seconds)."""
    out = np.empty(n_sym, complex)
    span = 16
    for k in range(n_sym):
        tk = (k + 20) / rs + tau
        i0 = max(0, int((tk - span / rs) * fs))
        i1 = min(len(t), int((tk + span / rs) * fs) + 1)
        out[k] = np.sum(r[i0:i1] * rrc_t((t[i0:i1] - tk) * rs, alpha))
    return out


def evm_db(a, y):
    c = np.vdot(a, y) / np.vdot(a, a)  # one complex gain (the receiver's pilot gain)
    e = y - c * a
    return 10 * np.log10(np.sum(np.abs(e) ** 2) / np.sum(np.abs(c * a) ** 2))


def evm_chain(theta, tx_shift, rx_shift, m_qam=64, n_sym=240, fs=FS, rs=28300.0, alpha=0.2, seed=3):
    """EVM (dB, after one complex gain and the best receive timing) of a burst: TX shift, complex gain e^{j theta}, RX shift."""
    rng = np.random.default_rng(seed)
    a, x, t = burst(m_qam, n_sym, fs, rs, alpha, rng)
    r = slot_shift(x, 1) if tx_shift else x
    r = r * np.exp(1j * theta)
    r = slot_shift(r, 1) if rx_shift else r
    best = None
    for tau in np.arange(-1.2, 1.21, 0.2) / fs if (tx_shift or rx_shift) else [0.0]:
        y = matched(r, t, n_sym, fs, rs, alpha, tau)
        e = evm_db(a[20:-20], y[20:-20])
        best = e if best is None else min(best, e)
    return best


# ---------------------------------------------------------------- run
def _evm_task(args):
    th, tx, rx, fs = args
    return evm_chain(th, tx, rx, fs=fs)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    add_jobs_argument(ap)
    ap.add_argument("--out", default="analysis/results/slotphase_check_0066/results.json")
    ap.add_argument("--mc-trials", type=int, default=200000)
    a = ap.parse_args()
    res = {"fs": FS, "delta_hz": DELTA}
    f_list = [20000.0, DELTA, 17000.0, 15000.0]
    res["skew_residual"] = {str(f): {"image_ratio_db": float(shift_gains(f)[2]), "main": float(shift_gains(f)[0]), "resid": float(shift_gains(f)[1])}
                            for f in f_list}
    res["marker_check"] = marker_phase_check()
    tnrs = list(range(-10, 41, 5))
    irrs = [24, 30, 40]
    ns = [1024, 4096, 16384]
    res["tnr_db"], res["irr_db"], res["n"] = tnrs, irrs, ns
    res["tables"] = {}
    for det in (1, 2):
        for n in ns:
            for irr in irrs:
                key = "det%d_N%d_IRR%d" % (det, n, irr)
                res["tables"][key] = [cell_p(det, n, t, irr)["p_wrong"] for t in tnrs]
    res["tnr_for_1e-6"] = {"det%d_N%d_IRR%d_K1" % (det, n, irr): tnr_for(det, n, irr)
                           for det in (1, 2) for n in ns for irr in irrs}
    res["tnr_for_1e-6"].update({"det%d_N1024_IRR%d_K16" % (det, irr): tnr_for(det, 1024, irr, k=16) for det in (1, 2) for irr in irrs})
    res["tnr_for_1e-6"].update({"det%d_N4096_IRR%d_K4" % (det, irr): tnr_for(det, 4096, irr, k=4) for det in (1, 2) for irr in irrs})
    # DC offset 40 dB above the tone: bins without / with mean removal (noise-free margin and P at TNR 10 dB, N = 1024)
    res["dc_effect"] = {}
    for rm in (False, True):
        c = cell_p(1, 1024, 10, 24, dc_db=40, remove_mean=rm)
        res["dc_effect"]["remove_mean_%s" % rm] = {"p_wrong_tnr10": c["p_wrong"], "amp_in_place": c["amp_in_place"], "amp_shifted": c["amp_shifted"]}
    # Monte Carlo against analytic at the TNR where P_analytic is about 1e-2 / 1e-4 (N = 1024, IRR 24)
    res["mc"] = []
    for det in (1, 2):
        n, irr = 1024, 24
        for target in (1e-2, 1e-4):
            phi, amp = worst_amplitudes(det, n, irr)
            g = lambda t: np.log10(max(max(p_wrong(amp[0][0], amp[0][1], n, t), p_wrong(amp[1][1], amp[1][0], n, t)), 1e-300)) - np.log10(target)
            tnr = float(optimize.brentq(g, -40, 60, xtol=0.01))
            p_an = cell_p(det, n, tnr, irr)
            st = 1 if p_an["p_shifted_state"] >= p_an["p_correct_state"] else 0
            pm, w, tot = mc_p(det, n, st, tnr, irr, phi, a.mc_trials, a.jobs)
            res["mc"].append({"det": det, "n": n, "irr": irr, "tnr_db": tnr, "state": st, "p_analytic": p_an["p_shifted_state" if st else "p_correct_state"],
                              "p_mc": pm, "wrong": w, "trials": tot})
            print("MC", res["mc"][-1], flush=True)
    # EVM floor of own bursts
    thetas = np.deg2rad(np.arange(0, 181, 15))
    out = {}
    for fs in (FS, 226400.0):
        tasks = [(th, 1, 1, fs) for th in thetas] + [(0.0, 0, 0, fs), (0.0, 1, 0, fs)]
        v = pmap(_evm_task, tasks, jobs=a.jobs)
        out["fs_%d" % int(fs)] = {"theta_deg": [int(round(np.rad2deg(t))) for t in thetas], "double_shift_evm_db": v[:len(thetas)],
                                  "no_shift_evm_db": v[-2], "single_shift_evm_db": v[-1],
                                  "double_shift_rms_over_theta_db": float(10 * np.log10(np.mean([10 ** (e / 10) for e in v[:len(thetas)]])))}
    res["evm_64qam"] = out
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w") as fh:
        json.dump(res, fh, indent=1)
    print("written", a.out)


if __name__ == "__main__":
    main()

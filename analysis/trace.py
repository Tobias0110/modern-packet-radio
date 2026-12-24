# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Channel-gain traces from the frames of a sounder-v0 run and their use in the rate-control model (task 0014 part 2).

The sounder analysis (`analysis.analyze`) gives one estimate per frame (about 20 ms): the received power `power_db` (sum of the LS tap
powers), the SNR `snr_db` (fitted signal over the residual noise in the signal band = average-power SNR in 34 kHz), and the complex
main tap. Validation on the emulator recordings of task 0011 (true gain known, `analysis.trace_validation`, docs/test-plan.md) showed:

* `snr_db` is a poor amplitude proxy at fading rates of 5 Hz and above (correlation with the true frame power 0.6): the LS estimate
  assumes a static channel over the frame, so the residual contains the intra-frame variation and `snr_db` saturates. The received
  power is not affected (correlation 0.998). The trace therefore uses `power_db` (or |main tap|^2 when only frames without power are
  available) as amplitude and the phase of the main tap.
* The mean SNR cannot be read from the mean of `snr_db` (biased low by the same residual). The noise-equivalent residual
  n_i = P_i / snr_i is thermal noise N plus a non-negative intra-frame term that is exponentially distributed for Rayleigh fading;
  fitting the lower quantiles of n_i with N + mu * (-ln(1 - p)) gives N, and SNR = mean(P) / N.
* Missing frames are filled by Wiener interpolation in the complex plane (Jakes covariance with the Doppler fitted from the
  frame-to-frame correlation) instead of linear interpolation; the filled frames are flagged.

SNR convention. `snr34_db` everywhere here is the average-power SNR in 34 kHz. Es/N0 of the 28.3 ksym/s signal is 0.797 dB more.
sim/ratecontrol.run takes the PEAK-referenced SNR: the average SNR of constellation m is snr_peak - PAPR[m] (PEP-limited transmitter,
the mean power of 16/64-QAM is 1.7 dB below that of QPSK). analysis/link_test (cabled loopback) transmits equal mean power in every mode,
so it zeroes PAPR and passes snr34 directly. Both are correct for their transmitter; `convention="avg"` / `"pep"` selects it.
"""
import contextlib
import csv
import importlib
import os
import pathlib
import sys

import numpy as np

REPO = pathlib.Path(__file__).resolve().parent.parent
PAPR_SOUNDER = 5.41
ES_N0_OFFSET_DB = 10 * np.log10(34000 / 28300)      # Es/N0 at 28.3 ksym/s minus SNR in 34 kHz


# ---------------------------------------------------------------------------------------------------- loading
def load_frames(path):
    """frames.csv (or a run directory) -> dict of arrays: t, counter, crc_ok, snr_db, power_db (nan if the column is missing),
    sinr_eq15_db, h (complex main tap or None)."""
    p = pathlib.Path(path)
    f = p / "frames.csv" if p.is_dir() else p
    rows = list(csv.DictReader(open(f, newline="")))

    def col(k, default=np.nan):
        return np.array([float(r[k]) if r.get(k) not in (None, "") else default for r in rows])
    fr = {"t": col("t_s"), "cfo_hz": col("cfo_hz", 0.0), "snr_db": col("snr_db"), "sinr_eq15_db": col("sinr_eq15_db"), "h": None,
          "counter": col("counter", -1.0).astype(int),
          "crc_ok": np.array([str(r.get("crc_ok", "True")) == "True" for r in rows]),
          "power_db": col("power_db") if "power_db" in rows[0] else np.full(len(rows), np.nan)}
    if "main_tap_re" in rows[0] and "main_tap_im" in rows[0]:
        fr["h"] = col("main_tap_re") + 1j * col("main_tap_im")
    fr["hc"], fr["phase_info"] = coherent_gain(fr)
    return fr


def _coherence(h):
    """|lag-1 complex correlation| of a frame sequence (1 for a static channel, J0(2 pi fd T) for Rayleigh fading, ~0 for random phases)."""
    return float(np.abs(np.mean(h[1:] * np.conj(h[:-1]))) / max(np.mean(np.abs(h) ** 2), 1e-300))


def _smooth(x, w):
    w = int(min(w, (len(x) - 1) // 2)); k = np.ones(2 * w + 1)
    return np.convolve(x, k, mode="same")[:len(x)] if len(k) <= len(x) else np.full(len(x), x.sum())


def coherent_gain(fr, win=500):
    """Complex gain per frame whose phase is coherent from frame to frame (needed for interpolation in the complex plane).
    The main-tap phase in frames.csv is NOT coherent: analysis.analyze derotates every frame with its own CFO estimate against the
    absolute sample index, so the tap carries the channel phase plus 2 pi (f_true - cfo_i) t_c with t_c the frame centre: random from
    frame to frame (lag-1 coherence 0.02 on the emulator recordings). Adding back 2 pi cfo_i t_c (t_c = t_s + frame/2) leaves the channel
    phase plus the carrier phase of the true offset f_true, which is removed with the moving median of cfo_i over +-win
    frames (the slow part of the frame CFOs; their 5 Hz scatter is estimation noise). If that does not give a coherent sequence (lag-1 coherence above 0.3) the
    rotation per frame is taken from the lag-1 complex product (summed over +-win/5 frames) instead. Amplitude: sqrt of the total
    received power (power_db) when available, else |main tap|. Returns (gain, info); info['phase'] is 'corrected' (lag-1 coherence
    above 0.3 and 0.1 above the raw one), else 'raw' and the raw phase is returned."""
    h = fr.get("h")
    if h is None:
        return None, {"phase": "none"}
    t = fr["t"]; pdb = fr["power_db"]
    amp = np.sqrt(10 ** (pdb / 10)) if np.all(np.isfinite(pdb)) else np.abs(h)
    raw = amp * np.exp(1j * np.angle(h))
    info = {"coherence_raw": _coherence(raw), "phase": "raw"}
    if "cfo_hz" not in fr or not np.any(fr["cfo_hz"]) or len(t) < 20:
        return raw, info
    idx, tf, n = frame_grid(t, fr.get("counter"))
    hp = h * np.exp(2j * np.pi * fr["cfo_hz"] * (t + tf / 2))
    P = amp ** 2
    cf = fr["cfo_hz"]
    fh = np.array([np.median(cf[max(0, i - win):i + win + 1]) for i in range(len(cf))])      # window shrinks at the ends
    dt = np.diff(t)
    phi = np.r_[0.0, np.cumsum(2 * np.pi * 0.5 * (fh[1:] + fh[:-1]) * dt)]
    cands = {"cfo": amp * np.exp(1j * (np.angle(hp) - phi))}
    prod = np.where(np.diff(idx) == 1, hp[1:] * np.conj(hp[:-1]), 0)
    om = np.angle(_smooth(prod, max(win // 5, 5)))
    cands["lag1"] = amp * np.exp(1j * (np.angle(hp) - np.r_[0.0, np.cumsum(om * np.diff(idx))]))
    # the CFO-based correction is preferred (independent of the fading); lag-1 maximises the coherence by construction, it is the fallback
    best = "cfo" if _coherence(cands["cfo"]) > max(0.3, info["coherence_raw"] + 0.1) else "lag1"
    info["coherence_corrected"] = _coherence(cands[best]); info["method"] = best
    if info["coherence_corrected"] > max(0.3, info["coherence_raw"] + 0.1):
        info["phase"] = "corrected"
        return cands[best], info
    return raw, info


# ---------------------------------------------------------------------------------------------------- noise and mean SNR
def noise_floor_lin(n_lin, p_lo=0.05, p_hi=0.6):
    """Thermal-noise part of the noise-equivalent residuals n_i (linear): the quantile function of N + X with X exponential
    (intra-frame channel variation of Rayleigh fading) is q(p) = N + mu * (-ln(1 - p)); least-squares fit over p_lo..p_hi.
    For a static channel mu -> 0 and N is the median. Clipped to [0.2 * median, median]."""
    n = np.sort(np.asarray(n_lin, float)); n = n[np.isfinite(n) & (n > 0)]
    if len(n) < 20:
        return float(np.median(n)) if len(n) else np.nan
    p = np.linspace(p_lo, p_hi, 25)
    q = np.quantile(n, p)
    x = -np.log(1 - p)
    A = np.c_[np.ones_like(x), x]
    N, mu = np.linalg.lstsq(A, q, rcond=None)[0]
    med = np.median(n)
    return float(np.clip(N, 0.2 * med, med)) if mu > 0 else float(med)


def mean_snr34_db(power_db_or_lin, snr_db, method="floor", lin=False, meta_noise_db=None):
    """Average-power SNR in 34 kHz of a run.
      floor: mean(P) over the noise floor fitted from P_i / snr_i (default, frames only)
      min1 : same with the 1 % quantile of P_i / snr_i
      snr  : 10 log10 mean(snr_i) (old method; low-biased when the channel varies within a frame)
      meta : mean(P) over meta_noise_db (noise in 34 kHz in the same units as P, e.g. from the recorder's off-signal noise)"""
    P = np.asarray(power_db_or_lin, float) if lin else 10 ** (np.asarray(power_db_or_lin, float) / 10)
    s = 10 ** (np.asarray(snr_db, float) / 10)
    ok = np.isfinite(P) & np.isfinite(s) & (P > 0)
    if method == "snr":
        return float(10 * np.log10(np.mean(s[ok])))
    if method == "meta":
        return float(10 * np.log10(np.mean(P[ok])) - meta_noise_db)
    n = P[ok] / s[ok]
    N = np.quantile(n, 0.01) if method == "min1" else noise_floor_lin(n)
    return float(10 * np.log10(np.mean(P[ok]) / N))


# ---------------------------------------------------------------------------------------------------- frame grid, bridging
def frame_grid(t, counter=None):
    """(grid index per frame, frame period, number of grid points). The index comes from the sequence counter when it is
    consecutive (missing frames are counter gaps), else from the time stamps."""
    t = np.asarray(t, float)
    if counter is not None and len(counter) == len(t) and np.all(np.diff(counter) > 0) and counter[0] >= 0:
        idx = counter - counter[0]
        tf = float(np.polyfit(idx, t, 1)[0]) if len(idx) > 2 else float(np.median(np.diff(t)))
    else:
        tf = float(np.median(np.diff(t)))
        idx = np.round((t - t[0]) / tf).astype(int)
    return idx.astype(int), tf, int(idx[-1]) + 1


def estimate_fd(hg, obs, tf):
    """Doppler (Hz) matched to the frame-to-frame complex correlation of a gain sequence on the frame grid (J0 model, lags 1 and 2)."""
    from scipy.special import j0
    both1 = obs[1:] & obs[:-1]; both2 = obs[2:] & obs[:-2]
    p = np.mean(np.abs(hg[obs]) ** 2)
    if both1.sum() < 10 or p <= 0:
        return 0.0
    r1 = np.real(np.mean(hg[1:][both1] * np.conj(hg[:-1][both1]))) / p
    r2 = np.real(np.mean(hg[2:][both2] * np.conj(hg[:-2][both2]))) / p if both2.sum() > 10 else None
    fds = np.linspace(0.0, 0.5 / tf, 501)
    err = (j0(2 * np.pi * fds * tf) - r1) ** 2
    if r2 is not None:
        err = err + (j0(2 * np.pi * fds * 2 * tf) - r2) ** 2
    return float(fds[np.argmin(err)])


def bridge(hg, obs, tf, method="wiener", fd=None, k=6, noise=1e-3, rng=None):
    """Fill the unobserved points of a complex gain sequence on the frame grid.
    linear: complex linear interpolation. wiener: conditional mean of a Rayleigh process (J0 covariance with Doppler fd, fitted when
    None) given k observed neighbours on each side. sample: a draw from the conditional distribution (keeps the power in a gap)."""
    hg = hg.copy(); n = len(hg); miss = ~obs
    if not miss.any():
        return hg, 0.0
    ii = np.arange(n)
    if method == "linear":
        hg[miss] = np.interp(ii[miss], ii[obs], hg[obs].real) + 1j * np.interp(ii[miss], ii[obs], hg[obs].imag)
        return hg, 0.0
    from scipy.special import j0
    fd = estimate_fd(hg, obs, tf) if fd is None else fd
    rng = rng or np.random.default_rng(1)
    # runs of missing points
    d = np.diff(np.r_[0, miss.astype(int), 0]); starts = np.nonzero(d == 1)[0]; ends = np.nonzero(d == -1)[0]
    oi = np.nonzero(obs)[0]
    scale = np.sqrt(np.mean(np.abs(hg[obs]) ** 2))
    for a, b in zip(starts, ends):
        lo = oi[oi < a][-k:]; hi = oi[oi >= b][:k]
        nb = np.r_[lo, hi]
        if len(nb) == 0:
            continue
        mi = np.arange(a, b)
        Coo = j0(2 * np.pi * fd * tf * np.abs(nb[:, None] - nb[None, :])) + noise * np.eye(len(nb))
        Cmo = j0(2 * np.pi * fd * tf * np.abs(mi[:, None] - nb[None, :]))
        W = Cmo @ np.linalg.inv(Coo)
        mean = W @ hg[nb]
        if method == "sample":
            Cmm = j0(2 * np.pi * fd * tf * np.abs(mi[:, None] - mi[None, :]))
            Cc = (Cmm - W @ Cmo.T + 1e-9 * np.eye(len(mi)))
            L = np.linalg.cholesky(0.5 * (Cc + Cc.T))
            z = (rng.standard_normal(len(mi)) + 1j * rng.standard_normal(len(mi))) / np.sqrt(2)
            mean = mean + scale * (L @ z)
        hg[a:b] = mean
    return hg, fd


# ---------------------------------------------------------------------------------------------------- trace extraction
class Trace:
    """Result of extract(): tg (s, recording time of the frame start), g (1 kHz power gain, mean 1), mean_snr34_db, and the book-keeping."""
    def __init__(self, **kw):
        self.__dict__.update(kw)


def deconvolve_frame(hg, tf, fd, fc_mult=1.3):
    """Undo the 20 ms box average of the per-frame LS estimate (the estimate is the frame mean of the gain, sinc(f T) in frequency, which
    fills the deep fades): inverse sinc up to fc = fc_mult * fd (fd from the frame-to-frame correlation), soft cut-off above."""
    n = len(hg); f = np.fft.fftfreq(n, tf); fc = min(fc_mult * fd, 0.45 / tf)
    if fc < 1.0:
        return hg
    inv = 1.0 / np.maximum(np.sinc(f * tf), 1e-3)
    w = np.where(np.abs(f) < fc, inv, 0.0) + (np.abs(f) >= fc) * np.clip((1.25 * fc - np.abs(f)) / (0.25 * fc), 0, 1) / max(np.sinc(fc * tf), 1e-3)
    return np.fft.ifft(np.fft.fft(hg) * w)


def extract(fr, amp="auto", interp="bandlimited", fill="wiener", fs=1000.0, snr_method="floor", fd=None, phase="auto", deconv=True):
    """Gain trace from the frame dict of load_frames().
    amp: 'auto' (|main tap| when it carries at least 90 % of the received power, else sqrt of the total power), 'power' (power_db),
    'tap' (|main tap|^2), 'snr' (old: snr_db as amplitude).
    interp: 'bandlimited' (polyphase interpolation of the complex gain on the frame grid) or 'linear' (power, linear in time).
    fill: how unobserved grid points are filled ('wiener', 'linear', 'sample'); only frames that were not detected.
    phase: 'auto' (coherent_gain; when the phase stays incoherent the band-limited path falls back to linear interpolation of the power),
    'raw' (main-tap phase of frames.csv as it is, for comparison).
    deconv: undo the frame averaging of the estimates (deconvolve_frame) in the band-limited path.
    The mean SNR (average power in 34 kHz) always comes from the received power and snr_db (mean_snr34_db), whatever amp is."""
    t, snr = fr["t"], fr["snr_db"]
    h = fr.get("h"); pdb = fr.get("power_db")
    have_p = pdb is not None and np.all(np.isfinite(pdb))
    hph = h if phase == "raw" or fr.get("hc") is None else fr["hc"]
    coherent = hph is not None and (phase == "raw" or fr.get("phase_info", {}).get("phase") == "corrected" or _coherence(hph) > 0.3)
    Ppow = 10 ** (pdb / 10) if have_p else (np.abs(h) ** 2 if h is not None else 10 ** (snr / 10))
    if amp == "auto":
        amp = "tap" if (h is not None and have_p and np.mean(np.abs(h) ** 2) >= 0.9 * np.mean(Ppow)) else ("power" if have_p else ("tap" if h is not None else "snr"))
    if amp == "tap" and h is None or amp == "power" and not have_p:
        amp = "tap" if h is not None else "snr"
    P = {"power": Ppow, "tap": np.abs(h) ** 2 if h is not None else None, "snr": 10 ** (snr / 10)}[amp]
    mean_snr = float(10 * np.log10(np.mean(10 ** (snr / 10)))) if amp == "snr" else mean_snr34_db(Ppow, snr, snr_method, lin=True)
    idx, tf, n = frame_grid(t, fr.get("counter"))
    obs = np.zeros(n, bool); obs[idx] = True
    tg = t[0] + np.arange(0, (n - 1) * tf, 1 / fs)
    fd_fit = None
    if interp == "linear" or hph is None or not coherent:
        pg = np.interp(np.arange(n), idx, P)
        g = np.interp(tg, t[0] + tf * np.arange(n), pg)
    else:
        hg = np.zeros(n, complex); hg[idx] = np.sqrt(P) * np.exp(1j * np.angle(hph))
        hg, fd_fit = bridge(hg, obs, tf, fill, fd=fd)
        if deconv:
            fdd = fd_fit if fd_fit else estimate_fd(hg, np.ones(n, bool), tf)
            fd_fit = fd_fit or fdd
            hg = deconvolve_frame(hg, tf, fdd)
        from scipy.signal import resample_poly
        up = int(round(tf * fs))
        hh = resample_poly(hg, up, 1)
        thh = t[0] + (tf / up) * np.arange(len(hh))
        g = np.interp(tg, thh, np.abs(hh) ** 2)
    bridged = np.zeros(len(tg), bool)
    for i in np.nonzero(~obs)[0]:
        bridged |= np.abs(tg - (t[0] + tf * i)) <= tf
    return Trace(tg=tg, g=g / g.mean(), mean_snr34_db=mean_snr, tf=tf, n_frames=int(len(t)), n_grid=int(n), n_missing=int(n - len(t)),
                 missing_idx=np.nonzero(~obs)[0], bridged=bridged, fd_fit=fd_fit, amp=amp,
                 interp=interp if (interp == "linear" or (hph is not None and coherent)) else "linear (phase incoherent)", fill=fill,
                 phase_info=fr.get("phase_info"))


# ---------------------------------------------------------------------------------------------------- alignment and comparison with a known gain
def frame_truth(tg_true, gain, t_frames, lag, t_frame, kind="power"):
    """True frame values from the emulator gain (1 kHz): 'power' = mean |g|^2 over [t + lag, t + lag + t_frame] (what the frame power
    measures), 'complex' = |mean g|^2 over the same window."""
    fs = 1.0 / np.median(np.diff(tg_true)); w = max(1, int(round(t_frame * fs)))
    x = np.abs(gain) ** 2 if kind == "power" else gain
    cs = np.r_[0, np.cumsum(x)]
    a = np.round((np.asarray(t_frames) + lag - tg_true[0]) * fs).astype(int); b = a + w
    out = np.full(len(a), np.nan, dtype=cs.dtype); ok = (a >= 0) & (b < len(cs))
    out[ok] = (cs[b[ok]] - cs[a[ok]]) / w
    return out if kind == "power" else np.abs(out) ** 2


def align(t_frames, p_frames, tg_true, gain, t_frame=0.02, search=(0.0, 6.0), step=0.001, refine=0.0001):
    """Offset (s) between recording time and emulator (TX stream) time: the lag that maximises the correlation of the frame powers
    with the emulator power averaged over the frame (box of t_frame at t + lag). Returns (lag, correlation); resolution 1 ms (the gain log is sampled at 1 kHz; `refine` only places the maximum within a sample)."""
    G = np.abs(gain) ** 2
    pf = np.asarray(p_frames, float)

    def corr(lag):
        x = frame_truth(tg_true, G, t_frames, lag, t_frame)
        m = np.isfinite(x)
        return np.corrcoef(x[m], pf[m])[0, 1] if m.sum() > 10 else -1.0
    lags = np.arange(search[0], search[1], step)
    c = np.array([corr(l) for l in lags])
    l0 = lags[np.argmax(c)]
    fine = np.arange(l0 - step, l0 + step + refine / 2, refine)
    cf = np.array([corr(l) for l in fine])
    return float(fine[np.argmax(cf)]), float(cf.max())


def db(x, floor=1e-12):
    return 10 * np.log10(np.maximum(x, floor))


def compare_traces(g_est, g_true, rel_floor_db=-15.0):
    """Statistics of an estimated gain trace against the true one on the same 1 kHz grid (both mean 1)."""
    n = min(len(g_est), len(g_true)); a = g_est[:n]; b = g_true[:n]
    a = a / a.mean(); b = b / b.mean()
    m = db(b) > rel_floor_db
    out = {"corr_linear": float(np.corrcoef(a, b)[0, 1]), "corr_db": float(np.corrcoef(db(a)[m], db(b)[m])[0, 1]),
           "rms_db_above_floor": float(np.sqrt(np.mean((db(a)[m] - db(b)[m]) ** 2))),
           "bias_db_above_floor": float(np.mean(db(a)[m] - db(b)[m])), "floor_db": rel_floor_db, "share_above_floor": float(m.mean())}
    for q in (1, 5, 10):
        out[f"p{q}_est_db"] = float(np.percentile(db(a), q)); out[f"p{q}_true_db"] = float(np.percentile(db(b), q))
    return out


def fade_stats(g, fs=1000.0, thresholds_db=(-10.0, -20.0)):
    """level crossing rate (1/s, upward crossings) and average fade duration (s) of the power trace g (mean 1, thresholds relative to the mean)."""
    out = {}
    T = len(g) / fs
    for th in thresholds_db:
        below = g < 10 ** (th / 10)
        up = int(np.sum(below[:-1] & ~below[1:]))
        out[f"{th:g}"] = {"lcr_per_s": up / T, "afd_ms": 1e3 * below.mean() / (up / T) if up else None, "share_below": float(below.mean())}
    return out


def rayleigh_lcr_afd(fd, th_db):
    """Rayleigh theory: LCR = sqrt(2 pi) fd rho exp(-rho^2), AFD = (exp(rho^2) - 1) / (rho fd sqrt(2 pi)), rho = amplitude threshold / rms."""
    rho = 10 ** (th_db / 20)
    return float(np.sqrt(2 * np.pi) * fd * rho * np.exp(-rho ** 2)), float(1e3 * (np.exp(rho ** 2) - 1) / (rho * fd * np.sqrt(2 * np.pi)))


# ---------------------------------------------------------------------------------------------------- rate-control model
@contextlib.contextmanager
def ratecontrol_model(convention="pep", base=7075.0):
    """sim/ratecontrol.py (it reads its JSON tables from the current directory, hence the chdir during import). convention 'avg': equal
    mean power in every mode (PAPR terms zero, as analysis/link_test on the cabled loopback); 'pep': peak-power limited transmitter
    (native PAPR). State restored on exit."""
    sim = str(REPO / "sim"); old = os.getcwd()
    if sim not in sys.path:
        sys.path.insert(0, sim)
    os.chdir(sim)
    try:
        rc = importlib.import_module("ratecontrol")
    finally:
        os.chdir(old)
    papr, b0 = dict(rc.PAPR), rc.BASE_RS
    if convention == "avg":
        rc.PAPR.update({k: 0.0 for k in rc.PAPR})
    rc.set_base(base)
    try:
        yield rc
    finally:
        rc.PAPR.update(papr); rc.set_base(b0)


def snr_for_model(snr34_db, convention="pep", tx_offset_db=0.0):
    """The SNR argument of ratecontrol.run for an average-power SNR in 34 kHz: unchanged ('avg') or plus the sounder QPSK PAPR ('pep')."""
    return float(snr34_db + tx_offset_db + (PAPR_SOUNDER if convention == "pep" else 0.0))


def predict_goodput(g, snr34_db, bursts=(512, 2048), strategies=("base", "olla", "genie"), convention="pep", base=7075.0, seconds=None,
                    seeds=(1, 2, 3), tx_offset_db=0.0):
    """Goodput (kbps) of the rate-control model along the gain series g (1 kHz, mean 1, wraps around). Returns {burst: {strategy: kbps}}."""
    T = len(g) / 1000.0 if seconds is None else seconds
    out = {}
    with ratecontrol_model(convention, base) as rc:
        sp = snr_for_model(snr34_db, convention, tx_offset_db)
        for B in bursts:
            out[int(B)] = {s: float(np.mean([rc.run(sp, 0.0, int(B), s, float(T - 1.0), seed=sd, g=g)["goodput_kbps"] for sd in seeds]))
                           for s in strategies}
    return out

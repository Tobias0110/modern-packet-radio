# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Run-level statistics from the per-frame results (task 0002, step 4): fading, Doppler, offsets."""
import numpy as np

FADE_THRESHOLDS_DB = (-10.0, -20.0, -30.0)


def coherent_main_tap(start, cfo_hz, tap, fs8, centre_samples):
    """Main tap made phase-coherent across frames. analysis.analyze derotates every frame with its own fitted CFO at the
    absolute sample index, so frame-to-frame CFO scatter (several Hz) turns into phase jumps that flatten the Doppler
    spectrum. The estimate averages over the frame, so its phase belongs to the frame centre (start + centre_samples);
    undo the derotation there, relative to the median CFO (checked against the emulator's true gain in task 0014)."""
    t_c = (np.asarray(start, float) + centre_samples) / fs8
    cfo = np.asarray(cfo_hz, float)
    return np.asarray(tap, complex) * np.exp(2j * np.pi * (cfo - np.median(cfo)) * t_c)


def fading(t, power_db, thresholds=FADE_THRESHOLDS_DB):
    """Channel power relative to its median: CDF points, level-crossing rate (downward crossings per second) and
    average fade duration (s) for each threshold. t: frame times (s)."""
    rel = np.asarray(power_db) - np.median(power_db)
    dur = t[-1] - t[0] if len(t) > 1 else 0.0
    out = {"cdf_db": np.sort(rel).tolist(), "cdf_p": (np.arange(1, len(rel) + 1) / len(rel)).tolist(), "thresholds": {}}
    for th in thresholds:
        below = rel < th
        down = np.sum(below[1:] & ~below[:-1])
        frac = below.mean()
        lcr = down / dur if dur > 0 else float("nan")
        out["thresholds"][str(th)] = {"fraction_below": float(frac), "lcr_per_s": float(lcr),
                                      "afd_s": float(frac / lcr) if lcr > 0 else None}
    return out


def doppler(t, tap, nfft=None):
    """Doppler spectrum of the complex main-tap time series (one value per frame, frame rate = sampling rate).
    Returns frequency (Hz), normalised power spectrum (dB) and the RMS Doppler spread (Hz)."""
    t, tap = np.asarray(t), np.asarray(tap)
    if len(tap) < 8:
        return None
    dt = np.median(np.diff(t))
    x = tap * np.hanning(len(tap))  # the mean stays: a static path shows as a line at 0 Hz
    nfft = nfft or int(2 ** np.ceil(np.log2(len(x))))
    S = np.abs(np.fft.fftshift(np.fft.fft(x, nfft))) ** 2
    f = np.fft.fftshift(np.fft.fftfreq(nfft, dt))
    p = S / S.sum()
    m1 = np.sum(p * f)
    return {"freq_hz": f.tolist(), "psd_db": (10 * np.log10(S / S.max() + 1e-30)).tolist(),
            "rms_doppler_hz": float(np.sqrt(np.sum(p * (f - m1) ** 2))), "frame_rate_hz": float(1 / dt)}


def offsets(t, cfo_hz, starts, counters, nominal_period):
    """CFO mean and drift (Hz/s); sample-clock offset (ppm) of the recorder relative to the transmitter (positive =
    recorder clock fast) from the frame start spacing against the nominal period. starts: fractional frame starts."""
    t, cfo = np.asarray(t), np.asarray(cfo_hz)
    out = {"cfo_hz_mean": float(cfo.mean()), "cfo_hz_std": float(cfo.std())}
    if len(t) > 2:
        out["cfo_drift_hz_per_s"] = float(np.polyfit(t, cfo, 1)[0])
        slope = np.polyfit(np.asarray(counters, float), np.asarray(starts, float), 1)[0]
        out["sfo_ppm"] = float((slope / nominal_period - 1) * 1e6)
    return out

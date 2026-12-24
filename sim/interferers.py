# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Synthetic interferers for impulse-detector false-alarm tests (task 0024, 5b): complex baseband at fs, centred on f_hz relative
to the wanted channel, mean power 1.0 while on. v1_neighbour, fm_voice, afsk1200, cw; occupied_bandwidth is the test helper."""
from fractions import Fraction
from functools import lru_cache

import numpy as np
from scipy import signal
from scipy.signal import firwin

from modem import fec
from sounder import frame_v1 as F

RATE_LABELS = {"28.3k": 0, "14.15k": 1, "7.08k": 2}
PED_HALF_HZ, INBAND_HZ = 75e3, 34e3     # the measured Lime pedestal reaches about +-75 kHz; in-band density = power / 34 kHz


def _shift(x, fs, f_hz):
    return x * np.exp(2j * np.pi * f_hz / fs * np.arange(len(x))) if f_hz else x


def _fm(m, fs, f_hz, deviation):
    return _shift(np.exp(2j * np.pi * deviation / fs * np.cumsum(m)), fs, f_hz)


@lru_cache(maxsize=None)
def _lp(fs, cutoff, taps=1601, beta=14):
    """Linear-phase low-pass (Kaiser) for the clean up- and down-sampling of the oversampled neighbour; stop band below -130 dB."""
    return firwin(taps, cutoff, window=("kaiser", beta), fs=fs)


def pedestal(n, fs, rng, ped_dbc, mask):
    """TX noise pedestal: complex white noise band-limited to +-75 kHz (brick wall in the FFT domain), switched on where `mask` is true
    (smoothed over 64 samples), with a density ped_dbc dB below the in-band density of a unit-power signal of 34 kHz bandwidth
    (1 / 34 kHz per Hz): total power inside +-75 kHz = 10^(-ped_dbc/10) x 150/34 (unit signal power)."""
    z = rng.standard_normal(n) + 1j * rng.standard_normal(n)             # variance 2: density 2 / fs per Hz
    z = np.fft.ifft(np.fft.fft(z) * (np.abs(np.fft.fftfreq(n, 1 / fs)) <= PED_HALF_HZ))
    z *= np.sqrt(10 ** (-ped_dbc / 10) / INBAND_HZ * fs / 2)
    return z * np.convolve(mask.astype(float), np.ones(64) / 64, "same")


def v1_neighbour(n, fs, f_hz, rng, rate_labels=("28.3k", "14.15k", "7.08k"), duty=0.8, shaping=None, ped_dbc=None, oversample=1):
    """Frame-v1 ladder bursts (random mode and rate) with random gaps (on fraction about duty), unit power while on.
    shaping: frame_v1.Shaping of the bursts (None: today). ped_dbc: TX noise pedestal (see pedestal), None = off, switched on with the
    bursts, centred on the neighbour. oversample > 1: the neighbour is built at oversample x fs (bursts interpolated with an ideal
    low-pass at +-113.2 kHz, pedestal and frequency shift at the high rate) and decimated to fs with a low-pass that is flat to
    +-158 kHz and below -130 dB from 164 kHz, so that nothing above Nyquist aliases into the wanted channel (at an offset of 80 kHz
    the pedestal reaches 155 kHz); at oversample 1 (default) content above fs/2 - offset aliases."""
    fs_hi, n_hi = fs * oversample, n * oversample
    ratio = Fraction(fs_hi / F.FS).limit_denominator(1000)
    y = np.zeros(n_hi, complex)
    on = np.zeros(n_hi, bool)
    pos = int(rng.uniform(0, 0.3) * F.FS * 0.05 * fs_hi / F.FS)
    seq = int(rng.integers(0, 0x10000))
    while pos < n_hi:
        mode = int(rng.integers(len(fec.MODES)))
        rate = F.PAYLOAD_RATES[RATE_LABELS[rate_labels[int(rng.integers(len(rate_labels)))]]]
        h = F.Header(type=F.TYPE_DATA, source=F.CALLSIGN, dest=F.BROADCAST, seq=seq)
        x, _ = F.build_burst(h, F.test_payload(seq, 250), mode, rate, 0.0, 4, shaping)
        if oversample > 1:
            x = signal.resample_poly(x, oversample, 1, window=oversample * _lp(fs_hi, F.FS / 2))
        elif ratio != 1:
            x = signal.resample_poly(x, ratio.numerator, ratio.denominator)
        x = x / np.sqrt(np.mean(np.abs(x) ** 2))
        k = min(len(x), n_hi - pos)
        y[pos:pos + k] = x[:k]
        on[pos:pos + k] = True
        pos += len(x) + int(len(x) * (1 - duty) / duty * rng.uniform(0.5, 1.5))
        seq = (seq + 1) & 0xFFFF
    if ped_dbc is not None:
        y = y + pedestal(n_hi, fs_hi, rng, ped_dbc, on)
    y = _shift(y, fs_hi, f_hz)
    if oversample > 1:
        y = signal.resample_poly(y, 1, oversample, window=_lp(fs_hi, 0.5 * (F.FS / 2 + (F.FS - 17e3))))
    return y


def fm_voice(n, fs, f_hz, rng, deviation=3e3):
    """Narrow-band FM, modulation 300-3000 Hz Gaussian noise with a 4 Hz syllabic envelope, peak deviation about `deviation`."""
    m = signal.sosfilt(signal.butter(4, [300, 3000], "bandpass", fs=fs, output="sos"), rng.standard_normal(n))
    env = np.abs(signal.sosfilt(signal.butter(2, 4, fs=fs, output="sos"), rng.standard_normal(n)))
    m = m * env
    return _fm(np.clip(m / (3 * np.sqrt(np.mean(m ** 2))), -1, 1), fs, f_hz, deviation)


def afsk1200(n, fs, f_hz, rng, deviation=3e3):
    """Bell 202 AFSK (1200/2200 Hz, 1200 baud, continuous phase, random bits) on FM with the given peak deviation."""
    bits = rng.integers(0, 2, n * 1200 // int(fs) + 2)
    f = np.where(bits[(np.arange(n) * 1200 / fs).astype(int)] == 1, 1200.0, 2200.0)
    return _fm(np.sin(2 * np.pi / fs * np.cumsum(f)), fs, f_hz, deviation)


def cw(n, fs, f_hz, rng, wpm=None):
    """Carrier; with wpm random dots and dashes keyed on and off with 5 ms raised-cosine edges."""
    if wpm is None:
        return _shift(np.ones(n, complex), fs, f_hz)
    unit = int(round(1.2 / wpm * fs))
    parts = [np.zeros(unit * 3)]
    while sum(map(len, parts)) < n + 2 * unit:
        for _ in range(int(rng.integers(1, 5))):
            parts += [np.ones(unit * int(rng.choice([1, 3]))), np.zeros(unit)]
        parts.append(np.zeros(2 * unit))
    k = max(int(0.005 * fs), 2)
    w = np.hanning(2 * k + 1)[:2 * k]
    key = np.convolve(np.concatenate(parts), w / w.sum())[k:k + n]
    return _shift(key.astype(complex), fs, f_hz)


def occupied_bandwidth(x, fs, frac=0.99):
    """Bandwidth (Hz) holding `frac` of the power (equal tails cut off)."""
    p = np.abs(np.fft.fft(x * np.hanning(len(x)))) ** 2
    c = np.cumsum(np.fft.fftshift(p))
    c /= c[-1]
    lo, hi = np.searchsorted(c, [(1 - frac) / 2, (1 + frac) / 2])
    return (min(hi, len(c) - 1) - lo) * fs / len(x)

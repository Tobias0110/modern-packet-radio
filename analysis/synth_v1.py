# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Synthetic recordings of frame v1 bursts: multipath, sample-clock and carrier offset, AWGN at a given Es/N0.

Es/N0 refers to the payload data symbols of the burst (header Es for a header-only burst) at the natural scale of
sounder.frame_v1.build_burst; white noise of variance es * fs_out / FS / 10^(Es/N0 / 10) per sample, so that the
unit-energy matched filter output has noise variance 1/(Es/N0) per symbol at Es = 1. Same SFO model as analysis.synth.

line_db (task 0019): a constant complex line at the signal centre (TX LO leak), amplitude line_db dB below the burst power, random
phase from the seed, present in the gaps too. line_at="tx": added to the transmit samples, so it passes the channel (static paths,
emu = sounder.channel_emu.Emulator applied to the whole recording) and fades like the signal; "rx": added after the channel
(receiver-side constant, a leak that does not fade).
"""
import numpy as np
from scipy.interpolate import CubicSpline

from sounder import frame_v1 as F


def multipath(x, paths):
    """paths: list of (delay in samples, complex gain), delays may be fractional; unit total power."""
    p = np.array([g for _, g in paths], complex)
    p /= np.sqrt(np.sum(np.abs(p) ** 2))
    n = len(x) + int(np.ceil(max(d for d, _ in paths))) + 8
    X = np.fft.fft(x, n)
    f = np.fft.fftfreq(n)
    return np.fft.ifft(X * sum(g * np.exp(-2j * np.pi * f * d) for (d, _), g in zip(paths, p)))


def recording(bursts, esn0_db, gap_s=0.02, lead=3000, cfo_hz=0.0, sfo_ppm=0.0, paths=None, fs_out=F.FS, offset_hz=0.0,
              seed=1, per_burst_channel=None, line_db=None, line_at="tx", emu=None):
    """bursts: list of (samples, info) from build_burst. Returns (recording at fs_out, burst start sample indices of
    the first preamble peak in the output at nominal timing)."""
    rng = np.random.default_rng(seed)
    gap = int(round(gap_s * F.FS))
    n = lead + sum(len(x) + gap for x, _ in bursts) + lead
    x = np.zeros(n, complex)
    starts, es, k = [], [], lead
    for b, info in bursts:
        w = multipath(b, paths) if paths else b
        x[k:k + len(w)] += w[:n - k]
        starts.append(k + info["preamble_peak"])
        es.append(info["es_payload"])
        k += len(b) + gap
    es = float(np.mean(es))
    if line_db is not None or emu is not None:
        line = 0.0
        if line_db is not None:
            p_burst = float(np.mean([np.mean(np.abs(b) ** 2) for b, _ in bursts]))
            line = np.sqrt(p_burst * 10 ** (line_db / 10)) * np.exp(2j * np.pi * rng.uniform())
        if line_at == "tx":
            if paths:
                pp = np.array([g for _, g in paths], complex)
                line = line * np.sum(pp) / np.sqrt(np.sum(np.abs(pp) ** 2))   # static paths: the line sees the DC response
            x = x + line
            line = 0.0
        if emu is not None:
            x = emu.process(x)
        x = x + line
    if sfo_ppm or fs_out != F.FS:
        n_out = int(n / F.FS * fs_out * (1 + sfo_ppm * 1e-6)) - 2
        t_out = np.arange(n_out) / (fs_out * (1 + sfo_ppm * 1e-6))
        t_in = np.arange(n) / F.FS
        y = CubicSpline(t_in, x.real)(t_out) + 1j * CubicSpline(t_in, x.imag)(t_out)
    else:
        y, n_out = x, n
    y = y * np.exp(2j * np.pi * (cfo_hz + offset_hz) * np.arange(n_out) / fs_out)
    sigma2 = es * fs_out / F.FS / 10 ** (esn0_db / 10) if esn0_db is not None else 0.0
    if sigma2:
        y = y + np.sqrt(sigma2 / 2) * (rng.standard_normal(n_out) + 1j * rng.standard_normal(n_out))
    return y, starts

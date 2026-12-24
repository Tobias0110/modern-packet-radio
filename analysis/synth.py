# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Synthetic sounder recordings through the ALPINE / STRESS channel models of sim/cmp.py (self-test of task 0002).

Block fading: every frame gets its own Rayleigh draw of the profile; the frames are overlap-added after the channel.
Then carrier offset, sample-clock offset (cubic interpolation onto the recorder's time grid, which may run at
another sample rate) and white noise at a given SNR in the 34 kHz signal band.
"""
import contextlib
import io
import sys
from pathlib import Path

import numpy as np
from scipy.interpolate import CubicSpline

from sounder import common as C
from sounder.frame import frame_symbols
from sounder.pulse import shape

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "sim"))
with contextlib.redirect_stdout(io.StringIO()):
    import cmp  # noqa: E402  (sim/cmp.py prints the profiles when imported)

PROFILES = cmp.PROFILES


def true_rms_delay_s(profile):
    return cmp.rms_ds(PROFILES[profile]) * 1e-6


def recording(profile, n_frames, snr_db, cfo_hz=0.0, sfo_ppm=0.0, fs_out=250e3, cfg=C.FrameConfig(), seed=1,
              sps=C.SPS, emu=None):
    rng = np.random.default_rng(seed)
    fs = cfg.symbol_rate * sps
    flen = C.frame_layout(cfg).length * sps
    tail = C.RRC_SPAN * sps
    x = np.zeros(n_frames * flen + 2 * tail + int(200e-6 * fs) + 64, complex)
    for k in range(n_frames):
        w = shape(frame_symbols(cfg, k), sps)
        if profile:
            d, a = cmp.draw_channel(rng, PROFILES[profile])
            w = cmp.apply_channel(w, fs, d, a)[:len(w) + int(100e-6 * fs)]
        x[k * flen:k * flen + len(w)] += w
    if emu is not None:  # time-continuous fading (sounder.channel_emu.Emulator at fs = symbol rate * sps) on the whole stream
        x = emu.process(x)
    # recorder clock fast by sfo_ppm: sample n is taken at n / (fs_out (1 + sfo)) seconds of transmitter time
    n_out = int((len(x) / fs) * fs_out * (1 + sfo_ppm * 1e-6)) - 2
    t_out = np.arange(n_out) / (fs_out * (1 + sfo_ppm * 1e-6))
    t_in = np.arange(len(x)) / fs
    y = CubicSpline(t_in, x.real)(t_out) + 1j * CubicSpline(t_in, x.imag)(t_out)
    y *= np.exp(2j * np.pi * cfo_hz * np.arange(n_out) / fs_out)
    p_sig = np.mean(np.abs(x[:n_frames * flen]) ** 2)  # average over fades (profiles are normalised to unit power)
    band = cfg.symbol_rate * (1 + C.RRC_ALPHA)
    sigma2 = p_sig * fs_out / band / 10 ** (snr_db / 10)
    y += np.sqrt(sigma2 / 2) * (rng.standard_normal(n_out) + 1j * rng.standard_normal(n_out))
    return y.astype(np.complex64), fs_out

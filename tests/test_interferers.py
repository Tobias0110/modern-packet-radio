# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""sim.interferers: length, power, centre frequency, occupied bandwidth, on fraction."""
import numpy as np
import pytest

from sim import interferers as I

FS = 226400.0
N = int(FS * 1.0)


def centre(x, fs):
    p = np.abs(np.fft.fft(x)) ** 2
    return np.sum(np.fft.fftfreq(len(x), 1 / fs) * p) / np.sum(p)


def on_power(x, fs, blk=0.002):
    b = int(blk * fs)
    p = np.mean(np.abs(x[:len(x) // b * b]).reshape(-1, b) ** 2, axis=1)
    return p, p > 0.3


def make(name, f, rng):
    return {"v1": lambda: I.v1_neighbour(N, FS, f, rng), "fm": lambda: I.fm_voice(N, FS, f, rng),
            "afsk": lambda: I.afsk1200(N, FS, f, rng), "cw": lambda: I.cw(N, FS, f, rng),
            "cwk": lambda: I.cw(N, FS, f, rng, wpm=20)}[name]()


@pytest.mark.parametrize("name", ["v1", "fm", "afsk", "cw", "cwk"])
def test_length_power_centre(name):
    f = 30e3
    x = make(name, f, np.random.default_rng(1))
    assert len(x) == N and x.dtype == np.complex128
    p, on = on_power(x, FS)
    assert on.any() and abs(np.mean(p[on]) - 1) < 0.1
    assert abs(centre(x, FS) - f) < 300


@pytest.mark.parametrize("name", ["fm", "afsk"])
def test_fm_bandwidth_and_constant_envelope(name):
    x = make(name, -20e3, np.random.default_rng(2))
    assert np.allclose(np.abs(x), 1)
    assert I.occupied_bandwidth(x, FS) < 16e3


def test_v1_neighbour_band_and_duty():
    rng = np.random.default_rng(3)
    x = I.v1_neighbour(int(FS * 3), FS, 50e3, rng, duty=0.8)
    p = np.abs(np.fft.fftshift(np.fft.fft(x))) ** 2
    f = np.fft.fftshift(np.fft.fftfreq(len(x), 1 / FS))
    assert p[(f > 30e3) & (f < 70e3)].sum() / p.sum() > 0.99
    _, on = on_power(x, FS)
    assert 0.6 < on.mean() < 0.95


def test_v1_neighbour_other_fs():
    x = I.v1_neighbour(100000, 100e3, -10e3, np.random.default_rng(4), rate_labels=("7.08k",))
    assert len(x) == 100000 and abs(centre(x, 100e3) + 10e3) < 2e3


def test_cw():
    rng = np.random.default_rng(5)
    assert I.occupied_bandwidth(I.cw(N, FS, 5e3, rng), FS) < 100
    x = I.cw(N, FS, 0, rng, wpm=20)
    _, on = on_power(x, FS, 0.001)
    assert 0.2 < on.mean() < 0.8
    assert I.occupied_bandwidth(x, FS) < 1e3

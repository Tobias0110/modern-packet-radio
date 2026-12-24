# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Channel emulator (task 0011): Rayleigh statistics, Doppler spectrum, level crossings, block continuity, taps, determinism."""
import numpy as np
import pytest
from scipy.signal import welch

from sounder.channel_emu import PROFILES, Emulator, emulate_blocks, frac_delay_fir, write_gain_log

FS = 226_400.0


def series(fd, seconds, seed, rate=1000.0, **kw):
    e = Emulator(FS, fd, seed, **kw)
    return e.gain_at(np.arange(int(seconds * rate)) / rate)[:, 0]


def test_unit_mean_power_and_rayleigh_cdf():
    g = np.concatenate([series(13.4, 200, s, rate=20.0) for s in range(8)])
    p = np.abs(g) ** 2
    assert np.mean(p) == pytest.approx(1.0, abs=0.06)
    for x in (0.1, 0.5, 1.0, 2.0, 3.0):  # |g|^2 is exponential with mean 1
        assert np.mean(p < x) == pytest.approx(1 - np.exp(-x), abs=0.03)
    assert np.mean(g.real ** 2) == pytest.approx(0.5, abs=0.04) and abs(np.mean(g)) < 0.05


@pytest.mark.parametrize("fd", [0.5, 5.0, 13.4])
def test_doppler_spectrum_width(fd):
    """Jakes spectrum: rms Doppler spread fd / sqrt(2), no power beyond +-fd."""
    rate = max(20 * fd, 50.0)
    secs = 600 if fd < 1 else 150
    f, s = welch(series(fd, secs, 3, rate=rate), rate, nperseg=int(rate * (60 if fd < 1 else 15)), return_onesided=False)
    f = np.fft.fftshift(f)
    s = np.fft.fftshift(s)
    m = np.sum(s * f) / np.sum(s)
    rms = np.sqrt(np.sum(s * (f - m) ** 2) / np.sum(s))
    assert rms == pytest.approx(fd / np.sqrt(2), rel=0.12)
    assert np.sum(s[np.abs(f) > 1.1 * fd]) / np.sum(s) < 0.02


@pytest.mark.parametrize("fd", [0.5, 5.0, 13.4])
def test_level_crossing_rate(fd):
    """LCR of the envelope at rho = r / r_rms: sqrt(2 pi) fd rho exp(-rho^2) per second."""
    secs, rate = (1500, 100.0) if fd < 1 else (300, 1000.0)
    g = np.abs(series(fd, secs, 5, rate=rate))
    for rho in (0.5, 1.0):
        lvl = rho * np.sqrt(np.mean(g ** 2))
        lcr = np.sum((g[:-1] < lvl) & (g[1:] >= lvl)) / secs
        assert lcr == pytest.approx(np.sqrt(2 * np.pi) * fd * rho * np.exp(-rho ** 2), rel=0.2)


@pytest.mark.parametrize("profile", [None, "ALPINE"])
def test_block_boundaries_do_not_matter(profile):
    rng = np.random.default_rng(0)
    x = rng.standard_normal(30_000) + 1j * rng.standard_normal(30_000)
    ref = Emulator(FS, 13.4, 7, profile=profile).process(x)
    e = Emulator(FS, 13.4, 7, profile=profile)
    cuts = np.cumsum(rng.integers(1, 4000, 30))
    parts = [e.process(b) for b in np.split(x, cuts[cuts < len(x)])]
    assert np.allclose(np.concatenate(parts), ref, atol=1e-12)
    assert e.n == len(x)


def test_deterministic_with_seed():
    x = np.ones(5000, complex)
    a, b = Emulator(FS, 5, 1).process(x), Emulator(FS, 5, 1).process(x)
    c = Emulator(FS, 5, 2).process(x)
    assert np.array_equal(a, b) and not np.allclose(a, c)
    # absolute time: skip() equals processing silence
    e1, e2 = Emulator(FS, 5, 1), Emulator(FS, 5, 1)
    e1.process(np.zeros(20_000, complex))
    e2.skip(20_000)
    assert np.allclose(e1.process(x), e2.process(x))


def test_static_scale_and_log_matches_applied_gain():
    e = Emulator(FS, 5, 1, gain_db=-6.0)
    y = e.process(np.ones(10_000, complex))
    g = e.gain_at(np.arange(10_000) / FS)[:, 0]
    assert np.allclose(y, g)
    g0 = Emulator(FS, 5, 1).gain_at(np.arange(10_000) / FS)[:, 0]
    assert np.allclose(g, g0 * 10 ** (-6 / 20))


@pytest.mark.parametrize("name", ["ALPINE", "STRESS"])
def test_tap_delays_and_powers(name):
    """Static channel (fd 0): the impulse response equals the tap gains at their (fractional) delays."""
    e = Emulator(FS, 0.0, 4, profile=name)
    imp = np.zeros(256, complex)
    imp[0] = 1
    h = e.process(imp)
    g = e.gain_at(0.0)
    assert np.sum(e.power) == pytest.approx(1.0) and np.sum(np.abs(g) ** 2) > 0
    f = np.linspace(-0.15, 0.15, 61)                      # in-band: |f| < 34 kHz of 226 kHz
    expect = sum(gi * np.exp(-2j * np.pi * f * (e.latency + d * 1e-6 * FS)) for gi, d in zip(g, e.delays_us))
    got = np.array([np.sum(h * np.exp(-2j * np.pi * fi * np.arange(256))) for fi in f])
    assert np.max(np.abs(got - expect)) < 0.01 * np.sqrt(np.sum(np.abs(g) ** 2))
    # integer-delay part: the last tap of STRESS at 60 us = 13.58 samples lands between 21 and 22 (latency 8)
    k = np.arange(256)
    c = np.sum(np.abs(h) ** 2 * k) / np.sum(np.abs(h) ** 2)
    assert 8 <= c <= 8 + e.delays_us.max() * 1e-6 * FS


def test_fractional_delay_fir():
    h = frac_delay_fir(0.0)
    assert np.argmax(h) == 8 and h[8] == pytest.approx(1.0)
    h = frac_delay_fir(2.5)
    n = np.arange(len(h))
    assert np.sum(h * n) == pytest.approx(8 + 2.5, abs=1e-3)       # centre of gravity = delay
    assert abs(np.sum(h) - 1) < 1e-12
    tone = np.exp(2j * np.pi * 0.1 * np.arange(200))             # 22 kHz: delayed by exactly 10.5 samples
    y = np.convolve(tone, frac_delay_fir(2.5))[60:140]
    assert np.allclose(y, np.exp(2j * np.pi * 0.1 * (np.arange(60, 140) - 10.5)), atol=2e-3)


def test_profile_mean_power_through_process():
    x = np.exp(2j * np.pi * 0.03 * np.arange(200_000))
    p = [np.mean(np.abs(Emulator(FS, 13.4, s, profile="ALPINE").process(x)) ** 2) for s in range(6)]
    assert np.mean(p) == pytest.approx(1.0, abs=0.3)


def test_emulate_blocks_events_and_log(tmp_path):
    e = Emulator(FS, 5, 1, profile="ALPINE", limit=0.5)
    src = iter([(1, np.ones(1000, complex)), (None, np.zeros(500, complex)), (2, np.ones(2000, complex))])
    out = list(emulate_blocks(src, e))
    assert [t for t, _ in out] == [1, None, 2] and [len(x) for _, x in out] == [1000, 500, 2000]
    assert e.events == [(1, 0, 1000), (2, 1500, 2000)]
    assert e.peak > 0 and e.n_clipped >= 0 and max(np.abs(x).max() for _, x in out) <= 0.5 + 1e-12
    p = write_gain_log(tmp_path / "g.npz", e, rate=1000.0, es_n0_db=12.0)
    z = np.load(p)
    assert z["gain"].shape == (round(3500 / FS * 1000), 3) and list(z["event_tag"]) == ["1", "2"]
    assert z["event_start_s"][1] == pytest.approx(1500 / FS) and float(z["es_n0_db"]) == 12.0 and str(z["profile"]) == "ALPINE"
    assert set(PROFILES) == {"ALPINE", "STRESS"}

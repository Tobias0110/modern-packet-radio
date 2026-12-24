# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0002 self-test: synthetic recordings through ALPINE / STRESS (sim/cmp.py) with carrier and sample-clock
offsets at the limits of the receive chain (+-5 kHz, +-50 ppm), recorded at 250 kS/s."""
import numpy as np
import pytest

from analysis import analyze, chanest, synth
from sounder import common as C

CFG = C.FrameConfig()


def run(profile, snr, cfo, sfo, frames=100, seed=11):
    x, fs = synth.recording(profile, frames, snr, cfo, sfo, cfg=CFG, seed=seed)
    fr, est, fs8 = analyze.analyze(x, fs, 0.0, CFG)
    return fr, est, analyze.summarize(fr, est, fs8, CFG)


@pytest.mark.parametrize("profile,cfo,sfo", [("ALPINE", 5000, 50), ("STRESS", -5000, -50)])
def test_profile_cfo_sfo_recovered(profile, cfo, sfo):
    fr, est, s = run(profile, 15, cfo, sfo)
    assert s["frames"] >= 95
    assert s["crc_ok"] >= 0.6 * s["frames"]  # deep fades lose headers; counters come from the frame grid
    assert [f["counter"] for f in fr] == list(range(fr[0]["counter"], fr[0]["counter"] + len(fr)))
    true = synth.true_rms_delay_s(profile) * 1e6
    assert abs(s["run_delay"]["rms_delay_us"] - true) <= 0.15 * true
    assert abs(np.median([f["cfo_hz"] for f in fr]) - cfo) < 10
    assert abs(s["offsets"]["sfo_ppm"] - sfo) < 10


@pytest.mark.parametrize("profile", ["ALPINE", "STRESS"])
def test_cfo_at_10db(profile):
    fr, est, s = run(profile, 10, -4000, 30, frames=60, seed=5)
    assert abs(np.median([f["cfo_hz"] for f in fr]) - (-4000)) < 10


def test_flat_channel_single_tap():
    fr, est, s = run(None, 30, 2000, 20, frames=40)
    assert s["crc_ok"] == s["frames"] >= 38
    assert s["run_delay"]["rms_delay_us"] < 1.0
    assert np.nanmedian([f["rms_delay_s"] for f in fr]) * 1e6 < 6.0  # per-frame figure: coarse at 34 kHz (README)
    assert s["sinr_eq15_db"][50] > 25
    assert abs(s["offsets"]["sfo_ppm"] - 20) < 2


def test_estimator_two_paths():
    w, p0 = chanest.known_waveform(CFG, 5)
    d, a = np.array([0, 30e-6]), np.array([1, 0.8 * np.exp(1j)])
    y = synth.cmp.apply_channel(w, CFG.symbol_rate * C.SPS, d, a)[:len(w) + 200]
    est = chanest.estimate(y, p0, CFG, 5)
    f = np.arange(-13e3, 13.1e3, 1e3)
    h_est = np.exp(-2j * np.pi * f[:, None] * est["delay_s"][None, :]) @ est["h"]
    h_true = (a[None, :] * np.exp(-2j * np.pi * f[:, None] * d[None, :])).sum(1)
    assert np.max(np.abs(h_est - h_true)) < 0.01
    assert est["snr_db"] > 40


@pytest.mark.parametrize("cfo", [10e3, -10e3])
def test_cfo_10khz(cfo):
    """Task 0009 part 4: the RTL-SDR alone is about -4.5 kHz off at 145 MHz; the coarse search must cover +-10 kHz."""
    fr, est, s = run(None, 15, cfo, 31, frames=30, seed=7)
    assert s["frames"] >= 28
    assert abs(np.median([f["cfo_hz"] for f in fr]) - cfo) < 10

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Burst search v2 (task 0036): streaming building blocks, the switch, and detection across the CFO range."""
import sys
from pathlib import Path

import numpy as np
import pytest
from scipy.signal import resample_poly

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "sim"))

from analysis import rx_v1, rx_v1_search as V, rx_v1_sync as S  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402
import impulse_sim as IS  # noqa: E402


def _signal(cfo, snr=3.0, mode="QPSK 1/2", rate="7.08k", seed=5):
    rng = np.random.default_rng(seed)
    s = IS.wanted(mode, rate, 77)
    pad = int(0.03 * F.FS)
    n = max(len(s) + 2 * pad, int(0.25 * F.FS))
    x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    x[pad:pad + len(s)] += np.sqrt(10 ** (snr / 10) * IS.NOISE34) * s * np.exp(2j * np.pi * cfo * np.arange(len(s)) / F.FS)
    return x, pad + S.RRC_DELAY


def test_decimator_matches_resample_poly_and_block_form():
    rng = np.random.default_rng(1)
    y = rng.standard_normal(40000) + 1j * rng.standard_normal(40000)
    z = V.decimate(y)
    assert np.allclose(z, resample_poly(y, 1, 4), atol=1e-12)
    d, parts, i = V.Decimator(), [], 0
    while i < len(y):
        k = int(rng.integers(1, 3000))
        parts.append(d.process(y[i:i + k]))
        i += k
    zz = np.concatenate(parts)
    assert len(zz) == len(z) - 10 and np.allclose(zz, z[:len(zz)], atol=1e-12)


def test_rotator_exact_at_large_stream_positions():
    m0 = 10 ** 11
    r = V.rotator(5000, 9000.0, m0)
    k = np.arange(5000)
    ref = np.exp(-2j * np.pi * ((9000 * (m0 + k)) % int(V.FSD)) / V.FSD)
    assert np.abs(r - ref).max() < 1e-9


def test_window_edges_match_energy_steps_on_noise():
    rng = np.random.default_rng(2)
    y = (rng.standard_normal(300000) + 1j * rng.standard_normal(300000)) / np.sqrt(2)
    assert V.window_edges(V.decimate(y)) == S.energy_steps(y)


def test_default_is_v2_and_v1_selectable():
    x, _ = _signal(2500.0)
    assert S.METHOD == "v2"
    assert S.detect(x) == V.detect(x) == S.detect(x, method="fast")
    assert S.detect(x, method="v1") != [] and S.detect(x, method="v1") is not None


@pytest.mark.parametrize("cfo", [0.0, 1500.0, -4480.0, 7525.0, -10500.0, 13000.0, -13000.0])
def test_fast_finds_burst_across_cfo_range(cfo):
    x, n0 = _signal(cfo)
    c = V.detect(x)
    assert len(c) == 1
    best = c[0]["cells"][0]
    assert abs(best["n0"] - n0) <= 2 * F.BASE_SPS and abs(best["cfo_hz"] - cfo) < 60 and best["rho"] > 0.5
    bs = rx_v1.receive(x, detect_kwargs={"method": "fast"})
    assert len(bs) == 1 and bs[0]["pay_ok"] and bs[0]["bit_errors"] == 0


def test_fast_noise_only_no_candidates_and_cheap():
    rng = np.random.default_rng(3)
    y = (rng.standard_normal(int(2 * F.FS)) + 1j * rng.standard_normal(int(2 * F.FS))) / np.sqrt(2)
    V.OPS.clear()
    assert V.detect(y) == []
    per_edge = V.OPS["fft_points"] / max(V.OPS["edges"], 1)
    assert per_edge < 200e3

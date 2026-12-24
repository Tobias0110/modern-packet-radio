# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""sounder.rxcheck on synthetic recordings: offset, phase, delay, noise."""
import numpy as np
import pytest

from sounder import common as C
from sounder.pulse import sounder_blocks
from sounder.rxcheck import check


@pytest.mark.parametrize("mod,offset,cfo", [("qpsk", 50e3, 0.0), ("16qam", 50e3, 120.0), ("64qam", -30e3, -80.0)])
def test_rxcheck_recovers_frames(mod, offset, cfo):
    cfg = C.FrameConfig(modulation=mod)
    fs = C.SYMBOL_RATE * C.SPS
    g = sounder_blocks(cfg, -20.0, start_counter=500, frames=12)
    x = np.concatenate([b for _, b in g])
    x = np.r_[np.zeros(1234, complex), x]  # unknown start
    n = np.arange(len(x))
    rng = np.random.default_rng(1)
    x = x * np.exp(1j * (2 * np.pi * (offset + cfo) * n / fs + 0.7))
    x += 10 ** (-55 / 20) * (rng.standard_normal(len(x)) + 1j * rng.standard_normal(len(x))) / np.sqrt(2)
    r = check(x.astype(np.complex64), fs, offset, cfg)
    assert r["crc_ok"] == 12 and r["counters_consecutive"]
    assert [f["counter"] for f in r["per_frame"]][0] == 500
    assert r["callsigns"] == ["OE3TEC"]
    assert r["snr_db_median"] > 25
    assert abs(r["residual_cfo_hz_median"] - cfo) < 10

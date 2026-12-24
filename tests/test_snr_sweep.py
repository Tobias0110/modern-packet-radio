# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0007: theory curves, error counting and the reference Es/N0 on synthetic flat-channel recordings."""
import numpy as np
import pytest

from analysis import analyze, snr_sweep as S, synth
from sounder import common as C
from sounder.frame import frame_symbols


def test_theory_known_values():
    ser, ber = S.theory("qpsk", 10.0)
    assert ser == pytest.approx(1.5648e-3, rel=1e-3)  # 2Q(sqrt(10)) - Q(sqrt(10))^2
    assert ber == pytest.approx(7.827e-4, rel=1e-3)
    assert S.theory_threshold("16qam", 1e-3) == pytest.approx(17.63, abs=0.02)
    assert S.theory_threshold("64qam", 1e-2) == pytest.approx(22.05, abs=0.02)


def test_measured_threshold_interpolates():
    x = [10, 12, 14]
    assert S.measured_threshold(x, [1e-1, 1e-2, 1e-4], 1e-3) == pytest.approx(13.0)
    assert S.measured_threshold(x, [1e-1, 1e-2, 1e-2], 1e-3) is None


@pytest.mark.parametrize("mod", list(C.MODULATIONS))
def test_counter_from_payload(mod):
    cfg = C.FrameConfig(modulation=mod)
    assert [analyze.counter_from_payload(frame_symbols(cfg, c), cfg) for c in (0, 5, 1234)] == [0, 5, 1234]


@pytest.mark.parametrize("mod,snr", [("qpsk", 7.0), ("16qam", 15.0), ("64qam", 22.0)])
def test_reference_esn0_and_ser(mod, snr):
    cfg = C.FrameConfig(modulation=mod)
    x, fs = synth.recording(None, 40, snr, 1500, 10, cfg=cfg, seed=3)
    r = S.evaluate(x, fs, 0.0, cfg)
    esn0 = snr + 10 * np.log10(1 + C.RRC_ALPHA)  # synth defines the SNR in the (1 + alpha) Rs band
    assert r["frames"] >= 37
    assert abs(r["esn0_ref_db"] - esn0) < 0.3
    # single-tap SER follows theory at its own SINR (Gaussian errors, counting is right)
    assert r["ser_1tap"] == pytest.approx(S.theory(mod, r["sinr_1tap_pooled_db"])[0], rel=0.3)


def test_low_snr_counters_without_header():
    cfg = C.FrameConfig()
    x, fs = synth.recording(None, 30, 2.0, 0, 0, cfg=cfg, seed=4)
    fr, _, _ = analyze.analyze(x, fs, 0.0, cfg)
    assert len(fr) >= 25 and sum(f["crc_ok"] for f in fr) < len(fr)
    assert [f["counter"] for f in fr] == list(range(fr[0]["counter"], fr[0]["counter"] + len(fr)))

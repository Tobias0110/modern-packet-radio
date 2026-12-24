# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0092 A: the receiver DC removal of the reference receiver (analysis/rx_dc.py stage (a), analysis/rx_v1.py DC_REMOVE / DC_FIT)."""
import numpy as np
import pytest

from analysis import rx_dc as DC
from analysis import rx_v1, rx_v1_eq as EQ, synth_v1
from sounder import frame_v1 as F


def feed(r, c, first, n, block=3000, lag=26 * DC.DC_CHUNK):
    for a in range(first, first + n, block):
        m = min(block, first + n - a)
        y = r.subtract(np.full(m, c, np.complex64), a)
        r.accumulate(y, a)
        r.commit(a + m - lag)


def test_startup_mean_of_the_first_chunks():
    r = DC.DcRemover()
    c = np.complex64(0.003 - 0.002j)
    y = r.subtract(np.full(8 * DC.DC_CHUNK, c, np.complex64), 0)
    assert y[DC.DC_CHUNK - 1] == c                                         # no estimate during the first chunk
    assert abs(y[DC.DC_CHUNK]) < 1e-9                                      # from the second chunk on: the first chunk's mean
    assert abs(r.estimate() - complex(c)) < 1e-9


def test_startup_takes_the_quietest_chunk_not_a_burst_at_the_stream_start():
    """A burst in the first chunks raises their variance: the start-up estimate is the mean of the quietest chunk (the line alone)."""
    rng = np.random.default_rng(5)
    n = 30 * DC.DC_CHUNK
    line = 0.01 + 0.004j
    x = line + (rng.standard_normal(n) + 1j * rng.standard_normal(n)) * 0.01
    x[:3 * DC.DC_CHUNK] += (rng.standard_normal(3 * DC.DC_CHUNK) + 1j * rng.standard_normal(3 * DC.DC_CHUNK)) * 0.3 + 0.05   # a burst with a mean of its own
    r = DC.DcRemover()
    r.subtract(x.astype(np.complex64), 0)
    assert abs(r.estimate() - line) < 3 * 0.01 / np.sqrt(DC.DC_CHUNK)
    assert abs(DC.startup_estimate(x) - line) < 3 * 0.01 / np.sqrt(DC.DC_CHUNK)
    assert abs(np.mean(x[:4 * DC.DC_CHUNK]) - line) > 0.03               # the plain mean of the first chunks would carry the burst


def test_excluded_burst_does_not_move_the_estimate():
    r = DC.DcRemover()
    idle, burst = np.complex64(0.002 + 0.001j), np.complex64(0.5 - 0.3j)
    feed(r, idle, 0, 200 * DC.DC_CHUNK)
    assert abs(r.estimate() - complex(idle)) < 1e-7
    r.exclude(200 * DC.DC_CHUNK, 300 * DC.DC_CHUNK)
    feed(r, burst, 200 * DC.DC_CHUNK, 100 * DC.DC_CHUNK)
    feed(r, idle, 300 * DC.DC_CHUNK, 100 * DC.DC_CHUNK)
    assert abs(r.estimate() - complex(idle)) < 1e-6
    assert r.stats["skipped"] >= 100 and r.stats["late"] == 0


def test_blanked_samples_are_neutral():
    r = DC.DcRemover()
    c = np.complex64(0.004)
    feed(r, c, 0, 100 * DC.DC_CHUNK, block=2048)
    before = r.estimate()
    r.subtract(np.full(DC.DC_CHUNK, c + np.complex64(0.9 + 0.9j), np.complex64), 100 * DC.DC_CHUNK)
    r.accumulate(np.zeros(DC.DC_CHUNK, np.complex64), 100 * DC.DC_CHUNK)       # the blanker zeroed the impulse
    r.commit(101 * DC.DC_CHUNK)
    assert abs(r.estimate() - before) < 1e-9


def test_time_constant_after_a_step():
    r = DC.DcRemover()
    k = DC.DC_TAU_CHUNKS
    feed(r, np.complex64(0.001), 0, 2 * k * DC.DC_CHUNK, block=DC.DC_CHUNK, lag=0)
    feed(r, np.complex64(0.002), 2 * k * DC.DC_CHUNK, k * DC.DC_CHUNK, block=DC.DC_CHUNK, lag=0)
    assert abs((0.002 - r.estimate().real) / 0.001 - (1 - 1 / k) ** k) < 1e-6
    assert DC.DC_TAU_CHUNKS == round(DC.DC_TAU_S * DC.FS / DC.DC_CHUNK)


def test_held_frontier_drops_the_oldest():
    r = DC.DcRemover()
    for k in range(DC.DC_RING + 100):
        y = r.subtract(np.full(DC.DC_CHUNK, 0.001, np.complex64), k * DC.DC_CHUNK)
        r.accumulate(y, k * DC.DC_CHUNK)
        r.commit(0)
    assert r.stats["dropped"] == 100
    r.commit((DC.DC_RING + 100) * DC.DC_CHUNK)
    assert r.stats["folded"] == DC.DC_RING


def test_contiguity_is_checked():
    r = DC.DcRemover()
    r.subtract(np.zeros(16, np.complex64), 0)
    with pytest.raises(AssertionError):
        r.subtract(np.zeros(16, np.complex64), 100)
    with pytest.raises(AssertionError):
        r.accumulate(np.zeros(16, np.complex64), 8)


def test_remove_batch_takes_the_line_away_and_skips_the_ranges():
    rng = np.random.default_rng(5)
    n = 400_000
    y = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) * 0.01 + (0.05 - 0.02j)
    y[100_000:200_000] += 0.3                     # a "burst" of another mean, excluded
    out, r = DC.remove_batch(y, [(100_000 - DC.DC_GUARD, 200_000 + DC.DC_GUARD)])
    assert abs(r.estimate() - (0.05 - 0.02j)) < 2e-4
    assert abs(np.mean(out[250_000:]) ) < 2e-4
    assert r.stats["skipped"] > 90


def test_dc_clean_rows_is_the_joint_model():
    """R w + d u = (R - c U) w: the cleaned rows with the tap weights give the output of the joint fit."""
    rng = np.random.default_rng(2)
    n, p, step = 50, 9, 16
    R = rng.standard_normal((n, p)) + 1j * rng.standard_normal((n, p))
    w = np.r_[rng.standard_normal(p) + 1j * rng.standard_normal(p), 0.3 - 0.2j]
    pos = 100.0 + 32.5 * np.arange(n)
    wdc = 2 * np.pi * 1700.0 / F.FS
    u = np.exp(-1j * wdc * pos)
    Rc, wt = rx_v1.dc_clean_rows(R, w, pos, wdc, step)
    assert np.allclose(Rc @ wt, R @ w[:p] + w[p] * u, atol=1e-10)
    R0, w0 = rx_v1.dc_clean_rows(R, np.r_[w[:p], 0.0], pos, wdc, step)    # weight 0: rows unchanged
    assert R0 is R and len(w0) == p


def test_train_select_with_a_dc_column_chooses_it_only_when_needed():
    rng = np.random.default_rng(4)
    rows, p = 120, 9
    b = np.exp(1j * (np.pi / 4 + np.pi / 2 * rng.integers(4, size=rows)))
    h = np.zeros(p, complex)
    h[4] = 0.02
    R = np.outer(b, h) + (rng.standard_normal((rows, p)) + 1j * rng.standard_normal((rows, p))) * 0.002
    u = np.exp(-1j * 0.05 * np.arange(rows))
    w0, _, _ = EQ.train_select(R, b, None, const=u)
    w1, _, _ = EQ.train_select(R + 0.01 * u[:, None], b, None, const=u)
    assert w0[p] == 0 and w1[p] != 0


def _bursts(mode="64-QAM 5/6", n=3, seed=3):
    return [F.build_burst(F.Header(source="OE3TEC", seq=seed + i), F.test_payload(seed + i, 250), mode, 28300) for i in range(n)]


def _receive(y, remove, fit):
    old = rx_v1.DC_REMOVE, rx_v1.DC_FIT
    rx_v1.DC_REMOVE, rx_v1.DC_FIT = remove, fit
    try:
        return [b for b in rx_v1.receive(y) if b["hdr_ok"]]
    finally:
        rx_v1.DC_REMOVE, rx_v1.DC_FIT = old


def test_receiver_line_is_removed_by_the_stage_and_the_fit():
    """A line at the receiver's DC 10 dB above the burst (the HAT's own DC is about +6 dBc at the 64-QAM 5/6 threshold): lost without, decoded with."""
    bursts = _bursts()
    y, _ = synth_v1.recording(bursts, 30.0, seed=3, cfo_hz=1500.0, lead=30000)
    p = float(np.mean([np.mean(np.abs(b) ** 2) for b, _ in bursts]))
    y = y + np.sqrt(p * 10.0) * np.exp(0.9j)             # at 0 Hz of the receiver's stream (synth_v1's line_at="rx" is before the carrier offset)
    assert not any(b["pay_ok"] for b in _receive(y, False, False))
    got = _receive(y, True, True)
    assert len(got) == 3 and all(b["pay_ok"] for b in got)


def test_dc_free_stream_decodes_as_before():
    y, _ = synth_v1.recording(_bursts("16-QAM 3/4", n=4), 16.0, seed=7, cfo_hz=-900.0, lead=30000)
    off, on = _receive(y, False, False), _receive(y, True, True)
    assert [b["pay_ok"] for b in on] == [b["pay_ok"] for b in off]
    assert [b["bit_errors"] for b in on] == [b["bit_errors"] for b in off]
    assert abs(np.median([b["sinr_pay_db"] for b in on if b["pay_ok"]]) - np.median([b["sinr_pay_db"] for b in off if b["pay_ok"]])) < 0.1   # DC_FIT_TOL 0 (owner, update 81): the column is chosen on noise, up to 0.05 dB (here 0.053); outcomes and bit errors stay equal

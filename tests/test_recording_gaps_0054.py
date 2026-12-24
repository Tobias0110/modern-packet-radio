# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis.recording_gaps_0054: stale-buffer (replay) scan and burst checks on synthetic data."""
import numpy as np

from analysis.recording_gaps_0054 import burst_checks, replay_scan

B = 4096  # small buffer for the test; the real one is 131072 / decimation


def _stream(tmp_path, replay, nbuf=80):
    rng = np.random.default_rng(3)
    x = (rng.standard_normal(nbuf * B) + 1j * rng.standard_normal(nbuf * B)).astype(np.complex64) + 0.5
    if replay:   # every 3rd buffer from buffer 20 on is replaced by the one 15 buffers earlier
        for i in range(20, nbuf, 3):
            x[i * B:(i + 1) * B] = x[(i - 15) * B:(i - 14) * B]
    p = tmp_path / "t.cf32"
    x.tofile(p)
    return p


def test_replay_detected(tmp_path):
    r = replay_scan(_stream(tmp_path, True), buf=float(B), blocks=60, n=1024, max_k=20)
    assert 0.15 < r["stale_fraction"] < 0.6 and 15 in r["matches_by_lag_buffers"]


def test_clean_stream_no_replay(tmp_path):
    r = replay_scan(_stream(tmp_path, False), buf=float(B), blocks=60, n=1024, max_k=20)
    assert r["stale_blocks"] == 0


def _row(seq, t, ok=True, hdr=30.0, pay=29.0, pay_ok=True, mode="QPSK 1/2"):
    return {"hdr_ok": ok, "pay_ok": pay_ok, "seq": seq, "t_s": t, "sinr_hdr_db": hdr, "sinr_pay_pilot_db": pay, "mode_name": mode,
            "rate": "28.3k", "length": 254}


def test_burst_checks():
    clean = [_row(i, 0.1 * i) for i in range(20)]
    c = burst_checks(clean)
    assert c["seq_repeated_at_other_times"] == 0 and c["seq_backward_steps"] == 0 and c["pairs_spacing_off_gt_0.5ms"] == 0
    bad = clean + [_row(5, 3.0, pay_ok=False, pay=2.0)]
    b = burst_checks(bad)
    assert b["seq_repeated_at_other_times"] == 1 and b["seq_backward_steps"] == 1
    assert b["pay_fail_at_hdr_sinr_gt_25"] == 1 and b["pilot_drop_gt_15_db"] == 1
    shifted = [_row(i, 0.1 * i + (0.0655 if i == 7 else 0)) for i in range(20)]
    assert burst_checks(shifted)["pairs_spacing_off_gt_0.5ms"] == 2

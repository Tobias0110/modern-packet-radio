# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis.drive_test (task 0023): ladder mapping, gap mask, loss stretches, header limit, impulse statistics (synthetic inputs)."""
import numpy as np

from analysis import drive_test as D


def _row(seq, t, status="found", power=-100.0, noise=-110.0, mode="QPSK 1/2", rate="28.3k", pay_ok=True, dur=0.1):
    return {"seq": seq, "t_s": t, "dur_s": dur, "status": status, "power_dbm": power, "noise_dbm": noise, "snr_db": power - noise,
            "snr_hdr_db": power - noise, "mode": mode, "rate": rate, "pay_ok": pay_ok, "dist_m": 1000.0, "speed_mps": 0.0}


def test_ladder_mapping_matches_the_transmitter():
    assert D.mode_rate(0)[:2] == ("QPSK 1/2", "28.3k")
    assert D.mode_rate(10)[:2] == ("QPSK 2/3", "28.3k")
    assert D.mode_rate(110)[:2] == ("QPSK 1/2", "14.15k")
    assert D.mode_rate(326)[:2] == ("64-QAM 5/6", "7.08k")   # first burst of the Site A recording
    assert D.mode_rate(330)[:2] == ("QPSK 1/2", "28.3k")


def test_gap_mask_covers_only_the_gaps():
    rows = [_row(i, 0.12 * i, dur=0.1) for i in range(5)]
    n = int(0.6 / D.BLOCK_S)
    m = D.gap_mask(rows, n)
    t = np.arange(n) * D.BLOCK_S
    for r in rows:
        assert not m[(t >= r["t_s"]) & (t < r["t_s"] + r["dur_s"])].any()
    assert m.sum() > 0


def test_loss_stretches_power_drop_and_no_drop():
    rows = [_row(i, 0.1 * i) for i in range(30)]
    for i in range(10, 14):
        rows[i] |= {"status": "lost", "power_dbm": -106.0}   # fade, still 3 dB above the noise
    for i in range(20, 23):
        rows[i] |= {"status": "header failed"}             # full power, not decoded
    st = D.loss_stretches(rows)
    assert [s["bursts"] for s in st] == [4, 3]
    assert st[0]["power_drop_db"] == 6.0 and st[0]["kind"].startswith("fade")
    assert st[1]["power_drop_db"] == 0.0 and st[1]["kind"].startswith("signal present")
    rows[10]["power_dbm"] = rows[11]["power_dbm"] = rows[12]["power_dbm"] = rows[13]["power_dbm"] = -111.0
    assert D.loss_stretches(rows)[0]["kind"].startswith("signal below the noise")
    assert st[1]["header_failed"] == 3


def test_header_limit_counts():
    rows = [_row(i, 0.1 * i, power=-110 + i % 10, status="found" if i % 10 >= 3 else "lost") for i in range(100)]
    h = D.header_limit(rows)
    assert h["28.3k"]["0"] == {"sent": 10, "header_ok": 0, "lost_completely": 10}
    assert h["28.3k"]["5"]["header_ok"] == 10
    assert h["all_snr_0_6_db"] == {"sent": 60, "header_ok": 30, "lost_completely": 30}


def test_impulses_rate_period_and_failure_split():
    t = np.arange(0.0, 20.0, 0.0922)
    scan = {"impulses": np.c_[t, np.full(len(t), 20.0)], "duration_s": 20.0}
    rows = [_row(i, 0.05 + 0.2 * i, dur=0.03, pay_ok=True) for i in range(100)]
    for r in rows:
        r["per_awgn"] = 0.0
        hit = np.any((t >= r["t_s"]) & (t <= r["t_s"] + r["dur_s"]))
        r["pay_ok"] = not hit
    out = D.impulses(scan, rows)
    assert abs(out["per_s"] - len(t) / 20.0) < 1e-9
    assert abs(out["period"]["period_s"] - 0.0922) < 0.0005 and out["period"]["coherence"] > 0.95
    a = out["awgn_clean_modes"]["all"]
    assert a["with_impulse"]["per"] == 1.0 and a["without_impulse"]["per"] == 0.0

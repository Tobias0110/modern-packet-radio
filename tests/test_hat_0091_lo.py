# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0091 L: the pure parts of bench/hat_0091_lo.py (no board): metrics, trimming, the limits of every state, the RX gain choice."""
import numpy as np

from bench import hat_0089 as H
from bench import hat_0091_lo as L

RATE = L.RATE


def _noise(n, dbfs_hz, rng):
    s = np.sqrt(10 ** (dbfs_hz / 10) * RATE / 2)
    return (rng.standard_normal(n) + 1j * rng.standard_normal(n)) * s


def test_metrics_dc_line_floor():
    rng = np.random.default_rng(91)
    n = 2 * RATE
    x = 0.01 + 0.001 * np.exp(2j * np.pi * 20000 / RATE * np.arange(n)) + _noise(n, -120.0, rng)
    m = L.capture_metrics(x, 20000.0)
    assert abs(m["dc_dbfs"] + 40.0) < 0.2
    assert abs(m["line_dbfs"] + 60.0) < 0.2
    assert abs(m["floor_dbfs_hz"] + 120.0) < 0.3
    assert m["flatness_db"] < 1.5


def test_trim_drops_start_and_tail_after_file():
    x = np.arange(int(10.06 * RATE))
    y = L.trim(x, 10.0)
    assert y[0] == int(0.1 * RATE)
    assert y[-1] == int(9.95 * RATE) - 1
    z = L.trim(x, None)
    assert z[-1] == len(x) - int(0.05 * RATE) - 1


def test_every_state_within_the_limits():
    c0 = H.stored_c0(H.BOARD_ID)
    for name, st in L.STATES.items():
        p = L.pred_j2(st, c0)
        if p is None:
            continue
        assert p <= L.J2_TARGET_DBM, name
        assert p - L.PADS_DB <= L.T.J1_LIMIT_DBM, name


def test_rx_choice_weak_gain_for_floor_and_corrected():
    c0 = H.stored_c0(H.BOARD_ID)
    assert L.rx_for(L.STATES["A"], c0) == L.RX_WEAK
    assert L.rx_for(L.STATES["C"], c0) == L.RX_WEAK
    assert L.rx_for(L.STATES["E"], c0) == L.RX_E
    lna, pga = L.rx_for(L.STATES["D7u"], c0)
    assert H.rx_prediction([H.lo_j2_dbm((3, 7), 0j)], False, lna, pga)["peak_dbfs"] <= L.RX_IDLE_TARGET_DBFS


def test_summary_refers_to_j1():
    rows = [{"dc_dbfs": -50.0, "floor_dbfs_hz": -120.0, "floor_mean_dbfs_hz": -119.0, "flatness_db": 1.0, "peak_fs": 0.01,
             "psd_1khz_dbfs_hz": {0: -120.0}}]
    s = L.summarise_state(rows, (1, 15), 0.0)
    assert abs(s["floor_j1_dbm_hz"] - (-120.0 + L.j1_dbm_per_dbfs((1, 15)))) < 1e-9
    assert abs(L.j1_dbm_per_dbfs((1, 15)) - H.CABLE_FS_J1_DBM) < 1e-9

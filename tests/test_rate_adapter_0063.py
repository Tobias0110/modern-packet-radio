# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Rate adapters of task 0063 (192 <-> 226.4 kS/s polyphase, Kaiser beta 9, 16 taps per phase): response, delay, EVM floor."""
import numpy as np

from analysis import rate_adapter_0063 as R


def test_response_and_delay():
    rx, tx = R.metrics("rx"), R.metrics("tx")
    for m in (rx, tx):
        assert m["ripple_pp_db"] < 0.01 and m["stop_from_209k_db"] > 95
    assert abs(rx["delay_samples_io"] - 8.0) < 0.01 and abs(tx["delay_samples_core"] - 8.0) < 0.01
    assert abs(rx["delay_s"] * 1e6 - 41.66) < 0.01 and abs(tx["delay_s"] * 1e6 - 35.33) < 0.01


def test_sine_gain_and_rate():
    n = 283 * 40
    t = np.arange(n) / R.FS_IO
    y = R.adapter(np.exp(2j * np.pi * 10e3 * t), "rx")
    assert len(y) == n * 283 // 240
    assert abs(np.abs(y[3000:-3000]).mean() - 1) < 1e-3


def test_evm_floor_chain():
    x, _ = R.test_burst(250)
    assert R.direct_evm(x, "both")["inband_17k"] > 90          # far above the 35-40 dB cap


def test_receiver_unchanged():
    r = R.receiver_sinr(None, chains=("ref", "both"), nbursts=1)
    assert r["both"]["n_ok"] == 1 and abs(r["both"]["sinr_pay_db"] - r["ref"]["sinr_pay_db"]) < 0.2

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0067 item 2: the generalised rate-adapter model reproduces task 0063 at 192 kS/s and passes at 144 / 250 kS/s."""
import json

import pytest

from analysis import rate_adapter_0063 as R
from analysis import rate_adapter_0067 as R67


def test_192_reproduces_0063():
    ref = json.load(open("analysis/results/rate_adapter_0063/results.json"))
    for d in ("rx", "tx"):
        m = R.metrics(d)
        for k, v in ref["metrics"][d].items():
            assert m[k] == pytest.approx(v, rel=1e-12, abs=1e-12), (d, k)
    x, _ = R.test_burst(250)
    e = R.direct_evm(x, "both")
    assert e["inband_17k"] == pytest.approx(ref["direct_evm"]["both"]["inband_17k"], rel=1e-9)
    assert R.Rates(192_000).fs_up == R.FS_UP and R.Rates(192_000).fc_hz == R.FC_HZ


def test_ratios():
    assert R.Rates(144_000).lm("rx") == (283, 180) and R.Rates(144_000).lm("tx") == (180, 283)
    assert R.Rates(250_000).lm("rx") == (566, 625) and R.Rates(250_000).fs_up == 141.5e6


@pytest.mark.parametrize("fs,fc", [(144_000, 52e3), (150_000, 52e3), (200_000, 52e3), (250_000, 58e3)])
def test_chosen_designs_pass_with_margin(fs, fc):
    rt = R.Rates(fs, fc)
    x, _ = R.test_burst(250)
    for d in ("rx", "tx"):
        m = R.metrics(d, 16, rt=rt)
        assert R67.passes(d, m, R.direct_evm(x, d, 16, rt=rt)["inband_17k"]), (fs, d)


def test_rule_cutoff_fails_tx_at_144():
    rt = R.Rates(144_000)                               # 0063 rule: 46 kHz
    assert rt.fc_hz == 46e3 and R.metrics("tx", 16, rt=rt)["ripple_pp_db"] > 0.05


def test_sine_rate_250():
    import numpy as np
    rt = R.Rates(250_000, 58e3)
    n = 625 * 20
    y = R.adapter(np.exp(2j * np.pi * 10e3 * np.arange(n) / 250e3), "rx", rt=rt)
    assert len(y) == n * 566 // 625 and abs(np.abs(y[2000:-2000]).mean() - 1) < 1e-3

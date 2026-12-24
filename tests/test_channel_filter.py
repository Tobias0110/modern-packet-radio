# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis.channel_filter (task 0027): design limits and the committed C++ test vectors."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

from analysis import channel_filter as CF

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "sim"))
import channel_filter_vectors as V  # noqa: E402


def test_design_limits():
    h = CF.taps()
    f, g = CF.response(h)
    assert len(h) == 125 and np.allclose(h, h[::-1])
    assert g[f <= 17e3].max() - g[f <= 17e3].min() < 0.01
    assert -g[f >= 25e3].max() > 69.0


@pytest.mark.parametrize("s", list(V.SETS))
def test_vectors_match_the_reference(s):
    h, x, y, meta = V.build(V.SETS[s][0])
    d = V.OUT / V.SETS[s][1]
    assert meta["shaping"].startswith("plain" if s == "plain" else "F.Shaping")
    # audit 5.3 option A (owner 2026-11-17, task 0070 item 1): 1e-12 instead of bit-exact, so another NumPy / SciPy build does not
    # fail on the last bit of the designed taps; the exact digests of tests/test_tx_shaping.py stay as the "this Python stack" guard
    assert np.allclose(np.fromfile(d / "taps.f64"), h, rtol=0, atol=1e-12)
    assert np.array_equal(np.fromfile(d / "input.cf32", np.complex64), x)
    assert np.allclose(np.fromfile(d / "output.cf32", np.complex64), y, rtol=0, atol=1e-5)
    assert json.loads((d / "vectors.json").read_text())["taps"] == 125
    assert meta["cw_amplitude_out"] < 1e-3 * meta["cw_amplitude_in"]


def test_field_check_filter_line_and_regression_changes():
    from analysis import field_check as FC, filter_regression as FR
    best = {"mode": "16-QAM 5/6", "rate": "28.3k", "goodput_kbps": 32.7}
    r = {"channel_filter": {"enabled": True, "taps": 125, "compared": True, "payload_ok_with": 1148, "payload_ok_without": 1147,
                            "header_ok_with": 1260, "header_ok_without": 1259, "best_without": best}}
    line = FC.filter_line(r)
    assert "125 taps" in line and "1148 (without 1147)" in line and "32.7 kbps" in line
    assert FC.filter_line({"channel_filter": {"enabled": False}}).startswith("channel filter: off")
    a = [{"start": 1000, "pay_ok": True}, {"start": 50000, "pay_ok": True}, {"start": 90000, "pay_ok": False}]
    b = [{"start": 1010, "pay_ok": True}, {"start": 50000, "pay_ok": False}, {"start": 90020, "pay_ok": True}]
    lost, rec = FR.changes(a, b)
    assert len(lost) == 1 and len(rec) == 1

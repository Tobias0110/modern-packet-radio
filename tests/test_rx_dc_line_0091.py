# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0091 L item 3: the receiver-side DC line injection (analysis/rx_dc_line_0091.inject)."""
import numpy as np

from analysis.rx_dc_line_0091 import inject


def _sig():
    rng = np.random.default_rng(1)
    return (rng.standard_normal(4096) + 1j * rng.standard_normal(4096)) * 0.3


def test_none_is_identity():
    x = _sig()
    assert inject(x, x, None, 1.0) is x


def test_level_phase_and_dc_position():
    burst = _sig()
    x = np.zeros(8192, complex)
    for dbc in (0.0, 26.0, 55.0):
        y = inject(x, burst, dbc, 0.7)
        c = y - x
        assert np.allclose(c, c[0])                                           # constant: all power at 0 Hz
        assert abs(10 * np.log10(abs(c[0]) ** 2 / np.mean(np.abs(burst) ** 2)) - dbc) < 1e-9
        assert abs(np.angle(c[0]) - 0.7) < 1e-12
        assert np.argmax(np.abs(np.fft.fft(c))) == 0


def test_adds_to_the_stream_without_changing_it():
    x = _sig()
    y = inject(x, x, 10.0, 0.0)
    assert np.allclose(y - x, (y - x)[0]) and not np.shares_memory(x, y)

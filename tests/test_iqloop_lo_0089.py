# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0089 B.1: the TX LO line hook of the chip model (sim.iqloop.chip.ChipParams.tx_lo_dbc): off = bit-identical, on = the stated level and phase."""
import numpy as np

from sim.iqloop.chip import ChipParams, StationClock, add_tx_lo, apply_link


def _burst():
    rng = np.random.default_rng(3)
    return (rng.standard_normal(3000) + 1j * rng.standard_normal(3000)).astype(np.complex64)


def _link(p):
    clk = StationClock(1234.0, 10.0)
    return apply_link(_burst(), [(0.0, 1.0 + 0j), (12e-6, 0.4j)], clk, StationClock(-300.0, -5.0), 0.01, p, np.random.default_rng(5))


def test_off_is_bit_identical():
    f0, y0 = _link(ChipParams())
    f1, y1 = _link(ChipParams(tx_lo_dbc=None, tx_lo_phase_deg=77.0))
    assert f0 == f1 and np.array_equal(y0, y1)


def test_level_and_phase():
    x = _burst()
    for dbc in (-40.0, -20.0):
        for ph in (0.0, 45.0, 90.0):
            d = (add_tx_lo(x, dbc, ph) - x)[0]                    # the added constant
            assert abs(10 * np.log10(abs(d) ** 2 / np.mean(np.abs(x) ** 2)) - dbc) < 1e-4
            assert abs(np.degrees(np.angle(d)) - ph) < 1e-4


def test_on_changes_the_link_output_by_the_line_only():
    p = ChipParams(tx_lo_dbc=-30.0, tx_lo_phase_deg=0.0, zero_offsets=True)
    q = ChipParams(zero_offsets=True)
    _, ya = apply_link(_burst(), None, StationClock(0, 0), StationClock(0, 0), 0.0, p, np.random.default_rng(1))
    _, yb = apply_link(_burst(), None, StationClock(0, 0), StationClock(0, 0), 0.0, q, np.random.default_rng(1))
    d = ya - yb
    assert np.allclose(d, d[0], atol=1e-5) and abs(10 * np.log10(abs(d[0]) ** 2 / np.mean(np.abs(_burst()) ** 2)) + 30.0) < 1e-3

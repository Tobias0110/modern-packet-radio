# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""SFO_GRID option (task 0039 item 4, task 0054 item 1): default "full" (+-90 ppm, 13 points); "rec" (5 points + 2-point refinement, the full
grid from 20000 symbols, docs/cpp-handoff.md "Clock grid") selectable, not the default (task 0054 item 1 criterion (c) failed); "proposal" = 5-point grid +-60 ppm, no search below 1000
symbols, an option only (task 0047, ADR 0025 addendum: 4096 B bursts at +-50 ppm lose 0.6-1.2 dB)."""
import os
import subprocess
import sys

import pytest
import numpy as np

from analysis import rx_v1
from modem import fec
from sounder import frame_v1 as F


_POS = rx_v1.PR.positions


def _rx(size, mode="QPSK 1/2"):
    md = fec.mode(mode)
    h = F.Header(type=F.TYPE_DATA, source=F.CALLSIGN, dest=F.BROADCAST, seq=1)
    x, _ = F.build_burst(h, F.test_payload(1, size), md["id"], F.PAYLOAD_RATES[0], None, 4)
    x = x / np.sqrt(np.mean(np.abs(x) ** 2))
    rng = np.random.default_rng(3)
    pad = int(0.03 * F.FS)
    y = 0.01 * (rng.standard_normal(len(x) + 2 * pad) + 1j * rng.standard_normal(len(x) + 2 * pad))
    y[pad:pad + len(x)] += x
    return rx_v1.receive(y)


def _grids(monkeypatch, grid, size):
    seen = []
    monkeypatch.setattr(rx_v1, "SFO_GRID", grid)
    monkeypatch.setattr(rx_v1.PR, "positions", lambda p0, sp, rows, _r=rx_v1.PR.positions: (seen.append(len(rows)) if sp < 2 * F.PAYLOAD_SPS[0] else None, _r(p0, sp, rows))[1])
    bursts = _rx(size)
    assert bursts and bursts[0]["pay_ok"]
    return seen, bursts[0]["pay"]["sfo_ppm"]


def test_default_is_full():
    """Task 0054 item 1: "rec" failed acceptance criterion (c) (field CRC counts), so "full" stays the default."""
    assert rx_v1.SFO_GRID == "full" or os.environ.get("MODEM_CLOCK_GRID")
    assert rx_v1.SFO_REC_FULL_FROM == 20000
    assert (rx_v1.SFO_RANGE, rx_v1.SFO_STEP, rx_v1.SFO_MIN_PILOTS) == (90.0, 15.0, 30)
    assert (rx_v1.SFO_PROP_RANGE, rx_v1.SFO_PROP_STEP, rx_v1.SFO_PROP_SKIP) == (60.0, 30.0, 1000)


def test_long_burst_grid_points(monkeypatch):
    for grid, n in (("full", 13), ("proposal", 5), ("rec", 7)):
        seen, _ = _grids(monkeypatch, grid, 1500)
        assert len(seen) == n + 1       # one positions call per grid point, plus the final one


def test_short_burst_skipped_only_in_proposal(monkeypatch):
    full, _ = _grids(monkeypatch, "full", 100)
    prop, eps = _grids(monkeypatch, "proposal", 100)
    assert eps == 0.0 and len(prop) == 1          # only the final positions call, no search
    assert len(full) >= 14                    # full searches when the burst has >= 30 pilots



def test_field_check_worker_sets_grid(monkeypatch):
    """field_check --sfo-grid reaches the pool worker (task 0047): the grid travels in the task, not as an inherited global."""
    from analysis import field_check as FC
    monkeypatch.setattr(rx_v1, "SFO_GRID", rx_v1.SFO_GRID)
    monkeypatch.setattr(FC, "decode_window", lambda inner: rx_v1.SFO_GRID)
    assert FC.decode_window_m((None, None, "full")) == "full"
    assert FC.decode_window_m((None, None, "proposal")) == "proposal"
    assert FC.decode_window_m((None, None)) == "proposal"        # no grid in the task: unchanged


def test_rec_short_burst_is_searched(monkeypatch):
    """rec has no length skip (only the 30-pilot rule): a 100 B QPSK burst (>= 30 pilots, < 1000 symbols) gets 7 evaluations."""
    seen, _ = _grids(monkeypatch, "rec", 100)
    assert len(seen) == 7 + 1


def _bowl(centre, k=1.0):
    return lambda e: 1.0 + k * (e - centre) ** 2


@pytest.mark.parametrize("centre", [-89.0, -75.0, -55.0, -50.0, -31.0, -7.5, 0.0, 12.0, 18.0, 45.0, 50.0, 60.0, 72.0, 90.0])
def test_rec_matches_the_study_reference(centre):
    """clock_grid_search("rec") = analysis.clock_grid_0053.grid_search: refine7 without the skip below 20000 symbols, full from 20000."""
    from analysis import clock_grid_0053 as C
    for n_sym, ref in ((5000, "refine7ns"), (19999, "refine7ns"), (20000, "full"), (68407, "full")):
        got = rx_v1.clock_grid_search("rec", _bowl(centre), n_sym)
        exp = C.grid_search(ref, _bowl(centre), n_sym)
        assert got == exp, (centre, n_sym, got, exp)


@pytest.mark.parametrize("centre", [50.0, -50.0, 62.0, -70.0])
def test_rec_edge_point_is_refined_not_stuck(centre):
    """+-50 ppm (the failure of the 5-point proposal): the minimum of the 5 points is at +-60, the refinement to +-75 brings the estimate back."""
    eps, ev = rx_v1.clock_grid_search("rec", _bowl(centre), 5000)
    assert ev == 7 and abs(eps - centre) < 1e-9 and abs(eps) < 75.0


def test_full_unchanged():
    """The full grid is the former code path: 13 evaluations, parabola at the interior minimum, edge value at the edge."""
    eps, ev = rx_v1.clock_grid_search("full", _bowl(37.0), 5000)
    assert ev == 13 and eps == pytest.approx(37.0)
    eps, ev = rx_v1.clock_grid_search("full", _bowl(120.0), 5000)
    assert eps == 90.0


def test_environment_selects_the_grid():
    code = "from analysis import rx_v1; print(rx_v1.SFO_GRID)"
    for v in ("full", "rec"):
        out = subprocess.run([sys.executable, "-c", code], env=os.environ | {"MODEM_CLOCK_GRID": v}, capture_output=True, text=True, check=True)
        assert out.stdout.strip() == v
    bad = subprocess.run([sys.executable, "-c", code], env=os.environ | {"MODEM_CLOCK_GRID": "x"}, capture_output=True, text=True)
    assert bad.returncode != 0 and "MODEM_CLOCK_GRID" in bad.stderr


def test_cli_flag_sets_the_grid(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(rx_v1, "load", lambda path, offset=None: (np.zeros(1000, complex), {}))
    monkeypatch.setattr(rx_v1, "receive", lambda y, test_payload=True: seen.setdefault("grid", rx_v1.SFO_GRID) and [])
    monkeypatch.setattr(rx_v1, "SFO_GRID", "rec")
    rx_v1.main([str(tmp_path / "x.cf32"), "--out", str(tmp_path / "o"), "--clock-grid", "full"])
    assert seen["grid"] == "full"

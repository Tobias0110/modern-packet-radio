# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis.clock_grid_0054 (task 0054 item 1): cell selection, Rician channel, one chunk through both grids, tables."""
import numpy as np

from analysis import clock_grid_0054 as C
from analysis import rx_v1


def test_cells_that_differ():
    assert not C.differs("QPSK 1/2", 4096) and not C.differs("64-QAM 5/6", 256)     # full grid / no search: identical by construction
    assert C.differs("QPSK 1/2", 2048) and C.differs("64-QAM 5/6", 7936)
    assert len(C.identical_cells()) == 13


def test_rician_unit_power():
    ch = C.Rician(226400.0, 13.4, 6.0, seed=3)
    y = ch.process(np.ones(400000))
    assert abs(np.mean(np.abs(y) ** 2) - 1.0) < 0.1


def test_one_chunk_both_grids(tmp_path):
    grid = rx_v1.SFO_GRID
    key, out = C.run_chunk(("awgn", "awgn", "QPSK 1/2", 256, 50.0, 12.0, 2, 77))
    assert rx_v1.SFO_GRID == grid
    assert set(out) == {"full", "rec"}
    assert out["full"]["evals"] == 2 * 13 and out["rec"]["evals"] == 2 * 7
    assert out["full"]["payload_ok"] == out["rec"]["payload_ok"] == 2
    acc = C.aggregate([(key, out), (key[:5] + (14.0,), out)])
    C.write_points(acc, tmp_path / "points_awgn.csv")
    cells = C.evaluate(C.read_points(tmp_path / "points_awgn.csv"))
    assert len(cells) == 1 and cells[0]["err_max_rec"] < 15


def test_field_summary_and_table(tmp_path):
    from analysis import clock_grid_field_0054 as G
    s = G.summarise([{"hdr_ok": True, "pay_ok": True}, {"hdr_ok": True, "pay_ok": False}, {"hdr_ok": False}], [18.0, None, 20.0])
    assert (s["bursts"], s["header_ok"], s["payload_ok"], s["n_sfo"], s["sfo_median"]) == (3, 2, 1, 2, 19.0)
    item = {"item": "x.cf32", "kind": "recording", "full": s, "rec": s | {"payload_ok": 0}, "same_counts": False, "sfo_max_diff": 0.5}
    G.write_md([item], tmp_path)
    assert "**no**" in (tmp_path / "field.md").read_text()

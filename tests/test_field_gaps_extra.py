# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0051: extra one-way runs for analysis/field_gaps_0048.py (--extra); the default groups are untouched."""
import csv

import pytest

from analysis import field_gaps_0048 as G


def _run(folder, n=400, step=10.0):
    folder.mkdir(parents=True)
    with open(folder / "bursts.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["t_s", "hdr_ok", "sinr_hdr_db", "pay_ok", "sinr_pay_db", "rate"])
        for i in range(n):
            w.writerow([i * step, "True", 20.0 + 6.8 + 0.3 * ((i * 7) % 5 - 2), "True", 20.0 + 0.5 * (i % 3), "28.3k"])


def test_parse_extra_checks_the_folder(tmp_path):
    with pytest.raises(SystemExit):
        G.parse_extra(f"x={tmp_path}")                        # no time stamp in the name
    d = tmp_path / "field_rec_rtlsdr_20261110T101500Z"
    _run(d)
    assert G.parse_extra(f"site A:mobile={d}") == ("site A", "mobile", [("20261110T101500Z", str(d))])
    assert G.parse_extra(f"site A={d}")[1] == "fixed"
    with pytest.raises(SystemExit):
        G.parse_extra(f"site A:flying={d}")


def test_extra_run_loads_with_its_own_folder(tmp_path):
    d = tmp_path / "field_rec_rtlsdr_20261110T101500Z"
    _run(d)
    t, h, pay, rows = G.load(tmp_path, "20261110T101500Z", d)
    assert len(t) == 400 and t[0] == pytest.approx(G.utc_s("20261110T101500Z"))
    assert abs(h.mean() - 20.0) < 0.5

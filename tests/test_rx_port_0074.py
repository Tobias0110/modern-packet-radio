# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0074 item 5: the case generator of analysis/rx_port_0074.py (the C++ comparison itself runs in cpp/tools/idle_port_check.cpp)."""
import struct

import numpy as np

from analysis import idle_load_0054 as IL
from analysis import rx_port_0074 as R


def _cases(n, seed=5):
    rng = np.random.default_rng(seed)
    return [R.draw_case(rng, i) for i in range(n)]


def test_merge_from_edge_rows_equals_idle_load_detect():
    """The candidate lists of gate off / B / D computed from the per-edge results (one search per edge) are the lists of idle_load_0054.detect."""
    checked = 0
    for c in _cases(6):
        y = R.make_recording(c).astype(np.complex64)
        z = R.fused(y)
        rows = R.edge_rows(z)
        for key, gate in (("off", None), ("B", IL.GATES["B"]), ("D", IL.GATES["D"])):
            ref = [(g["edge"], int(g["cells"][0]["n0"]), g["cells"][0]["rho"]) for g in IL.detect(z, gate, 1.15)]
            got = [(m["edge"], m["n0"], m["rho"]) for m in R.merge_candidates(rows, R.THR[key])]
            assert got == ref
            checked += len(ref)
    assert checked > 0


def test_case_file_layout_and_variants():
    cases = _cases(30, seed=11)
    assert {c["variant"] for c in cases} == {"mid", "start", "end"}
    assert any(c["kind"] == "noise" for c in cases)
    c = next(c for c in cases if c["kind"] != "noise")
    blob, st = R.case_bytes(c)
    cid, n, n_edges, n_fused, kind = struct.unpack_from("<qiiii", blob, 0)
    assert (cid, n, n_edges, kind) == (c["id"], st["n_samples"], st["n_edges"], 1)
    assert n_fused == (n + 3) // 4
    # y and z, the edge records (144 bytes each), then three candidate lists
    pos = 24 + 8 * n + 8 * n_fused + 144 * n_edges
    total = 0
    for _ in range(3):
        cnt, _pad = struct.unpack_from("<ii", blob, pos)
        pos += 8 + 32 * cnt
        total += cnt
    assert pos == len(blob)


def test_gate_statistic_none_near_start_and_no_ranking_near_end():
    """The 'start' and 'end' variants exist to reach the let-through and the no-ranking branches: check one stream of each kind directly."""
    rng = np.random.default_rng(3)
    z = (rng.standard_normal(4200) + 1j * rng.standard_normal(4200)) / np.sqrt(2)
    z[460:] *= 1.8
    row = min(R.edge_rows(z), key=lambda r: abs(r["edge"] - 4 * 460))      # (white noise has natural edges too)
    assert abs(row["edge"] - 4 * 460) < 200 and row["ranked"] and row["stat"] is None
    z = (rng.standard_normal(4200) + 1j * rng.standard_normal(4200)) / np.sqrt(2)
    z[3740:] *= 1.8
    row = min(R.edge_rows(z), key=lambda r: abs(r["edge"] - 4 * 3740))
    assert abs(row["edge"] - 4 * 3740) < 200 and not row["ranked"]

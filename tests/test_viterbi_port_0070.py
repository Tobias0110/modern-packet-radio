# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0070 item 5a driver: the C++ Viterbi port against the int32 reference of task 0068 (small smoke run; the long run is on the
sim-box). Skipped without gcc / g++."""
import shutil

import numpy as np
import pytest

pytestmark = pytest.mark.skipif(shutil.which("gcc") is None or shutil.which("g++") is None, reason="no gcc / g++")


def test_same_generator_and_zero_mismatches(tmp_path):
    from analysis import viterbi_port_0070 as P
    lib = P.build_lib(str(tmp_path))
    assert P.same_inputs_check(lib, ncw=3)            # vw_run_cell and the check runner see the same codewords
    assert lib.vp_production_variant().decode() == "vext"
    for mode, cls in [(0, 9), (3, 8), (10, 4)]:
        st = np.zeros(len(P.VW.STATS), np.int64)
        cnt = np.zeros(10, np.int64)
        assert lib.vp_run_cell(mode, cls, 4, 77 + mode, P.INIT_PEN, st.ctypes.data, cnt.ctypes.data) == 0
        assert st[P.VW.STATS.index("n")] == 4 and not cnt.any()


def test_report_counts(tmp_path):
    from analysis import viterbi_port_0070 as P
    agg, prod = P.run(2, 2, 5, 1, str(tmp_path))
    res = P.summarise(agg, {}, 0.0, prod)
    assert res["total_codewords"] == 2 * 110 and res["pass"] and "PASS" in P.report(res)

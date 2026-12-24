# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis.perf_class_0079 (task 0079 item 2a): instruction classes of AArch64 disassembly lines and the per-decode event arithmetic."""
from analysis import perf_class_0079 as PC


def test_classes():
    cases = {("fmadd", "d0, d24, d29, d0"): "fp_double", ("fcvt", "d24, s24"): "fp_double", ("fcmpe", "d16, d17"): "fp_double",
             ("fadd", "s0, s1, s2"): "fp_single", ("fmla", "v0.4s, v1.4s, v2.4s"): "neon", ("fmul", "v0.2d, v1.2d, v2.2d"): "neon",
             ("ldr", "s21, [x0, x2]"): "ld_st", ("ldp", "q22, q21, [x20], #32"): "ld_st", ("ld1r", "{v30.2s}, [x1], #4"): "ld_st",
             ("str", "w1, [x2]"): "ld_st", ("add", "w9, w9, #0x1"): "other", ("ret", ""): "other", ("prfm", "pldl1keep, [x0]"): "other"}
    for (mn, ops), want in cases.items():
        assert PC.classify(mn, ops)[0] == want, (mn, ops)
    assert PC.classify("fmul", "v0.2d, v1.2d, v2.2d")[1] == "double" and PC.classify("ldr", "q1, [x0]")[1] == "neon"


def test_per_decode_and_names(tmp_path):
    log = tmp_path / "l.log"
    log.write_text("#stat_line c 41 4100,,cycles:u,1,100.0,,\n#stat_line c 1 100,,cycles:u,1,100.0,,\n#stat_line c 41 x mode\n")
    assert PC.per_decode(PC.stat_counts(log), 41) == {"c": {"cycles:u": 100.0}}
    assert PC.short_name("modem::lagrange_at(modem::Span<int const>, double) [clone .isra.0]") == "modem::lagrange_at"

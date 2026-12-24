# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
from analysis import v3b_loop_0091 as v


def row(variant, seed, kbps, size=1000000, fd=None):
    c = dict(scenario="ALPINE", esn0_db=20.0, size=size, seed=seed, variant=variant)
    if fd:
        c.update(channel="varying_norm", fd_hz=fd)
    return dict(case=c, delivered_kbps=kbps)


def test_cases_pair_variants():
    cs = v.make_cases([1, 2], 900.0, "/x")
    assert len(cs) == 2 * 2 * (30 + 4 * 4 * 4)
    assert {c["v3b"] for c in cs} == {"0", "1"}
    assert all(c["scan_ms"] == 10.0 and c["block"] == 4096 for c in cs)


def test_summary_groups_and_lower():
    rows = [row("v3b off", 1, 5.0, fd=2), row("v3b on", 1, 6.0, fd=2), row("v3b off", 2, 5.0, fd=2), row("v3b on", 2, 7.0, fd=2),
            row("v3b off", 1, 4.0, size=1), row("v3b on", 1, 3.5, size=1)]
    res = v.summarise(rows)
    assert [r["channel"] for r in res] == ["per attempt", "varying_norm 2 Hz"]
    assert res[1]["diff_median"] == 1.5 and (res[1]["diff_min"], res[1]["diff_max"]) == (1.0, 2.0)
    assert [r["size"] for r in v.lower(res)] == [1]
    g = v.groups(res)
    assert g["time-varying, long (100 kB, 1 MB)"]["median"] == 1.5 and g["static, short (1 B .. 10 kB)"]["min"] == -0.5
    assert "Rows whose median went down (1)" in "\n".join(v.md(res))

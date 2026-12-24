# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""tools/find_existing.py (task 0053 item 1d): keyword search over docs, tasks, ADRs and script docstrings."""
import importlib.util
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("find_existing", REPO / "tools" / "find_existing.py")
fe = importlib.util.module_from_spec(spec)
sys.modules["find_existing"] = fe
spec.loader.exec_module(fe)

ENTRIES = fe.collect()


def top(*kw, n=5):
    return [h[3] for h in fe.search(kw, ENTRIES)[:n]]


def test_limits_and_format():
    hits = fe.search(["task"], ENTRIES)
    assert 0 < len(hits) <= 15
    assert all(len(fe.fmt(h)) <= 160 for h in hits)


def test_all_keywords_rank_first():
    hits = fe.search(["hackrf", "timing"], ENTRIES)
    assert hits[0][0] == -2
    assert [h[0] for h in hits] == sorted(h[0] for h in hits)


def test_fast():
    # CPU time of this process, not wall time: other processes loading the machine (the full suite, task 0097) delay the wall clock but not the work done
    t = time.process_time()
    entries = fe.collect()
    hits = fe.search(["combiner"], entries)
    assert hits and entries                       # the same work as before: collect and search
    assert time.process_time() - t < 2


def test_no_hits():
    assert fe.search(["qqzzxxnothing"], ENTRIES) == []


@pytest.mark.parametrize("kw,expected", [
    (("combiner",), {"docs/hardware/bench-combiner-setup.md"}),
    (("hackrf", "timing"), {"bench/hackrf_timing.py"}),
    (("two-station",), {"sounder/two_station.py", "analysis/two_station_loop.py"}),
    (("exchange", "convention"), {"analysis/exchange_convention_0051.py", "analysis/results/exchange_convention_0051/report.md"}),
    (("field", "day"), {"docs/field-day-plan.md"}),
])
def test_known_searches(kw, expected):
    if not any((REPO / e).exists() for e in expected):
        pytest.skip("target not in this checkout")
    got = top(*kw, n=5)
    assert expected & set(got), got

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
import os
import pytest
from modem import parallel as P


def test_default_jobs_all_cores(monkeypatch):
    monkeypatch.delenv("MODEM_JOBS", raising=False)
    assert P.default_jobs() == P.cpu_count() >= 1


def test_env_override(monkeypatch):
    monkeypatch.setenv("MODEM_JOBS", "3")
    assert P.default_jobs() == 3
    monkeypatch.setenv("MODEM_JOBS", "x")
    assert P.default_jobs() == P.cpu_count()


def test_seeds_independent_of_jobs():
    s = P.spawn_seeds(5, 6)
    assert s == P.spawn_seeds(5, 6) and len(set(s)) == 6 and s[:3] == P.spawn_seeds(5, 3)


def test_same_result_for_any_job_count_and_order():
    items = [(s, 1000) for s in P.spawn_seeds(9, 8)]
    a = [r[0] for r in P.pmap(P._selftest_work, items, jobs=1)]
    b = [r[0] for r in P.pmap(P._selftest_work, items, jobs=2)]
    assert a == b


def test_workers_single_thread_and_separate_processes():
    r = P.pmap(P._selftest_work, [(s, 10) for s in range(6)], jobs=2)
    assert all(x[1] == "1" for x in r)
    assert all(x[2] != os.getpid() for x in r)


def test_exception_reaches_caller():
    with pytest.raises(Exception):
        P.pmap(P._selftest_work, [("bad", 1), ("bad", 1)], jobs=2)


def test_empty_and_argparse():
    import argparse
    assert P.pmap(P._selftest_work, [], jobs=4) == []
    p = P.add_jobs_argument(argparse.ArgumentParser())
    assert p.parse_args([]).jobs == P.default_jobs() and p.parse_args(["--jobs", "2"]).jobs == 2


def test_pmap_iter_and_workerpool_equal_to_pmap():
    items = [(s, 1000) for s in P.spawn_seeds(3, 6)]
    ref = [r[0] for r in P.pmap(P._selftest_work, items, jobs=1)]
    for jobs in (1, 2):
        got = dict(P.pmap_iter(P._selftest_work, items, jobs=jobs))
        assert [got[i][0] for i in range(6)] == ref
    with P.WorkerPool(2) as pool:
        assert [r[0] for r in pool.map(P._selftest_work, items)] == ref
        assert pool.submit(P._selftest_work, items[0]).result()[0] == ref[0]
        assert pool.submit(P._selftest_work, items[0]).result()[1] == "1"
    with P.WorkerPool(1) as pool:
        assert pool.submit(P._selftest_work, items[1]).result()[0] == ref[1]
        with pytest.raises(Exception):
            pool.submit(P._selftest_work, ("bad", 1)).result()

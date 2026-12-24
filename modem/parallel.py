# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Use every CPU core: one small helper for all decode, sweep and simulation scripts (task 0018).

    from modem.parallel import add_jobs_argument, pmap, spawn_seeds

    add_jobs_argument(parser)                       # --jobs N, default = all cores (env MODEM_JOBS overrides the default)
    seeds = spawn_seeds(1234, len(cells))           # independent seeds, result does not depend on the number of jobs
    results = pmap(work, [(cell, s) for cell, s in zip(cells, seeds)], jobs=args.jobs)

Rules
- `work` must be a module-level function (picklable); it takes ONE argument (a tuple for several values).
- Results come back in the order of the input, exceptions are raised in the caller.
- Worker processes run NumPy/BLAS with ONE thread each (OMP/OPENBLAS/MKL_NUM_THREADS=1) so that N workers do not fight
  over N*M threads.
- The start method is 'forkserver'/'spawn' safe: scripts that call pmap must keep their work under `if __name__ == "__main__":`.
- jobs=1 runs in the calling process (debugging, tests, profiling).
- Split the work so that there are clearly more tasks than cores (4 to 10 per core), otherwise the last task decides the run time.
"""
import os
from concurrent.futures import Future, ProcessPoolExecutor, as_completed

import numpy as np

_THREAD_VARS = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS")


def cpu_count():
    """Cores this process may use (respects taskset / cgroup affinity)."""
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except AttributeError:  # not on Linux
        return max(1, os.cpu_count() or 1)


def default_jobs():
    """MODEM_JOBS from the environment if set, else all cores."""
    env = os.environ.get("MODEM_JOBS")
    if env:
        try:
            return max(1, int(env))
        except ValueError:
            pass
    return cpu_count()


def add_jobs_argument(parser, help_text=None):
    parser.add_argument("--jobs", type=int, default=default_jobs(),
                        help=help_text or "worker processes (default: all %d cores; env MODEM_JOBS)" % default_jobs())
    return parser


def spawn_seeds(seed, n):
    """n independent integer seeds derived from one seed (SeedSequence.spawn): the same list for any number of jobs."""
    return [int(s.generate_state(1, dtype=np.uint64)[0]) for s in np.random.SeedSequence(seed).spawn(n)]


def _init_worker():
    for v in _THREAD_VARS:
        os.environ[v] = "1"
    try:  # NumPy is already imported here, so the variables alone may be too late: limit the loaded BLAS directly
        from threadpoolctl import threadpool_limits
        threadpool_limits(1)
    except ImportError:
        pass


def pmap(func, items, jobs=None, chunksize=1):
    """Ordered parallel map. jobs=None means all cores, jobs<=1 means in-process."""
    items = list(items)
    jobs = default_jobs() if jobs is None else int(jobs)
    jobs = min(jobs, len(items)) if items else 1
    if jobs <= 1:
        return [func(x) for x in items]
    # the variables are set in the parent while the pool exists, so spawned children inherit them before they import NumPy
    # (the parent's own BLAS is already initialised and is not affected); the initializer repeats it and uses threadpoolctl if present
    saved = {v: os.environ.get(v) for v in _THREAD_VARS}
    os.environ.update({v: "1" for v in _THREAD_VARS})
    try:
        with ProcessPoolExecutor(jobs, initializer=_init_worker) as pool:
            return list(pool.map(func, items, chunksize=chunksize))
    finally:
        for v, old in saved.items():
            if old is None:
                os.environ.pop(v, None)
            else:
                os.environ[v] = old


class WorkerPool:
    """Persistent pool for scripts that call the pool many times (a sweep point after the other) or submit work while the
    parent does something else (hardware recording). `with WorkerPool(jobs) as pool:` then `pool.map(func, items)` (ordered list),
    `pool.submit(func, arg)` (a Future) or `pool.imap_unordered(func, items)` (yields (index, result) as they finish).
    jobs<=1 runs in the calling process (submit returns an already finished Future). Same one-thread-BLAS rule as pmap."""

    def __init__(self, jobs=None):
        self.jobs = default_jobs() if jobs is None else max(1, int(jobs))
        self._pool = None
        self._saved = {}

    def __enter__(self):
        if self.jobs > 1:
            self._saved = {v: os.environ.get(v) for v in _THREAD_VARS}
            os.environ.update({v: "1" for v in _THREAD_VARS})
            self._pool = ProcessPoolExecutor(self.jobs, initializer=_init_worker)
        return self

    def __exit__(self, *exc):
        if self._pool is not None:
            self._pool.shutdown(wait=True, cancel_futures=exc[0] is not None)
            for v, old in self._saved.items():
                if old is None:
                    os.environ.pop(v, None)
                else:
                    os.environ[v] = old
        return False

    def submit(self, func, arg):
        if self._pool is not None:
            return self._pool.submit(func, arg)
        f = Future()
        try:
            f.set_result(func(arg))
        except BaseException as e:  # noqa: BLE001  re-raised by result()
            f.set_exception(e)
        return f

    def map(self, func, items, chunksize=1):
        items = list(items)
        if self._pool is None:
            return [func(x) for x in items]
        return list(self._pool.map(func, items, chunksize=chunksize))

    def imap_unordered(self, func, items):
        """Yield (index, result) in completion order (input order with jobs=1). Exceptions are raised in the caller."""
        items = list(items)
        if self._pool is None:
            for i, x in enumerate(items):
                yield i, func(x)
            return
        futs = {self._pool.submit(func, x): i for i, x in enumerate(items)}
        for f in as_completed(futs):
            yield futs[f], f.result()


def pmap_iter(func, items, jobs=None):
    """One-shot version of WorkerPool.imap_unordered: yields (index, result) as the tasks finish."""
    items = list(items)
    jobs = default_jobs() if jobs is None else int(jobs)
    with WorkerPool(min(jobs, len(items)) if items else 1) as pool:
        yield from pool.imap_unordered(func, items)


def _selftest_work(arg):
    """Module-level worker for tests and `python -m modem.parallel`: seeded random sum, thread variables seen by the worker."""
    seed, n = arg
    rng = np.random.default_rng(seed)
    return float(rng.standard_normal(n).sum()), os.environ.get("OMP_NUM_THREADS"), os.getpid()


if __name__ == "__main__":
    import time
    t0 = time.time()
    r = pmap(_selftest_work, [(s, 2_000_000) for s in spawn_seeds(1, 4 * default_jobs())])
    print(f"{cpu_count()} cores usable, default jobs {default_jobs()}, {len(r)} tasks in {time.time() - t0:.2f} s, "
          f"{len({x[2] for x in r})} worker processes used")

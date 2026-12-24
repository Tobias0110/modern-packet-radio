# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Check of the spike extension (host and board): import works, loop results right, GIL released.
Usage: python3 check.py [DIR with spikeext*.so]   exit code 0 = pass, prints one 'pyext ...' line."""
import sys
import threading
import time

if len(sys.argv) > 1:
    sys.path.insert(0, sys.argv[1])
import spikeext


def ref(n):
    return (n * (n - 1) // 2) % 2**32


for n in (0, 1, 10, 100000, 3_000_000_000):
    assert spikeext.sum_mod32(n) == ref(n), n
c = spikeext.Counter(5)
assert c.value == 5 and c.add(7) == 12 and c.add(2**32 - 2) == 10
assert c.sum_mod32(1000) == (10 + ref(1000)) % 2**32 and c.value == (10 + ref(1000)) % 2**32
try:
    spikeext.sum_mod32(-1)
    raise SystemExit("negative n accepted")
except OverflowError:
    pass

# GIL released: a Python thread keeps counting while the C++ loop runs
ticks = [0]
stop = threading.Event()


def ticker():
    while not stop.is_set():
        ticks[0] += 1
        time.sleep(0.001)


t = threading.Thread(target=ticker)
t.start()
t0 = time.time()
r = spikeext.sum_mod32(300_000_000)
dt = time.time() - t0
stop.set()
t.join()
assert r == ref(300_000_000)
gil_ok = ticks[0] >= 0.2 * dt / 0.001 / 10 if dt > 0.05 else True
print(f"pyext ok: {spikeext.ABI}, loop 3e8 in {dt:.2f} s, ticker ticks {ticks[0]}, gil_released={gil_ok}")
sys.exit(0 if gil_ok else 1)

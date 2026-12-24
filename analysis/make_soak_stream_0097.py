# SPDX-License-Identifier: GPL-3.0-or-later
# a 120 s test stream: noise with a burst of mixed modes every 0.8-2.5 s, written as complex64 at 150 kS/s
import sys, numpy as np
sys.path.insert(0, "/home/tobias/.cache/d5r/native-release-vext/lib")
import modem_native as m
RATE = 150000
rng = np.random.default_rng(1)
N = RATE * 120
x = ((rng.normal(size=N) + 1j * rng.normal(size=N)) * 0.01).astype(np.complex64)
pos = RATE // 2
k = 0
while pos < N - 4 * RATE:
    a = m.BurstTransceiver(mode="step", device_rate=RATE)
    mode = int(rng.integers(0, 8)); n = int(rng.integers(40, 900))
    user = b"\x80\x00" + bytes(rng.integers(0, 256, n - 2, dtype=np.uint8))
    st, _, nc, nd = a.submit_burst(0, b"OE3TEC", 0xFFFF, k & 0xFF, 0, 255, 0, True, mode, 0, user, a.tx_position())
    if st != "QUEUED":
        k += 1; continue
    iq = np.frombuffer(a.step_pull_tx(nd), dtype=np.complex64)
    x[pos:pos + nd] += iq * 0.3
    pos += nd + int(rng.integers(RATE * 4 // 5, RATE * 5 // 2)); k += 1
x.tofile("/home/tobias/.cache/burst_soak.cf32")
print("bursts", k, file=sys.stderr)

<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0090 R1: Pi check of the RX core thread at scan 100 ms and 10 ms (4096-sample blocks, fixed hand-over point)

Board `raspi` (Raspberry Pi 4), 2026-12-10 01:14-01:28. Binary: `a1_bench` cross-built from tree 2f90875 (`cpp/build.py cross-a64`). Started by `cpp/tools/run_board_a1.sh` with `A1_EXTRA="--scan-ms S --block 4096"`, 8 s of exchanges per case, the default A1 cases, two passes (the second is the throttling check).

**Placement:**
- The RX core thread (idle chain + probe) runs alone on core 3, SCHED_FIFO 70.
- The decode worker is on core 2, SCHED_OTHER. It shares core 2 with the TX proxy (FIFO 70) and the I/O proxy (FIFO 80).
- The monitor runs on core 1. A 50 % busy load runs on cores 0-1, SCHED_OTHER.
- Kernel arguments read from the board: `isolcpus=2-3 irqaffinity=0-1`.
- Governor: performance, 1.5 GHz before and after both passes. `vcgencmd get_throttled` 0x0 throughout. Temperature 36.5 -> 41.4 degC.
- Device rate 192 kS/s (the a1 default, as in 0087 / 0089).

Columns: core 3 = CPU of the RX core thread / wall of the window; rt-s max = the highest 1 s window on core 3 (A1 criterion: below 0.95); lag = the RX thread's largest block lag. Values of pass 1 (pass 2 within 0.002 on core 3).

| case | core 3 at 100 ms | core 3 at 10 ms | difference | rt-s max at 10 ms | lag max at 10 ms (s) | data / ack at 10 ms | A1 (both scans, both passes) |
|---|---|---|---|---|---|---|---|
| idle | 0.069 | 0.075 | +0.007 | 0.084 | 0.006 | 0/0 / 0/0 | PASS |
| 10:7936:0 | 0.077 | 0.085 | +0.008 | 0.097 | 0.015 | 14/14 / 14/14 | PASS |
| 10:2048:0 | 0.124 | 0.139 | +0.015 | 0.159 | 0.015 | 37/37 / 37/37 | PASS |
| 10:512:0 | 0.178 | 0.204 | +0.026 | 0.230 | 0.018 | 65/65 / 65/65 | PASS |
| 10:1:0 | 0.225 | 0.262 | +0.037 | 0.302 | 0.016 | 86/86 / 86/86 | PASS |
| 6:7936:0 | 0.067 | 0.071 | +0.004 | 0.084 | 0.015 | 9/9 / 9/9 | PASS |
| 6:2048:0 | 0.102 | 0.112 | +0.010 | 0.134 | 0.018 | 27/27 / 27/27 | PASS |
| 6:512:0 | 0.157 | 0.180 | +0.024 | 0.202 | 0.015 | 56/56 / 56/56 | PASS |
| 0:7936:0 | 0.057 | 0.059 | +0.002 | 0.086 | 0.015 | 4/4 / 4/4 | PASS |
| 0:2048:0 | 0.070 | 0.076 | +0.006 | 0.097 | 0.015 | 12/12 / 12/12 | PASS |
| 0:512:0 | 0.111 | 0.119 | +0.008 | 0.130 | 0.013 | 32/32 / 32/32 | PASS |
| 0:1:0 | 0.216 | 0.258 | +0.042 | 0.315 | 0.019 | 85/85 / 85/85 | PASS |
| 10:max:1 | 0.065 | 0.069 | +0.004 | 0.077 | 0.016 | 8/8 / 8/8 | PASS |
| 10:max:2 | 0.058 | 0.061 | +0.003 | 0.082 | 0.015 | 4/4 / 4/4 | PASS |
| 10:7936:0r | 0.071 | 0.075 | +0.004 | 0.084 | 0.016 | 14/14 / 7/7 | PASS |
| 10:512:0r | 0.144 | 0.170 | +0.026 | 0.208 | 0.018 | 64/64 / 32/32 | PASS |
| 6:2048:0r | 0.090 | 0.106 | +0.016 | 0.138 | 0.021 | 28/28 / 14/14 | PASS |
| 0:7936:0r | 0.056 | 0.058 | +0.002 | 0.081 | 0.016 | 4/4 / 2/2 | PASS |

**Reading:**
- Scan 10 ms costs the RX core thread +0.007 of real time when idle (0.069 -> 0.075).
- During exchanges the extra is +0.002 .. +0.042 (pass 1). The most is in the shortest-burst cases (1-byte transfers, 85-86 exchanges in 8 s): 0.217 -> 0.258.
- The highest 1 s window on core 3 is 0.316 (0:1:0). **That leaves a margin of 0.63 to the A1 limit of 0.95.**
- The A1 verdict is PASS in every case, at both scans and in both passes. Every data and ACK burst is decoded.
- **Scan 10 ms fits on the Pi 4 with a wide margin.**

**The first run with the tree 69de741 failed.** Data bursts handed to the decode worker ended `PAYLOAD_TRUNCATED` (data 0 / n in 14 of 18 cases, at both scans). The cause was the hand-over bound; the fix is 2f90875 (`docs/cpp-port/review-package-0090.md` section 1a). That run's CPU figures were within 0.01 of these, but it is not a valid check.

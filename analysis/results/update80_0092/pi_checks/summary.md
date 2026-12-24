<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0092: Pi checks of the update-80 receiver (block 1024, DC removal on / off)

Existing: `analysis/pi_checks_0091.py` (hand-over rule: air >= 100 ms), `analysis/a1_load_0091.py`, `cpp/tools/run_board_a1.sh`. Reused: all of these. New: these two logs.
Build: `python3 cpp/build.py cross-a64 --build-dir cpp/build-pi92` at commit ca44a6d (AArch64 NEON, static), staged as `cpp/build-pi92/stage/new`.

**Placement:** a1_bench on core 3 SCHED_FIFO 70 (the RX core thread), decode worker core 2 SCHED_OTHER, TX build proxy core 2 FIFO 70, I/O proxy core 2 FIFO 80, housekeeping load cores 0 / 1 duty 0.5, monitor core 1 FIFO 80; `--block 1024` (scan 10 ms, gate B, 100 % channel occupancy, 18 cases, two passes); kernel arguments read from the board `isolcpus=2-3 irqaffinity=0-1`, governor performance, 1500 MHz before and after, 38.5 -> 42.8 degC, throttled 0x0 (both runs). Board otherwise idle (the H.2 hour had ended).

| variant | highest RT second (A1 0.95) | case | decode fraction mean / max | data ok / sent | hand-over ms (air >= 100 ms) |
|---|---|---|---|---|---|
| DC removal on (default, `pi92_dc_on.log`) | 0.253 | 10:1:0 | 0.1208 / 0.1446 | 1098 / 1098 | 7.40 (6.2 .. 10.2, n 24) |
| DC removal off (`MODEM_DC=0`, `pi92_dc_off.log`) | 0.252 | 10:1:0 | 0.1184 / 0.1430 | 1098 / 1098 | 7.41 (6.2 .. 10.3, n 24) |
| task 0091, 4096 (V3b on) | 0.321 | 0:1:0 | - / 0.143 | 1098 / 1098 | 8.34 |
| task 0091, 1024 (V3b on, no DC removal) | 0.251 | 10:1:0 | - / 0.143 | 1098 / 1098 | 7.41 |

- **Pi cost of the DC removal:** +0.0016 on the highest real-time second (0.2516 -> 0.2532), +2.0 % on the mean decode fraction (the regressor; the PC said +2.3..2.6 %). A1 limit 0.95: 0.70 of a core left.
- **Hand-over at 10 / 1024:** 7.40 ms against the presets' 8.34 ms (measured at 4096): the pi4 presets are updated by -0.936 ms in c0 (`tnc/hwprofile.py`, `tests/test_pi_profile_0080.py`).

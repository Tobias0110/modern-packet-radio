<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
Written for: the project owner and Matthias (task 0085 item F3, the Pi acceptance of the library refactor of planning update 73).

# Library refactor of task 0085 on the Raspberry Pi 4: decode time unchanged

**No receiver, waveform or protocol change. Redundancy check: no protocol field changed. Goodput: 0 kbit/s (the decode time is unchanged within the noise).**

Reused: `cpp/tools/run_board_demod.sh`, `run_board_a1.sh` and `board_placement.sh` unchanged since task 0081, the 0081 run as reference (`analysis/results/refactor_pi_0081/board_pi0081.log`), the same noise file.

**Placement:** read from the log headers: `demod_bench` pinned to **core 3, SCHED_FIFO 70**, alone on its core; `a1_bench` process on core 3 SCHED_FIFO 70 with the TX thread core 2 FIFO 70, I/O proxy core 2 FIFO 80, decode worker core 2 SCHED_OTHER (variant A), 50 % loads on cores 0-1; kernel arguments `isolcpus=2-3 irqaffinity=0-1` read from the board; governor performance; `get_throttled` 0x0 at every reading (start, after pass 1, end of each section); temperature 33-38 degC; board idle before (load 0.00), after the 1 h HAT run of task 0084 had ended. Binaries: `python3 cpp/build.py cross-a64 --simd neon` at commit `84e8961` (AArch64 static `-O3 -mcpu=cortex-a72`, NEON), the build of task 0085 with the 69 abort checks (64 `fatal` in every build), the status-code table and the C2 style rules. 2026-12-06 01:38-01:52.

| measurement | new (task 0085) | task 0081 | change | noise |
|---|---|---|---|---|
| `demod_bench`, 99 cells + the header-only candidate, 2 passes (200 cell-passes), median of 5 per cell | all decoded | all decoded | mean -0.75 %, median -0.73 %, range -2.31 % to +0.34 % (largest: 16-QAM 2048 B rate 0 pass 2, 25.42 -> 24.84 ms) | pass-to-pass max 1.07 % (this run), 1.18 % (0081) |
| QPSK 1/2 7936 B, pass 1 | 254.96 ms | 254.54 ms | +0.2 % | |
| 64-QAM 5/6 7936 B, pass 1 | 56.39 ms | 57.00 ms | -1.1 % | |
| `a1_bench` 0:7936:0, worker decode CPU / wall, two passes | 258.5, 260.0 / 312.4, 316.4 ms | 259.1, 258.5 / 313.2, 312.0 ms | -0.2 / +0.6 % CPU, -0.3 / +1.4 % wall | 1.4 % (0080/0081) |
| `a1_bench` 10:7936:0 | 58.3, 58.1 / 71.3, 71.6 ms | 58.3, 58.4 / 71.3, 71.2 ms | 0.0 / -0.5 % CPU | |

A1 verdict PASS in both passes, every burst decoded (`all_ok`), 0 dropped, highest real-time second 0.098 (limit 0.95). **The abort checks cost nothing measurable** (task 0080 budget statement: unchanged). No timing constant changed.

Log: `board_pi0085.log` (sections `demod_neon`, `a1`).

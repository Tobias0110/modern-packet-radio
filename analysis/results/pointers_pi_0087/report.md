<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
Written for: the project owner and Matthias (task 0087 items A.5 and E, the Pi check of the pointer types, Spans and references).

# Task 0087 on the Raspberry Pi 4: the pointer types, Spans and the reference changes cost nothing measurable

**No receiver, waveform or protocol change. Redundancy check: no protocol field changed. Goodput: 0 kbit/s (decode time unchanged within the noise).**

Reused: `cpp/tools/run_board_demod.sh`, `run_board_a1.sh`, `board_placement.sh` (unchanged; only a comment of `run_board_demod.sh` was synced), the
noise file of task 0085 (`cpp/build-pi85/stage/idle_noise_226k.iq32`), the run script pattern of task 0086 (`stagetimers_pi_0086`). New: the run script
`cpp/build-pi87/stage/run_pi87.sh` on the board (new and old in one session: `demod_new`, `demod_old`, `a1_new`, `a1_old`).

Binaries: AArch64 static `-O3` (`cpp/build.py cross-a64`, NEON). **New** = the tree of `a3947bd` (A.1-A.7 of task 0087: `fatal` Q-c / Q-d,
the `constexpr` geometry, `Nullable` traces and timers, Span / MatrixSpan kernel parameters, `NonNull` locals, the blanker without its `State&`).
**Old** = `08d14ba` (the end of task 0086, base of 0087).

**Placement:** read from the log headers: `demod_bench` and the `a1_bench` process pinned to **core 3, SCHED_FIFO 70**, alone on its core;
`a1_bench` with its product neighbours (TX thread core 2 FIFO 70, I/O proxy core 2 FIFO 80, decode worker core 2 SCHED_OTHER, 50 % loads on
cores 0-1, monitor core 1 FIFO 80); kernel arguments read from the board `isolcpus=2-3 irqaffinity=0-1`; governor `performance`; board otherwise
idle; temperature 37.0-42.4 degC; `vcgencmd get_throttled` 0x0 at every start, after every pass and at every end (12 readings).

| measurement | new against old, same session | noise |
|---|---|---|
| `demod_bench`, 99 cells + header-only, 2 passes (200 cell-passes), median of 5 per cell | all decoded in both; **mean -0.16 %, median -0.20 %, range -1.58 % to +1.90 %** (pass 1 mean -0.12 %, pass 2 -0.20 %) | pass-to-pass max 1.25 % (new), 0.99 % (old) |
| largest cell: QPSK 1/2 2048 B rate 2, pass 2 | 92.07 against 90.35 ms (+1.90 %); pass 1 of the same cell 90.93 against 90.63 ms (+0.33 %): the jitter of new's pass 2 (90.93 -> 92.07, its 1.25 %) | |
| QPSK 1/2 7936 B rate 0, pass 1 | 252.49 ms (old 252.45) | |
| 64-QAM 5/6 7936 B rate 0, pass 1 | 56.41 ms (old 56.52) | |
| `a1_bench`, 18 cases x 2 passes (36 case-passes) | **every verdict PASS, every count identical** (decoded data / ACK, bad 0, idle counts, calls, exchanges, `all_ok`); worker decode CPU mean -0.22 % (-2.08 to +0.86 %, 34 case-passes with a decode); idle fraction mean +0.91 % (-1.26 to +2.96 %); highest real-time second 0.249 (limit 0.95) | 1.4 % (0080/0081) |

**A.5 / A.7: no measurable cost.** The checked `Nullable::get()` runs once per decode stage (timing family only) or once per thread entry, the
Span parameters of the kernels add no measurable time (the generated code was not compared), and the bit-identity checks of the package (597 burst hashes, differential checker) show the same
output. **A.2 / A.4** (the `fatal` checks before the pilot writes, the `constexpr` geometry) are inside the same numbers.

Log: `board_pi0087.log` (sections `demod_new`, `demod_old`, `a1_new`, `a1_old`).

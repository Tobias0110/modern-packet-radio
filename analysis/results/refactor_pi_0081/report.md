<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
Written for: the project owner and Matthias (task 0081 item B7, the Pi acceptance of the refactor).

# Refactor of task 0081 on the Raspberry Pi 4: decode time unchanged

**No receiver, waveform or protocol change. Redundancy check: no protocol field changed. Goodput: 0 kbit/s (the decode time is unchanged within the noise).**

Reused: `cpp/tools/run_board_demod.sh` and `run_board_a1.sh` unchanged, the board logs of task 0078 (`raspi_0078/board_pi0078.log`, section `demod_neon`) and task 0080 (`pi_profile_0080/board_a1_pi0080.log`, section `a1`), `analysis/decode_model_0076.board_rows`.

**Placement:** read from the log headers: `demod_bench` pinned to **core 3, SCHED_FIFO 70**, alone on its core; `a1_bench` process on core 3 SCHED_FIFO 70 with the TX thread core 2 FIFO 70, I/O proxy core 2 FIFO 80, decode worker core 2 SCHED_OTHER (variant A), 50 % loads on cores 0-1; kernel arguments `isolcpus=2-3 irqaffinity=0-1` read from the board; governor performance; `get_throttled` 0x0 at every reading; each section after an idle wait. Binaries: `python3 cpp/build.py cross-a64-test` at commit `074d83a` (AArch64 static `-O3 -mcpu=cortex-a72 -ffp-contract=fast`, NEON). 2026-12-02.

| measurement | new (task 0081) | earlier | change | noise of the earlier two passes |
|---|---|---|---|---|
| `demod_bench`, 198 cells x 2 passes, median of 5 per cell | | task 0078 | mean +0.07 %, median +0.12 %, **largest +1.42 %** (16-QAM 3/4 2048 B rate 0, pass 2: 27.28 -> 27.67 ms) | 1.03 % (0078), 1.18 % (this run) |
| QPSK 1/2 7936 B, pass 1 | 254.54 ms | 255.57 ms | -0.4 % | |
| 64-QAM 5/6 7936 B, pass 1 | 57.00 ms | 56.93 ms | +0.1 % | |
| `a1_bench` 0:7936:0, worker decode CPU / wall, two passes | 259.1, 258.5 / 313.2, 312.0 ms | 261.7, 265.4 / 315.6, 318.9 ms (task 0080) | -1 to -3 % | 1.4 % |
| `a1_bench` 10:7936:0 | 58.3, 58.4 / 71.3, 71.2 ms | 58.4, 58.3 / 71.4, 71.2 ms | 0.0 % | |

10 of the 396 cell-passes differ from the 0078 run by more than the 0078 pass-to-pass maximum, all within the 1.18 % pass-to-pass noise of this run. A1 verdict PASS, every burst decoded, 0 dropped. The `ErrorOr` change (one storage, the checked mark) shows no cost.

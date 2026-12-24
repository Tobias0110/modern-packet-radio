<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
Written for: the project owner and Matthias (task 0086 items A.3 and F.2/F.3, Pi checks).

# Task 0086 on the Raspberry Pi 4: `StageTimers` in every build costs nothing measurable; `a1_bench` unchanged after the RX chain moved to `rx_chain.h`

**No receiver, waveform or protocol change. Redundancy check: no protocol field changed. Goodput: 0 kbit/s (decode time unchanged within the noise).**

Reused: `cpp/tools/run_board_demod.sh`, `run_board_a1.sh`, `board_placement.sh`, the 0085 binaries on the board (`cpp/build-pi85/stage/neon`, commit `84e8961`) and its noise file, `analysis/results/refactor_pi_0085/` as the earlier reference. New: the run script `cpp/build-pi86/stage/run_pi86.sh` (build folder, not committed: four calls, new then old, for `demod_bench` and `a1_bench`).

**Placement:** read from the log headers: `demod_bench` and the `a1_bench` process pinned to **core 3, SCHED_FIFO 70**, alone on its core; `a1_bench` with its product neighbours (TX thread core 2 FIFO 70, I/O proxy core 2 FIFO 80, decode worker core 2 SCHED_OTHER, 50 % loads on cores 0-1, monitor core 1); kernel arguments `isolcpus=2-3 irqaffinity=0-1` read from the board; governor performance; `get_throttled` 0x0 at every reading; temperature 36.5-42.3 degC (fan fitted); board idle before (load 0.00; HAT group 3 had ended, the chip in its idle state `MODE` 0x01). Binaries: `python3 cpp/build.py cross-a64 --simd neon --build-dir cpp/build-pi86` at main after A.3 and D (`716f798` content: `StageTimers` compiled in, no clock set; `a1_bench` on `cpp/tools/rx_chain.h`), AArch64 static `-O3 -mcpu=cortex-a72`, NEON. 2026-12-06 19:11-19:28. **Same session, new and old binary back to back** (no board drift between them).

| measurement | new (0086) against old (0085 binary), same session | new against the 0085 log | noise |
|---|---|---|---|
| `demod_bench`, 99 cells + header-only, 2 passes (200 cell-passes), median of 5 | all decoded; **mean -0.09 %, median -0.15 %, range -1.34 % to +0.81 %** | mean -0.01 %, range -1.22 % to +0.97 % | pass-to-pass max 1.08 % (new), 1.38 % (old) |
| QPSK 1/2 7936 B, pass 1 | 251.86 ms (old 252.28) | (0085: 254.96) | |
| 64-QAM 5/6 7936 B, pass 1 | 56.25 ms (old 56.18) | (0085: 56.39) | |
| `a1_bench`, 18 cases x 2 passes (36 case-passes) | **every verdict PASS, every count identical** (idle counts, decoded data / ACK, bad 0, drop 0); worker decode CPU mean +0.09 % (-2.13 to +2.13 %); idle fraction mean +0.62 % (-2.3 to +3.6 %); highest real-time second 0.246 (limit 0.95) | | 1.4 % (0080/0081) |

**A.3 (pending Matthias, question 9.7 of package 0085): the null check per stage costs nothing measurable; `StageTimers` stays in every build.**
**F.2: `a1_bench` gives the same results after the RX chain moved into `cpp/tools/rx_chain.h`** (counts identical, timing within the noise; on the PC its `--fast` count fields were identical before and after, report of the D agent in `review-package-0086.md`).

Log: `board_pi0086.log` (sections `demod_new`, `demod_old`, `a1_new`, `a1_old`).

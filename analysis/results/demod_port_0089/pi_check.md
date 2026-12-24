<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
Written for: the project owner and Matthias (task 0089 item A.7, the Pi check of A.3 and A.4).

# Task 0089 A.3 / A.4 on the Raspberry Pi 4: one `DemodStatus` per cause and the `forward.h` include pass cost no decode CPU

**No receiver, waveform or protocol change. Redundancy check: no protocol field changed. Goodput: 0 kbit/s (decode time unchanged within the noise).**

Reused: `cpp/tools/run_board_demod.sh`, `board_placement.sh` (unchanged), the method and the analysis of `analysis/results/pointers_pi_0087/`, the run
script pattern `run_pi87.sh` (new copy `cpp/build-pi89/stage/run_pi89.sh`, not tracked), `tools/raspi-board/raspi-run`, `raspi-sync-up`. New: nothing
but the run script (`demod_bench` only; `a1_bench` not run).

Binaries: AArch64 static `-O3` (`cpp/build.py cross-a64`, NEON, `--jobs 3`). **New** = tree of `f1ff29f` (HEAD: contains `979c0f9` A.3 and `5997139` A.4).
**Old** = `74836a9` (A.1 / A.2 done, before A.3 / A.4), built from a separate worktree.

**Placement:** read from the log headers: `demod_bench` pinned to **core 3, SCHED_FIFO 70**, alone on its core (`product_configuration yes`); kernel
arguments read from the board (`/proc/cmdline`) `isolcpus=2-3 irqaffinity=0-1`; governor `performance`; board Raspberry Pi 4, otherwise idle;
temperature 33.6-37.9 degC; `vcgencmd get_throttled` 0x0 at every start, after every pass and at every end (6 readings; no run discarded).
Sequence: `demod_new` (2 passes), then `demod_old` (2 passes), one session.

| measurement | new against old, same session | noise |
|---|---|---|
| `demod_bench`, 99 cells + header-only, 2 passes (200 cell-passes), median of 5 per cell | all decoded in both (decoded equal: yes); **mean +0.01 %, median -0.05 %, range -4.02 % to +1.15 %** (pass 1 mean 0.00 %, pass 2 +0.01 %) | pass-to-pass max 0.93 % (new), 3.67 % (old; the 512 B cells), mean 0.23 % / 0.41 % |
| largest cell: mode 0 7936 B rate 2, pass 2 | 352.95 against 354.37 ms (-0.40 %) | |
| mode 0 7936 B rate 0, pass 1 / 2 | 252.38 / 251.93 ms (old 252.61 / 251.04) | |
| mode 10 7936 B rate 0, pass 1 / 2 | 56.18 / 56.26 ms (old 56.41 / 56.09) | |
| extremes | +1.15 % (mode 10 2048 B rate 2, pass 1; 23.55 against 23.28 ms), -4.02 % (mode 3 512 B rate 1, pass 1; 14.69 against 15.31 ms: old's jitter, its own pass 2 differs by 3.67 %) | |

**A.3 / A.4: no measurable cost.** The two `int32_t` counts and the `if` per round (A.3) and the include order (A.4) are inside the noise; both
extremes lie in the smallest cells (15-24 ms) and go both ways.

Log: `board_pi0089.log` (sections `demod_new`, `demod_old`).

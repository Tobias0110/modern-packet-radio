<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# B.3 harness check: a static varying channel behaves like the per-attempt channel

Why: the time-varying runs give 5-15 kbit/s where the per-attempt table gives 35-65. If the channel option were wrong, a channel that does not vary
(fd 0.001 Hz) would also be slow. Command (PC, 2 jobs, 2026-12-08), once per channel:
`tools/loop_table.py --jobs 2 --seeds 2 --sizes 10000 --scenarios STRESS --policies fixed --no-scan-table --channel <ch> --fd-hz <fd> --max-s 300`

Goodput kbit/s, fixed mode (16-QAM 3/4 at 25 dB, 64-QAM 3/4 at 35 dB), seeds 1 / 2; in brackets the burst attempts:

| channel | STRESS 25 dB | STRESS 35 dB |
|---|---|---|
| per attempt (sim/cmp.py draw) | 16.83 (16) / 26.74 (14) | 5.57 (29) / 19.08 (17) |
| varying_norm, fd 0.001 Hz (static) | 26.74 (14) / 26.74 (14) | 29.01 (14) / 7.93 (31) |
| varying_norm, fd 1 Hz | 1.98 (51) / 4.48 (31) | **not arrived in 300 s** (98) / 4.91 (33) |

The static realisation is as good as the per-attempt draws (same spread over the draws), so the channel option is not the cause: the loss comes
from the change of the channel during the transfer. Power is normalised in both varying rows, so it is not flat fading either: the frequency
selectivity changing within and between bursts. Hypothesis (not tested here, a receiver topic): the equaliser is trained once per burst and the pilots
track a common gain / phase only, so relative tap changes during a 100-300 ms burst at fd 1 Hz (up to 0.6-1.9 rad per tap) are not followed.

<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# B.4: the effect of A on the loop's model column

The loop's model column is `run_transfer(case, model=True)` (tnc.radiolink ChannelEnv driving `run_exchange`: burst + TA + ACK, never the 90 ms).
12 rows of `analysis/results/loop_0087/table.json` (scan 100 / 4096, sizes <= 100 kB, random.seed(88) sample) re-run with the code of commit d88c204:

| row | model 0087 kbit/s | model now | difference |
|---|---|---|---|
| ALPINE 30 auto 10 kB seed 6 | 57.81 | 57.93 | +0.12 |
| AWGN 30 fixed 10 kB seed 1 | 60.34 | 60.55 | +0.21 |
| ALPINE 20 fixed 10 kB seed 6 | 46.91 | 47.03 | +0.12 |
| AWGN 30 auto 100 kB seed 8 | 90.36 | 90.49 | +0.13 |
| STRESS 35 auto 10 kB seed 1 | 57.81 | 57.93 | +0.12 |
| AWGN 15 auto 10 kB seed 4 | 44.12 | 44.19 | +0.07 |
| STRESS 25 auto 10 kB seed 7 | 57.81 | 57.93 | +0.12 |
| STRESS 35 fixed 10 kB seed 3 | 60.34 | 60.55 | +0.21 |
| AWGN 15 auto 10 kB seed 3 | 40.42 | 40.48 | +0.06 |
| ALPINE 20 fixed 10 kB seed 8 | 46.91 | 47.03 | +0.12 |
| STRESS 35 auto 100 kB seed 8 | 90.36 | 90.49 | +0.13 |
| ALPINE 30 fixed 10 kB seed 7 | 60.34 | 60.55 | +0.21 |

+0.06 to +0.21 kbit/s (+0.15 to +0.35 %): only the exact tails (8 / 7075 + 8 / payload rate instead of 2.3 ms) and the exact ACK (39.011 instead of
39.049 ms). The double count (36.75 ms) never entered the model column. The measured column changes for the same reason (the link clock's burst
model now equals the C++ burst; `finding_airtime_model_differs` 0), which is why the published table (B.1) is a new run at the corrected code.

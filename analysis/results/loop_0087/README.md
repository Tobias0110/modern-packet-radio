<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
Written for: the project owner and the planning chat (task 0087 item 0).

# Large IQ loop run (sim-box): does the +12.9 kbit/s of scan 10 ms / 1024 blocks hold?

**No, not as a single number.** The +12.9 kbit/s median of the 12-row table of task 0086 was seed 1. Over 8 seeds:

| subset (policy auto, gain = 10/1024 minus 100/4096 per seed) | n | median kbit/s | mean | sd | min | max |
|---|---|---|---|---|---|---|
| the 0086 rows (10 kB and 100 kB) | 96 | **+8.2** | +7.4 | 9.5 | -23.4 | +29.4 |
| 10 kB | 48 | **+11.7** | +10.9 | 8.4 | -8.9 | +29.4 |
| 100 kB | 48 | **+3.4** | +3.9 | 9.4 | -23.4 | +24.6 |
| 1 MB | 48 | **-1.0** | -1.2 | 4.5 | -11.4 | +6.2 |
| all | 144 | +3.6 | +4.5 | 9.1 | -23.4 | +29.4 |

- **Short transfers gain the most** (10 kB: +8.4 to +13.8 kbit/s mean per row; in AWGN 0 of 16 seeds negative): there every time-out is a large part of the transfer.
- **100 kB:** +1.4 to +5.3 kbit/s mean per row, 2-4 of 8 seeds negative; the spread (sd up to 16 kbit/s in STRESS) is mostly fading.
- **1 MB: AWGN gains +2.5 / +3.8 kbit/s (1 of 8 seeds negative each); the fading rows lose 2.4 to 3.9 kbit/s, with 6-8 of 8 seeds negative in every fading row (21 of 24): not noise in this model.** The time-outs drop from 8-10 per transfer to 0, but the transfer at scan 10 ms needs more retries (ALPINE 20 dB: 29.8 -> 37.5; pooled fading 1 MB: 32.4 -> 38.7) and uses the top modes 9 / 10 less (42 against 50 bursts per transfer).
  **Mechanism (a hypothesis, not tested):** at 100 / 4096 about 9 ACKs per transfer arrive after the sender's time-out; their codeword bitmaps never reach the rate controller. At 10 / 1024 every bitmap arrives and the controller steps down after each fade. With the loop's channel drawn independently per attempt (`sim/cmp.py`, task 0086 D.4), a fade says nothing about the next attempt, so stepping down costs goodput. A real channel is correlated over time, where stepping down after a fade can pay off. **So this effect may be partly a property of the per-attempt channel model.** The time-varying channel over a whole transfer (`sounder/channel_emu.py`) would settle it, together with the controller's reaction to time-outs.
- **The present receiver against the model** (summary.md, third table): every transfer arrives (432 of 432). The goodput is below the exchange model in every row:
  - AWGN: -2.0 to -31.7 kbit/s (mean per row);
  - fading: -13.1 to -59.6 kbit/s (there the model has no fading).
  - Time-outs per transfer at 100 / 4096: 6-16 with the auto policy, 12-13 with the fixed policies.
- **Reproducible:** every row of the 0086 tables (seed 1, 36 rows) is byte-identical in this run (goodput difference 0.0 on all 36), on another machine (the box: Xeon E5-2680 v4, g++ 12.2, the `modem_server` built there with `cpp/build.py release`).

Run: `sim-start loop87b ... tools/loop_table.py --seeds 8 --sizes 10000,100000,1000000 --jobs 54 --out analysis/results/loop_0087` (321 s on 54 jobs, 432 transfers plus their model runs); the harness is unchanged (the table header still names task 0086 and shows no commit: the box has no `.git`; the code was `08d14ba`). Assumptions as in the table header: RX filter delay 7 ms (H3 era) until HAT group 5, sender time-out in stream time, channel per attempt, one exchange at a time. Files: `table.md` / `table.json` (per transfer), `summary.md` / `summary.json` (`analysis/loop_summary_0087.py`).
**Goodput rule:** no default changed; the decision on scan 10 ms / 1024 blocks is the next update's. The measured effect is +8 to +14 kbit/s for 10 kB transfers and about +3 kbit/s for 1 MB in AWGN, but -2 to -4 kbit/s for 1 MB in fading with the per-attempt channel.

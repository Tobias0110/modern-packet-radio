<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) 2026 Tobias Ecker and Matthias Preymann -->
Written for: the project owner and the planning chat

# Exchange-time accounting: three functions, one exchange (task 0087 item B, analysis only)

Made by `analysis/exchange_accounting_0087.py` (numbers in `results.json`; test `tests/test_exchange_accounting_0087.py`). Nothing was transmitted and no function, profile or published table was changed.

## Answer

1. **Yes, the header is counted twice in `hwprofile.exchange_time_s` / `exchange_overhead_s` and in `linkrate.frame_airtime_s` (and in everything that adds `exchange_overhead_s` or 90 ms to a burst time): by 36.75 ms per exchange.** The 90 ms is `overhead_proto_s` of `analysis/link_test.py`: the protocol time of a whole exchange (data burst + turn-around + ACK burst + turn-around + gap) minus the PAYLOAD symbol time only. It contains the data burst's own preamble and header (9.0 + 27.7 ms), its training, the ACK (36.7 ms) and 3 x 5 ms. Every burst time that is added to it (`airtime.burst_s`, `links.burst_airtime_s`) already holds that preamble and header. The constants say so: `TA_S = 90 ms - HEADER_S - ACK_S`, so 90 ms = header 36.75 + ACK 39.05 + TA 14.20; in every preset `exchange_overhead_s - ta_s - ack_s` is exactly 36.75 ms (table 4.5). **This was found in task 0051; the owner decided on 2026-11-03 (task 0052) on two columns, conservative = burst + 90 ms as the headline and protocol = burst + 53.25 ms.** The loop now supplies the measurement for the second column.
2. **`run_exchange` / `radiolink` (burst + TA + ACK) is the right accounting.** The loop with the real C++ bursts and ACKs agrees with it: its link clock is `run_exchange`'s, and the physical time (real burst + TA + real ACK) is 0.9 ms shorter (0.2-1.0 % of the exchange). At 64-QAM 5/6, 1000 B `linkrate` is 32.6 ms too long (the header's 36.75 ms less the 2.30 ms ramp and the 1.84 ms header pilots that `links.burst_airtime_s` leaves out) and `hwprofile` 36.7 ms (the header exactly).
3. **The 180.2 / 187.5 / 217.0 ms of the review package (5.4 item 3) are not one case.** 187.5 ms is `linkrate` for a 1000 B burst (`links.burst_airtime_s` 97.5 ms + 90 ms); 180.2 ms and 217.0 ms are `run_exchange` and `hwprofile` for a burst of 126.95 ms (about 1.42 kB at 64-QAM 5/6, the burst the loop run sent). At equal bursts: `hwprofile` - `run_exchange` = 36.75 ms (217.0 - 180.2 = 36.8 is exactly that), `linkrate` - `run_exchange` = 32.6 ms (table 2).
4. **`airtime.burst_s` is 0.887 ms (payload rate 28.3 k), 0.604 ms (14.15 k), 0.039 ms (7.075 k) longer than the real C++ burst, constant, independent of mode and size (99 points).** Cause: `RAMP_S = 2.3 ms` is the tail of a header-only (ACK) burst, 2 x 8 symbols at the base rate 7.075 ksym/s = 2.2615 ms, rounded up to 2.3. In a data burst the second tail (8 symbols, half the RRC span of 16) is at the PAYLOAD rate: 8 / 28300 = 0.283 ms instead of 1.131 ms at rate 0. Real tails = 8 / 7075 + 8 / payload rate. With that, `exact_burst_s` equals the C++ burst to 1e-16 s on all points (not block rounding, not the I2S period). The ACK: model 39.049 ms, real 39.011 ms (the same 2.3 against 2.2615 ms).
5. **Effect in kbit/s** (section 4): replacing "burst + 90 ms" by "real burst + TA + ACK" raises the published conservative figures. 64-QAM 5/6, 28.3 ksym/s: 256 B 14.4 -> 18.9, 2048 B 65.2 -> 75.3, 7936 B 104.1 -> 110.2 kbit/s; 16-QAM 3/4 2048 B 49.0 -> 54.4; QPSK 1/2 2048 B 21.8 -> 22.8; the HAT group 3 sensitivity table (254 B messages) 14.33 -> 18.76 kbit/s at its plateau, the cost of the X1 filter at 437.700 MHz at 20 dB SNR -8.6 -> -12.3 kbit/s. **No goodput is reduced by the correction (it removes a double count and the ramp error); the published figures are low by 0.3 to 11.1 kbit/s at 1 kB and above and by up to 31 % for single 256 B frames.** The owner decides; section 5 proposes the formulas and lists the tables.

## 1. Where the 90 ms comes from and what it was meant to cover

- `docs/decisions/0016-rate-controller-and-burst-size.md` (line 14): the fixed overhead "preamble, header, ACK, turnarounds" is "about 45 ms" in the first text (an assumption); task 0011 measured it on the cabled loopback: 90-92 ms (ADR update 2026-10-18; 90-91 ms after task 0013). `docs/tnc-design.md` section 16 keeps 90 ms as `exchange_overhead_s` (its 0.045 in the text of that section is a different quantity, the burst-build start delay, replaced by the TX build model of task 0075).
- `analysis/link_test.py:149-154`: `dt = t_data + turn + t_ack + turn + gap`, `overhead_proto_s = dt - t_payload_s`. `docs/test-plan.md:440` breaks it down: preamble 9.0 + header 27.7 + training + ACK 36.7 + 3 x 5 ms = 88.5 ms + training 1.3-5.1 ms. It is protocol time from symbol counts, not wall clock.
- So it was meant to cover **everything of one exchange except the payload symbols**: the right quantity to add to the PAYLOAD time, the wrong one to add to a burst time (which holds preamble, header and training). `git log -S`: `EXCHANGE_OVERHEAD_S = 0.090` first appears in the task 0037 / 0040 commits (2026-10-30; `tnc/links.py`, `tnc/airtime.py`); `HwProfile.exchange_overhead_s` took it over in task 0053 (2026-11-04); `links.EXCHANGE_OVERHEAD_S` aliases it. The convention text is in `docs/tnc-design.md` section 3 (owner 2026-11-03); `analysis/exchange_convention_0051.py` and `two_column_0052.py` made the two columns.
- "Switching" in the comments of `hwprofile.py` / `links.py` is not a separate term: chip and TX turn-arounds are inside `ta_s` (the `sdr-dev*` presets add 2 x `tx_latency_s` to `ta_s` and to the overhead alike). The "header" in that comment is the data header, which is what makes the double count when a burst with its header is added.

## 2. Terms of each function (ms, 28.3 ksym/s)

Columns: preamble, header (with pilots; `links` leaves the pilots out: 34.9 against 36.7 ms), training, payload (with pilots), tail / ramp, ACK burst, turn-arounds (both), "unnamed" = the 90 ms as one lump. In no function (all zero in this protocol-profile run): the probe (header-only probes use `ack_s` as their burst), the receiver's decode-ready term `r` (`HwProfile.decode_ready_s`; `run_exchange` and `exchange_time_s(ready_s=)` both add `max(0, r - TA/2)`, so they agree on that term), a minimum ACK delay (same), the TX build / start delay (`start_s`, only in `exchange_time_s`), switching as a separate term. `corrected` = the proposal: real burst + TA + real ACK.

| case | function | preamble | header | training | payload | tail | ACK | TA | unnamed 90 | total |
|---|---|---|---|---|---|---|---|---|---|---|
| QPSK 1/2, 1000 B | run_exchange | 9.05 | 27.70 | 1.27 | 305.87 | 2.30 | 39.05 | 14.20 | - | **399.44** |
|  | linkrate | 9.05 | 25.87 | 1.27 | 305.87 | - | - | - | 90.00 | **432.05** |
|  | hwprofile | 9.05 | 27.70 | 1.27 | 305.87 | 2.30 | - | - | 90.00 | **436.19** |
|  | corrected | 9.05 | 27.70 | 1.27 | 305.87 | 1.41 | 39.01 | 14.20 | - | **398.51** |
| 16-QAM 3/4, 1000 B | run_exchange | 9.05 | 27.70 | 1.27 | 102.05 | 2.30 | 39.05 | 14.20 | - | **195.62** |
|  | linkrate | 9.05 | 25.87 | 1.27 | 102.05 | - | - | - | 90.00 | **228.23** |
|  | hwprofile | 9.05 | 27.70 | 1.27 | 102.05 | 2.30 | - | - | 90.00 | **232.37** |
|  | corrected | 9.05 | 27.70 | 1.27 | 102.05 | 1.41 | 39.01 | 14.20 | - | **194.70** |
| 64-QAM 5/6, 1000 B | run_exchange | 9.05 | 27.70 | 1.27 | 61.27 | 2.30 | 39.05 | 14.20 | - | **154.84** |
|  | linkrate | 9.05 | 25.87 | 1.27 | 61.27 | - | - | - | 90.00 | **187.46** |
|  | hwprofile | 9.05 | 27.70 | 1.27 | 61.27 | 2.30 | - | - | 90.00 | **191.59** |
|  | corrected | 9.05 | 27.70 | 1.27 | 61.27 | 1.41 | 39.01 | 14.20 | - | **153.92** |
| QPSK 1/2, 1 B (ACK-like) | run_exchange | 9.05 | 27.70 | 1.27 | 1.80 | 2.30 | 39.05 | 14.20 | - | **95.37** |
|  | linkrate | 9.05 | 25.87 | 1.27 | 1.80 | - | - | - | 90.00 | **127.99** |
|  | hwprofile | 9.05 | 27.70 | 1.27 | 1.80 | 2.30 | - | - | 90.00 | **132.12** |
|  | corrected | 9.05 | 27.70 | 1.27 | 1.80 | 1.41 | 39.01 | 14.20 | - | **94.45** |
| 64-QAM 5/6, 2048 B (aggregate) | run_exchange | 9.05 | 27.70 | 1.27 | 125.05 | 2.30 | 39.05 | 14.20 | - | **218.63** |
|  | linkrate | 9.05 | 25.87 | 1.27 | 125.05 | - | - | - | 90.00 | **251.24** |
|  | hwprofile | 9.05 | 27.70 | 1.27 | 125.05 | 2.30 | - | - | 90.00 | **255.37** |
|  | corrected | 9.05 | 27.70 | 1.27 | 125.05 | 1.41 | 39.01 | 14.20 | - | **217.70** |

Goodput (user bits / exchange time, clean channel, kbit/s):

| case | loop | run_exchange | linkrate | hwprofile | corrected |
|---|---|---|---|---|---|
| QPSK 1/2, 1000 B | 20.03 | 20.03 | 18.52 | 18.34 | 20.07 |
| 16-QAM 3/4, 1000 B | 40.90 | 40.90 | 35.05 | 34.43 | 41.09 |
| 64-QAM 5/6, 1000 B | 51.66 | 51.66 | 42.68 | 41.76 | 51.98 |
| QPSK 1/2, 1 B (ACK-like) | 0.08 | 0.08 | 0.06 | 0.06 | 0.08 |
| 64-QAM 5/6, 2048 B (aggregate) | 74.94 | 74.94 | 65.21 | 64.16 | 75.26 |

## 3. The loop's timeline (ground truth)

`sim/iqloop` with the real C++ chain (`modem_server`), ideal timing, zero decode time, no offsets, AWGN 40 dB, one data burst and its real ACK per case, `run_exchange` driving `IqEnv`. Times in ms. "loop" = the loop's link clock; the physical timeline is the real burst, the gap to the ACK start (TA/2 plus the burst-model overrun, rounded to the I2S period of 0.853 ms at both starts), the real ACK, the gap to the next start. TA is an INPUT of the loop (profile `protocol`, 14.2 ms, chip turn-around 0): the loop measures lengths, not a turn-around. `physical` = real burst + TA + real ACK.

| case | run_exchange | loop (link clock) | real burst | gap data -> ACK | real ACK | gap ACK -> next | physical | corrected |
|---|---|---|---|---|---|---|---|---|
| QPSK 1/2, 1000 B | 399.44 | 399.44 | 345.30 | 7.98 | 39.01 | 7.15 | 398.51 | 398.51 |
| 16-QAM 3/4, 1000 B | 195.62 | 195.62 | 141.48 | 7.85 | 39.01 | 7.28 | 194.70 | 194.70 |
| 64-QAM 5/6, 1000 B | 154.84 | 154.84 | 100.71 | 8.52 | 39.01 | 6.61 | 153.92 | 153.92 |
| QPSK 1/2, 1 B (ACK-like) | 95.37 | 95.37 | 41.24 | 8.26 | 39.01 | 6.87 | 94.45 | 94.45 |
| 64-QAM 5/6, 2048 B (aggregate) | 218.63 | 218.63 | 164.49 | 7.89 | 39.01 | 7.24 | 217.70 | 217.70 |

The loop equals `run_exchange` exactly (its link clock is `run_exchange`'s). The real bursts are shorter by the ramp constant, so the real exchange is 0.9 ms shorter; the corrected formula equals the physical time to within 1e-6 s (the test checks it).

## 4. Effect in kbit/s per table

Clean channel, 28.3 ksym/s unless said. "now" = the published formula, "corrected" = real burst + TA + ACK. The "protocol column" of task 0052 is burst + 53.25 ms (the same without the ramp / pilot exactness).

**4.1 `docs/competition-vara-fm.md`, `docs/tnc-design.md` sections 3 and 13, field-day 2026-11-01 figures** (these documents already show a protocol column next to the headline "now"; `exchange_convention_0051.py`, `two_column_0052.py`):

| mode | user bytes | now (burst + 90) | protocol column (burst + 53.25) | corrected | corrected - now |
|---|---|---|---|---|---|
| 64-QAM 5/6 | 256 | 14.4 | 19.5 | 18.9 | +4.5 |
| 64-QAM 5/6 | 512 | 26.0 | 33.9 | 33.0 | +7.0 |
| 64-QAM 5/6 | 1024 | 43.4 | 53.8 | 52.7 | +9.4 |
| 64-QAM 5/6 | 2048 | 65.2 | 76.4 | 75.3 | +10.0 |
| 64-QAM 5/6 | 4096 | 87.2 | 96.6 | 95.7 | +8.5 |
| 64-QAM 5/6 | 7936 | 104.1 | 110.8 | 110.2 | +6.1 |
| 16-QAM 3/4 | 256 | 13.4 | 17.7 | 17.2 | +3.8 |
| 16-QAM 3/4 | 512 | 22.9 | 28.9 | 28.2 | +5.3 |
| 16-QAM 3/4 | 1024 | 35.5 | 42.3 | 41.6 | +6.0 |
| 16-QAM 3/4 | 2048 | 49.0 | 55.0 | 54.4 | +5.5 |
| 16-QAM 3/4 | 4096 | 60.4 | 64.8 | 64.4 | +4.0 |
| 16-QAM 3/4 | 7936 | 68.1 | 70.9 | 70.7 | +2.5 |
| QPSK 1/2 | 256 | 10.0 | 12.2 | 12.0 | +2.0 |
| QPSK 1/2 | 512 | 14.4 | 16.6 | 16.4 | +1.9 |
| QPSK 1/2 | 1024 | 18.6 | 20.4 | 20.2 | +1.5 |
| QPSK 1/2 | 2048 | 21.8 | 22.9 | 22.8 | +1.0 |
| QPSK 1/2 | 4096 | 23.8 | 24.5 | 24.4 | +0.6 |
| QPSK 1/2 | 7936 | 25.0 | 25.3 | 25.3 | +0.3 |

The rule-A table of `docs/tnc-design.md` (64-QAM 5/6, 7936 B, `h3_streaming` 103.31, batch rows) is the conservative column too (`ack_ready_check_0071.py`: `OVH_EXTRA` = 90 ms instead of TA + ACK per round): every row gains 36.75 ms less per exchange, the streaming column 103.3 -> about 110.2 kbit/s (burst + 90: 103.4).

**4.2 HAT group 3 sensitivity table** (`analysis/results/hat_bringup_0084/report.md`, via `analysis/items123_goodput.py`: 254 B messages, AWGN, real-threshold PER, default profile; SNR in 34 kHz at 430 MHz):

| SNR dB | inside, now | inside, corrected | 437.7 MHz, now | 437.7 MHz, corrected | cost now | cost corrected |
|---|---|---|---|---|---|---|
| 0 | 4.59 | 4.96 | 0.00 | 0.00 | -4.59 | -4.96 |
| 5 | 9.95 | 11.90 | 0.00 | 0.00 | -9.95 | -11.90 |
| 10 | 11.74 | 14.57 | 0.00 | 0.00 | -11.74 | -14.57 |
| 15 | 13.35 | 17.12 | 0.00 | 0.00 | -13.35 | -17.12 |
| 20 | 14.15 | 18.46 | 5.58 | 6.13 | -8.57 | -12.34 |
| 25 | 14.33 | 18.76 | 9.95 | 11.90 | -4.38 | -6.86 |
| 30 | 14.33 | 18.76 | 11.74 | 14.57 | -2.58 | -4.20 |
| 35 | 14.33 | 18.76 | 13.58 | 17.50 | -0.75 | -1.26 |
| 40 | 14.33 | 18.76 | 14.15 | 18.47 | -0.17 | -0.30 |

The cost in kbit/s grows because the whole scale grows by 31 %; the loss in dB (19.4) does not change. The other outputs of `items123_goodput.py` (task 0046, lower_db candidates, mean goodput over SNR -2..26) scale by the same exchange-time ratio for the same bursts; the ranking of the candidates does not change.

**4.3 `analysis/native_goodput_0048.py` / `results/native_goodput_0048/report.md`** (`table_formula` = burst + 90; `emu_model` = `airtime.burst_s` + TA + ACK, already protocol; the emulator runs (`lossless_run`) come from `run_exchange` and are unchanged):

| mode | bytes | table_formula (now) | emu_model | corrected | corrected - now |
|---|---|---|---|---|---|
| 64-QAM 5/6 | 256 | 14.4 | 18.7 | 18.8 | +4.4 |
| 64-QAM 5/6 | 512 | 26.0 | 32.7 | 32.9 | +6.9 |
| 64-QAM 5/6 | 1024 | 43.4 | 52.3 | 52.6 | +9.2 |
| 64-QAM 5/6 | 2048 | 65.2 | 74.7 | 75.0 | +9.8 |
| 64-QAM 5/6 | 4096 | 87.2 | 95.1 | 95.4 | +8.2 |
| 64-QAM 5/6 | 7902 | 104.1 | 109.5 | 109.7 | +5.6 |
| 16-QAM 3/4 | 256 | 13.4 | 17.0 | 17.2 | +3.7 |
| 16-QAM 3/4 | 512 | 22.9 | 27.9 | 28.1 | +5.2 |
| 16-QAM 3/4 | 1024 | 35.5 | 41.2 | 41.4 | +5.9 |
| 16-QAM 3/4 | 2048 | 49.0 | 54.0 | 54.2 | +5.2 |
| 16-QAM 3/4 | 4096 | 60.4 | 64.0 | 64.1 | +3.7 |
| 16-QAM 3/4 | 7902 | 68.1 | 70.3 | 70.4 | +2.3 |

**4.4 `analysis/ack_delay_cost_0047.py` (`exchange_time_s`, 2048 B, minimum ACK delay 0 / 59.5 ms HackRF):**

| mode | bytes | now 0 ms | corrected 0 ms | now 59.5 ms | corrected 59.5 ms |
|---|---|---|---|---|---|
| 64-QAM 5/6 | 2048 | 64.2 | 75.3 | 53.2 | 60.7 |
| 16-QAM 3/4 | 2048 | 48.4 | 54.4 | 41.9 | 46.4 |
| QPSK 1/2 | 2048 | 21.7 | 22.8 | 20.3 | 21.3 |

The cost of the HackRF delay at 64-QAM 5/6: now -10.9 kbit/s, corrected -14.6 (the ACK extra falls on a shorter exchange).

**4.5 Presets through `hwprofile.exchange_time_s`** (task 0075 loopback goodput `analysis/loopback_0075.py` with `sdr-dev` and `h3_batch_neon`; `ack_ready_check_0071` / `ack_ready_sim_0069` conservative columns; `blanker_order_0063` e2e column = burst samples / 226.4 kS/s + 90 ms). `overhead - TA - ACK` is 36.75 ms in EVERY preset, so the correction is the same 36.75 ms per exchange (+ 0.9 ms ramp) everywhere:

| profile | case | overhead - TA - ACK ms | now | corrected | corrected - now |
|---|---|---|---|---|---|
| protocol | 64-QAM 5/6, 2048 B | 36.75 | 64.2 | 75.3 | +11.1 |
| protocol | QPSK 1/2, 1000 B | 36.75 | 18.3 | 20.1 | +1.7 |
| h3_batch_neon | 64-QAM 5/6, 2048 B | 36.75 | 64.2 | 75.3 | +11.1 |
| h3_batch_neon | QPSK 1/2, 1000 B | 36.75 | 18.3 | 20.1 | +1.7 |
| pi4_batch_neon | 64-QAM 5/6, 2048 B | 36.75 | 64.2 | 75.3 | +11.1 |
| pi4_batch_neon | QPSK 1/2, 1000 B | 36.75 | 18.3 | 20.1 | +1.7 |
| sdr-dev | 64-QAM 5/6, 2048 B | 36.75 | 25.8 | 27.5 | +1.6 |
| sdr-dev | QPSK 1/2, 1000 B | 36.75 | 9.8 | 10.3 | +0.5 |
| sdr-dev-stamped | 64-QAM 5/6, 2048 B | 36.75 | 63.9 | 74.9 | +11.0 |
| sdr-dev-stamped | QPSK 1/2, 1000 B | 36.75 | 18.3 | 20.0 | +1.7 |
| sdr-dev-burststart | 64-QAM 5/6, 2048 B | 36.75 | 59.5 | 68.9 | +9.4 |
| sdr-dev-burststart | QPSK 1/2, 1000 B | 36.75 | 17.5 | 19.1 | +1.6 |

`loopback_0075` gives the same goodput for the Python and the C++ modem in every cell ("no decision reduces goodput"); the correction scales both equally, no verdict changes. `blanker_order_0063` adds 90 ms to the real burst samples (tails and header included): its e2e figures are low by 36.75 ms per exchange (about 11 kbit/s at 64-QAM 5/6 and 2 kB, 5 kbit/s at 16-QAM 3/4); its paired comparisons between blanker variants use the same bursts and are unaffected.

**4.6 `apps/filexfer/linkrate.frame_airtime_s` users** (`engine.rate_hint` x 0.85 = the file engine's first rate estimate; `measure.py` "single-frame ceiling"; `simchannel.py` = the per-frame time of the application-test medium, which has NO radio ACK, so the 90 ms stands for the whole exchange and the same correction applies). Single-frame transfer, block 256 / 1000 / 7875 B (frame = block + 27, burst of frame + 2 user bytes):

| mode | block B | frame ms now | frame ms corrected | ceiling now | ceiling corrected | rate hint now | rate hint corrected |
|---|---|---|---|---|---|---|---|
| QPSK 1/2 | 256 | 214 | 180 | 9.6 | 11.4 | 8.1 | 9.7 |
| QPSK 1/2 | 1000 | 441 | 407 | 18.1 | 19.6 | 15.4 | 16.7 |
| QPSK 1/2 | 7875 | 2532 | 2499 | 24.9 | 25.2 | 21.1 | 21.4 |
| 16-QAM 3/4 | 256 | 155 | 122 | 13.2 | 16.8 | 11.2 | 14.3 |
| 16-QAM 3/4 | 1000 | 231 | 198 | 34.6 | 40.5 | 29.4 | 34.4 |
| 16-QAM 3/4 | 7875 | 928 | 895 | 67.9 | 70.4 | 57.7 | 59.8 |
| 64-QAM 5/6 | 256 | 144 | 110 | 14.3 | 18.6 | 12.1 | 15.8 |
| 64-QAM 5/6 | 1000 | 189 | 156 | 42.3 | 51.4 | 35.9 | 43.7 |
| 64-QAM 5/6 | 7875 | 607 | 574 | 103.7 | 109.8 | 88.1 | 93.3 |

`links.EmulatedLink.send` delays a frame by burst + 90 ms: a latency (36.75 ms too late), not a goodput figure. `sim/tnc_aggregate.py` has its own `EXCHANGE_OVERHEAD_S`; not recomputed.

## 5. Proposal (the owner decides; nothing is applied)

1. **One definition**: `exchange = exact burst (preamble + header with pilots + training + payload with pilots + tails 8 / 7075 + 8 / payload rate) + ta_s + ack_s (+ extra of the ACK slot + start delay)`; `ack_s = HEADER_S + 16 / 7075 = 39.01 ms` (now 39.05), `ta_s` stays 14.20 ms (a protocol parameter; the chip turn-around is added to it as now).
2. **Code, in a later task**: (a) `airtime.RAMP_S` becomes a function of the payload rate (8 / 7075 + 8 / payload rate; ACK 16 / 7075), so `airtime.burst_s` equals the C++ burst and the loop's `finding_airtime_model_differs` stays 0; (b) `hwprofile.exchange_overhead_s` is derived (`ta_s + ack_s`, 53.2 ms) instead of a stored 90 ms and `exchange_time_s` = burst + `ta_s` + `ack_s` + extra + start; (c) the aliases `links.` / `linkrate.` / `airtime.EXCHANGE_OVERHEAD_S` follow (`tests/test_hwprofile_0053.py` checks them); (d) `links.burst_airtime_s` delegates to `airtime.burst_s` or is dropped (it lacks the header pilots 1.84 ms and the tails); (e) the wording of ADR 0016 and of the `hwprofile.py` comment: "90 ms = protocol time without the payload symbols, never added to a burst".
3. **Tables the correction touches** (4.1-4.6): `docs/competition-vara-fm.md`, `docs/tnc-design.md` (sections 3, 13, the rule-A table, the preset section), the field-day 2026-11-01 report, `results/native_goodput_0048`, `ack_delay_cost_0047`, `items123_goodput` and with it the HAT group 3 sensitivity table, `loopback_0075` and `ack_ready_*` conservative columns, `blanker_order_0063` e2e column, the file engine's `rate_hint` and `simchannel`, `docs/hardware/radio-interface-requirements.md` ("90 ms per exchange"). Unchanged because built from `run_exchange` / `radiolink`: the model column of `loop_0086`, `emu_model`, the file-transfer runs on `nativesim`.
4. **Goodput rule:** the correction lowers no goodput; it raises the published conservative figures (section 4). The conservative column was a deliberate margin of the owner (2026-11-03); if it stays a headline it should be called "burst + 90 ms (header counted twice)", and the loop-confirmed protocol figure be the headline.

## Assumptions and interpretations

- "Loop's real exchange" = `run_exchange` driving `IqEnv` with the real C++ data and ACK bursts (ideal timing, no offsets). TA (14.2 ms) is the profile's input; the loop cannot measure it (HAT groups 4-5 measure the chip turn-around). The physical column uses the real lengths with the profile's TA.
- Five cases at 28.3 ksym/s (rate index 0), one burst with one ACK, no retry; "1000 B" = 1000 user bytes of the burst (`n_user`), the aggregate 2048, "1 B" one user byte.
- "Corrected" columns are computed by formulas inside this script (`exact_burst_s`, `corrected_exchange_s`); a corrected HAT figure keeps the PER and mode choice of the original calculation. The "now" columns reproduce the published numbers to 0.1 kbit/s.

Reused: `tnc/radio_ack.run_exchange`, `sim/iqloop` (`IqEnv`, `make_world`, `ModemServer`), `tnc/airtime.py`, `tnc/links.py`, `tnc/hwprofile.py`, `apps/filexfer/linkrate.py`, `analysis/exchange_convention_0051.py` and `two_column_0052.py` (the earlier double-count finding and the owner's two columns), `analysis/items123_goodput.py`, `results/native_goodput_0048`, `analysis/ack_delay_cost_0047.py`, the harness pattern of `tests/test_iqloop_0086.py`. New: the per-function term table, the exact tail formula and its cause, the loop timeline per case, the effect lists.

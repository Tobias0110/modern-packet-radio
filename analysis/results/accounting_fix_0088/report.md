<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0088 report, parts A and B: one exchange definition, the loop as the published goodput, where the time goes

Written for the owner and the planning chat. Part C (SX1255 TX LO calibration) has its own report: `analysis/results/hat_txcal_0088/report.md`.

Existing: `analysis/results/exchange_accounting_0087/report.md` (the specification, section 5), `analysis/results/loop_0087/` (the large loop run, the 1 MB fading finding), `tools/loop_table.py` and `sim/iqloop/` (the two-modem IQ loop), `sounder/channel_emu.py` (Jakes fading).
Reused: all of these; `sounder/channel_emu.Emulator` for the time-varying channel; the 0087 seeds 1-8 and rows.
New: the definition in `tnc/airtime.py` / `tnc/hwprofile.py` and the test `tests/test_exchange_definition_0088.py`; `analysis/accounting_fix_0088.py` (recomputed tables); `analysis/loop_published_0088.py` (the published table); `analysis/loop_decomp_0088.py` (the decomposition); `analysis/loop_varying_0088.py` (B.3 summary); `sim/iqloop` channel option `varying` / `varying_norm`; `docs/goodput-figures-status.md`.

Redundancy check: no protocol field changed (no native key, message, frame header or session item); the change is in the accounting of the time only.

## Summary in kbit/s (goodput rule)
- **A raises the exchange-model figures and lowers none.** 64-QAM 5/6: 256 B 14.4 -> 18.9, 2048 B 65.2 -> 75.3, 7936 B 104.1 -> 110.2 kbit/s; 16-QAM 3/4 2048 B 49.0 -> 54.4; QPSK 1/2 2048 B 21.8 -> 22.8; rule A streaming 103.31 -> 110.06; HAT group 3 plateau 14.33 -> 18.76. Every table: `report_A.md`; every figure family with old / new / where: `docs/goodput-figures-status.md`.
- **The published goodput is now the measured loop value** (B.1), clearly lower than the model: auto policy, median of 8 seeds, AWGN 30 dB 1 MB **75.0**, 100 kB 68.6, 10 kB 30.2, 1 kB **3.8** kbit/s; ALPINE 20 dB 1 MB 40.5; STRESS 25 dB 1 MB 34.9.
- **Finding for the owner: 1 kB transfers are below VARA FM wide** (3.5-4.3 kbit/s against VARA's 5-10 real): a 1 kB transfer takes about 2 s, of which time-outs and retries are 43-52 % (B.2). From 10 kB upward the loop is above VARA in every channel of the table (22.5-30.2 kbit/s at 10 kB, 34.9-75.0 at 1 MB).
- The model column of the loop moves by +0.06 to +0.21 kbit/s only (B.4).
- **B.3: the negative sign of scan 10 ms / 1024 blocks at 1 MB with fading survives a time-varying channel** (128 of 128 pairs, median -0.9 to -7.5 kbit/s; at 100 kB it turns negative too). **Larger finding: with a channel that evolves during the transfer (fd 1-5 Hz) the fading rows fall to 5.6-14.8 kbit/s at 1 MB (published per-attempt table: 34.9-65.6), at or below VARA FM wide**; the harness is not the cause (static check). The published table is labelled optimistic for fading paths.

## A. One definition of the exchange time
1. Definition (`tnc/airtime.py`, `tnc/hwprofile.py`): **exchange = exact burst + TA + ACK**. `airtime.tail_s(rate) = 8 / 7075 + 8 / payload rate` (the exact tails; `RAMP_S` = the ACK's tail); `ack_s = HEADER_S + 16 / 7075 = 39.011 ms`; `ta_s = 14.202 ms` unchanged; `hwprofile.exchange_overhead_s` = ta_s + ack_s = **53.21 ms**, a derived property (`from_dict` refuses it as an input). The old 90 ms counted the header twice (36.75 ms per exchange). `tnc/links.burst_airtime_s`, `tnc/radiolink`, `apps/filexfer/linkrate` and `sim/tnc_aggregate` use the one function.
2. `cpp/generated/modem_constants.{h,json}` were regenerated (the generated constants carry the exact ACK time); no hand-written C++ changed; note for Matthias: `docs/cpp-port/review-package-0088.md`.
3. **Double-count test** `tests/test_exchange_definition_0088.py` (15 tests): for every preset of `hwprofile`, the five reference cases of the 0087 accounting report through the loop (`sim/iqloop`, ideal timing) against `run_exchange` to 1e-6 s, and the former formula is shown to be off by exactly HEADER_S (36.75 ms); burst equality Python / C++ model for 11 modes x 3 rates.
4. Figures regenerated, figure now / corrected per table: `report_A.md` sections 1-8 (exchange model, rule-A table, HAT group 3 sensitivity, `native_goodput_0048`, `ack_delay_*`, presets / `loopback_0075`, `blanker_order_0063`, file engine, `radio-interface-requirements.md`). New output in `<old folder>_0088/`; nothing deleted or overwritten. **Paired comparisons keep their verdicts:** blanker A / B, 14 of 18 rows with a non-zero difference keep the sign and the ranking (example 64-QAM 5/6 250 B, 50 impulses/s: B - A -0.065 -> -0.088 kbit/s, A still better).
5. Old data marked: "Superseded (task 0088)" first line on every affected report / doc section; `docs/goodput-figures-status.md` (one row per family); `exchange_convention_0051.py` / `two_column_0052.py` kept as history with the marker; ADR 0016 / 0026 / 0027 amended.
6. **Class change (A.6):** the published "conservative" column was a model with a deliberate margin (5.5 % at 7936 B, 13.4 % at 2048 B, 23.8 % at 256 B); it is replaced by a model without margin (an upper bound for an ideal receiver), which is therefore no longer a headline: the measured loop table (B.1) is.

## B.1 The published table
`analysis/results/accounting_fix_0088/published.md` / `.json` (made by `analysis/loop_published_0088.py` from `analysis/results/loop_0088/table.json`; reproduce: `tools/loop_table.py --out analysis/results/loop_0088 --jobs 54` on the sim-box, then `python3 analysis/loop_published_0088.py`). 480 transfers (6 channels x 2 policies x 5 sizes x 8 seeds), **all arrived**. Receiver as it is (scan 100 ms, 4096-sample blocks; no default changed). Every assumption is in the table header (pi4_batch_neon, 150 kS/s, RX filter delay 7 ms H3-era until HAT group 5, CFO +-2.5 kHz and SCO +-25 ppm per station, no third station, channel per attempt). Auto policy medians (kbit/s):

| channel | 1 kB | 10 kB | 100 kB | 1 MB |
|---|---|---|---|---|
| AWGN 30 dB | 3.8 | 30.2 | 68.6 | 75.0 |
| AWGN 15 dB | 4.3 | 22.5 | 51.0 | 52.1 |
| ALPINE 30 dB | 3.8 | 30.2 | 62.4 | 65.6 |
| ALPINE 20 dB | 3.9 | 27.1 | 36.5 | 40.5 |
| STRESS 35 dB | 3.7 | 24.5 | 40.5 | 41.6 |
| STRESS 25 dB | 3.5 | 22.7 | 35.1 | 34.9 |

The table with the spread (2.5-97.5 %), the mean with its 95 % CI, the model column, the transfer time, time-outs and retries is in `published.md`; it replaced the model figures as the goodput in `docs/competition-vara-fm.md` and `docs/tnc-design.md` (the model stays beside it, labelled "upper bound for an ideal receiver").

## B.2 Where the time goes
`decomposition.md` / `.png` (`analysis/loop_decomp_0088.py`): per row the shares of the measured transfer time: preamble + header, training + payload + tails, TA, ACK burst, scan wait, decode wait, ACK slot other, the sender's ACK detection, retries, time-out waits, probes, idle. **The parts add up to the measured time; residual 0.0 s in every row** (the span list is sorted by stream time).
- Short transfers (1 B, 1 kB): time-out waits 21-41 % (1 kB 21-29 %, 1 B 39-41 %), repeated bursts 22-29 %, the sender's ACK detection 9-15 %; payload + training under 16 %. About 10 time-outs per transfer; a 1 B transfer takes 2.0 s.
- 1 MB: training + payload 55-68 %, the sender's ACK detection 7-14 %, decode wait about 7 %, ACK burst about 3 %.
- Levers to name (no verdict, the owner's in the next update): the time-out and the first-exchange behaviour (short transfers), the ACK detection / scan wait (all sizes; the scan-wait analysis), the ACK air time (39 ms, about 20 % of a short exchange: a protocol lever).

## B.3 The 1 MB fading question with a time-varying channel
Run: `tools/loop_table.py --channel varying|varying_norm --fd-hz 1|5 --scenarios ALPINE,STRESS --policies auto --seeds 8 --sizes 10000,100000,1000000 --jobs 54` on the sim-box, four configurations (`analysis/results/loop_varying_0088/{v1,n1,v5,n5}/table.md`; the JSON stays out of git), code at commit ea26989 (A applied). Summary: `analysis/results/loop_varying_0088/summary.md` (`analysis/loop_varying_0088.py`).
- **Channel:** one `sounder/channel_emu` realisation per transfer (ADR 0005 tap profiles, each tap a Jakes process), read at the true air time of every sample, so the channel evolves over the whole transfer and between the bursts and ACKs. `varying` keeps the Rayleigh power fades; `varying_norm` normalises the total tap power at every instant (only the frequency selectivity changes, like the unit-power per-attempt draw). Seeds 1-8, the realisation seeded by `SeedSequence([seed, 0x0088])`; both scan variants of a pair see the same realisation.
- **Doppler:** no measured Doppler exists yet (ADR 0005 freezes it after field data). 1 Hz stands for fixed stations with moving scatterers (on 2 m it is the Doppler of 7.5 km/h, on 437.7 MHz of 2.5 km/h); 5 Hz for a slowly moving station or a windy vegetated path (37 / 12 km/h). Both are below the 13 Hz of 100 km/h on 2 m in the risk register.
- **Metric:** delivered rate (`delivered_kbps`): file size over transfer time, or the confirmed bytes over max_s = 900 s for a transfer that hit max_s (all STRESS 1 MB transfers did; ALPINE 1 MB 1-7 of 16 per configuration).

**The negative sign at 1 MB survives in every configuration:** scan 10 ms / 1024 blocks minus 100 ms / 4096, median over 8 seeds (kbit/s), negative seeds:

| channel | ALPINE 20 dB | ALPINE 30 dB | STRESS 25 dB | STRESS 35 dB |
|---|---|---|---|---|
| per attempt (0087) | -3.9 (7/8) | -2.4 (7/8) | -4.7 (6/8) | -2.6 (8/8) |
| varying 1 Hz | -5.6 (8/8) | -5.8 (8/8) | -1.5 (8/8) | -1.4 (8/8) |
| varying_norm 1 Hz | -7.5 (8/8) | -5.1 (8/8) | -1.5 (8/8) | -1.2 (8/8) |
| varying 5 Hz | -6.1 (8/8) | -4.4 (8/8) | -1.1 (8/8) | -1.2 (8/8) |
| varying_norm 5 Hz | -7.5 (8/8) | -7.0 (8/8) | -0.9 (8/8) | -0.9 (8/8) |

128 of 128 time-varying pairs at 1 MB are negative (per attempt: 28 of 32). The README's hypothesis (the per-attempt channel rewards not stepping down) is therefore **not** the explanation: the sign is stronger with a channel that evolves. At 100 kB the sign also turns: per attempt +3.1 to +5.8, time-varying -0.0 to -7.5 (5 to 8 of 8 seeds negative in most rows). At 10 kB it is positive at 1 Hz (+0.5 to +8.2) and negative at 5 Hz (-0.0 to -4.0). No receiver default changed; the decision is the owner's in the next update.

**Finding for the owner (goodput rule): in a time-varying multipath channel the loop's goodput is far below the published table.** Base variant (scan 100 / 4096, auto), median kbit/s: ALPINE 1 MB 11.8-14.8, STRESS 1 MB 5.6-6.7 (all hit 900 s), ALPINE 10 kB 9.2-18.4, STRESS 10 kB 5.7-7.8; per attempt the same rows give 40.5-65.6, 34.9-42.1, 27.1-30.2 and 22.7-24.5. That is at or below VARA FM wide (5-10 kbit/s real). **The published table (B.1) uses the per-attempt channel, which is static during a burst; for fading paths it is optimistic, and its header says so.** Harness check (`analysis/results/loop_varying_0088/static_check.md`): the same channel option with fd 0.001 Hz gives the per-attempt rates (STRESS 10 kB fixed mode 26.7 / 26.7 / 29.0 / 7.9 against 16.8 / 26.7 / 5.6 / 19.1 kbit/s), fd 1 Hz with the power normalised gives 2.0 / 4.5 / not arrived / 4.9: the loss is caused by the change of the frequency selectivity during the transfer, not by the option itself and not by flat fades. Hypothesis, not tested (a receiver topic, outside this task): the equaliser is trained once per burst and the pilots follow a common gain and phase only, so relative tap changes over a 100-300 ms burst at fd 1 Hz are not followed. Proposed next step for the owner to decide: a burst-length / equaliser-tracking study on this channel option before any receiver default is chosen from the scan-wait analysis, and field Doppler data (ADR 0005) to fix fd.

## B.4 Effect of A on the loop's model column
`b4_model_check.md`: 12 rows of the 0087 table re-run at the corrected code: **+0.06 to +0.21 kbit/s** (exact tails and ACK constant only); the double count never entered the model column (it is built from `run_exchange`).

## D. Verification
- **Full pytest once (2026-12-08, PC): 2250 passed, 5 skipped, 1 failed** (`test_make_index`: the index was regenerated at the end; then `test_make_index`, `test_protocol_inventory`, `test_exchange_definition_0088`, `test_hat_txcal`: 66 passed). The vector drift tests (`test_blanker_vectors`, `test_search_vectors`, `test_stage_vectors`, `test_session_vectors_0049`) are in the suite and pass: **no receiver code was touched**, the decoded results of Python and C++ are unchanged; in `cpp/` only the generated constants changed (`review-package-0088.md`).
- **`finding_airtime_model_differs` = 0** in the loop (the link clock's burst model equals the C++ burst for 11 modes x 3 rates; test in `test_exchange_definition_0088.py`).
- B: the table is reproducible from one command (B.1); the decomposition's parts add up to the measured transfer time with residual 0.0 s in every row (B.2); the time-varying run with its seeds 1-8 and the seeding rule (B.3), plus the static harness check.
- No default, preset, receiver behaviour, waveform or protocol field changed (Redundancy check: no protocol field changed). Nothing on air.


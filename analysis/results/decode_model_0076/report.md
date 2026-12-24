Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
Written for: the project owner (task 0076 item 7).

**Batch decode, test configuration: not an accepted goodput; the product needs streaming (owner 2026-11-21).** (task 0077 item 1; the h3 batch numbers below describe the batch decoder as a test configuration.)

# Decode model of the h3 presets fitted to the pinned board runs (task 0076 item 7, route C, first adoption)

**Reused:** `analysis/tx_build_model_0075.py` (the pattern: log reader, fit, residual table, goodput cells, results.json), `analysis/tx_start_0073.py` (`fade_job` structure, ALPINE cells, 24 seeds as in 0075), `analysis/prep_s_0074.py` (`real_path_job`, the RadioLink path), `analysis/ack_ready_check_0071.py` (`fake_burst`, `Adaptor`, `Lossless`, `OVH_EXTRA`), `analysis/ack_ready_sim_0069.py` (`_dm().work`, `draw_r`, `CHAIN_S`), `tests/test_ack_ready_0071.py` (GOLDEN_SWEEP, SCRIPTS), `modem/parallel.py`; data `analysis/results/pinned_0076/board_base0076.log` (section `demod`, NEON) and `board_runA0076.log` (section `demod_none`, scalar), proposal and method of `analysis/results/demod_board_0075/report.md`.

**Redundancy check:** a profile setting (seconds, seconds per bit, seconds per symbol: the existing fields `decode_c0_s`, `decode_c1_s_per_bit`, `decode_c2_s_per_symbol`), host side, no wire byte, no native key (the key-10 wire format is unchanged; only the preset values differ); the decode model is the only source of the receiver's ACK time (rule A: the sender's time-out and the receiver's ACK slot both come from `decode_ready_s`), nothing else added, no sentinel, no new field; 0 bytes on air, 0 kbit/s of overhead on air (the goodput cost is the longer exchange time, below).

**Goodput statement (owner rule 2026-10-31; step 1 numbers, superseded by step 2 below: 64-QAM 5/6 7936 B -18.8, QPSK 1/2 7936 B -5.2, ALPINE 7936 -11.3 kbit/s):** the adoption **reduces the modelled goodput of the h3 presets**: conservative column, clean channel, `h3_batch_neon`: 64-QAM 5/6 7936 B **-20.4 kbit/s** (85.3 -> 64.9), 2048 B **-10.2** (54.3 -> 44.1); QPSK 1/2 7936 B **-5.8** (21.1 -> 15.3), 2048 B **-4.7**; 16-QAM 3/4 7936 B -14.5; ALPINE 18 dB cap 7936 B **-12.3** (50.8 -> 38.5), cap 2048 B -7.2; real RadioLink path 7900 B -22.6, 2048 B -13.5. The loss is real on this hardware with this code (the C++ demodulator takes 0.60-0.78 of the burst air time at 28.3 ksym/s); the old model only hid it. Still above VARA FM wide (5-10 kbit/s real) in every cell. The owner can stop after this step; steps after the speed-ups (item 2 and what follows) give part of it back.

## Step 1 (pinned, before the speed-ups)

Data: board `nanopineo`, product configuration (core 3, SCHED_FIFO 70, isolcpus 2-3, governor performance), `demod_bench` median of 5, both passes, **198 cells** (11 modes x 7936 / 2048 / 512 B x 3 symbol rates x 2 passes; the header-only candidate rows are not cells). Fit: `scipy.optimize.nnls` on the rows [1, info bits, symbols at that rate] weighted by 1 / y (relative error), info bits and symbols from `decode_model_0069.work`, exactly the method of the 0075 proposal.

**c0 of the profile = fitted c0 + 4.04 ms.** The measured time is `demodulate()` alone; the preset convention is "c0 includes the 4.04 ms rest of the ACK chain D1" (`CHAIN_S` of `ack_ready_sim_0069`, `hwprofile` docstring), so 4.04 ms is added to the fitted c0 (NEON 13.73 -> 17.77 ms, scalar 13.35 -> 17.39 ms). The 0075 proposal quoted the bare fit (17.1 ms on the unpinned data) and did not say that the chain must be added: the preset value is 4 ms higher than the "proposal" would have been. The residual table below is the model **without** the chain against the measured median.

| profile | c0 incl. chain (ms) | c1 (us per info bit) | c2 at 28.3 / 14.15 / 7.08 ksym/s (us per symbol) | k |
|---|---:|---:|---|---:|
| h3_batch_neon old (0075) | 5.76 | 0.374 | 4.30 / 7.10 / 12.69 | 1 |
| h3_batch_neon step1 | 17.77 | 0.244 | 21.07 / 24.05 / 29.37 | 1 |
| h3_batch_scalar old (0075) | 6.03 | 1.426 | 4.30 / 7.10 / 12.69 | 1 |
| h3_batch_scalar step1 | 17.39 | 1.322 | 21.21 / 24.16 / 29.81 | 1 |
| h3_unknown_peer old (0075) | 5.76 | 0.374 | 4.30 / 7.10 / 12.69 | 1.5 |
| h3_unknown_peer step1 | 17.77 | 0.244 | 21.07 / 24.05 / 29.37 | 1.5 |


Fitted values (before rounding): NEON c0 13.729 ms, c1 0.24394 us, c2 21.068 / 24.050 / 29.365 us; scalar c0 13.352 ms, c1 1.3224 us, c2 21.207 / 24.157 / 29.809 us. The 0075 unpinned NEON fit was c0 17.1 (no chain), c1 0.207, c2 20.7 / 23.6 / 28.9: the pinned values are 2-3 % higher in c2 (RT throttling of long calls, `pinned_0076/report.md`).

### Residuals against the board (relative error of the model, 198 rows per build)
NEON: **rms 7.4 %, largest -23.3 %** (7936 B QPSK 1/2, 28.3 ksym/s, pass 2: model 1471 ms, board 1918 ms), largest over-estimate +11.4 %. Scalar: **rms 7.2 %, largest -21.9 %** (same cell: model 1549, board 1983 ms), largest over-estimate +11.4 %. The model is short for the largest QPSK bursts (the cost there is not linear in symbols alone) and long by about 10 % for the short 64-QAM bursts; k covers both (below).

| bytes | rate | board ms | NEON rms | NEON largest | scalar rms | scalar largest |
|---|---|---|---|---|---|---|
| 7936 | 0 | 313-1918 | 10.1 % | -23.3 % | 10.4 % | -21.9 % |
| 7936 | 1 | 350-2092 | 9.5 % | -19.9 % | 8.9 % | -19.7 % |
| 7936 | 2 | 419-2479 | 8.3 % | -17.8 % | 7.3 % | -17.1 % |
| 2048 | 0 | 88-409 | 6.6 % | +11.3 % | 6.9 % | +11.4 % |
| 2048 | 1 | 98-457 | 6.0 % | +10.0 % | 6.5 % | -11.6 % |
| 2048 | 2 | 118-594 | 6.1 % | -9.5 % | 6.2 % | +9.5 % |
| 512 | 0 | 38-102 | 7.0 % | +11.4 % | 6.3 % | +10.0 % |
| 512 | 1 | 41-116 | 6.5 % | +11.0 % | 5.9 % | +9.9 % |
| 512 | 2 | 45-139 | 5.2 % | +8.5 % | 4.8 % | +7.9 % |

### Rule A in every cell
Sender's time-out `HwProfile.ack_timeout_for(burst)` (TA + ACK + m + max(0, g - TA/2), g = f x (1 + k)) against the end of the ACK of a receiver that needs the **measured decode + 4.04 ms chain** (the late-ACK condition of `run_exchange`); both passes, 198 rows per build; "strict" = the 0075 criterion r <= f x (1 + k) + m (without the TA/2 turn-around that the real time-out contains).

| preset, build | cells too short, old model: rule A / strict | new model: rule A / strict | smallest margin new (ms): rule A / strict | smallest k that keeps rule A |
|---|---|---|---|---|
| h3_batch_neon (k 1.0), NEON build | 156 / 184 | 0 / 0 | 51.8 / 44.7 | 0.29 |
| h3_batch_scalar (k 1.0), scalar build | 134 / 159 | 0 / 0 | 56.0 / 48.9 | 0.27 |
| h3_unknown_peer (k 1.5), NEON build | 102 / 127 | 0 / 0 | 71.0 / 63.9 | 0.29 |

**Count of cells too short with the adopted model: 0 of 198 in both builds (and for the unknown-peer preset), no cell to list.** With the old model: 156 of 198 (NEON) and 134 (scalar) by rule A on the pinned data (184 / 159 by the strict criterion; the 0075 figure 175 was the strict criterion on the unpinned run, same order). The largest absolute shortfall of the old model: 1257 ms.

**k-margin.** The fitted model is short by up to 23 % (largest cell), so the smallest k that keeps every cell above the time-out is 0.29 (NEON) / 0.27 (scalar) and 0.29 for the unknown-peer preset: k 1.0 (policy A) has a smallest margin of 51.8 ms and k 1.5 of 71.0 ms, no change of k is needed and none is made. k does not enter the clean goodput (the receiver starts its ACK at its ready time, the time-out only matters after a lost ACK). ALPINE 18 dB, new NEON model, 24 seeds (conservative / protocol kbit/s, late ACKs per exchange; the sim draws the receiver's ready time as the model x lognormal spread 0.10, so late ACKs here are the spread, not the model error):

| k | cap | kbit/s | late ACKs per exchange |
|---|---|---|---|
| 1 | 7936 | 38.47 / 40.07 | 0.0000 |
| 1 | 2048 | 28.88 / 31.72 | 0.0000 |
| 0.5 | 7936 | 38.46 / 40.07 | 0.0001 |
| 0.5 | 2048 | 28.88 / 31.72 | 0.0000 |
| 0.3 | 7936 | 38.36 / 39.96 | 0.0022 |
| 0.3 | 2048 | 28.88 / 31.73 | 0.0004 |

A smaller k would give back at most 0.1 kbit/s and start producing spurious time-outs: not worth it; k stays 1.0 / 1.5.

### Goodput, old model against new model (kbit/s, conservative / protocol)
**How the new coefficients enter.** `run_exchange(..., hw=profile, ready_fn=...)` with the profile as the sender's and the receiver's model (as `analysis/tx_start_0073`). The old `ack_ready_check_0071.make_ready` draws the receiver's ready time from the 0069 *kernel* model (`decode_model_0069`) and so would ignore the new coefficients; `decode_model_0076.preset_ready` draws it from the profile's own `decode_ready_s` (the `r_model` argument of `ready_fn`) x lognormal spread 0.10, + 7 ms chip delay + the rare scheduler events (`draw_r`, heavy 1), as before. The start delay is `hw.start_delay_s` (prep 10 ms + the TX build model of 0075, unchanged). Old = the frozen 0069-0075 coefficients (`ack_ready_check_0071.HIST_*`), run through the same machinery: it reproduces the 0075 table (85.31 / 89.75 against 85.32 / 89.75; real path 90.25 exactly; ALPINE cap 7936 50.75 against 50.64, 2048 36.08 against 36.15: the receiver draws differ slightly because the old column used the kernel model with its fit residual). The real path (`RadioLink`) needs no `ready_fn`: the receiving link takes `decode_ready_s` of its profile directly. 4000 clean exchanges per cell, ALPINE 18 dB OLLA 24 seeds x 600 s, `--jobs 2`.

**h3_batch_neon**

| case | old model (cons / prot) | new model (cons / prot) | change (cons / prot) | late ACKs per exchange old / new |
|---|---|---|---|---|
| clean 64-QAM 5/6, 7936 B | 85.31 / 89.75 | 64.93 / 67.47 | -20.38 / -22.28 | 0.000 / 0.000 |
| clean 64-QAM 5/6, 2048 B | 54.27 / 61.79 | 44.08 / 48.92 | -10.18 / -12.87 | 0.000 / 0.000 |
| clean QPSK 1/2, 7936 B | 21.10 / 21.36 | 15.26 / 15.40 | -5.83 / -5.96 | 0.000 / 0.000 |
| clean QPSK 1/2, 2048 B | 18.46 / 19.25 | 13.72 / 14.15 | -4.74 / -5.10 | 0.000 / 0.000 |
| clean 16-QAM 3/4, 7936 B | 56.60 / 58.52 | 42.10 / 43.15 | -14.50 / -15.36 | 0.000 / 0.000 |
| ALPINE 18 dB, cap 7936 B, 24 seeds | 50.75 / 53.59 | 38.47 / 40.07 | -12.28 / -13.52 | 0.000 / 0.000 |
| ALPINE 18 dB, cap 2048 B, 24 seeds | 36.08 / 40.64 | 28.88 / 31.72 | -7.20 / -8.91 | 0.000 / 0.000 |
| real path (RadioLink), 64-QAM 5/6, 7900 B | 90.25 | 67.67 | -22.58 | |
| real path (RadioLink), 64-QAM 5/6, 2048 B | 63.24 | 49.78 | -13.47 | |

**h3_batch_scalar** (clean cells; the scalar peer's own model against the old scalar model)

| case | old model (cons / prot) | new model (cons / prot) | change (cons / prot) | late ACKs per exchange old / new |
|---|---|---|---|---|
| clean 64-QAM 5/6, 7936 B | 78.22 / 81.93 | 60.56 / 62.76 | -17.65 / -19.16 | 0.000 / 0.000 |
| clean 64-QAM 5/6, 2048 B | 51.27 / 57.93 | 42.05 / 46.43 | -9.22 / -11.50 | 0.000 / 0.000 |
| clean QPSK 1/2, 7936 B | 20.63 / 20.88 | 14.98 / 15.11 | -5.65 / -5.77 | 0.000 / 0.000 |
| clean QPSK 1/2, 2048 B | 18.10 / 18.86 | 13.49 / 13.91 | -4.60 / -4.95 | 0.000 / 0.000 |
| clean 16-QAM 3/4, 7936 B | 53.38 / 55.09 | 40.19 / 41.14 | -13.20 / -13.94 | 0.000 / 0.000 |

**h3_unknown_peer** (clean: identical to `h3_batch_neon`, k 1.5 only matters after a lost ACK)

| case | old model (cons / prot) | new model (cons / prot) | change (cons / prot) | late ACKs per exchange old / new |
|---|---|---|---|---|
| clean 64-QAM 5/6, 7936 B | 85.31 / 89.75 | 64.93 / 67.47 | -20.38 / -22.28 | 0.000 / 0.000 |
| clean 64-QAM 5/6, 2048 B | 54.27 / 61.79 | 44.08 / 48.92 | -10.18 / -12.87 | 0.000 / 0.000 |
| clean QPSK 1/2, 7936 B | 21.10 / 21.36 | 15.26 / 15.40 | -5.83 / -5.96 | 0.000 / 0.000 |
| clean QPSK 1/2, 2048 B | 18.46 / 19.25 | 13.72 / 14.15 | -4.74 / -5.10 | 0.000 / 0.000 |
| clean 16-QAM 3/4, 7936 B | 56.60 / 58.52 | 42.10 / 43.15 | -14.50 / -15.36 | 0.000 / 0.000 |

Against the first-order estimate of 0075 (-19.9 / -9.4 / -7.0 / -4.9 at 64-QAM 5/6 7936 / 2048, QPSK 7936 / 2048 on unpinned numbers): the full exchange model with the pinned numbers gives -20.4 / -10.2 / -5.8 / -4.7; the QPSK 7936 B cell is smaller because the first-order estimate used the board time itself, the fit is 23 % short there.

## What changed in the code
`tnc/hwprofile.py` (the three presets; comment with source, date 2026-11-21, owner route C; `h3_streaming`, `protocol`, `sdr-dev`, `hackrf` unchanged; the 144-exchange hash is unchanged), `tnc/limits.py` (comments only; the ranges hold), `analysis/decode_model_0076.py` (new), `analysis/ack_ready_check_0071.py` (the 0069-0075 coefficients frozen as `HIST_NEON / HIST_SCALAR / HIST_UNKNOWN` and used as the default base of `profile()`), `analysis/ack_mismatch_0072.py`, `analysis/tx_start_0073.py`, `analysis/prep_s_0074.py`, `analysis/tx_build_model_0075.py` (use the frozen coefficients so that the analyses of 0069-0075 stay reproducible), `tests/test_ack_ready_0071.py` (the tests of the 0069 fits use `HIST_*`; one floor test uses min_ack_delay 1.5 s because 2 x f now exceeds 0.5 s), `tests/test_decode_model_0076.py` (new), `docs/tnc-design.md`, `docs/native-client-guide.md`. The generated C++ constants do not contain the decode models (`tools/gen_cpp_constants.py` skips presets with a decode model): `--check` says up to date, no regeneration. `docs/native-protocol.md` keeps the old numbers as a wire-format example (`SET DECODE_MODEL c0 5.76 ms ...`): an example, not a preset value.

Not done here: ROADMAP M7u and the sync report (the coordinator), the board A1 recomputation, the whole-receiver numbers.

## Step 2 (after item 2): adopted 2026-11-21
Pinned run B (`analysis/results/pinned_0076/board_runB0076.log`, sections `demod_neon` / `demod_none`; the item-2 build: PFFFT for the 8192..131072-point ramp search, |X|^2 argmax; core 3, SCHED_FIFO 70, isolcpus 2-3, 1296 MHz throughout, load at start 0.05 / 0.04). Fit: NEON fitted c0 17.36 ms (profile 21.40 ms with the chain), c1 0.426 us/bit, c2 18.23 / 20.95 / 26.38 us/symbol, rms 6.0 %, largest -20.7 % (mode 0, 7936 B, rate 0); scalar fitted c0 17.25 ms (21.29), c1 1.399 us, c2 18.39 / 21.25 / 26.95 us, rms 5.5 %, largest -18.0 %. **Rule A: 0 of 198 cells too short** (smallest margin 54.6 ms NEON, 58.5 scalar, 74.6 unknown peer); the old model on these data: 152 (NEON), 113 (scalar). c2 is 13 % lower than in step 1 (the ramp search), c0 higher (the fit moves weight to the constant).
**Goodput against the 0074 / 0075 model (conservative):** 64-QAM 5/6 7936 B **-18.8 kbit/s** (85.3 -> 66.6; step 1 -20.4), 2048 B **-9.8** (54.3 -> 44.5), QPSK 1/2 7936 B **-5.2** (21.1 -> 16.0), 2048 B **-4.2**, 16-QAM 3/4 7936 B -13.1, ALPINE 18 dB cap 7936 B **-11.3** (50.8 -> 39.5), cap 2048 B -6.8; real RadioLink path 7900 B -20.8, 2048 B -12.9. Scalar: 64-QAM 5/6 7936 B -15.9.

| profile | c0 incl. chain (ms) | c1 (us per info bit) | c2 at 28.3 / 14.15 / 7.08 ksym/s (us per symbol) | k |
|---|---:|---:|---|---:|
| h3_batch_neon old (0075) | 5.76 | 0.374 | 4.30 / 7.10 / 12.69 | 1 |
| h3_batch_neon step2 | 21.40 | 0.426 | 18.23 / 20.95 / 26.38 | 1 |
| h3_batch_scalar old (0075) | 6.03 | 1.426 | 4.30 / 7.10 / 12.69 | 1 |
| h3_batch_scalar step2 | 21.29 | 1.399 | 18.39 / 21.25 / 26.95 | 1 |
| h3_unknown_peer old (0075) | 5.76 | 0.374 | 4.30 / 7.10 / 12.69 | 1.5 |
| h3_unknown_peer step2 | 21.40 | 0.426 | 18.23 / 20.95 / 26.38 | 1.5 |

### goodput, neon

| case | old model (cons / prot) | new model (cons / prot) | change (cons / prot) | late ACKs per exchange old / new |
|---|---|---|---|---|
| clean 64-QAM 5/6, 7936 B | 85.31 / 89.75 | 66.55 / 69.21 | -18.77 / -20.53 | 0.000 / 0.000 |
| clean 64-QAM 5/6, 2048 B | 54.27 / 61.79 | 44.51 / 49.44 | -9.76 / -12.35 | 0.000 / 0.000 |
| clean QPSK 1/2, 7936 B | 21.10 / 21.36 | 15.95 / 16.10 | -5.15 / -5.26 | 0.000 / 0.000 |
| clean QPSK 1/2, 2048 B | 18.46 / 19.25 | 14.24 / 14.71 | -4.22 / -4.55 | 0.000 / 0.000 |
| clean 16-QAM 3/4, 7936 B | 56.60 / 58.52 | 43.53 / 44.66 | -13.07 / -13.86 | 0.000 / 0.000 |
| ALPINE 18 dB, cap 7936 B, 24 seeds | 50.75 / 53.59 | 39.49 / 41.19 | -11.26 / -12.40 | 0.000 / 0.000 |
| ALPINE 18 dB, cap 2048 B, 24 seeds | 36.08 / 40.64 | 29.31 / 32.25 | -6.77 / -8.39 | 0.000 / 0.000 |
| real path (RadioLink), 64-QAM 5/6, 7900 B | 90.25 | 69.43 | -20.81 | |
| real path (RadioLink), 64-QAM 5/6, 2048 B | 63.24 | 50.32 | -12.92 | |

### goodput, scalar

| case | old model (cons / prot) | new model (cons / prot) | change (cons / prot) | late ACKs per exchange old / new |
|---|---|---|---|---|
| clean 64-QAM 5/6, 7936 B | 78.22 / 81.93 | 62.34 / 64.67 | -15.88 / -17.25 | 0.000 / 0.000 |
| clean 64-QAM 5/6, 2048 B | 51.27 / 57.93 | 42.59 / 47.09 | -8.68 / -10.84 | 0.000 / 0.000 |
| clean QPSK 1/2, 7936 B | 20.63 / 20.88 | 15.66 / 15.81 | -4.97 / -5.08 | 0.000 / 0.000 |
| clean QPSK 1/2, 2048 B | 18.10 / 18.86 | 14.01 / 14.46 | -4.09 / -4.40 | 0.000 / 0.000 |
| clean 16-QAM 3/4, 7936 B | 53.38 / 55.09 | 41.65 / 42.68 | -11.73 / -12.41 | 0.000 / 0.000 |

### goodput, unknown

| case | old model (cons / prot) | new model (cons / prot) | change (cons / prot) | late ACKs per exchange old / new |
|---|---|---|---|---|
| clean 64-QAM 5/6, 7936 B | 85.31 / 89.75 | 66.55 / 69.21 | -18.77 / -20.53 | 0.000 / 0.000 |
| clean 64-QAM 5/6, 2048 B | 54.27 / 61.79 | 44.51 / 49.44 | -9.76 / -12.35 | 0.000 / 0.000 |
| clean QPSK 1/2, 7936 B | 21.10 / 21.36 | 15.95 / 16.10 | -5.15 / -5.26 | 0.000 / 0.000 |
| clean QPSK 1/2, 2048 B | 18.46 / 19.25 | 14.24 / 14.71 | -4.22 / -4.55 | 0.000 / 0.000 |
| clean 16-QAM 3/4, 7936 B | 56.60 / 58.52 | 43.53 / 44.66 | -13.07 / -13.86 | 0.000 / 0.000 |


Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
Written for: the project owner and the planning chat (task 0075 item 1).

# TX build model for the h3 presets (task 0075 item 1)
Script `analysis/tx_build_model_0075.py` (`results.json`), test `tests/test_tx_build_model_0075.py` (replaces `tests/test_prep_s_0074.py`, which pinned 0.045). Host side only: no frame, wire byte, native key, waveform or receiver change. Nothing transmitted.

**Reused:** `analysis/results/tx_board_0075/board_tx0075.log` (the fit), `analysis/tx_start_0073.py` (board log reader, `clean_job`, `fade_job`; variant `model` added, `PREP45_S` constant so that "before" stays reproducible), `analysis/prep_s_0074.py` (`real_path_job`), `analysis/ack_ready_check_0071.py`, `analysis/decode_model_0069.work` (counts), `tests/test_ack_ready_0071.py` (GOLDEN_SWEEP, SCRIPTS), `modem/parallel.py`, the board log of `tx_board_0072`.

**Redundancy check:** (1) one quantity, the TX start delay: source `prep_s` (LBT sensing only, 0.010 in every preset) + `build_s(burst)` (`HwProfile.start_delay_s`); the fixed 0.045 is gone. Confirmed. (2) Build time is derived from mode, rate and length (`_work` counts), not sent. Confirmed. (3) No sentinel: all-zero coefficients mean "no build term" as a real value of 0 s (protocol, sdr-dev, hackrf), not a marker. Confirmed. (4) n/a: profile settings in s, s per bit, s per symbol (three floats, one per symbol rate for t2, like decode c2). (5) n/a. (6) No reserved bytes. Confirmed. (7) Host only, 0 bytes, 0 airtime on air; the goodput cost is the modelled start delay (below). (8) `prep_s` 0.045 of 0074 removed in the same change: back to 0.010 in the four h3 presets. Confirmed.

## Model and settings
`build_s = t0 + t1 x info bits + t2[rate] x symbols` (`build_t0_s`, `build_t1_s_per_bit`, `build_t2_s_per_symbol`; counts of `decode_model_0069.work`, batch). One build kernel (scalar float32): one set `_H3_BUILD` for `h3_batch_neon`, `h3_batch_scalar`, `h3_unknown_peer` and `h3_streaming` (the build is the sender's, whatever the peer decodes). `h3_streaming` carries a comment in `tnc/hwprofile.py` and the marker `FIRST_BLOCK_TERM_PENDING` in the test for the first-block term (62-90 % of the batch loss given back, `tx_start_0073`); the term is added when the TX path streams. Ranges in `tnc/limits.py` (`BUILD_T0/T1/T2_RANGE_S`), validation, JSON load and `to_dict` mirror the decode model.

**Update (owner asked for the board run that separates t0 and t1; `analysis/results/tx_board_0075/board_tx0075.log`).** The fit uses **both passes together, all 264 rows** (2 passes x payloads 7936 / 2048 / 512 / 64 B x symbol rates 0 / 1 / 2 x 11 modes, medians of 21; NanoPi NEO idle, governor performance, 1296 MHz, 34.9 -> 41.6 -> 43.9 degC, no throttling), unweighted least squares, five parameters. t0 and t1 are separated by the sizes, t2 per symbol rate is measured (no scaling any more).

| coefficient | value (profile, 5 significant digits) | first fit of item 1 (history) |
|---|---|---|
| t0 | 1.5241e-3 s | 0 (not separable, one size) |
| t1 | 8.4625e-8 s per information bit | 1.0770e-7 |
| t2, 28.3 / 14.15 / 7.08 ksym/s | 1.7881e-6 / 3.4061e-6 / 6.6553e-6 s per symbol | 1.7690e-6 / 3.4095e-6 / 6.6906e-6 (rates 1, 2 scaled) |

The first fit (7936 B, 28.3 ksym/s, pass 1 of `tx_board_0072`, `fit_item1()`) was good at 7936 B (1.8 % there) but wrong for small bursts: at 64 B it gives 0.33 ms against about 2.0 ms measured (-83 %), because the 1.5 ms constant was folded into the per-bit term; `test_first_fit_of_item_1_is_kept_for_history...` pins this. A relative-error weighted fit would give rms 1.5 % (t0 1.65 ms, t1 82.3 ns, t2 1.755 / 3.368 / 6.620 us) at the same largest error, but charges the big bursts 1-2 ms worse in absolute terms; the unweighted fit is used because the goodput cost is absolute time.

## Residuals against the board (all 264 rows, model of the profile)
Overall: **rms 2.7 %, largest 8.8 %** (2048 B, rate 2, mode 7, pass 1: 3.7 ms of 42 ms; the one noisy point the coordinator found). Per payload size and symbol rate (relative error of the model against the board median; absolute error = largest |model - board| in ms):

| bytes | rate | max rel | rms rel | worst mode | max abs ms | board ms range |
|---|---|---|---|---|---|---|
| 7936 | 0 | 2.2 % | 0.9 % | 4 (pass 1) | 1.55 | 31.3-129.9 |
| 7936 | 1 | 1.7 % | 0.6 % | 1 (pass 1) | 3.06 | 53.4-240.2 |
| 7936 | 2 | 0.6 % | 0.2 % | 4 (pass 1) | 1.33 | 98.0-462.9 |
| 2048 | 0 | 2.8 % | 1.7 % | 7 (pass 2) | 0.42 | 9.1-34.7 |
| 2048 | 1 | 1.0 % | 0.6 % | 10 (pass 1) | 0.31 | 14.9-63.3 |
| 2048 | 2 | 8.8 % | 1.9 % | 7 (pass 1) | 3.73 | 26.7-120.8 |
| 512 | 0 | 3.7 % | 2.2 % | 3 (pass 2) | 0.28 | 3.6-9.7 |
| 512 | 1 | 2.3 % | 1.4 % | 2 (pass 1) | 0.27 | 5.0-17.0 |
| 512 | 2 | 1.5 % | 0.8 % | 7 (pass 2) | 0.16 | 8.0-31.8 |
| 64 | 0 | 8.0 % | 6.2 % | 10 (pass 2) | 0.16 | 2.0-2.8 |
| 64 | 1 | 6.9 % | 4.9 % | 10 (pass 1) | 0.16 | 2.3-3.7 |
| 64 | 2 | 5.3 % | 3.3 % | 10 (pass 1) | 0.15 | 2.7-5.7 |

Small sizes in ms: 64 B at most 0.16 ms (board 2.0-5.7 ms; the large relative error is a small absolute one), 512 B at most 0.28 ms, 2048 B at most 0.42 ms except the noisy point (3.7 ms), 7936 B at most 3.1 ms (rate 1, 240 ms burst, 1.7 %).

## Goodput in kbit/s, conservative / protocol (change after = model against prep 10 ms)
Before = fixed `prep_s` 0.045 (task 0074, `prep_s_0074`), after = `prep_s` 0.010 + `build_s`. Clean: 4000 exchanges per cell, spread 0.10, chip 7 ms. ALPINE 18 dB OLLA: **24 seeds** x 600 s (0074 used 4; see below).

| case | prep 10 ms | before (0.045) | after (build model) | change after | 0073 batch column |
|---|---|---|---|---|---|
| clean 64-QAM 5/6, 7936 B (build 31.5 ms) | 89.09 / 93.93 | 84.92 / 89.31 | 85.32 / 89.75 | -3.77 / -4.18 | -3.71 / -4.11 |
| clean 64-QAM 5/6, 2048 B (9.3 ms) | 56.00 / 64.04 | 50.02 / 56.34 | 54.27 / 61.79 | -1.73 / -2.25 | -1.50 / -1.96 |
| clean QPSK 1/2, 7936 B (129.3 ms) | 22.04 / 22.33 | 21.78 / 22.06 | 21.10 / 21.36 | -0.94 / -0.97 | -0.94 / -0.96 |
| clean QPSK 1/2, 2048 B (34.6 ms) | 19.20 / 20.07 | 18.45 / 19.24 | 18.45 / 19.25 | -0.75 / -0.82 | -0.72 / -0.78 |
| ALPINE 18 dB, cap 7936 B, 24 seeds (mean start delay 55.2 ms) | 52.84 / 55.91 | 51.16 / 54.03 | 50.64 / 53.47 | -2.20 / -2.44 | -1.98 / -2.22 (4 seeds) |
| ALPINE 18 dB, cap 2048 B, 24 seeds (22.7 ms) | 37.22 / 42.10 | 34.45 / 38.58 | 36.15 / 40.73 | -1.07 / -1.37 | -1.18 / -1.51 (4 seeds) |
| real path (RadioLink), 64-QAM 5/6, 7900 B | 94.49 | 89.80 | 90.25 | -4.25 | |
| real path (RadioLink), 64-QAM 5/6, 2048 B | 65.61 | 57.55 | 63.24 | -2.37 | |

**Difference to the 0073 batch column.** The 0073 per-mode builds were estimates (linear in symbols, no constant, from the 7936 B runs); the measured builds of small bursts are longer (64-QAM 5/6 2048 B 9.3 ms against 8.1, QPSK 1/2 2048 B 34.6 against 33.2). Clean cells: 64-QAM 7936 B -3.77 against -3.71 (0.06), QPSK 7936 B 0.00, QPSK 2048 B 0.03, **64-QAM 5/6 2048 B -1.73 against -1.50 (0.23 kbit/s, outside 0.05)**. As instructed the test compares with the board-fitted model (-3.77 / -0.94 / -1.73), not with the old column. ALPINE: 24-seed values; the 0073 values are 4-seed cells (+-0.4 kbit/s, see the per-seed spread 49.7-51.2 of the batch variant); the mean start delays are 55.2 / 22.7 ms against 54.8 / 21.5 ms of 0073 batch, so the test checks the start delay (within 2 ms), not the 4-seed goodput. (With the first fit of this item the 4-seed cap-7936 cell gave -1.61, history.)

## Why the build is not part of the ACK path (rule A not touched)
Rule A (`ack_timeout_for`, `ack_expect_s`) counts from the END of the sender's data burst: TA + ACK + m + max(0, g - TA/2). The sender builds its burst before it starts transmitting; the receiver's decode-ready time f is counted from the end of that burst. So the sender's build delays the start of the exchange and enters goodput (as a start delay), but neither f nor the time-out. Checked: `run_exchange` and `ack_timeout_for` give bit-identical results with and without the build coefficients (`test_rule_a_does_not_see_the_build_time`), the 144-exchange hash (4 old presets x 6 delays x 6 loss scripts) is unchanged (`test_144_exchange_hash_unchanged_for_the_old_presets`, GOLDEN_SWEEP), and the whole exchange, ACK-ready and radiolink test files pass. The ACK burst is not charged (its build is the 4.04 ms chain inside `decode_c0_s`, as in 0073); retries are built during the sender's time-out wait and not charged; header-only ping and probe bursts have no build term.

## Where the start delay is applied
`RadioMedium._exchange` (tnc/radiolink.py): the exchange is decided at `max(busy_until, oldest + prep_s)` (unchanged: `advance`, `nativesim.link_next_event`, `native_goodput_0048`, `ardop_goodput_0049`, `defaults_0051` read `medium.prep_s` only to schedule the decision), the burst is built there and goes on air `build_s(opt.mode, opt.rate, n_user)` later, so `t_end`, `busy_until`, the fading channel time and the tx listener callbacks (LBT / own-TX window) see the real start. `HwProfile.exchange_time_s` / `goodput_kbps` got an optional `start_s` argument (default 0, unchanged); `HwProfile.start_delay_s(mode, rate, n_user)` is the single place that adds `prep_s` and `build_s`. `run_exchange` keeps no start delay of its own (the caller adds it, as before). `sim/tnc_aggregate.py` has its own `prep_s` 0.01 (protocol model) and is untouched.

## Goodput statement (owner rule)
The loss is the same real loss as in 0073 (the batch build was accepted); the model charges it per burst. Against the fixed 0.045: small and fast bursts get cheaper (64-QAM 5/6 2048 B: -1.7 instead of -6.0 kbit/s conservative, ALPINE cap 2048 B -1.1 instead of -2.8), big and slow ones as before (64-QAM 7936 B: -3.8 against -4.2; QPSK 1/2 7936 B: -0.9 against -0.3, charged more). Against prep10 (no build): -3.8 / -0.9 / -1.7 / -0.75 (clean cells), -2.2 and -1.1 (ALPINE caps 7936 / 2048 B), real path -4.3 / -2.4. Above 1 kbit/s in six of the eight rows. `protocol`, `sdr-dev`, `hackrf`: 0. Headline h3 numbers (convention of 0069: old value with the start delay of 41.5 ms for 64-QAM 5/6 7936 B added as 1/(1/g + d/bits)): `h3_batch_neon` 90.36 -> about 85.3, `h3_batch_scalar` 82.43 -> about 78.2, `h3_streaming` 103.31 -> about 96.8 (the 0074 "about 85.7 / 78.6 / 97.4" were old value plus the protocol-column change of the fixed 35 ms, a different convention; the rerun conservative column of this report is 85.32).

## Not done / open
Sizes between 64 and 7936 B are interpolated by the model (the fit has four sizes; largest error 8.8 %, one noisy point); first-block term for `h3_streaming` pending until the TX path streams. The C++ profile struct of `docs/cpp-port/module-interface.md` (line 78) does not yet list the three build fields (host-side Python only for now).

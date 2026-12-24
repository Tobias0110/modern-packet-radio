Written for: the project owner and the planning chat (task 0079 item 4).

**Batch decode, test configuration: not an accepted goodput.**

# Decode model of the Raspberry Pi 4 (proposal only; no preset added, nothing changed)

Reused: `analysis/decode_model_0076.py` (`board_rows`, `fit`, `profile_from_fit`, `profile_residuals`, `rule_a`, `rule_a_summary`, `clean_job`), `analysis/a1_worker_0077.py` (`goodput_job` for rate 1 and 2), the Pi log `analysis/results/raspi_0078/board_pi0078.log` (sections `demod_neon`, `demod_none`, core 3, product configuration), `tnc/hwprofile.py` (`H3_BATCH_NEON`, `H3_BATCH_SCALAR`, unchanged). New: `analysis/decode_model_pi_0079.py`, `tests/test_decode_model_pi_0079.py`. Run: `python3 -m analysis.decode_model_pi_0079 --jobs 3` (41 s, full, 4000 exchanges per cell).

Method as in task 0076: nnls on the rows [1, info bits, symbols at that rate], weighted by 1 / y, 198 rows (99 cells, two passes). Candidate profile = the H3 preset with the Pi decode coefficients, profile c0 = fitted c0 + CHAIN_S. CHAIN_S = 4.04 ms is an H3 measurement of the rest of the ACK chain and is kept; it was not measured on the Pi.

## 1. Coefficients

| model | c0 fitted (demodulate only, ms) | c0 profile (+ 4.04 ms) | c1 (us per info bit) | c2 at 28.3 / 14.15 / 7.08 ksym/s (us per symbol) | rms | largest residual (model - board) |
|---|---:|---:|---:|---|---:|---|
| Pi NEON | 4.608 | 8.648 | 0.1395 | 3.190 / 3.692 / 4.732 | 2.21 % | -9.3 % (mode 0, 7936 B, rate 0, pass 1: board 255.6 ms, model 231.8 ms) |
| Pi scalar | 4.796 | 8.836 | 0.7741 | 3.542 / 4.116 / 5.352 | 2.11 % | -6.5 % (mode 4, 7936 B, rate 0, pass 1: board 187.8 ms, model 175.6 ms) |
| H3 NEON (`h3_batch_neon`, step 2) | 17.36 | 21.40 | 0.426 | 18.23 / 20.95 / 26.38 | see 0076 | see 0076 |
| H3 scalar (`h3_batch_scalar`) | 17.25 | 21.29 | 1.400 | 18.39 / 21.25 / 26.95 | see 0076 | see 0076 |

The largest residuals are negative: the model is shorter than the board in the long QPSK and 16-QAM cells (7936 B rate 0 rms 3.6 % NEON). The model is under by more than 5 % in 6 of 198 rows (NEON) and 4 (scalar); the largest over-estimate is +3.7 % (NEON). Fit statistics and the per size and rate table are in `results.json` (`fit.*.by_size_rate`).

## 2. Rule A on the 198 rows

Criterion: 0 too short (sender's time-out against the ACK of a receiver that needs measured decode + CHAIN_S; as in 0076).

| profile | rows | too short | smallest margin | strict criterion of 0075 (r <= f (1 + k) + m, without TA/2), too short | smallest strict margin |
|---|---:|---:|---:|---:|---:|
| Pi NEON candidate | 198 | **0** | +29.1 ms (mode 10, 512 B, rate 0) | 0 | +22.0 ms |
| Pi scalar candidate | 198 | **0** | +32.4 ms (mode 10, 512 B, rate 0) | 0 | +25.3 ms |
| H3 preset on the Pi times (timers too long, for comparison) | 198 / 198 | 0 / 0 | +85.0 / +90.1 ms | 0 / 0 | +77.9 / +83.0 ms |

Nothing is short, so no k or margin change is needed (k = 1.0, m as in the H3 presets).

## 3. Modelled goodput per cell, H3 preset against the Pi candidate (kbit/s)

Clean channel, 4000 exchanges per cell, `run_exchange` with the profile as sender and receiver, lognormal spread 0.10, 7 ms chip delay, rare scheduler events (as `decode_model_0076.clean_job`). "cons" = with the extra overhead per burst, "prot" = protocol column. H3 column = the unchanged preset `h3_batch_neon` (its model, not the measured H3 call). Pi column = the Pi candidate, with the H3 TX build model, `prep_s` and policy (assumption below). All 99 cells for NEON and scalar: `goodput_neon.md`, `goodput_scalar.md`, `results.json` (`goodput`).

NEON, cells of the 0078 table:

| cell (mode:bytes:rate) | cons H3 | cons Pi | diff | prot H3 | prot Pi | diff |
|---|---:|---:|---:|---:|---:|---:|
| 10:7936:0 (64-QAM 5/6) | 66.55 | 88.58 | +22.03 | 69.21 | 93.37 | +24.15 |
| 10:2048:0 | 44.51 | 55.18 | +10.67 | 49.44 | 62.97 | +13.53 |
| 10:512:0 | 19.02 | 21.85 | +2.83 | 22.93 | 27.17 | +4.24 |
| 0:7936:0 (QPSK 1/2) | 15.95 | 21.73 | +5.78 | 16.10 | 22.01 | +5.91 |
| 0:2048:0 | 14.24 | 18.90 | +4.66 | 14.71 | 19.73 | +5.03 |
| 0:512:0 | 9.93 | 12.38 | +2.44 | 10.91 | 13.92 | +3.02 |

Scalar: 64-QAM 5/6 7936 B 62.34 -> 83.28 cons (+20.94), 64.67 -> 87.50 prot (+22.82); QPSK 1/2 7936 B 15.66 -> 21.26 (+5.60) and 15.81 -> 21.53 (+5.72).

Range over all 99 cells, Pi minus H3, NEON: cons +0.58 (0:512:2) to +22.03 (10:7936:0), median +2.80; prot +0.63 to +24.15, median +3.15. Scalar: cons +0.57 to +20.94 (median +2.77); prot +0.62 to +22.82 (median +3.13). No cell is lower on the Pi.

Difference to the 0078 report (section 6): that table scales the H3 preset so that its decode time equals the measured one, cell by cell; this one uses the preset's own model for the H3 and the fitted model for the Pi. The Pi numbers agree within 0.2 kbit/s in the 64-QAM cells (88.58 against 88.63, 93.37 against 93.42) and within 0.2 in QPSK 1/2 7936 B (21.73 against 21.56 cons; the fit is 9 % short in that cell). The H3 numbers differ more where the preset model is off the measured H3 time (64-QAM 5/6 7936 B 66.55 against 67.40; QPSK 1/2 7936 B 15.95 against 14.71, because the preset is short by about 8 % there). So the gains here are +22.03 / +24.15 and +5.78 / +5.91 against +21.23 / +23.29 and +6.85 / +7.00 in 0078. Nothing contradicts 0078; the 0078 gains are the better estimate against the measured H3.

## 4. Which `HwProfile` fields would have to differ for a Pi (read from `tnc/hwprofile.py`, not changed)

Decode model `decode_c0_s`, `decode_c1_s_per_bit`, `decode_c2_s_per_symbol` (this report); the TX build model `build_t0_s`, `build_t1_s_per_bit`, `build_t2_s_per_symbol` (`_H3_BUILD`, fitted to NanoPi board medians, not measured on the Pi); `prep_s` (LBT sensing 0.010 s, set by the sensing, so only changes if the Pi's RX path differs); `blind_s` (0.0 in the batch presets; depends on the radio front end, not on the host). `ack_ready_k`, `ack_ready_margin_s`, `ta_s`, `ack_s`, `min_ack_delay_s` follow from rule A and the radio, not from the host. The `name` would differ.

## 5. Assumptions and not known

- The Pi candidate keeps the H3 build model: the Pi probably builds faster (not measured). This is conservative: the Pi start delay is too long, so the Pi goodput is under-stated by the build difference (`build_s` of a 7936 B burst at rate 0 on the H3 model: 31 ms for 64-QAM 5/6, 129 ms for QPSK 1/2).
- CHAIN_S (4.04 ms) on the Pi: not known, taken from the H3. If the Pi chain is shorter, c0 and rule A margins change by the same few ms.
- TX build time on the Pi: not known.
- Streaming decode on the Pi: not known (the product needs streaming, owner 2026-11-21); all numbers are batch.
- Jitter and worker wall time (preemption by the TX build and I/O) are not in this model; see 0078 section 6.
- The fit is from one Pi run (two passes, Pi at 1.5 GHz, not the CM4S clock).
- Spread 0.10 and the scheduler events are the H3 values.

Redundancy check: no protocol field changed.

Goodput: no on-air change. In the model the Pi raises goodput against the H3 in every cell (NEON, 64-QAM 5/6 7936 B +22.0 cons / +24.2 prot kbit/s, QPSK 1/2 7936 B +5.8 / +5.9). No default and no preset was changed.

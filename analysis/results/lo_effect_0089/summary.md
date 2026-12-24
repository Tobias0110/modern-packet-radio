<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# B.1: what the residual TX LO line costs the receiver (task 0089)

Existing: `sim/iqloop` (chip model, `modem_server` client), `tools/loop_table.py`, `analysis/results/hat_txcal_0088/` (readings), `analysis/synth_v1.py` (`line_db`, task 0019) and `rx_v1.OFFSET_LS` (ADR 0021), `sim/cmp.py` channels. Reused: all of these. New: the chip-model hook `ChipParams.tx_lo_dbc / tx_lo_phase_deg` (off = bit-identical, `tests/test_iqloop_lo_0089.py`), `analysis/lo_effect_0089.py` (one script: `thresholds`, `run`, `loop`, `offset-ls`, `report`, `levels`), this folder.

## Answer to the owner
**N = 35 dB.** The line must be at least 35 dB below the mean signal power for the 64-QAM 5/6 penalty to stay below 0.1 dB of Es/N0 (model fit of the low-level data: AWGN 35.1 dBc, ALPINE 35.3 dBc, STRESS 30.7 dBc but STRESS 64-QAM 5/6 has a PER floor of 29 % and is not a usable mode there; direct grid points: 0.05 dB at -40 dBc, 0.10 dB at -35 dBc, 0.30 dB at -30 dBc, 1.0 dB at -25 dBc, 4 dB at -20 dBc). Take 36 dB as the product target for margin (0.08 dB); 40 dB gives 0.03 dB. The penalty grows by a factor of 3.2 per 5 dB (a line adds to the noise).

At the working gain (tx_dac_gain 3) **yes, the LO is low enough for QPSK, 16-QAM 3/4 and 64-QAM 5/6.** The readings of 0088 against the mean 64-QAM signal at the stream's peak limit: median -38.6 dBc, power mean -36.3, best -47.3, worst -31.7. Penalty at the median: 64-QAM 5/6 0.05 dB, 16-QAM 3/4 and QPSK below 0.05 dB; at the worst reading (-31.7): 64-QAM 5/6 0.14 dB (ALPINE 0.16, STRESS 0.08), 16-QAM 3/4 and QPSK below 0.05 dB. In the two-modem loop (both stations carry the line) the goodput at -30 dBc and below is unchanged within the seed scatter on every row (AWGN 30 dB: +0.4 +- 0.6 / +0.4 +- 0.5 kbit/s at 100 kB / 1 MB; ALPINE 30 dB: -2.4 +- 4.5 / -2.1 +- 3.8; ALPINE 20 dB: +3.3 +- 7.0 / -0.6 +- 3.4).
**At the lowest gain the answer is no for 64-QAM:** median -22.8 dBc (power mean -20.7, worst -15.2): 64-QAM 5/6 costs 1.8 dB (3.3 at the power mean, beyond 10 dB at the worst reading), 16-QAM 3/4 0.1-0.3 dB, QPSK below 0.1 dB (worst reading: QPSK 0.3-0.6 dB, 16-QAM 3/4 2-3 dB). Loop at about -22.8 dBc: AWGN 30 dB 100 kB about -6 kbit/s (1 MB about 0), ALPINE 30 dB about -8 / -7 kbit/s, ALPINE 20 dB within the scatter (-1 .. -2 +- 3), AWGN 15 dB about -8 kbit/s. The planning chat's reading is confirmed (below).

Calibration accuracy and drift: one FSU reading scatters with a standard deviation of 4.0-4.6 dB around the same correction (0088 C.3), so the median of 5 readings has about 2 dB of reading uncertainty; the repeatability at the lowest gain (-35.8 dBm after a power cycle, -37.9 dBm warm at 48.7 degC against -37.5 median) moves the line by 2 dB (+- 1 dB). At gain 3 a 2-4 dB drift around the median (-38.6 dBc) stays above N = 35 (a 4 dB rise gives -34.6 dBc, 0.11 dB for 64-QAM 5/6; a 7 dB rise, the worst reading, 0.14-0.16 dB). So at gain 3 the calibration has about 3.6 dB of margin to N = 35 at the median reading and nothing is lost to the calibration's accuracy; at the lowest gain the 0.1 dB limit is missed by 13 dB.

## Item 1: the planning chat's reading (computed by `analysis/lo_effect_0089.py levels` from `search_d0m0_430.json` and `search_d3.json`)
Mean 64-QAM signal = J2 full scale (-0.34 / +8.66 dBm) + 20 log10(peak limit 0.445 / 0.79 FS) - 7.3 dB (PAPR) = -14.67 / -0.69 dBm. Residual = the last 15 (lowest gain) / 16 (gain 3) readings of the search at the final correction.
| | lowest gain | gain 3 |
|---|---|---|
| mean signal | -14.7 dBm | -0.7 dBm |
| residual median / power mean (dBm) | -37.5 / -35.4 | -39.3 / -36.9 |
| best / worst | -44.3 / -29.8 | -48.0 / -32.4 |
| median, power mean, best, worst in dBc | **-22.8**, -20.7, -29.7, -15.2 | **-38.6**, -36.3, -47.3, **-31.7** |
Confirmed: 21-23 dB below the mean signal at the lowest gain (median -22.8, power mean -20.7), 38-39 dB at gain 3 (-38.6; the report's own -39.8 dBm median gives -39.1: the difference of 0.5 dB comes from which of the 16 readings are counted, the corrections differ in the 4th digit), worst case -31.7 dBc. Correction: the dBc values hold only while the stream stays at its peak limit (the line does not scale with the stream level, 0088 `levels.json`); with a lower stream level the line rises dB for dB. At the lowest gain the worst reading is -15 dBc.

## Method (item 2)
C++ receiver through `sim/iqloop/server.py` (`modem_server`, built from HEAD 1d812e0 on the box: `/work/lo89_src`, release vext): one burst per trial, 250 user bytes, 28.3 ksym/s, all 11 modes. Why this and not the full loop for the PER study: a per-burst harness gives paired, controlled PER curves (same channel, clocks and noise in every condition); the loop (below) gives the kbit/s with the real rate controller. Chain: C++ TX build -> adapter proxy (150 kS/s) -> line added at the device rate (`add_tx_lo`: |c|^2 = mean power of all burst samples x 10^(dBc/10)) -> `apply_link` (ALPINE / STRESS draw per burst from `sim/cmp.py`, AWGN = one path; each station a carrier offset uniform +-2.5 kHz, sample clock +-25 ppm, so the raw RX stream has the line at the carrier difference, up to +-5 kHz) -> AWGN (Es/N0 of the 28.3 ksym/s payload; Es/N0 = SNR34 + 0.80 dB) -> `rx_feed`. Success = decoded, every codeword ok, user bytes equal. Seeds: SeedSequence([0x0089, channel, mode, burst]) (channel, clocks, noise do not depend on level, phase or SNR: paired). Grid: levels none, -50 .. -15 dBc in 5 dB steps, phases 0 / 45 / 90 deg, 8 Es/N0 points at the no-line 10 % PER threshold + (-1.5 .. +12 dB), 300 bursts per point (1.98 M bursts, sim-box 54 jobs, 2803 s); the no-line threshold comes from a separate 1000-burst baseline (`thresholds.json`, `baseline_fit.json`; PER = f + (1-f)/(1+exp((snr-t)/s)); the quoted Es/N0 is the point where PER = f + (1-f) 0.1, i.e. 10 % when the floor f = 0). Penalty = ML shift (dB of Es/N0) of the no-line curve of the same run (same bursts) onto the condition's counts, 95 % profile interval in `penalties.json`. Phase: the line phase is the TX baseband angle to the real axis of the constellation (the signal's own reference); the channel's common phase and the CFO rotate signal and line together, the receiver derotates both, so the line is back at DC after correction. Phase 0 / 45 / 90 differ by at most 0.1 dB up to -25 dBc and 0.5 dB at -20 dBc (64-QAM 5/6, no trend): the table pools the three. The CFO draw puts the line at 0 .. 5 kHz in the raw stream: no special DC-blocking effect was seen. Loop: `analysis/lo_effect_0089.py loop` = `tools/loop_table.one` with the hook on both stations, rows of the published table (AWGN 15 / 30, ALPINE 20 / 30, STRESS 25 / 35), 100 kB and 1 MB, 8 seeds, auto policy, phase 45 deg, receiver and link unchanged; difference = paired mean over the seeds with its 95 % t interval.

## Penalty per mode (C++ receiver)
Reading the tables: penalty in dB of Es/N0 (SNR needed for the PER target = the "Es/N0 at 10 % PER" column + penalty; SNR34 = Es/N0 - 0.8). The level for 0.1 / 0.5 / 1 dB is from the model penalty = 10 log10(1 + kappa 10^(L/10)) fitted to the levels with a penalty below 1.5 dB; its range is the statistical range of kappa only. In ALPINE / STRESS the PER floor f (bracket) is the PER at high SNR of a 250-byte burst on a static draw of the fading channel; where it is above 10 % the "10 % PER" Es/N0 is the f + (1-f) 0.1 point.


## Item 3: what an offset term would buy (Python receiver `rx_v1`, no decision)
Same method with `analysis/synth_v1` (line at the TX, random phase, 150 bursts per point after a 400-burst baseline per setting, Python receiver thresholds, `OFFSET_LS = OFFSET_POST = on / off`). With the term off the Python receiver gives the same penalties as the C++ receiver (AWGN 64-QAM 5/6: 0.05 / 0.35 / 1.05 / 3.75 dB at -35 / -30 / -25 / -20 dBc against C++ 0.10 / 0.30 / 1.0 / 4.0): the C++ receiver is equivalent to the Python one without the term. With the term on, the 64-QAM 5/6 penalty is 0.35 at -25 and 0.2 at -20 and -15 dBc (AWGN; ALPINE and STRESS about 0), i.e. the term removes the line cost down to the noise of the estimate; below -30 dBc it buys nothing (0.05-0.35 either way). Offsets of the fading rows (ALPINE 16-QAM 3/4 on: 1.15 at all levels, STRESS 1.7) are baseline-fit artefacts of 150 bursts with a PER floor, not an effect of the line. What it would buy: at gain 3 nothing (penalty already 0.05-0.14 dB); at the lowest gain 64-QAM 5/6 from 1.8 dB (3.3 at the power mean) to about 0.3 dB. ADR 0021 stays as it is (off, not in C++); the cheaper way is the gain choice: gain 3 gives the same result for free.

## Known entries (not seen by this study)
- TX image (-47 dB at gain 3, 0088/0087): an I/Q imbalance image of the signal, not simulated; its effect on a mode is a second additive error at -47 dBc, about 12 dB below the line of N = 35 and below its 0.1 dB level (it would cost about 0.01 dB for 64-QAM 5/6 if it acted like noise, which is not shown).
- The 8-bit DAC (quantisation noise of the stream, the DAC step 1/128 FS as floor of the LO correction, nonlinearity), the PA stage U4 (compression, AM/AM, always powered), phase noise of the TX/RX PLLs, the TX filter ripple and the RX droop at the band edge, the on-board TX-RX leakage path (about 60 dB), drift of the line with temperature during a burst and between bursts (only the repeatability of two readings is known), and the line of the RX side (RX DC offset, not TX LO: the receiver has its own DC handling).
- The line was a constant in the TX baseband added after the adapter at the device rate; a real line also passes the SX1255 interpolation filters' DC response (same constant) and the PA chain; the 5 dB steps and 300 bursts leave penalties below 0.05 dB unresolved (shown as "<0.05").
- The loop numbers use phase 45 deg only and 8 seeds; differences below the interval are not significant (a negative sign at -35 .. -30 dBc on some rows is scatter: AWGN 15 dB 100 kB -1.6 +- 3.2 at -35).
- Pre-existing issue found: `cpp/build/native-release-vext/bin/modem_server` synced from the PC (glibc 2.43) does not run on the box (glibc 2.36); I built HEAD on the box under `/work/lo89_src` and used `MODEM_SERVER` for the run.

## Goodput statement (CLAUDE.md rule)
No default changes. Effect of the residual line in kbit/s (loop, paired, 100 kB / 1 MB): at gain 3 (worst -31.7 dBc, i.e. at most the -30 column): 0 within +-0.6 (AWGN 30), +-4.5 (ALPINE 30), +-7 (ALPINE 20; scatter of fading rows); at the lowest gain (-22.8 dBc median, between the -25 and -20 columns): about -6 / 0 (AWGN 30), -8 / -7 (ALPINE 30), -1 .. -2 +- 3 (ALPINE 20), -8 (AWGN 15); at -15 dBc up to -26 kbit/s (AWGN 30, 100 kB).

# Tables (generated by `python3 analysis/lo_effect_0089.py report --out analysis/results/lo_effect_0089`; also `tables.md`, `penalties.json`, `penalties.csv`, `loop_summary.json`)

## Penalty at the measured readings (dB of Es/N0)

| reading (line to mean 64-QAM signal at the peak limit) | dBc | AWGN QPSK 1/2 | ALPINE QPSK 1/2 | STRESS QPSK 1/2 | AWGN QPSK 5/6 | ALPINE QPSK 5/6 | STRESS QPSK 5/6 | AWGN 16-QAM 3/4 | ALPINE 16-QAM 3/4 | STRESS 16-QAM 3/4 | AWGN 64-QAM 5/6 | ALPINE 64-QAM 5/6 | STRESS 64-QAM 5/6 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| lowest gain: median | -22.8 | 0.07 | 0.08 | 0.12 | 0.09 | 0.09 | <0.05 | 0.27 | 0.09 | 0.14 | 1.83 | 1.81 | 1.02 |
| lowest gain: power mean | -20.7 | 0.09 | 0.13 | 0.14 | 0.16 | 0.16 | 0.11 | 0.46 | 0.16 | 0.96 | 3.26 | 3.19 | 2.84 |
| lowest gain: worst | -15.2 | 0.29 | 0.34 | 0.34 | 0.57 | 0.48 | 0.52 | 2.04 | 3.21 | 2.51 | > grid (several dB) | > grid (several dB) | > grid (several dB) |
| gain 3: best | -47.3 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 |
| gain 3: median | -38.6 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 |
| gain 3: power mean | -36.3 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 |
| gain 3: worst | -31.7 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | <0.05 | 0.14 | 0.16 | 0.08 |

## Penalty of the 0.1 dB model against N (dB of Es/N0, low-level fit)

| N (dB below the mean signal) | AWGN 64-QAM 5/6 | ALPINE 64-QAM 5/6 | STRESS 64-QAM 5/6 | AWGN 64-QAM 3/4 | ALPINE 64-QAM 3/4 | STRESS 64-QAM 3/4 | AWGN 16-QAM 3/4 | ALPINE 16-QAM 3/4 | STRESS 16-QAM 3/4 |
|---|---|---|---|---|---|---|---|---|---|
| 28 | 0.49 | 0.51 | 0.19 | 0.40 | 0.47 | 0.41 | 0.09 | 0.03 | 0.00 |
| 30 | 0.32 | 0.33 | 0.12 | 0.25 | 0.30 | 0.27 | 0.06 | 0.02 | 0.00 |
| 32 | 0.20 | 0.21 | 0.07 | 0.16 | 0.19 | 0.17 | 0.04 | 0.01 | 0.00 |
| 35 | 0.10 | 0.11 | 0.04 | 0.08 | 0.10 | 0.09 | 0.02 | 0.01 | 0.00 |
| 36 | 0.08 | 0.09 | 0.03 | 0.07 | 0.08 | 0.07 | 0.02 | 0.00 | 0.00 |
| 38 | 0.05 | 0.05 | 0.02 | 0.04 | 0.05 | 0.04 | 0.01 | 0.00 | 0.00 |
| 40 | 0.03 | 0.03 | 0.01 | 0.03 | 0.03 | 0.03 | 0.01 | 0.00 | 0.00 |
| 45 | 0.01 | 0.01 | 0.00 | 0.01 | 0.01 | 0.01 | 0.00 | 0.00 | 0.00 |

## C++ receiver: penalties

### AWGN: penalty in dB of Es/N0 (pooled over the three phases; '>' = beyond the grid) against the line level (dBc to the mean signal power)

| mode | Es/N0 at 10 % PER, no line (dB) [PER floor] | -50 | -45 | -40 | -35 | -30 | -25 | -20 | -15 | level for 0.1 dB (model, 95 % range) | for 0.5 dB | for 1 dB |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| QPSK 1/2 | 2.0 [0.00] | -0.00 | -0.00 | -0.00 | -0.00 | -0.00 | 0.05 | 0.10 | 0.30 | -19.9 (-20.3 .. -19.5)  |  -12.7  |  -9.5 |
| QPSK 2/3 | 3.7 [0.00] | -0.00 | -0.00 | -0.00 | -0.00 | -0.00 | 0.05 | 0.10 | 0.40 | -21.1 (-21.5 .. -20.9)  |  -13.9  |  -10.7 |
| QPSK 3/4 | 4.6 [0.00] | -0.00 | -0.00 | -0.00 | -0.00 | -0.00 | 0.05 | 0.10 | 0.45 | -21.5 (-21.9 .. -21.3)  |  -14.3  |  -11.1 |
| QPSK 5/6 | 5.5 [0.00] | -0.00 | -0.00 | -0.00 | -0.00 | 0.05 | 0.05 | 0.20 | 0.60 | -22.9 (-23.1 .. -22.7)  |  -15.7  |  -12.5 |
| 16-QAM 1/2 | 7.3 [0.00] | -0.00 | -0.05 | -0.00 | -0.00 | 0.05 | 0.10 | 0.30 | 0.90 | -24.9 (-25.1 .. -24.7)  |  -17.7  |  -14.5 |
| 16-QAM 2/3 | 9.5 [0.00] | -0.00 | -0.00 | -0.00 | -0.00 | 0.05 | 0.15 | 0.45 | 1.65 | -26.7 (-26.9 .. -26.3)  |  -19.5  |  -16.3 |
| 16-QAM 3/4 | 10.7 [0.00] | -0.05 | -0.05 | -0.05 | -0.00 | -0.00 | 0.15 | 0.55 | 2.15 | -27.7 (-27.9 .. -27.5)  |  -20.5  |  -17.3 |
| 16-QAM 5/6 | 11.9 [0.00] | -0.00 | -0.00 | -0.00 | -0.00 | 0.05 | 0.20 | 0.75 | 2.75 | -28.9 (-29.1 .. -28.9)  |  -21.7  |  -18.5 |
| 64-QAM 2/3 | 14.6 [0.00] | -0.00 | 0.05 | 0.05 | 0.10 | 0.25 | 0.60 | 2.00 | 11.15 | -33.1 (-33.5 .. -32.9)  |  -25.9  |  -22.7 |
| 64-QAM 3/4 | 16.0 [0.00] | -0.00 | 0.05 | 0.05 | 0.10 | 0.25 | 0.75 | 2.65 | 13.50 | -34.1 (-34.3 .. -33.9)  |  -26.9  |  -23.7 |
| 64-QAM 5/6 | 17.3 [0.00] | -0.00 | -0.00 | 0.05 | 0.05 | 0.25 | 1.00 | 3.95 | >13.9 | -35.1 (-35.3 .. -35.1)  |  -27.9  |  -24.7 |

### ALPINE: penalty in dB of Es/N0 (pooled over the three phases; '>' = beyond the grid) against the line level (dBc to the mean signal power)

| mode | Es/N0 at 10 % PER, no line (dB) [PER floor] | -50 | -45 | -40 | -35 | -30 | -25 | -20 | -15 | level for 0.1 dB (model, 95 % range) | for 0.5 dB | for 1 dB |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| QPSK 1/2 | -3.3 [0.00] | -0.00 | 0.05 | -0.00 | 0.05 | 0.05 | 0.05 | 0.15 | 0.35 | -20.9 (-22.3 .. -19.1)  |  -13.7  |  -10.5 |
| QPSK 2/3 | -2.0 [0.00] | -0.00 | -0.00 | 0.05 | 0.05 | 0.05 | 0.05 | 0.15 | 0.40 | -21.3 (-22.5 .. -19.7)  |  -14.1  |  -10.9 |
| QPSK 3/4 | -0.8 [0.00] | -0.00 | -0.00 | -0.00 | 0.05 | 0.05 | 0.10 | 0.20 | 0.50 | -22.5 (-23.3 .. -21.3)  |  -15.3  |  -12.1 |
| QPSK 5/6 | 0.2 [0.00] | -0.00 | -0.00 | -0.00 | -0.05 | -0.05 | 0.05 | 0.20 | 0.50 | -22.1 (-23.3 .. -20.7)  |  -14.9  |  -11.7 |
| 16-QAM 1/2 | 2.3 [0.01] | -0.00 | -0.00 | -0.00 | -0.00 | -0.00 | 0.05 | 0.20 | 0.85 | -24.5 (-25.1 .. -23.9)  |  -17.3  |  -14.1 |
| 16-QAM 2/3 | 1.6 [0.03] | -0.00 | -0.00 | -0.00 | -0.00 | -0.00 | 0.10 | 0.35 | 1.30 | -26.3 (-26.9 .. -25.7)  |  -19.1  |  -15.9 |
| 16-QAM 3/4 | 1.8 [0.01] | -0.00 | -0.00 | 0.05 | -0.00 | 0.05 | 0.05 | 0.20 | 3.60 | -22.7 (-23.9 .. -21.3)  |  -15.5  |  -12.3 |
| 16-QAM 5/6 | 4.9 [0.02] | 0.05 | -0.00 | 0.05 | -0.00 | 0.05 | 0.15 | 0.60 | 3.00 | -27.9 (-28.7 .. -26.7)  |  -20.7  |  -17.5 |
| 64-QAM 2/3 | 9.0 [0.05] | -0.00 | 0.05 | 0.05 | 0.05 | 0.20 | 0.55 | 1.70 | 8.65 | -32.5 (-33.5 .. -31.1)  |  -25.3  |  -22.1 |
| 64-QAM 3/4 | 11.3 [0.06] | 0.05 | 0.05 | 0.10 | 0.15 | 0.35 | 0.85 | 2.75 | >12.8 | -34.9 (-35.5 .. -34.1)  |  -27.7  |  -24.5 |
| 64-QAM 5/6 | 13.8 [0.05] | -0.00 | -0.05 | -0.05 | 0.05 | 0.30 | 1.00 | 3.85 | >14.3 | -35.3 (-35.9 .. -34.7)  |  -28.1  |  -24.9 |

### STRESS: penalty in dB of Es/N0 (pooled over the three phases; '>' = beyond the grid) against the line level (dBc to the mean signal power)

| mode | Es/N0 at 10 % PER, no line (dB) [PER floor] | -50 | -45 | -40 | -35 | -30 | -25 | -20 | -15 | level for 0.1 dB (model, 95 % range) | for 0.5 dB | for 1 dB |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| QPSK 1/2 | -0.4 [0.00] | -0.00 | -0.00 | -0.00 | 0.05 | 0.05 | 0.10 | 0.15 | 0.35 | -20.7 (-21.9 .. -19.1)  |  -13.5  |  -10.3 |
| QPSK 2/3 | 1.8 [0.00] | -0.00 | -0.00 | 0.05 | 0.05 | 0.05 | 0.10 | 0.20 | 0.45 | -21.7 (-22.5 .. -20.3)  |  -14.5  |  -11.3 |
| QPSK 3/4 | 1.9 [0.01] | -0.05 | -0.05 | -0.00 | -0.05 | -0.05 | -0.00 | 0.15 | 0.50 | -22.1 (-22.9 .. -20.9)  |  -14.9  |  -11.7 |
| QPSK 5/6 | 1.5 [0.01] | -0.00 | -0.00 | -0.00 | -0.05 | -0.00 | -0.00 | 0.15 | 0.55 | -22.5 (-23.5 .. -21.1)  |  -15.3  |  -12.1 |
| 16-QAM 1/2 | -1.0 [0.06] | -0.00 | -0.00 | -0.00 | 0.05 | 0.05 | 0.05 | 0.10 | 0.25 | -19.7 (-20.9 .. -18.3)  |  -12.5  |  -9.3 |
| 16-QAM 2/3 | 4.8 [0.13] | -0.00 | 0.05 | 0.05 | 0.05 | 0.10 | 0.15 | 0.50 | 1.35 | -27.1 (-27.5 .. -26.5)  |  -19.9  |  -16.7 |
| 16-QAM 3/4 | 1.0 [0.14] | -0.00 | -0.00 | -0.10 | -0.10 | -0.10 | -0.20 | 1.80 | 2.55 | 3.7 (-28.3 .. 3.7)  |  10.9  |  14.1 |
| 16-QAM 5/6 | 7.1 [0.18] | -0.05 | -0.00 | -0.00 | -0.05 | -0.00 | 0.25 | 0.85 | 2.60 | -29.5 (-30.3 .. -28.7)  |  -22.3  |  -19.1 |
| 64-QAM 2/3 | 7.5 [0.24] | -0.00 | -0.00 | -0.00 | -0.00 | 0.05 | 0.10 | 0.45 | 4.95 | -26.5 (-27.1 .. -25.9)  |  -19.3  |  -16.1 |
| 64-QAM 3/4 | 11.2 [0.27] | -0.00 | 0.05 | 0.05 | 0.05 | 0.20 | 0.80 | 2.70 | >10.8 | -34.3 (-35.1 .. -33.3)  |  -27.1  |  -23.9 |
| 64-QAM 5/6 | 9.4 [0.29] | -0.00 | -0.00 | -0.00 | 0.05 | 0.10 | 0.35 | 4.00 | >5.0 | -30.7 (-31.7 .. -29.5)  |  -23.5  |  -20.3 |

## Loop goodput (kbit/s: median over 8 seeds, in brackets the paired mean difference to no line with 95 % interval)

| scenario | Es/N0 dB | size | none | -40 dBc | -35 dBc | -30 dBc | -25 dBc | -20 dBc | -15 dBc |
|---|---|---|---|---|---|---|---|
| ALPINE | 20 | 100000 | 36.5 | 35.4 (+0.3 +- 5.5) | 35.6 (+0.9 +- 4.9) | 36.9 (+3.3 +- 7.0) | 35.2 (+1.2 +- 5.0) | 39.5 (+2.9 +- 5.9) | 31.8 (-3.8 +- 5.7) |
| ALPINE | 20 | 1000000 | 40.5 | 41.3 (+1.6 +- 3.8) | 39.4 (+0.1 +- 4.2) | 38.4 (-0.6 +- 3.4) | 37.0 (-1.1 +- 3.3) | 38.3 (-2.0 +- 2.4) | 35.5 (-4.5 +- 3.1) |
| ALPINE | 30 | 100000 | 62.4 | 62.4 (-0.1 +- 0.8) | 62.4 (-0.2 +- 1.0) | 59.8 (-2.4 +- 4.5) | 53.8 (-8.9 +- 8.3) | 52.4 (-10.8 +- 4.8) | 41.5 (-22.3 +- 4.3) |
| ALPINE | 30 | 1000000 | 65.6 | 68.5 (+1.1 +- 3.8) | 63.1 (-2.1 +- 4.5) | 63.2 (-2.1 +- 3.8) | 62.1 (-5.8 +- 3.1) | 56.2 (-9.3 +- 3.9) | 48.9 (-16.8 +- 2.3) |
| AWGN | 15 | 100000 | 51.0 | 51.0 (+0.0 +- 0.0) | 50.6 (-1.6 +- 3.2) | 49.6 (-3.1 +- 4.8) | 47.4 (-5.5 +- 4.7) | 36.2 (-12.4 +- 4.6) | 35.0 (-15.8 +- 1.8) |
| AWGN | 15 | 1000000 | 52.1 | 54.2 (+0.7 +- 2.0) | 53.5 (+0.5 +- 3.2) | 51.5 (-1.0 +- 3.7) | 49.5 (-3.1 +- 3.9) | 37.7 (-14.4 +- 1.9) | 36.1 (-16.0 +- 2.2) |
| AWGN | 30 | 100000 | 68.6 | 68.6 (+0.2 +- 0.5) | 68.6 (+0.2 +- 0.5) | 68.6 (+0.4 +- 0.6) | 64.0 (-2.8 +- 2.4) | 57.3 (-11.7 +- 2.8) | 42.2 (-26.4 +- 2.9) |
| AWGN | 30 | 1000000 | 75.0 | 74.7 (-0.2 +- 0.5) | 74.7 (-0.2 +- 0.5) | 75.3 (+0.4 +- 0.5) | 75.4 (+0.2 +- 0.8) | 73.9 (-0.9 +- 0.8) | 56.7 (-18.3 +- 1.0) |
| STRESS | 25 | 100000 | 35.1 | 29.4 (-3.3 +- 6.8) | 34.9 (+0.2 +- 4.2) | 34.0 (-1.8 +- 7.1) | 32.2 (-2.6 +- 8.5) | 32.1 (-2.4 +- 9.4) | 33.8 (-2.7 +- 12.0) |
| STRESS | 25 | 1000000 | 34.9 | 35.7 (+0.5 +- 1.3) | 35.0 (-0.0 +- 1.7) | 34.8 (-0.0 +- 1.6) | 34.2 (-1.0 +- 2.1) | 33.2 (-1.7 +- 2.2) | 27.5 (-6.8 +- 3.5) |
| STRESS | 35 | 100000 | 40.5 | 33.6 (-1.1 +- 5.5) | 36.1 (+2.0 +- 10.6) | 46.8 (+5.4 +- 11.8) | 39.3 (+1.3 +- 8.1) | 37.7 (-0.5 +- 8.0) | 32.5 (-4.0 +- 4.9) |
| STRESS | 35 | 1000000 | 41.6 | 38.7 (-2.0 +- 1.9) | 40.5 (-1.5 +- 2.0) | 39.0 (-2.5 +- 2.5) | 36.8 (-4.4 +- 2.9) | 36.6 (-5.1 +- 3.5) | 33.2 (-10.6 +- 5.5) |

## Python receiver, OFFSET_LS off / on (penalty in dB against its own no-line curve)

| channel | mode | OFFSET_LS | Es/N0 at 10 % PER, no line | -35 dBc | -30 dBc | -25 dBc | -20 dBc | -15 dBc |
|---|---|---|---|---|---|---|---|---|
| AWGN | QPSK 1/2 | off | 2.0 | 0.05 | 0.10 | 0.05 | 0.10 | 0.25 |
| AWGN | QPSK 1/2 | on | 2.0 | 0.10 | 0.10 | 0.05 | 0.10 | 0.20 |
| AWGN | QPSK 5/6 | off | 5.5 | -0.05 | -0.05 | 0.05 | 0.20 | 0.55 |
| AWGN | QPSK 5/6 | on | 5.5 | -0.05 | -0.05 | 0.05 | 0.20 | 0.40 |
| AWGN | 16-QAM 3/4 | off | 10.7 | -0.05 | -0.00 | 0.05 | 0.50 | 2.05 |
| AWGN | 16-QAM 3/4 | on | 10.7 | -0.10 | -0.05 | 0.05 | 0.15 | -0.05 |
| AWGN | 64-QAM 5/6 | off | 17.4 | 0.05 | 0.35 | 1.05 | 3.75 | >12.8 |
| AWGN | 64-QAM 5/6 | on | 17.4 | 0.05 | 0.35 | 0.35 | 0.20 | 0.20 |
| ALPINE | QPSK 1/2 | off | 0.4 | -0.00 | -0.00 | -0.00 | 0.05 | 0.25 |
| ALPINE | QPSK 1/2 | on | 0.4 | -0.00 | 0.05 | -0.00 | 0.10 | 0.30 |
| ALPINE | QPSK 5/6 | off | 3.9 | 0.20 | 0.20 | 0.25 | 0.30 | 0.70 |
| ALPINE | QPSK 5/6 | on | 3.9 | 0.20 | 0.20 | 0.25 | 0.35 | 0.50 |
| ALPINE | 16-QAM 3/4 | off | 9.6 | -0.00 | 0.05 | 0.15 | 0.70 | 2.30 |
| ALPINE | 16-QAM 3/4 | on | 7.9 | 1.15 | 1.15 | 1.25 | 1.30 | 1.20 |
| ALPINE | 64-QAM 5/6 | off | 15.9 | -0.10 | 0.05 | 0.80 | 3.55 | >14.1 |
| ALPINE | 64-QAM 5/6 | on | 15.9 | -0.10 | -0.00 | 0.05 | -0.10 | -0.10 |
| STRESS | QPSK 1/2 | off | 1.4 | -0.05 | -0.10 | -0.05 | 0.05 | 0.25 |
| STRESS | QPSK 1/2 | on | 1.3 | -0.05 | -0.05 | -0.05 | 0.05 | 0.25 |
| STRESS | QPSK 5/6 | off | 5.1 | 0.10 | 0.10 | 0.15 | 0.30 | 0.55 |
| STRESS | QPSK 5/6 | on | 5.1 | 0.05 | 0.10 | 0.15 | 0.30 | 0.40 |
| STRESS | 16-QAM 3/4 | off | 10.1 | 1.70 | 1.80 | 1.95 | 2.25 | 4.25 |
| STRESS | 16-QAM 3/4 | on | 10.1 | 1.75 | 1.80 | 2.00 | 2.05 | 1.80 |
| STRESS | 64-QAM 5/6 | off | 18.3 | 0.85 | 0.90 | 1.15 | 4.70 | >12.4 |
| STRESS | 64-QAM 5/6 | on | 18.3 | 0.85 | 0.90 | 0.85 | 0.80 | 0.80 |

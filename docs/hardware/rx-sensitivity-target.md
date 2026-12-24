<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Receiver sensitivity target (task 0092 section S; desk study, a proposal for the owner's decision)

Existing: `docs/onair-evaluation.md` section 5 (receiver noise figures, SNR in 34 kHz = RX power + 128.7 dBm - NF), `docs/test-plan.md` (RTL-SDR calibration about lines 598-623, HackRF 813-822), `sim/real_thresholds.json` (the thresholds used below), `analysis/results/lo_into_rx_0091/report.md` (HAT floor, DC, weak sweep), `analysis/results/hat_bringup_0084/report.md` (group 3 levels), `docs/hardware/hat-datasheet-notes.md`, `docs/hardware/frontend-dynamic-range.md`. New: the one table and the proposal. No hardware decision is taken here.

## 1. The thermal floor in the channel
k T0 = -174 dBm/Hz. **Bandwidth used: the 34 kHz reference of the project (SNR34 = mean signal power / (kT x 34 kHz), as in all repo threshold tables: `sim/real_thresholds.json`, `docs/onair-evaluation.md`).** Es/N0 uses the symbol rate as noise bandwidth. Both give the same sensitivity.

| symbol rate | noise in the symbol rate (Es/N0 basis) | noise in 34 kHz (SNR34 basis) | Es/N0 = SNR34 + |
|---|---|---|---|
| 28.3 ksym/s | -129.5 dBm | -128.7 dBm | 0.80 dB |
| 14.15 ksym/s | -132.5 dBm | -128.7 dBm | 3.81 dB |
| 7.075 ksym/s | -135.5 dBm | -128.7 dBm | 6.82 dB |

(The occupied bandwidth, 1.2 x Rs, would give -128.7 / -131.7 / -134.7 dBm; it is not used.) Sensitivity S = -128.7 dBm + NF + SNR34(mode) = -174 + 10 log Rs + NF + Es/N0.

## 2. Required SNR per ladder mode
**Source:** `sim/real_thresholds.json` (from `analysis/results/real_threshold_20261028/results.json`, `sim/real_threshold.py`): the full receiver `rx_v1`, AWGN, 250 user bytes, 100 bursts per point, **SNR34 at 10 % PER** (mean power). It dates from 2026-10-28, before V3b, the C++ receiver and DC removal; it is the repo's per-mode table. **ADR 0005 contains no SNR or Es/N0 target** (it fixes the channels ALPINE / STRESS and the 34 kHz reference only); the L report of task 0091 and the task text say it does; that is not so. The "design" SNRs of `docs/onair-evaluation.md` (3.8 dB for QPSK 1/2, 20.0 dB for 64-QAM 5/6) are these thresholds plus loss and margin (ADR 0014: PER10 + loss + 1 dB), not the thresholds.

Sensitivity at the antenna port for 10 % PER, AWGN, 250 B, in dBm, at 28.3 ksym/s:

| mode | SNR34 (dB) | Es/N0 (dB) | NF 6 | NF 9 | NF 12 | NF 15 |
|---|---|---|---|---|---|---|
| QPSK 1/2 | 2.55 | 3.35 | -120.2 | -117.2 | -114.2 | -111.2 |
| QPSK 2/3 | 4.04 | 4.84 | -118.7 | -115.7 | -112.7 | -109.7 |
| QPSK 3/4 | 5.08 | 5.88 | -117.6 | -114.6 | -111.6 | -108.6 |
| QPSK 5/6 | 6.05 | 6.85 | -116.6 | -113.6 | -110.6 | -107.6 |
| 16-QAM 1/2 | 8.04 | 8.84 | -114.7 | -111.7 | -108.7 | -105.7 |
| 16-QAM 2/3 | 10.38 | 11.18 | -112.3 | -109.3 | -106.3 | -103.3 |
| 16-QAM 3/4 | 11.29 | 12.09 | -111.4 | -108.4 | -105.4 | -102.4 |
| 16-QAM 5/6 | 12.37 | 13.17 | -110.3 | -107.3 | -104.3 | -101.3 |
| 64-QAM 2/3 | 15.88 | 16.68 | -106.8 | -103.8 | -100.8 | -97.8 |
| 64-QAM 3/4 | 17.02 | 17.82 | -105.7 | -102.7 | -99.7 | -96.7 |
| 64-QAM 5/6 | 18.41 | 19.21 | -104.3 | -101.3 | -98.3 | -95.3 |

The two ends at the fallback rates (the same threshold table; Es/N0 is nearly rate independent, as it should be):

| mode, rate | SNR34 (dB) | Es/N0 (dB) | NF 6 | NF 9 | NF 12 | NF 15 |
|---|---|---|---|---|---|---|
| QPSK 1/2, 14.15 k | -0.53 | 3.28 | -123.2 | -120.2 | -117.2 | -114.2 |
| QPSK 1/2, 7.075 k | -3.39 | 3.43 | -126.1 | -123.1 | -120.1 | -117.1 |
| 64-QAM 5/6, 14.15 k | 15.52 | 19.33 | -107.2 | -104.2 | -101.2 | -98.2 |
| 64-QAM 5/6, 7.075 k | 12.63 | 19.45 | -110.1 | -107.1 | -104.1 | -101.1 |

A design margin (fade, ADR 0014) is not included.

## 3. Reference receivers (measured values, with sources)
| receiver | NF | noise in 34 kHz | QPSK 1/2, 28.3 k, 10 % PER | source |
|---|---|---|---|---|
| RTL-SDR, tuner 49.6 (144.925 MHz) | 12.2 dB | -116.5 dBm | -114.0 dBm | `docs/test-plan.md` 598-623 (calibration table; uncertainty 0.4 dB, FSU absolute level not included) |
| HackRF clone, AMP on, LNA 40 / VGA 20 | 14.3 dB (11.3-15.8 within the +-1.5 dB level uncertainty) | -114.3 dBm | -111.7 dBm | `docs/test-plan.md` 813-822 |
| Lime RX, gain 50 | about 8 dB (from -120.9 dBm in 34 kHz; kTB -128.7) | -120.9 dBm | -118.4 dBm | `docs/hardware/bench-combiner-setup.md` C4 table (a bench figure, not a calibration to the FSU) |
| assumption of the on-air evaluation | 10 dB (earlier 5 dB, superseded) | -118.7 dBm | -116.2 dBm | `docs/onair-evaluation.md` section 5 |
| **HAT, SX1255 on its board, TX off** | **9.0 +- 0.7 dB** (section 4) | -119.7 dBm | **-117.2 dBm** | `lo_into_rx_0091/report.md` |

(The third column to the sixth is arithmetic: -128.7 + NF + 2.55 dB.) The frontend-dynamic-range model uses the same RTL-SDR number (`docs/hardware/frontend-dynamic-range.md` line 24).

## 4. The HAT's noise figure: the planning assistant's arithmetic checked
**Result: confirmed, NF = 9.0 dB at J1, 430.000 MHz, RX (LNA 1, PGA 15), TX off, X1 included; uncertainty +-0.7 dB statistical, plus one unexplained gap (below).**

Chain of the arithmetic:
* Full scale: the group-3 tone of -101.7 dBm at J1 reads -64.3 dBFS, so 0 dBFS = -37.4 dBm at J1 at this gain (`hat_bringup_0084/report.md`, level table; `bench/hat_0089.py` `CABLE_FS_J1_DBM`). Tone and noise are scaled alike (a complex tone of amplitude A is A^2; PSD per Hz as scipy Welch "density"; `bench/hat_0091_lo.py` `capture_metrics`, `tools/raspi-board/hat0084/g3_analyse.py` `spectrum`).
* In-channel floor: -127.6 dBFS/Hz (median over +-1..17 kHz, TX off, 0091 states A / A2 / A_2: -127.6 / -127.6 / -127.5) = -165.0 dBm/Hz at J1 = 9.0 dB above -174.
* TX driver on (state C, the product's idle): -111.9 dBFS/Hz = -149.3 dBm/Hz at J1, **+15.7 dB, an apparent NF of 24.7 dB (25.2 dB uncorrected)**. This is not a receiver noise figure: it is the TX's noise arriving through the board path (about 60.7 dB isolation from J2). Cross-check: the in-channel TX noise at J2 of about -90 dBm/Hz (0090 report, finding 2) less 60.7 dB is -150.7 dBm/Hz; the measured excess density -148.9 dBm/Hz corresponds to -88.2 dBm/Hz at J2; through the loop cable (floor -92.4 dBFS/Hz = -129.8 dBm/Hz at J1, 40.7 dB of pads) -89.1 dBm/Hz. Within 2 dB, so the numbers hang together.

**A discrepancy in the reports, resolved.** The 0091 report notes that its floor "reads 6.7 dB above that of the group 3 / 0088 reports (-134.3 dBFS/Hz)". Read as an in-channel floor, -134 dBFS/Hz would give NF = 2.7 dB, below the chip's own 4.5 dB typ before X1 is added: it cannot be the in-channel noise. I re-read a state-A capture (`bench/hat_0091_caps/board/off0/A/cap_000.i2sf`, not committed) with both estimators: Welch 1-17 kHz -127.6 dBFS/Hz; the group-3 estimator (single Blackman periodogram, median + 1.59 dB, over the band out to 0.4 fs = 60 kHz) -132.4 dBFS/Hz; the same group-3 estimator restricted to 1-17 kHz -127.6. **The receiver noise is not flat**: in 2 kHz bins -125.4 (|f| below 2 kHz), -127.2 .. -128.2 (2-17 kHz), -129.1 at 20 kHz, -133.9 at 40 kHz, -142.8 at 60 kHz, -149.6 at 74 kHz. The old floors averaged mostly the roll-off outside the channel. The in-channel value is the right one for NF; the remaining 1.5 dB between my -132.4 and the reported -133.9 / -134.3 is not traced (other captures and sessions) and does not enter the NF.

**Uncertainty (what it comes from):**
| source | size |
|---|---|
| level calibration of the tone at J1 (FSU-referenced Lime and pads: -102.1 .. -101.3 dBm across 424-441 MHz; two attenuator checks agree within 0.2 dB; FSU absolute accuracy stated as < 0.3 dB in general, not verified) | +-0.5 dB |
| floor repeatability (states A, A2, A_2, board and loop sessions) | +-0.1 dB |
| noise tilt inside the channel (the floor is -127.2 .. -128.2 in 2-17 kHz, higher near DC); the band chosen | +-0.4 dB |
| J1 / X1 mismatch, connector and cable at the pads' output, one board, one chip | not estimated |
| total (root sum of squares of the first three) | **+-0.7 dB** |

**Against the datasheet:** SX1255 NF 4.5 typ / 7 max at maximum LNA gain (Table 7, p. 11; test conditions 434 MHz, 36 MHz crystal, mode A) plus X1 (1.6 dB from the plot, 2.0 typ / 3.6 max, `hat-datasheet-notes.md` section 1) gives 6.1 typ ... 10.6 worst. The measured 9.0 is inside that range and 0.9 - 2.9 dB above the typical stack. The HAT runs at 38.4 MHz (outside the 32-36.864 range) with mode B2 and an input match not checked against the datasheet.

**A second, unexplained gap: end to end.** The weak sweep (0091 L.2, state A, QPSK 1/2, 250 B, 28.3 k, both receivers, 10-sample moving-average DC block) has its **50 % PER point at -114.7 dBm at J1**. With NF 9.0 and the real threshold (10 % at SNR34 2.55 dB, so the 50 % point at about 1-2 dB lower: 0.5-1.5 dB) the expectation is -128.7 + 9.0 + 1.5 = about -118 dBm. The receiver chain needs about 3.5 dB (+-1.5) more than floor and threshold say, i.e. an **effective NF of about 12.5 dB**. The difference may be the moving-average filter (subtracting a 10-sample mean from a 150 kS/s stream is not a narrow DC notch: by the standard formula 1 - sin(pi f N / fs) / (N sin(pi f / fs)) it attenuates -55 dB at 0.5 kHz, -19 dB at 4 kHz, -8 dB at 8 kHz, has its 3 dB point at 11.4 kHz and removes 4.3 dB of the power of a flat 34 kHz spectrum, signal and noise alike, which the equaliser has to restore; my arithmetic, not a measurement of the sweep), the chip's spurs, the Lime's own noise and EVM at -115 dBm, the 150 to 226.4 kS/s adapter, or the 10 % to 50 % step; nothing in the repo separates them. The weak sweep with the real DC removal (task 0092 H) gives the number in the product configuration.

## 5. Proposal for the target (for the owner's decision)
Numbers of the repo only; assumptions marked.

**Noise figure at the antenna port of the final board** (passive losses in front of the chip add dB for dB):
| item | typ | note |
|---|---|---|
| T/R switch (RX state) | 1.0 - 1.3 dB | the bench ZSWA4-63DR+ (`bench-switch-setup.md`); the product switch is not chosen, its loss at 430 MHz is not in the repo (assumption: same order) |
| cable / connector to the board | 0.3 dB | **assumption, no repo number** |
| X1 SAW (428-432 MHz) | 1.6 (plot) .. 2.0 (spec typ) dB | at 437.7 MHz: **-19.4 dB more** (group 3), see below |
| SX1255 + board as measured behind J1 (includes X1) | 9.0 dB | section 4; the chip alone 4.5 typ |
| **sum, HAT as measured + switch + cable** | **10.3 - 10.6 dB** | |
| sum, datasheet typ (4.5 + 1.6..2.0 + 1.0..1.3 + 0.3) | 7.4 - 8.1 dB | what the stack would give if the HAT met the typical chip |

**Proposal:** a requirement **NF <= 10 dB measured at the antenna port, including switch, band-pass and cable** (the assumption already made in `docs/onair-evaluation.md`; 2.2 dB better than the RTL-SDR reference of 12.2 dB, which the project already beats on air at 10 dB assumed), with 8 dB as the goal. The as-measured HAT with a 1 dB switch and a 0.3 dB cable is at 10.3 dB: the target is met only with a low-loss switch (about 0.7 dB or less) or a better input match; that is a finding, not a decision.

Sensitivities that follow, 10 % PER, AWGN, 250 B (section 2), NF 10 dB / goal 8 dB:
| mode | NF 10 dB | NF 8 dB |
|---|---|---|
| QPSK 1/2, 28.3 k | -116.2 dBm | -118.2 dBm |
| 64-QAM 5/6, 28.3 k | -100.3 dBm | -102.3 dBm |
| QPSK 1/2, 7.075 k (base mode) | -122.1 dBm | -124.1 dBm |

**Second criterion (end to end):** the number above is the floor-plus-threshold one. Because section 4 shows 3.5 dB between it and the weak sweep, the acceptance should be the weak-signal sweep itself (`bench/hat_0091_weak.py`, run in task 0092 H with the real DC removal): the 10 % PER level at J1 of QPSK 1/2 and 64-QAM 5/6 within a stated allowance X dB of the floor-plus-threshold value, X to be set from that run (today about 3.5 dB). The measurement in the product configuration is that sweep.

**X1 at the on-air frequency:** the passband is 428-432 MHz; at 437.700 MHz the filter costs another 19.4 dB (group 3, measured), so the NF at the on-air test frequency is about 28 dB and the sensitivities above shift by 19.4 dB (QPSK 1/2 about -97 dBm at 28.3 k). The target holds inside the passband only; the filter choice for the product band is a hardware decision not made here.

## 6. Effects to measure against the target
| effect | what is known | what to measure |
|---|---|---|
| TX driver noise | +15.7 .. +16.2 dB with the driver on (MODE 0x0F) in RX, 0 dB with the driver off (0x07); VBAT3 alone 0.0 dB; independent of TX gain and of the LO correction; 2.7 dB lower 20 kHz off the carrier (0091 L) | floor in RX with the product's switching (driver off) and with the PA stage fitted; the noise leaking during the T/R switch's isolation state; section N of the same task (supply) |
| DC line | RX DC -54.6 dBFS, 28 dB above the in-channel noise; 0 decodes at weak levels without removal; line penalty table (`lo_into_rx_0091/report.md` section 3) | weak sweep with the real DC removal (0092 H); the estimator's residual |
| decimator droop and ripple at the band edge | not measured on the chip; the radio interface requires <= 0.05 dB ripple over +-17 kHz (`radio-interface-requirements.md`); Semtech question 3; noise is also tilted (-0.6 dB at +-17 kHz, -2 dB at 20 kHz in section 4) | a swept tone through the chip at +-17 kHz against the centre; sensitivity of a signal at the channel edge |
| blocker / AGC | the chip has no AGC; RX gain fixed per state; IIP3 -23 dBm at maximum LNA gain (datasheet p. 11); X1 gives 40-51 dB out of band; RTL-SDR model in `frontend-dynamic-range.md` | a blocker sweep at (1,15) against the weak signal at the threshold; the clip level at the working gain |
| supply noise | not measured (section N); the TX supply VBAT3 and the U4 5 V come from the Pi's 5 V through the HAT's own filter | RX floor with a lab supply against the Pi rail; ripple lines in the RX spectrum |
| chip spurs | lines of -107 .. -110 dBFS near +-8..11 kHz and +15.4 kHz, 25-30 dB above the floor per Hz, also with J1 terminated (group 3) | spur level against the signal at the threshold; do they fall inside the occupied band |
| clock / mode | 38.4 MHz is outside the chip's 32-36.864 MHz; 150 kS/s with 32-bit slots instead of 192 kS/s | NF at the final clock; the rate adapter's noise contribution |
| level calibration | FS = -37.4 dBm at J1 holds at (1,15) only; other gain codes use the model | per product gain code, with the FSU |

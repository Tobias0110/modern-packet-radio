<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# TX level plan for the SX1255 HAT chain (desk analysis, task 0089 B.2, 2026-12-08; section 8 added task 0090 T, 2026-12-09; 8.6-8.8 task 0091 D, 2026-12-11)

**PLAN, not a design and not a measurement.** Sections 1-7 are the HAT chain on its own (chip -> U4 -> J2). **Section 8 is the owner's target of 25 W at the antenna port in three settings (100 / 50 / 25 %); it amends the assumed range of section 4 and the use of the position decision of section 3.** Everything marked "H2" is replaced by the FSU measurements of task 0090 H2 (`analysis/results/hat_txcal_0090/report.md`) when they exist.

Written for: the project owner and the planning chat.
Existing: `analysis/results/hat_txcal_0088/report.md` (C.4 levels, headroom, residuals), `docs/hardware/sx1255-tx-calibration.md`, `docs/hardware/hat-datasheet-notes.md` sections 2, 3, 5, `docs/regulation/etsi-en-301-783.md`; `python3 tools/find_existing.py tx level attenuator` found no earlier level plan (only the attenuation plan for the cabled tests, `hat-datasheet-notes.md` section 5, which is for protecting instruments, not for the product).
Reused: the measured numbers of task 0088 (not re-measured), the datasheet figures of U4 and FL1, the PAPR figures of CLAUDE.md; for section 8 (task 0090 T; `python3 tools/find_existing.py tx power plan` and `PAPR 25 W power amplifier` found no earlier 25 W document): `docs/regulation/etsi-en-301-783.md` (PEP, Table 6, the "final 25 W system" example), `docs/hardware/pa-eni406l.md` (the only measured PA-linearity data in the repository: a class A 5 W amplifier at 145 MHz), `analysis/results/lo_effect_0089/summary.md` (N), `docs/hardware/tx-spectrum.md`, `docs/hardware/tx-output-filter.md`. No measurement and no code in this document.
New: the choice of the chip working point, the position and range of the product attenuator, the table of power per constellation, the list of what has to be measured later.

Owner direction (2026-12-08): signal quality first; the chip runs at its best configuration; the TX power is set by a switchable attenuator in the product.

## 1. Conventions and inputs
| item | value | source |
|---|---|---|
| J2 = output of U4 and FL1; full-scale tone at J2, lowest gain (dac 0, mixer 0) | -0.34 dBm | 0088 C.4 |
| gain over lowest: `tx_dac_gain` | 3.0 dB per code (8.88 dB at code 3) | 0088 C.4 |
| gain over lowest: `tx_mixer_gain` codes 1..4 | 1.2 / 2.4 / 1.9 / 1.9 dB (cumulative 1.2, 3.6, 5.5, 7.4) | 0088 C.4; codes above 4: **not measured, nominal 2 dB assumed** |
| LO line uncorrected at J2 | -3.1 dBm, independent of gain | 0088 C.4 |
| LO residual after correction, median (worst reading) | -37.5 (-30) dBm lowest gain; -39.8 (-32.5) dBm gain 3 | 0088 C.3 / C.4 |
| correction law | c(g) = c0 x 10^(-g/20), c0 = 0.535 FS at the lowest gain; stream peak per component limited to 0.98 - c | 0088 C.4 |
| image | -57.2 dBm (36.6 dB below the -20.6 dBm tone) lowest gain; -58.7 dBm (47.0 dB below the -11.7 dBm tone) gain 3 | 0088 C.3 |
| U4 gain, NF | about 24.4 dB, 0.4 dB; output noise -149 dBm/Hz = -104 dBm in 34 kHz | datasheet notes section 2 |
| U4 output P1dB | +20 dBm (900 MHz table) .. +23.5 dBm (600 MHz evaluation board); FL1 0.8 dB, so **+19.2 .. +22.7 dBm at J2; the lower value is used** | notes sections 2, 3 |
| PAPR with PRBS, alpha 0.2 | 4-QAM 5.2 dB, 16-QAM 6.8 dB, 64-QAM 7.3 dB | CLAUDE.md |

Peak convention (as in 0088 C.4): the stream peak is taken as the limit p = 0.98 - c(g) in FS as a magnitude (conservative: the per-component limit would allow up to 1.41 p as a magnitude); peak at J2 = full-scale tone + 20 log p; mean = peak - PAPR of the mode.
Criterion for "U4 stays linear" (an assumption of this plan, replaced by the compression and ACLR measurement of section 7): **the stream peak at J2 at least 3 dB below the lowest P1dB (+19.2 dBm), i.e. peak at most +16.2 dBm.**

## 2. Chip gain codes: what the table says
Mean power at J2 at A = 0 dB (no attenuator) with the stream at its peak limit. LO ratio = residual LO / mean 64-QAM signal, **assuming the residual stays at the measured -39.8 dBm (median) or -32.5 dBm (worst) at higher gains** (true for the two measured gains, 3 dB apart in median, scatter 4 dB; **to be confirmed for the mixer codes by 0089 C.5**). SQNR = estimate for an 8-bit uniform quantiser (white, -49.9 dB re full scale for the complex signal), 64-QAM at the peak limit; sigma-delta shaping and the DAC's real noise not included (EVM "tbd" in the datasheet).

| dac, mixer | gain g (dB) | full-scale tone (dBm) | peak limit p (FS) / range lost | peak at J2 (dBm) | mean 4-QAM / 16-QAM / 64-QAM (dBm) | U4 peak back-off from +19.2 (dB) | LO below 64-QAM mean, median / worst (dB), N = 35 | SQNR 64-QAM (dB) |
|---|---|---|---|---|---|---|---|---|
| 0, 0 | 0 | -0.3 | 0.445 / 7.0 dB | -7.4 | -12.6 / -14.2 / -14.7 | 26.6 | 25 / 18, fails | 36 |
| 3, 0 | 8.9 | +8.5 | 0.788 / 2.1 dB | +6.5 | +1.3 / -0.3 / -0.8 | 12.7 | 39 / 32 (worst fails N) | 40.5 |
| 3, 2 | 12.5 | +12.1 | 0.853 / 1.4 dB | +10.8 | +5.6 / +4.0 / +3.5 | 8.4 | 43 / 36 | 41.2 |
| **3, 4** | **16.3** | **+15.9** | **0.898 / 0.9 dB** | **+15.0** | **+9.8 / +8.2 / +7.7** | **4.2** | **47.5 / 40** | **41.7** |
| 3, 5 (assumed step) | 18.3 | +17.9 | 0.915 / 0.8 dB | +17.2 | +12.0 / +10.4 / +9.9 | 2.0 (fails the 3 dB rule) | 50 / 42 | 41.8 |
| 3, 6 (assumed step) | 20.3 | +19.9 | 0.928 / 0.6 dB | +19.3 | +14.1 / +12.5 / +12.0 | -0.1 (at P1dB) | 52 / 44 | 42.0 |

Reading:
* The chip signal quality rises with gain on every measured axis: the peak range lost to the offset falls from 7.0 dB to 0.9 dB, the quantisation share improves by about 6 dB, and the LO line (constant in dBm) falls relative to the signal dB for dB. The reasons not to go higher are only U4's linearity and the unmeasured mixer codes above 4.
* **Recommended working point: `tx_dac_gain` 3, `tx_mixer_gain` 4** (the highest code measured in 0088; 15.0 dBm peak, 4.2 dB below the conservative P1dB, 7.7 .. 8.5 dB below the +22.7 dBm of the other P1dB reading). It is the highest gain that meets the 3 dB rule with measured step sizes. Mixer 5 would also pass on the +22.7 dBm reading but its step is not measured: decide after section 7.
* Gain 3 / mixer 0 alone (the earlier idea) does not meet N = 35 in the worst reading (32 dB); the working point does (40 dB). The lowest gain is not a candidate (25 dB median).
* Lower constellations at the same stream peak have the same peak at U4 and a higher mean (4-QAM +2.1 dB above 64-QAM); the plan uses one chip gain for all modes and sets the power only by the attenuator. A mode-dependent attenuator offset (equal mean power for all modes) is the rate controller's choice, not needed for the chip.
* Image: measured 47 dB below a -20 dBFS tone at gain 3 and about the same absolute level (-57 / -59 dBm) at both gains, so it did not scale with the signal in these two points; at the working point the ratio is at least as good (to be measured, section 7).

## 3. Attenuator position
| | A. after U4 and FL1 (at J2, between the HAT and the antenna / next stage) **recommended** | B. before U4 (between the chip and U4) |
|---|---|---|
| U4 working point | fixed at the linear point for every output power | falls with A: U4 backs off further, its noise is the same |
| signal, LO line, image, chip noise, U4's output noise, U4's harmonics | all scaled together: **every ratio (LO to signal, image, SNR against U4 noise, spur to carrier) is independent of A**, down to the thermal floor of the attenuator | signal, LO, image, chip noise scaled before U4; **U4's own noise is not**: SNR against it falls dB for dB (111.7 dB at +8 dBm mean falls to 71.7 dB at 40 dB attenuation) |
| noise floor at the antenna port, 34 kHz | -104 dBm at A = 0, -114 / -123 / -128 / -129 dBm at A = 10 / 20 / 30 / 40 dB (U4 noise only; tends to -129 dBm = kT); the chip's own wideband noise is not known (section 7) | fixed -104 dBm (U4 only) at every setting, so the floor does not fall with the carrier |
| idle (TX enabled, zeros): LO line | scaled down by A with the carrier | scaled by A, then amplified again |
| level and linearity the attenuator has to take | +15 dBm peak (+8 dBm mean) at A = 0: the attenuator's own IP3 matters (a MMIC step attenuator or relay pads: to be checked, nothing in the repo) | chip level only (about -9 dBm peak before U4 at the working point: +15 dBm peak at J2 minus 24.4 dB gain plus 0.8 dB FL1; estimate), easy |
| load seen by U4 | improved by the attenuator (return loss better by 2 A) | unchanged |
| spur and harmonic margin for ETSI (-13 dBm absolute) | improves dB for dB | harmonics of U4 only partly reduced |
| hardware | no change of the HAT; the board of the product takes the attenuator at J2 | a cut in the signal path of the HAT, a 50 ohm matched section next to the chip's 100 ohm differential drive (not documented), a new board |
| calibration | one gain, one stored correction | same |

*(Section 8.4 re-reads this decision for the 25 W chain: it stays, and the attenuator becomes a small one.)*

Decision: **A, after U4 / FL1.** The cost is that U4 always runs at full output (68 mA typ, already always on in the HAT) and that the attenuator sees the full level, a lesser problem than losing 40 dB of SNR against U4 noise. A later final PA stage (ADR 0028 path) is driven from the attenuator output, so the position stays valid: the attenuator is the drive control. Unresolved: whether the TX stays enabled between bursts (LO line **-3.1 dBm** at J2 uncorrected (TX enabled, zeros; 0088 `repeat.json`; corrected about -38 .. -48 dBm, 0088 report section on the search; the "-31 dBm" of the earlier text was a misquote, corrected in task 0091)) or the chip TX bits are switched off, which is a protocol / PA-control question, not a level one.

## 4. Power range: no requirement in the repository (until 2026-12-09; the owner's target is in section 8)
Searched: `docs/regulation/README.md` (licence class 1, power class B 200 W is the owner's licence limit, not a product requirement), `docs/regulation/etsi-en-301-783.md` (a "final 25 W system" is named only as an example for spurious limits), `hat-with-pa-review.md`, `sx1255-interface.md`, ADR 0013 / 0028 (bench and on-air test levels, not the product). **There is no maximum or minimum output power for the product.** Added as an owner question to `docs/documents-needed.md`.

**ASSUMPTION, to be replaced: maximum at the antenna port (A = 0) = what the working point gives, mean +8 dBm (64-QAM, +10 dBm 4-QAM at the peak limit); range 40 dB downwards, step 1 dB** (reason for 40 dB: the cabled tests and short-range links used about -40 dBm at J1, ADR 0013 on-air test -10 dBm; for 1 dB: finer than the rate controller's SNR margin steps; neither is a document). Table for the working point (3, 4), mean power in dBm at the antenna port (peak = 15.0 - A dBm):

| attenuator A (dB) | 4-QAM mean | 16-QAM mean | 64-QAM mean | LO line (median / worst), dBm | LO below 64-QAM mean (dB) | noise floor 34 kHz (dBm, U4 only) | SNR against U4 noise, 64-QAM (dB) |
|---|---|---|---|---|---|---|---|
| 0 | +9.8 | +8.2 | +7.7 | -39.8 / -32.5 | 47.5 / 40 | -104 | 111 |
| 10 | -0.2 | -1.8 | -2.3 | -49.8 / -42.5 | 47.5 / 40 | -114 | 112 |
| 20 | -10.2 | -11.8 | -12.3 | -59.8 / -52.5 | 47.5 / 40 | -123 | 111 |
| 30 | -20.2 | -21.8 | -22.3 | -69.8 / -62.5 | 47.5 / 40 | -128 | 106 |
| 40 | -30.2 | -31.8 | -32.3 | -79.8 / -72.5 | 47.5 / 40 | -129 | 97 |

The ratios are the same at every setting (position A). Below about 30 dB the thermal floor of the attenuator limits the noise ratio, still above 95 dB. Required attenuator (assumption): 0 .. 40 dB, step 1 dB (for example a 31 dB digital step attenuator in 1 dB steps plus a switchable 10 dB pad; or 0.5 dB steps if the rate controller wants them), insertion loss at 0 dB counted (not in the table: adds to A, unknown), IIP3 high enough for +15 dBm peak (section 7). If the owner needs a higher maximum than +8 dBm mean, U4 is the limit (P1dB +19 .. +23 dBm at J2): a larger PA after the attenuator is then a separate design.

## 5. Open question to the owner
0. **25 W mean or 25 W peak (PEP)?** (task 0090 T, section 8; decides the PA class.)
1. Maximum and minimum mean (and peak) output power at the antenna port of the product, and at which place (J2, or after a later PA stage); whether equal mean power for all modes is wanted. Until answered the table in section 4 is an assumption.
2. Whether the chip TX stays enabled (LO line **-3.1 dBm** at J2 uncorrected (TX enabled, zeros; 0088 `repeat.json`; corrected about -38 .. -48 dBm, 0088 report section on the search; the "-31 dBm" of the earlier text was a misquote, corrected in task 0091)) between bursts.

## 6. LO requirement N
**N = 35 dB from B.1 (`analysis/results/lo_effect_0089/summary.md`): the LO ratio at which the penalty is 0.1 dB for 64-QAM 5/6 (35.1 dB AWGN, 35.3 dB ALPINE; 16-QAM 3/4 needs 23-30 dB, QPSK 20-23 dB).** The provisional value of the planning chat is confirmed. At the working point the ratio is 47.5 dB (median) and 40 dB (worst of 32 readings), so N up to 40 dB is met; N above 47 dB would need a higher gain (mixer 5 or more, which U4's 3 dB rule does not allow) or a better residual.

## 7. To be measured later (needs the FSU and the owner at the hardware; group 6 or later, not before the owner's go)
| what | why | when |
|---|---|---|
| U4's real compression: output power, gain and EVM / ACLR against the drive level at 430 and 437.7 MHz, mixer codes 4 to 6 | replaces the 3 dB rule and the P1dB range +19.2 .. +22.7 dBm; decides mixer 4 against 5 | group 6 (FSU at J2 through a 20 dB or larger pad; limit the level first) |
| real output spectrum and ACLR / adjacent channel, harmonics at the working point (ETSI 5.2.3, FL1) | the 34 kHz mask | group 6 |
| noise floor at J2 at the working point, TX enabled idle and in a burst, and at A = 10 .. 40 dB | the chip's wideband noise is not in the repo; confirms the table's -104 dBm (U4 only) | group 6 |
| the residual LO, image and c(g) at mixer codes 1 to 4 (and 5, 6 if used) with the stream at the peak limit | the table assumes a constant -39.8 dBm and 47 dB image | RX read-back part in task 0089 C.5 (no FSU); FSU confirmation in group 6 |
| the attenuator's own linearity (IIP3 / IM at +15 dBm peak), insertion loss at 0 dB, step accuracy and phase, repeatability of settings, and the noise floor of the attenuator | the position A puts the full level on it | when a part is chosen; bench with FSU |
| EVM at the working point (the datasheet says "tbd") against the SQNR estimate | measures the real DAC and chain | group 6 |
| the true peak magnitude of the stream at the peak limit against the conservative convention | moves every peak by up to a few dB | desk, from the C++ TX output (no hardware) |

## 8. The 25 W target in three settings (owner, 2026-12-09; task 0090 T; desk plan, final hardware not the focus)
**Target:** 25 W at the antenna port with 100 / 50 / 25 % = 25 / 12.5 / 6.25 W = +44.0 / +41.0 / +38.0 dBm (3 dB steps), set by a switchable attenuator, if the BOM cost is not too high. Chain: chip -> U4 (P1dB +19.2 .. +22.7 dBm at J2, section 1) -> **a further PA stage** -> low-pass -> antenna. Band of the HAT: 70 cm (X1 428-432 MHz, 437.7 MHz on air).

### 8.1 What "25 W" means: mean or peak (PEP)
The stream peak is what the chip and U4 fix (peak limit p, sections 1-2); the mean follows from the mode's peak-to-mean (4 / 16 / 64-QAM: 5.2 / 6.8 / 7.3 dB). ETSI EN 301 783 (our reference, `etsi-en-301-783.md`) defines the maximum power PX as **PEP** and gives the spurious limit relative to it. Two readings:

| | **A: 25 W mean** of the modulated signal | **B: 25 W peak (PEP)** |
|---|---|---|
| peak the PA must stay linear to (4-QAM / 16-QAM / 64-QAM) | **82.8 / 119.7 / 134.3 W** (+49.2 / +50.8 / +51.3 dBm) | 25 W (+44.0 dBm) |
| mean at 100 % (4-QAM / 16-QAM / 64-QAM) | 25 W (+44.0 dBm) | 7.55 / 5.22 / 4.66 W (+38.8 / +37.2 / +36.7 dBm) |
| mean at 50 % / 25 % (64-QAM) | 12.5 / 6.25 W | 2.33 / 1.17 W (+33.7 / +30.7 dBm) |
| gain needed after J2 from the working point (peak +15.0 dBm, mean 64-QAM +7.7 dBm at J2) | 36.3 dB (64-QAM), 34.2 dB (4-QAM) | **29.0 dB** |
| ETSI spurious limit Table 6 at that PEP | -64.3 dBc (64-QAM; -62.2 dBc at 4-QAM peak 82.8 W); absolute -13 dBm | -57 dBc; absolute -13 dBm |
| repository datum for the PA's peak room (below) | P1dB about 200 W (+53 dBm) | P1dB about 39 W (+46 dBm) |
| BOM class (qualitative, no shopping) | a PA about 5.4 times (7.3 dB) larger than B: a 150-200 W class device or module with its supply, heat sink and a low-pass / attenuator rated for the peak (the bench low-pass in the repository is rated 50 W); the supply current and the heat to remove scale with the peak capability at the same efficiency | a PA of the 25-50 W class, the usual size of a "25 W" amateur transmitter stage |

Points:
* **The 21 dB gain of the task's chain does not reach 25 W from the working point.** With U4 at the working point (+15.0 dBm peak, +7.7 dBm mean 64-QAM) 21 dB more gives +36.0 dBm peak (4 W) and +28.7 dBm mean (0.74 W). 21 dB is the step from U4's P1dB (+23 dBm) to +44 dBm: it reaches 25 W only with U4 compressing, which section 1's 3 dB rule excludes. At the working point the PA chain (driver plus final) needs 29 dB (B) to 36 dB (A, 64-QAM).
* **A constant stream peak means a constant PEP for all modes; the mean differs by mode** (2.1 dB between 4-QAM and 64-QAM, section 2). That is the natural meaning of 25 W for this chip chain (B). A mean-power rating (A) would need a mode-dependent drive (the rate controller's choice, section 2); the PA then has to take the highest peak of any mode at that mean (64-QAM, 134 W).
* Repository datum for how much room a linear PA needs (`pa-eni406l.md` section 3, true scale): the class A ENI 406L (P1dB +31.5 dBm CW) kept the 64-QAM SINR loss at 0.5 dB or less up to +22.3 dBm mean = +29.6 dBm peak, **1.9 dB below its P1dB peak-wise (9.2 dB below it by the mean)**. Applied to 25 W: peak 25 W -> P1dB about 39 W; mean 25 W (peak 134 W) -> about 200 W. **This is one amplifier of another class at 145 MHz, an indication only**; a class AB or GaN stage has other numbers. Replaced by: H2 item 2 (AM/AM of U4 now) and the data sheet of the chosen PA stage later.
* The licence of the owner (power class B, 200 W, `docs/regulation/README.md`) does not say whether 200 W is mean or PEP in the repository text; not assumed.

### 8.2 The linearity the ladder needs
All from documents in the repository; there is **no ACPR / EVM requirement document** for the product.
* LO line: **N = 35 dB** below the mean 64-QAM signal for 0.1 dB penalty of 64-QAM 5/6 (B.1, section 6). At the working point 47.5 dB median / 40 dB worst at J2 (assuming it stays constant in dBm). In the 25 W chain the line is amplified with the signal: the ratio is unchanged (section 3 argument) while the PA adds its own, so **N has to be met at the PA output**: H2 item 1 measures it at J2, the final check is at the antenna port.
* EVM / SINR: 64-QAM 5/6 needs 21 dB payload SINR (`pa-eni406l.md` section 3); distortion alone at 34 dB SINR costs it about 0.2 dB, at the level of the 0.1 dB budget of N around 35 dB; the chip's SQNR estimate is 41.7 dB at the working point (the datasheet's EVM is "tbd"; H1 and H2 measure it). So the **whole chain's distortion plus LO plus image should stay at or below about -35 dBc to leave 64-QAM 5/6 its full range**; the 7 dB PAPR makes the PA the dominant term (section 8.1's datum: back-off 9.2 dB mean for 0.5 dB loss in the one measured amplifier).
* Adjacent channel: the Lime's phase noise limited the old bench to -50 dBc at +-40 kHz (`tx-spectrum.md`: -54 dBc in the next 34 kHz channel, a neighbour may be 31-49 dB stronger and still be received); in the ENI test the PA added nothing up to +23 dBm mean and cost 7 dB at +4.3 dB more drive (-50.5 -> -43.1 dBc). The HAT's own value is not yet measured: **H2 item 3 replaces this by ACPR at +-25, +-40, +-50, +-75, +-100 kHz in 34 kHz at two levels**, which fixes the PA back-off for the ladder.

### 8.3 What the regulation says at that power (only `etsi-en-301-783.md`; the standard is our design reference, not binding on a home-built modem)
* Table 6, spurious domain above 30 MHz: -(43 + 10 log PEP[W]) dBc or -70 dBc, whichever is higher = **-13 dBm absolute up to about 500 W**; example in the document: PEP 25 W -> -57 dBc. Mean case: PEP 134 W -> -64.3 dBc. So the requirement is the same in dBm and stricter in dBc for A: the harmonics (2f / 3f / 5f of U4 and the PA stage) must be 64 dB (A) or 57 dB (B) below the peak carrier; the document's own derived target for the final 25 W system is at least 60 dB at 3 f, 5 f and 7 f (and at least 46 / 42 dB before the PA for the Lime's copies; the HAT chip's own copies are not in the repository).
* Measured at the antenna port, mean power, 150 kHz to 4 GHz, reference bandwidth 100 kHz below 1 GHz (4.12), exclusion band 85 kHz around the carrier for Bn = 34 kHz (4.13); inside it the Austrian bandwidth allowance applies (not Table 6). Measurement uncertainty up to 4 dB.
* **Stand-by (Table 7): at most -57 dBm at the antenna port when not transmitting.** The HAT's idle LO line is **-3.1 dBm** at J2 uncorrected (TX enabled, zeros; 0088 `repeat.json`; corrected about -38 .. -48 dBm, 0088 report section on the search; the "-31 dBm" of the earlier text was a misquote, corrected in task 0091): uncorrected 54 dB too high even before the PA (corrected 9-19 dB), and 29-36 dB more after the PA gain. The chain needs gating (TX bits off and a PA stage that is off or isolated by that margin); derived from these two documents, not stated in either.
* Noise: U4's output noise -149 dBm/Hz = -99 dBm in 100 kHz; after 29-36 dB of PA gain -70 .. -63 dBm against -13 dBm (at least 50 dB margin before the PA's own noise and the chip's unknown wideband noise; H2 item 3 measures the real spectrum +-10 MHz and the harmonics at 860 / 1290 MHz at J2).

### 8.4 Where the three-setting attenuator can sit
| | **P1: after U4 / FL1, before the PA stage** (the decision of section 3, position A) | **P2: behind the PA, at the output** | P3: between chip and U4 (position B) |
|---|---|---|---|
| PA drive and linearity | 100 % = full drive, 50 % / 25 % back off 3 / 6 dB: **better linearity at the lower settings**, efficiency falls (the PA stays on its bias) | PA always at full drive in every setting: no linearity gain at lower power | U4 and the PA both back off |
| the attenuator | at +15 dBm peak: a small, cheap part (section 7 IIP3 check as before) | **must dissipate** the difference: 12.5 W at 50 % and 18.8 W at 25 % of a 25 W output (continuous, mean case: the same mean, higher peaks): a high-power part | at the chip's level (about -9 dBm peak), trivial |
| LO line, image, chip noise, U4 noise | scale with the signal: all ratios unchanged at the PA input; the PA's own noise is not scaled, a loss of only 3 / 6 dB against the 40 dB of section 4 | everything scales together including the PA's, ratios constant, thermal floor irrelevant | U4's noise is not scaled: 3 / 6 dB loss in SNR against it, negligible out of 111 dB |
| accuracy of the setting | depends on the PA's gain being stable across drive levels (compression moves the 3 dB step: calibrate per setting with the FSU) | exact (a passive pad) | same as P1 |
| verdict | **keep** | rejected on the dissipation and the unchanged PA stress | possible; same effect as P1, but moves the U4 working point away from the one the calibration (c(g), N) was done at |

Digital scaling of the stream instead (no attenuator) is the third option and is rejected on signal quality (SQNR and LO ratio fall dB for dB, section 2).
**How the 25 W chain changes the old decision:** the position stays (P1, after U4), but the argument changes. The 40 dB range of section 4 was an assumption and its main cost (U4's noise against a deeply attenuated carrier) disappears when the range is 0 / 3 / 6 dB; the attenuator is a 3-state part at +15 dBm peak rather than a 40 dB step attenuator. If lower powers than 25 % are wanted (cabled tests need -40 dBm and below, ADR 0013 on-air tests -10 dBm) a second, larger range is needed in front of the PA: **open owner question 3** below. Whether the PA stage is switched off between bursts (stand-by, 8.3) is the same open question as section 5 item 2.

### 8.5 What H2 of task 0090 will replace
| plan statement | replaced by |
|---|---|
| U4 linear at peak +16.2 dBm (3 dB rule), P1dB range +19.2 .. +22.7 dBm | H2 item 2: power at J2 against stream level at (3, 4) and the other codes, compression point |
| N = 35 dB met with 47.5 / 40 dB (constant residual) | H2 item 1: the line at J2 at (3, 4), mean of 5-10 sweeps per reading, at least 5 readings |
| ACPR / PA back-off for the ladder (8.2), the -50 dBc of the old bench | H2 item 3: ACPR at +-25 .. +-100 kHz, two levels |
| harmonics and spurs at J2 (8.3), noise floor | H2 item 3: spectrum +-10 MHz, 860 and 1290 MHz |
| the PA stage's P1dB / linearity (the ENI datum) | the data of the chosen PA stage; no measurement possible before a PA is connected (never without the owner's go, CLAUDE.md) |

### 8.5a What H2 measured (task 0090, 2026-12-09; `analysis/results/hat_txcal_0090/report.md`)
| plan statement | H2 result |
|---|---|
| U4 linear at peak +16.2 dBm (3 dB rule), P1dB range +19.2 .. +22.7 dBm | **Linear, 3 dB per 3 dB step, up to the highest level allowed** (CW): (3, 4) -14.3 dBm at -30 dBFS to +12.8 dBm at -3 dBFS and +15.1 dBm at -1.22 dBFS; mixer 5 / 6 / 7 add about 2.2 / 2.1 / 2.1 dB; highest +17.06 dBm at (3, 6) -3 dBFS; **P1dB not reached** (above +17 dBm CW); (3, 7) at -3 dBFS skipped by the J2 limit. The 3 dB rule stays as the planning bound until a higher drive is measured. |
| N = 35 dB met with 47.5 / 40 dB (constant residual) | **Met at (3, 4): 47.7 dB median, 44.8 dB worst, margin +12.7 dB** (product tool 49.0 dB); (3, 2) 43.5, (3, 0) 37.6, (0, 0) 22.2 dB (not met). **New limit:** the line is not constant near full scale: at 0.98 FS envelope it rises to -27 dBc (41.7 dBc at -3 dBFS): **stream peak at most about -3 dBFS** (the 64-QAM build's peak is about -4.7 dBFS: met). |
| ACPR / PA back-off for the ladder (8.2), the -50 dBc of the old bench | +-40 kHz at least 48.4 / 52.5 dBc down, +-50 kHz at least 50.2 / 55.6 dBc down (at -9 / -1.22 dBFS, (3, 4)); **every row at the FSU's floor, so bounds**; +-75 / +-100 kHz not measured (span). The HAT's own ACPR is therefore not the limit; the PA stage's back-off still comes from its own data. |
| harmonics and spurs at J2 (8.3), noise floor | Harmonics 2 / 3 at least 59-70 dBc down (FSU floor); over +-10 MHz one line at +200 kHz, -58 dBc, at -1.22 dBFS, nothing else above the floor. In-channel TX noise about -90 dBm/Hz at J2 independent of the chip gain (H1): at the working point and full stream this is about 52 dB below the signal, so the attenuator behind the chip keeps that ratio at every setting. |

### 8.6 Owner answers (2026-12-11, planning update 79, task 0091 D)
1. **25 W is the MEAN power** (case A of 8.1): peaks 82.8 / 119.7 / 134.3 W for 4 / 16 / 64-QAM (peak-to-mean 5.2 / 6.8 / 7.3 dB). The PA stage is of the **150 W PEP class** (linear to the 64-QAM peak with the margin of 8.1's datum: P1dB about 200 W by the ENI indication, replaced by the chosen stage's data). The ETSI reference then counts PEP 134 W: spurious limit -64.3 dBc (-13 dBm absolute), 8.3.
2. **The PA is off in stand-by** (a switchable PA stage). Consequences: (a) the stand-by limit of 8.3 (-57 dBm at the antenna port) is met only if the switched-off stage isolates the chip's idle LO line (-3.1 dBm at J2 uncorrected, 54 dB above the limit before any PA gain; corrected about -38 .. -48 dBm, 9-19 dB above it; task 0091 L re-reads it through the RX) by that margin plus the PA's gain, **or** the chip's TX bits are off in stand-by as well: **open point for the PA-off design** (recorded here; task 0091 L measures what the TX bits cost the receiver, `analysis/results/lo_into_rx_0091/report.md`). (b) **The PA-on lead time becomes part of the turn-around.** The protocol budget is `TA_S` = 14.2 ms for both turn-arounds of an exchange (7.1 ms per TX start, `tnc/airtime.py`). The PA is switched on at the start of the turn-around, in parallel with the RX -> TX change; only lead time beyond the 7.1 ms of each TX start costs, twice per exchange (data and ACK). Cost of 1 / 5 / 10 ms of extra time per exchange (exchange model, exact burst + 53.2 ms + extra, 28.3 ksym/s): 64-QAM 5/6 7936 B 110.15 -> 109.96 / 109.21 / 108.28 kbit/s (-0.19 / -0.94 / -1.87); 64-QAM 5/6 250 B 18.50 -> 18.33 / 17.69 / 16.94 (-0.17 / -0.81 / -1.56); QPSK 1/2 250 B 11.80 -> 11.73 / 11.46 / 11.14 (-0.07 / -0.34 / -0.66). **Requirement for the PA stage: on and settled (gain and phase stable within the 0.1 dB / 1 degree that the header training tolerates) within 7.1 ms of the switch command;** a slower stage costs the figures above (goodput rule) and needs the owner's choice.
3. **Three settings only: 100 / 50 / 25 % = 25 / 12.5 / 6.25 W mean** (+44.0 / +41.0 / +38.0 dBm). No second attenuator range (8.4's open question closed): the attenuator is a 3-state part at position P1 (after U4, about +15 dBm peak). Cabled tests at -40 dBm and below and the ADR 0013 on-air levels keep using the bench path (not the product chain).

### 8.7 Per-mode power caps (idea to try, desk; like ADR 0028's QPSK cap on the bench amplifier)
With a PA whose usable linear peak is P_lin, the mean at which a mode's peak just reaches P_lin is P_lin / PAPR. Rule: **each mode runs at min(25 W, P_lin / PAPR_mode) mean**, i.e. QPSK and 16-QAM keep 25 W where the stage allows and 64-QAM is lowered so that its peak stays linear.
| P_lin (usable linear peak) | QPSK (5.2 dB) | 16-QAM (6.8 dB) | 64-QAM (7.3 dB) | 64-QAM below 25 W |
|---|---|---|---|---|
| 134 W (the full case A stage) | 25 W | 25 W | 25 W | 0 dB |
| 100 W | 25 W (30.2 W possible) | 20.9 W | 18.6 W | 1.28 dB |
| 80 W | 24.2 W | 16.7 W | 14.9 W | 2.25 dB |
These are before the linearity margin (the ENI datum of 8.1: 1.9 dB below P1dB peak-wise for 0.5 dB SINR loss; the chosen stage's data replaces it).
**Effect on range and on the ladder:** a cap of x dB on 64-QAM moves the SNR at which the rate controller can use 64-QAM up by x dB; QPSK / 16-QAM keep their 25 W, so the range of the link (the base mode) is unchanged. In free space 1.28 dB less power for 64-QAM is 13.7 % less distance at which 64-QAM still works. Goodput (exchange model `analysis/items123_goodput.goodput`, 254 B bursts, static channel): the cap costs only near the 64-QAM threshold: at SNR34 20 dB 18.46 -> 18.10 kbit/s (-0.36), at 22 dB 18.76 -> 18.47 (-0.29), from 24 dB on 0 (64-QAM 5/6 already saturates). **Effect: at most -0.36 kbit/s on a 254 B exchange, only within about 2 dB of the 64-QAM threshold, nothing elsewhere; in exchange the PA stage can be one class smaller (100 W instead of 134 W linear peak, -1.3 dB).** To try on the bench like ADR 0028 when a PA stage is chosen (the rate controller needs a per-mode TX level table; no protocol field changes: the level is the sender's choice).

### 8.8 Former owner questions (answered 2026-12-11, 8.6)
1. **25 W mean or 25 W peak (PEP)?** Case A needs a PA linear to about 134 W peak (a class up in size, supply and heat, 7.3 dB more than B); case B is 25 W PEP = 4.7 W mean at 64-QAM (7.6 W at 4-QAM). The ETSI reference counts PEP; the HAT chain naturally fixes the peak.
2. Is the PA stage to be switched off in stand-by (Table 7)?
3. Are settings below 25 % needed (a second attenuator range) or are 100 / 50 / 25 % the whole range?

Open points of the product calibration (owner's requirement: no antenna signal during calibration): `docs/hardware/product-calibration-open-points.md`.

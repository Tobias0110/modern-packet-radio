<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0089 part C: HAT group 5 (delays) and the TX LO calibration follow-ups without the FSU

Written for: the project owner and the planning chat.

**Run.** Board `hat-4206e123` on the Pi 4 (`raspi`), 2026-12-09 00:35-02:23 CET (the JSON `start` fields are UTC). Cabling as the owner left it: J2 -> 40 dB -> J1, J1 not terminated, fan on, no FSU, no Lime. 430.000 MHz, TX LO offset +20 kHz (546 carrier words = 19 995.1 Hz). Nothing radiated. Data: `analysis/results/hat_txcal_0089/*.json` (C.2-C.5), `analysis/results/hat_bringup_0084/group5/*.json` (C.1), `a2_board_check.md` (the rebuilt I2S tools, before group 5).

Existing: the 0088 report and tools (`txcal.sh`, `txcal_stream.py`, `bench/hat_txcal.py`, `tools/sx1255_txcal.py`), `sx1255-tx-calibration.md`, `semtech-questions.md` section E, `tx-level-plan.md` (B.2), `cpp-spike/src/i2s_duplex.cpp` (linked ALSA start, task 0063-0079), `slotphase-detector-notes.md`, `bench/hat_txcal/hat-4206e123.json` (the stored 0088 FSU correction c0 = (+0.5351, +0.4838) FS).
Reused: `txcal.sh` (its trap, end checks and `_burst` under `hat_pa run --tx`, extended with `--pattern`, `--tones`, `--iq-gain-db`, `--iq-phase-deg`, `--txfe2` and the `delay` step), the 0088 gain model and limits, `i2s_duplex` (a file mode added), the stored correction.
New: `bench/hat_0089.py` (the no-FSU driver), `bench/hat_group5.py` + `tools/raspi-board/hat0088/g5_delay.py` (group 5), `tests/test_hat_0089.py`, `tests/test_hat_group5.py`, the result JSONs, the preset `pi4_hat150`.

**Placement** (identical in every JSON): i2s_play / i2s_duplex (I/O thread) on core 2 SCHED_FIFO 80; i2s_rec on core 3 SCHED_FIFO 80; scripts re-executed by `board_placement.sh` on core 2 FIFO 80 (`_burst`: cores 0-1 SCHED_OTHER as the child of `hat_pa`, the I/O processes pinned explicitly); SPI tool, `hat_pa`, stream generation and analysis on cores 0-1 SCHED_OTHER; kernel arguments read from the board `isolcpus=2-3 irqaffinity=0-1`; neighbours: none (idle board). The delays of C.1 are stream-index differences, not timing numbers.
**Temperature:** 34.1-38.0 degC over 238 bursts of C.2-C.5, 36.5-38.5 degC in group 5, never throttled.
**End state of every step:** `end_ok` true in every file: chip TX bits off, loopback bits off, TXFE1 0x00, TXFE2 0x1F, GPIO22 / GPIO23 low, `hat_pa` row 1, `tx_supply` off.

## Limits computed before the first step
- **J1 at most -30 dBm** = J2 at most +10 dBm with the 40 dB pads (pads below 40 refused). Model of 0088 C.4: full-scale tone -0.34 dBm at the lowest gain, +3 dB per `tx_dac_gain` code, mixer steps 1.2 / 2.4 / 1.9 / 1.9 dB (2.5 dB per code beyond 4), LO leakage -3.1 dBm at every gain, the offset in phase with it, the tones as peak envelope. Highest predicted burst: +7.1 dBm at J2 = **-32.9 dBm at J1**. A full-scale tone at the working point (3, 4) (+16.1 dBm at J2) is refused; the tones ran at -15 dBFS (one) and -20 dBFS each (two). Mixer code 6 refused (-29.8 dBm at J1). Group 5: J1 -40.5 dBm in every TX run.
- RX peak at most -12 dBFS (largest reading 0.20 FS, the cable path at RX 1,11); nothing clipped.
- Jump rule: a reading may rise by its expected change + 2 dB; Pi at 75 degC stops; offset at most 0.9 FS, offset + tone peak at most 0.98 FS.

## Findings first
1. **TXFE2 after a hardware reset reads 0x1F (tank cap 3, res 7), not the datasheet's 0x24** (TXFE1 reads 0x2C, dac 2 / mixer 12, against the table's 0x2E; init overwrites TXFE1). Every 0088 measurement ran at 0x1F; the scripts now restore 0x1F.
2. **The RF loopback does not see J1** (`paths.json`): the loop line does not depend on the LNA code (6,8 vs 3,8: 0.03 dB; 36 dB expected if the J1 path were in). Without the loopback the cable path reads -65.6 dBFS at RX 6,8 (model -67.4).
3. **The 4 dB scatter of the corrected LO line is the chip's, not the FSU's** (C.3).
4. **At least 10 bits reach the DAC**: an offset finer than one 8-bit step is realisable (C.2 Q15); the 0088 hypothesis "the floor is the DAC step" is not supported.
5. **A stream-side image correction works** (44.7 -> 81.6 dB best reading, fit 70 dB) but its null is narrow; the uncorrected image is already 44-47 dB (Q14).
6. **TXFE2 is a gain trim only** (Q16): about +1.2 dB per cap code, about 0.35 dB per res code; no effect on image, flatness or LO-to-tone ratio; nothing beats the reset value.
7. **c(g) holds over the working range** dac 3, mixer 0-4: 31.7-34.5 dB suppression with the scaled correction (C.5).
8. **Group 5: the TX stream -> RX stream delay is 4.59 samples = 0.031 ms** at 150 kS/s (spread 0.44 samples over 100 linked starts); the 7 ms H3-era chip filter delay of the simulations is not there (C.1).

## C.1 HAT group 5: delays (`analysis/results/hat_bringup_0084/group5/`)
Method: `i2s_duplex` file mode (linked ALSA start: play frame k and capture frame k counted from one trigger), a QPSK marker of two degree-9 m-sequences (3 per start) at -12 dBFS, lowest TX gain, TX LO offset +20 kHz; cross-correlation after mixing down by the exact beat, refined on a 1/64-sample grid; median of the 3 markers per start. Detector 1 (N 16384, the leakage line at +-20 kHz) and detector 2 (a +10 kHz tone through TX, the LO line projected out) per start, with the "undecided" rule.

| path | starts | delay, samples median (std; min..max) | ms | gain dB | slot phase | det 1 | det 2 | TNR in 100 Hz, min |
|---|---|---|---|---|---|---|---|---|
| RF loopback (MODE 0x0F) | 100 / 100 | **4.588** (0.443; 3.442..4.933) | **0.0306** | -47.6 | 0 in 100 | in place 100 | in place 100 | 57.0 dB |
| cable J2 -> 40 dB -> J1 (RX 1,10) | 100 / 100 | 4.702 (0.377; 3.700..4.710) | 0.0313 | -14.1 | 0 in 100 | in place 100 | in place 100 | 61.4 dB |
| smoke (RF) | 3 / 3 | 4.498 (0.578) | 0.0300 | -47.9 | 0 in 3 | 3 | 3 | 58.5 dB |

- RF vs cable: -0.11 samples (tolerance 1.8): **the same delay**; the paths differ only in level (33.4 dB). The cable, the on-board leak and the RF loopback all pass the same filters and differ by nanoseconds against 6.67 us per sample.
- Bench plan step 8 passes: TNR >= 12.6 dB required, 57 dB measured; detectors right in 100 of 100.
- **What the number includes:** the chip's interpolator and decimator and whatever the SoC's I2S FIFO / DMA adds on both sides as seen through a linked start. The ALSA pointer estimate of the playback lead is 48 frames (spread 1.1) per start; subtracting the 53-frame FIFO term of task 0079 (Pi master, wire loopback) would give a negative chip delay (-0.32 ms), so the FIFO term as modelled in `CHAIN_S` is not inside this stream-to-stream delay in the same way. The measured quantity is the one the product sees (TX stream index -> RX stream index); the split into TX and RX delay needs an external time reference (**skipped**: the Lime into J1 against the RX stream time, or a scope on the I2S data line and J2).
- **Digital loopback** (`dig_loopback_en`, MODE 0x03): **not run**: with the chip's TX disabled the TX PLL does not lock (`#pll tx 0`) and the burst step refused before the first start (end state verified). It would not split TX from RX either (the digital loop joins the converters' bit streams, inside both filters).
- **Skipped (needs the Lime and the group 3 cabling):** decimator droop and alias rejection with a swept tone (bench plan step 9).

**Profile fields: measured against the H3-era assumption**

| field | assumed | measured | status |
|---|---|---|---|
| chip filter delay (`sim/iqloop` ChipParams.rx_filter_delay_s + tx_filter_delay_s) | 7 ms (H3-era, on the RX side) | **0.031 ms total** TX stream -> RX stream | measured (total); split open |
| I2S period terms of `CHAIN_S` | 2 x 0.667 ms (128 frames at 192 kS/s) | 2 x 0.853 ms at 150 kS/s | exact from the measured device rate |
| I2S FIFO / DMA round trip | 0.276 ms (53 frames, task 0079) | ALSA pointer estimate 48 frames | estimate only, not used |
| adapter delays at 150 kS/s | 0.08 ms (design) | - | inside the C++ chain, not measured here |
| I/O lateness | 0.311 ms p99.99 (task 0079) | - | not measured (a timing run of its own) |
| slave-mode start behaviour | static slot phase (group 3, 1200 starts) | static in 100 linked duplex starts; detectors right 100 / 100 | measured |

New preset **`pi4_hat150`** (`tnc/hwprofile.py`, appended; no default changed): `pi4_batch_neon` with c0 + 0.373 ms (the I2S periods at 150 kS/s). The chip delay is not a profile field; its effect is the loop re-run below.

**Loop table with the measured delay:** `analysis/results/loop_0089_g5/` (`tools/loop_table.py --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0`, filled when the sim-box run ends).

## C.3 The LO line and its scatter without the FSU (`scatter.json`, `drift.json`)
Corrected = the 0088 FSU correction scaled to `tx_dac_gain` 3 by c(g) (8.88 dB): c = (0.1925, 0.1741) FS; RF loopback, RX 6,15, zeros.
- **The 4 dB scatter is in the RX baseband reading too: the chip's own variation, not the FSU's measurement noise.** Corrected line: std 2.0 dB in pattern bursts (corrected and uncorrected states in one capture, n 32), 5.6 dB in constant bursts (interquartile 4.7 dB, five low outliers down to -108 dBFS). Uncorrected line: std 0.04-0.07 dB. The corrected line is about 48 dB above the bin noise: the reading's own noise is negligible.
- **Suppression (corrected below uncorrected), median:** pattern bursts 33.1 dB, the 30-minute drift series 33.8 dB, constant bursts 35.3 dB. (0088 C.5, the loop's view of its own correction: 51-54 dB; the J2 view of the FSU correction: 31-36 dB.)
- **The residual as a vector** (per-capture phasors): mean 0.0202 of the leakage amplitude (-33.9 dB), rms jitter 0.0087 (-41.2 dB) in `scatter`; 0.0192 / 0.0082 in `drift`. The mean is stable over 30 minutes; **about 41 dB median suppression is the ceiling for any constant correction** at this jitter.
- **The 0088 gap explained:** the loop judges the FSU's correction at 33 dB, as J2 does; the 15-23 dB gap of 0088 is the difference between the loop's null and J2's null (2-3 % of the leakage amplitude), not a reading problem. Its cause is not separated (needs the FSU).
- **Drift:** slope -0.035 +- 0.055 dB/min (none), correlation with temperature -0.09; the temperature moved only 34.1-36.5 degC in that run.
- Median of 5 readings: std 0.9 dB (pattern) / 2.2 dB (constant), resampled from the 32 readings.

## C.2 The Semtech questions by measurement (`dacfmt`, `dacstep`, `image`, `tank`, `tank_res`, `paths`)
- **Q15, the DAC word.** Format: two's complement (or sign-magnitude): +d and -d give equal and opposite responses (I ratio 0.12 dB median, Q 1.21 dB, std 1.6 dB: a 3 % response against 0.9 % LO jitter); the 2.5/128 FS floor test gives 0.06 dB where an 8-bit floor would give 3.5 dB; offset binary would show tens of dB and the zero word would not give the -3.1 dBm line. **Bits: smooth, not a staircase**: fit rms 0.21 step (I) / 0.23 (Q), slope 1.002, against 2.14 / 2.18 for a 1/128 FS staircase and 0.54 for a staircase of 2 steps of 1/1024: **at least 10 bits reach the DAC; an offset finer than one 8-bit step is realisable in band.** Null depth in the step scan 48.8 dB below the uncorrected line (single burst). All-zero stream: LO line -62.79 dBFS at dac 3, the same as at the lowest gain (-62.6, 0088).
- **Q14.** A correction register cannot be shown by measurement; the register map has none (0088 `datasheet_registers.md`). **The stream-side I/Q matrix works:** TX image of the +10 kHz tone 44.7 dB -> 81.6 dB at +0.031 dB / +0.40 deg (best single reading; the quadratic fit predicts 70.0 dB). The null is narrow: +-0.075 dB or 0.5 deg puts the image back at 44 dB. With 44-47 dB uncorrected the correction is optional for the product (inference; no EVM measured).
- **Q16, TXFE2 tank.** A gain trim of the whole TX path: LO and tones move together within 0.1 dB. Cap: -2.35 / -1.14 / 0 / +1.16 dB for cap 1 / 2 / 3 / 4, and +2.17 dB at cap 5, where the run stopped (the jump rule expected 0 dB per code; with a gain control the stop was certain, the reading continues the trend). Res (cap 3): -0.28 / -0.75 / -1.02 / -1.45 / -1.73 / -2.14 / -2.41 dB for res 6 .. 0. Image (46.2-47.1 dB at +4 kHz, 42.7-43.6 dB at +14 kHz), flatness over 10 kHz (0.00 dB) and the LO-to-tone ratio do not change. **No setting is better than the reset 0x1F for a 34 kHz channel at 430 MHz.** Not covered: cap 6-7, flatness over 428-432 MHz.
- **Q17** answered in 0088 (the loop needs MODE 0x0F, J2 stays driven); new: the J1 path is not in the loop reading (finding 2).
- **Q18, the datasheet's TXLO figure** (uncorrected LO against a tone at -10 dBFS; LO -3.1 dBm at every gain): (0,0) +7.2 dBc (datasheet typ -8 dBc: 15 dB worse), (3,0) -1.6 dBc, (3,4) **-9.1 dBc (agrees with -8 dBc typ)**; after our calibration -27 / -35 / -43 dBc. The datasheet figure has meaning only with a gain; it fits a high TX gain (inference).
- To Semtech only what measurement cannot settle: `docs/hardware/semtech-questions.md` section E.

## C.4 The absolute target of the product calibration
Target (owner, 2026-12-08): **the residual LO line at the working gain at least N dB below the mean signal power at the stream's peak limit, measured as the median of at least 5 readings; N = 35 dB from B.1** (`analysis/results/lo_effect_0089/summary.md`: the 64-QAM 5/6 penalty 0.1 dB at 35.1 dB; the provisional value confirmed); check in `tools/sx1255_txcal.py --target-readings 5` (`lo_target_check`). Required suppression S = N - M (M = the uncorrected LO below the 64-QAM mean, `tx-level-plan.md`):

| gain (dac, mixer) | S needed (N = 35) | S measured (loop, median) | verdict |
|---|---|---|---|
| (0, 0) | 46.6 dB | 34 dB | not met |
| (3, 0) | 32.7 dB | 33.1 dB | marginal (+0.4 dB) |
| (3, 4), the working point of B.2 | 24.2 dB | 33.9 dB | 9.7 dB spare |

The product tool's accuracy against the FSU (0088): +6.9 dB at the lowest gain (outside the target there anyway), -1.0 dB at gain 3 (inside the 2 dB scatter of the loop). A margin under about 2 dB is not decidable even with 5 readings; use pattern bursts (median-of-5 std 0.9 dB). The 41 dB jitter ceiling is above the 24 dB needed at (3, 4). **The FSU verification of the residual at (3, 4) against N waits for the owner at the hardware (not done).**

## C.5 Mixer codes and c(g) (`mixer.json`)
Tone steps (RX read-back, dac 3) 1.22 / 2.38 / 1.93 / 1.90 dB for mixer 1-4 (0088 at J2: 1.2 / 2.4 / 1.9 / 1.9). The uncorrected LO line is constant (-49.77 .. -49.88 dBFS): the leakage enters after the gain stages, as in 0088. **c(g) with the measured steps: 31.7 / 34.5 / 31.7 / 34.5 / 33.9 dB suppression at mixer 0-4** (median 33.9, single readings; the run's own gain differs from the table by at most 0.017 dB): the scaling holds over the working range.

## Not done (needs the FSU, the Lime or the owner at the hardware)
J2 levels in dBm and the FSU check of the residual at (3, 4) against N; the cause of the 2-3 % loop-versus-J2 null difference; TXFE2 cap 6-7 and flatness over 428-432 MHz; mixer codes above 4; the image correction at other frequencies, gains, temperatures and its repeatability; temperature beyond 38 degC; the TX / RX split of the delay; decimator droop and alias rejection; group 6 (EVM). **No cabling change was needed this round; the cabling stays J2 -> 40 dB -> J1.**

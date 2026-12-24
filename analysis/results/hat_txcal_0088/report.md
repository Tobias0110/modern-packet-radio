<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0088 part C: SX1255 TX LO / DC calibration on the Pi HAT

Written for: the project owner and the planning chat (task 0088 part C).

All numbers below come from the JSON files in this folder (named per table) and from `bench/hat_txcal/hat-4206e123.json`. Times are the UTC times of the files (local time is one hour later). Everything is conducted: J2 -> 20 dB pads -> FSU (input attenuation 20 dB), J1 50 ohm, 430.000 MHz, board `hat-4206e123`, run 2026-12-07 21:49 to 22:53 UTC. Nothing was radiated. Every run ended with the chip's TX bits off, `hat_pa` row 1 (GPIO22 and GPIO23 low) and `end_ok: true` (field `end` in every JSON).

Existing: the group-4 tools and rules of task 0084/0087 (`tools/raspi-board/hat0084/lib.sh`, `tools/hat_pa.py`, `tools/sx1255_ctl.py`), the loopback notes (`docs/hardware/sx1255-loopback-notes.md`), the Lime stored-null method (ADR 0011, `docs/hardware/lime-dc-offset.md`), the FSU notes (`bench/fsu-scpi-notes.md`).
Reused: `hat_pa.py` state machine (the TX bits are set only as a child of `hat_pa.py run --tx`), `lib.sh`, the analysis helpers of group 4b.
New: `tools/raspi-board/hat0088/` (`txcal.sh`, `txcal_stream.py`), `tools/sx1255_txcal.py` (product method), `bench/hat_txcal.py` (FSU method), `tests/test_hat_txcal.py`, `docs/hardware/sx1255-tx-calibration.md`, the results of this folder and the stored `bench/hat_txcal/hat-4206e123.json`. Commits `4c80834`, `a79bd65`, `a131b36`, `71e1f53` (the runs), `371a5d0`/`496f2b9` (tool state at the time of the runs, see the `commit` field of each JSON).

**Placement:** (copied from the `placement` field of every burst in the JSONs) i2s_play (I/O thread) on core 2, SCHED_FIFO 80; i2s_rec on core 3, SCHED_FIFO 80; the scripts re-executed by `board_placement.sh` on core 2; SPI tool, `hat_pa`, stream generation and analysis on cores 0-1 SCHED_OTHER; kernel arguments read from the board `isolcpus=2-3 irqaffinity=0-1`; neighbours: none (idle board). Nothing here is a timing number except the duration of the product method (C.5); the level measurements do not depend on the placement. Board temperature: `temp_end_mc` 36 998 to 38 946 in all runs with the fan on, 46 738 with the fan off (`repeat_warm.json`); never throttled.

## Limits computed before the first step
(From `limits` in the JSONs and `tools/raspi-board/hat0088/README.md`.) Model from group 4b at TXFE1 0x00: full-scale tone -0.34 dBm at J2, LO leakage -2.8 dBm (0.753 FS as an offset). J2 at most +10 dBm; every burst is predicted before it starts (offset adding in phase to the leakage, leakage scaling with gain), above +10 dBm it is not started. Lowest gain, whole search box (0.9 FS per component): +5.8 dBm, allowed. A gain step stops the run when a line rises more than the nominal step + 2 dB. Stream: offset at most 0.9 FS, offset + tone peak at most 0.98 FS. FSU attenuation below 20 dB and pads below 20 dB / 1 W are refused. The run used these limits unchanged; no burst was refused for level reasons except the planned skips (gainsweep: corrected bursts at the two highest steps, predicted 11.6 dBm, "above the limit +10 dBm"; levels: -6 dBFS, offset + tone peak above 0.98 FS).

## C.1 The chip's RF loopback with VBAT3 on (owner's question)
**Answer: yes, the internal RF loopback works with VBAT3 on (GPIO22 high) and the chip's TX enabled. It needs `driver_enable` (MODE 0x0F). With MODE 0x07 (no driver) the RX sees no loop line and J2 drops to the floor.** With the driver on, J2 carries the full TX LO leakage (-3.0 to -3.4 dBm in every burst of `rfloop.json`, 32 bursts): the RF loopback is never a "nothing on air" check. The statement of group 4c "the loopback does not work" holds for VBAT3 off only (the owner's correction is confirmed).

Table 1: RX level of the TX LO leakage line, TX LO offset +20 kHz (line at +20 kHz in the RX baseband), dBFS (`rfloop.json` "table", first row of each cell is MODE 0x0F; the same level at all four `tx_dac_gain` codes 0..3, which differ by at most 0.3 dB, so one column per RX gain):

| RX gain (LNA code, PGA) | LO line, MODE 0x0F | mirror line (-20 kHz) | bin noise | LO line, MODE 0x07 |
|---|---|---|---|---|
| 6, 0 | -77.5 | -129.1 | -142.9 | -150.8 (noise) |
| 6, 8 | -62.6 | -114.5 | -142.9 | -129.8 |
| 6, 15 | -49.6 | -105.7 | -138.6 | -116.7 |
| 1, 15 | -49.6 | not tabulated | -139.2 | -116.7 |

(Rows for tx_dac_gain 0; the other TX gains: LO line -77.4 .. -77.7 at 6,0, -62.7 at 6,8, -49.5 .. -49.6 at 6,15 and 1,15.) The mirror is about 52 dB below the line. The LNA code does not change the level (codes 6 and 1 give -49.6 dBFS at PGA 15): the loop enters after the LNA. The PGA gives 14.9 and 13.0 dB for 0 -> 8 -> 15, 27.9 dB in all. No burst clipped (`rx_peak_fs` at most 0.0059 FS).

Table 2: the -12 dBFS stream tone (at +10 kHz from the LO line) in the RX, MODE 0x0F, offset 20 kHz, dBFS, and at J2 (dBm; the FSU reading in the same burst):

| tx_dac_gain | tone at J2 (dBm) | RX 6,0 | RX 6,8 | RX 6,15 |
|---|---|---|---|---|
| 0 | -12.6 | -89.1 | -74.2 | -61.1 |
| 1 | -9.7 | -86.2 | -71.3 | -58.2 |
| 2 | -6.7 | -83.1 | -68.2 | -55.1 |
| 3 | -3.7 | -80.2 | -65.3 | -52.2 |

The tone rises 3 dB per `tx_dac_gain` code at J2 and in the RX; the LO line does not move (it enters after the gain stages, see C.4). The tone is 11.6 dB below the LO line in the RX at tx_dac_gain 0, against 9.5 dB at J2 (-12.6 against -3.1 dBm): the RX view is 2.1 dB lower than J2 (the parent's reading "11.6 dB as at J2" does not hold exactly; the cause, e.g. the RX filter at +10 kHz, is not resolved). Dynamic range of the loop: line to bin noise 65 dB at PGA 0 and 89 dB at PGA 15 (-49.6 against -138.6).

Table 3: offset 0 (no TX LO offset), dBFS in the RX, tx_dac_gain 0: MODE 0x0F -68.8 / -61.9 / -51.4 (RX 6,0 / 6,8 / 6,15); MODE 0x07 -71.9 / -65.4 / -55.3. The MODE 0x07 values are the RX's own DC (`rxfloor.json`: DC -72.1 dBFS at 6,0 and -54.9 at 1,15). With the driver on, the loop line sits on that DC and adds only 3 dB at PGA 0: **offset 0 is not usable**; the 20 kHz offset is needed. The loop level is independent of the RX LNA code and of the TX gain, so the RX gain 6,8 (line -62.6 dBFS, 80 dB above the bin noise, no clipping) is a good default for the calibration.

MODE 0x07 at offset 20 kHz: J2 reads -72.3 .. -75.3 dBm (the floor of the FSU trace, about -73 dBm), and the RX line is at the noise at PGA 0 and 8; at PGA 15 a line at -116.7 dBFS is visible, 22 dB above the bin noise and 67 dB below the MODE 0x0F line. This is the direct TX-to-RX coupling inside the chip or on the board with the driver off. Disagreement with the parent summary ("nothing (noise)"): true at PGA 0 and 8, a weak line at PGA 15.

**What the always-on state costs** (`rxfloor.json`; `rfloop.json`; `repeat*.json`):
* RX noise floor with VBAT3 on and the chip's TX bits 0, against VBAT3 off, same session: RX 1,15 floor -134.34 against -134.33 dBFS/Hz, DC -54.86 against -54.88 dBFS; RX 6,0 floor -141.43 against -141.42, DC -72.03 against -72.09. No change beyond 0.06 dB.
* Leakage with the TX enabled and idle (zeros): -3.1 dBm at J2 (uncorrected readings -2.9 .. -3.4 dBm in `repeat.json`, `repeat_warm.json`, `search_d0m0_430.json`); with the TX bits 0 and VBAT3 on J2 stays at the floor (group 4a, unchanged).
* Temperature: no rise attributable to the always-on state (37.0 .. 38.9 degC with the fan on during all runs); not measured over hours (the 1 h run is group 2).
* `tools/hat_pa.py` is unchanged; the owner decides the always-on wiring.

## C.2 The chip's calibration registers
None (`datasheet_registers.md`, register map 0x00-0x13, p. 36): no TX DC offset, LO leakage, I/Q gain or phase correction register, and no RX one. The datasheet (p. 22) leaves it to the host through the RF loopback. The correction is a constant (I, Q) added to the TX stream. The DAC has 8 bits (p. 17), one LSB 1/128 FS = 0.0078 FS; the datasheet gives no LSB in volts and no word format (Semtech questions 14 and 15 in `docs/hardware/semtech-questions.md`). The correction reaches the leakage: |c| = 0.721 FS at the lowest gain (below the 0.9 FS box).

## C.3 The calibration with the FSU (reference method)
Method: `bench/hat_txcal.py search`: quadratic passes on I and Q (readings at c - a, c, c + a, vertex as a fourth point), then coordinate refinement; one reading = one board burst plus one FSU sweep (algorithm in `docs/hardware/sx1255-tx-calibration.md` section 4).

Table 4 (`search_d0m0_430.json`, TXFE1 0x00; `search_d3.json`, TXFE1 0x30):

| | lowest gain (dac 0, mixer 0) | tx_dac_gain 3 |
|---|---|---|
| correction (I, Q), FS | (+0.5351, +0.4838), |c| 0.721 | (+0.1894, +0.1743), |c| 0.257 |
| uncorrected LO at J2 | -3.06 dBm | -3.13 dBm |
| best single reading | -44.3 dBm | -48.0 dBm |
| median / mean (power) of the readings at the final correction or next to it | -37.5 / -35.4 dBm (last 15 readings) | -39.8 / -37.6 dBm (16 readings at the same correction) |
| reading with a -20 dBFS tone after the search | -37.9 dBm | -35.4 dBm |
| full scale at that gain (model) | -0.34 dBm | +8.66 dBm |
| best reading to full scale (file) | -44.0 dBc | -56.6 dBc |
| median reading to full scale (computed here) | -37.2 dBc | -48.5 dBc |
| readings, time | 32, 500.0 s (15.6 s per reading) | 32, 499.8 s |
| `converged`, stop reason | false, `max_readings` | false, `max_readings` |
| image (I/Q imbalance), with tone | -57.2 dBm, 36.6 dB below the -20.6 dBm tone | -58.7 dBm, 47.0 dB below the -11.7 dBm tone |

(The JSON lists 30 readings per search and gives `n_readings` 32; the other two are the tone reading and one more, not listed.) The line falls from -3.2 dBm (reading 0) to -27.6 dBm at reading 6 and -41.1 dBm at reading 17; after that the search moves in steps of 0.001 FS and below, much finer than one 8-bit LSB (0.0078 FS), and the readings scatter between -29.8 and -44.3 dBm at essentially the same correction (lowest gain, readings 15-29) and between -48.0 and -32.5 dBm at the identical correction (dac 3, 16 readings: standard deviation 4.4 dB). **The best-reading figures (-44.3, -48.0 dBm) are the minimum of a scattering reading and are not the residual to quote.** The realistic residual is about -35 .. -40 dBm at J2 (suppression 32 .. 37 dB) at the lowest gain and about -38 .. -40 dBm at dac 3 (about -45 .. -48 dBc to full scale). The uncorrected line is stable to 0.5 dB (-2.9 .. -3.4 dBm), so the scatter belongs to the small residual vector: a residual of -37 dBm is 2 % of the leakage amplitude, and a change of 1-3 % of the amplitude between bursts gives the observed spread. One 8-bit LSB (0.0078 FS) is 1.1 % of 0.721 FS, which is the same size; this is consistent with a floor set by the DAC step, but it was not tested (no run with a deliberately coarse correction).

Repeatability (`repeat.json`, `repeat_warm.json`, stored correction of Table 4, lowest gain, no new search):

| condition | uncorrected | corrected | suppression | Pi temperature at end |
|---|---|---|---|---|
| second power-up (owner power-cycled Pi and HAT) | -2.92 dBm | -35.8 dBm | 32.9 dB | 37.5 degC |
| fan off, 45-48 degC | -3.39 dBm | -37.9 dBm | 34.6 dB | 46.7 degC |

Against the search's -37.9 dBm (tone reading) and median -37.5 dBm: the stored correction holds after a power-cycle and at 46 degC within the scatter (no change visible; the difference between conditions, 2 dB, is smaller than the scatter of one condition).

Stored: `bench/hat_txcal/hat-4206e123.json` (entries `fsu` at dac 0 and dac 3, `loopback` entries from C.5; not in the ID EEPROM).

## C.4 Dependency on gain, frequency and stream level
**Gain** (`gainsweep.json`, correction of the lowest gain applied at higher gains; level dBm at J2, tone at -20 dBFS):

| TX gain (dac, mixer), nominal dB | LO uncorrected | LO with the lowest-gain correction | tone |
|---|---|---|---|
| 0, 0 (0 dB) | -3.09 | -43.2 | -20.5 |
| 1, 0 (+3) | -3.13 | -11.1 | -17.7 |
| 2, 0 (+6) | -3.12 | -3.3 | -14.6 |
| 3, 0 (+9) | -3.14 | +1.8 | -11.7 |
| 3, 1 (+11) | -3.24 | +3.7 | -10.5 |
| 3, 2 .. 3, 4 (+13 .. +17) | -3.06 / -3.15 / -3.05 | skipped (predicted above +10 dBm) | -8.1 / -6.2 / -4.2 |

The leakage stays at -3.1 dBm (spread 0.2 dB) at all 8 steps while the tone rises (3.0 dB per dac code; the mixer codes give 1.2, 2.4, 1.9, 1.9 dB in this file, not a constant 2). The leakage enters after the gain stages, so the offset that cancels it is smaller at a higher gain: **the correction scales as c(g) = c0 x 10^(-(g - g0)/20)**, g the TX gain in dB at the DAC-to-RF path. The tone steps of the same sweep give g: 8.88 dB at dac 3. Checks: |c| at dac 3 from the search divided by |c| at the lowest gain = 0.357, the scaling law with 8.95 dB gives 0.357 (`search_d3.json` against `search_d0m0_430.json`); the scaled correction, unsearched, gave -41.5 dBm at dac 3 (`leak_d3_scaled.json`, c = (0.190, 0.172), tone -11.7 dBm). **One stored correction per board plus the gain formula is enough; no table.** Tested with corrected readings: dac 0 and dac 3 (mixer 0) only; the mixer codes were not verified with a corrected reading (the steps above +10 dBm were skipped). For the mixer codes use the measured step, not the nominal 2 dB (1.2 .. 2.4 dB measured).

**Headroom (computed here from the model, c as in Table 4):** the stream's peak per component is limited to 0.98 - max(|c_I|, |c_Q|) FS: 0.445 FS at the lowest gain (6.9 dB below 0.98 FS, peak at J2 about -7.4 dBm), 0.79 FS at dac 3 (1.9 dB below, peak about +6.6 dBm). At equal output level the calibration costs the lowest gain 5 dB more peak range than dac 3: 64-QAM at a peak-to-mean of 7.3 dB at the lowest gain has a mean of about -14.7 dBm at most, with the LO line (corrected, about -38 dBm) 23 dB below it. Goodput effect: none measured; the signal level at the lowest gain is lower by the offset's share of the range, not by a rate.

**Frequency** (`freqs.json`, 430 MHz correction, stream zeros, lowest gain):

| frequency | uncorrected | corrected |
|---|---|---|
| 428.5 MHz | -3.24 dBm | -34.6 dBm |
| 430.0 MHz | -3.11 dBm | -32.3 dBm |
| 431.5 MHz | -2.83 dBm | -39.0 dBm |

All three lie in the scatter of the 430 MHz search (-30 .. -44); no frequency table is needed across the 428-432 MHz passband (three points only).

**Stream level** (`levels.json`, correction fixed, tone -30 .. -9 dBFS): residual LO -39.7, -44.5, -40.1, -40.6, -32.5, -34.3, -40.8, -37.2 dBm at -30, -27, -24, -21, -18, -15, -12, -9 dBFS; zeros -31.0 dBm. The file's fit gives a slope of 0.24 dB per dB and a spread of 12.0 dB, that is 5 dB over the 21 dB of range, smaller than the spread of one setting. The correction does not move with the signal level within the measurement scatter. -6 dBFS was skipped (offset + peak above 0.98 FS).

## C.5 The product tool in the chip's loopback against the FSU
Tool: `tools/sx1255_txcal.py` (closed form from three states in one capture, RX gain 6,8, TX LO offset 19 995 Hz, MODE 0x0F; the FSU watched J2, 21 sweeps, J2 at most -3.14 dBm).

| | lowest gain | tx_dac_gain 3 |
|---|---|---|
| correction of the tool (I, Q), FS | (0.5444, 0.4917) | (0.1921, 0.1803) |
| correction of the FSU search | (0.5351, 0.4838) | (0.1894, 0.1743) |
| distance | 0.0121 FS (1.6 LSB of 1/128) | 0.0066 FS (0.8 LSB) |
| residual at J2, tool / FSU, same session | -33.7 / -40.5 dBm | -39.4 / -38.4 dBm |
| difference tool - FSU | +6.9 dB | -1.0 dB |
| tolerance 6 dB | outside | within |
| captures, time | 4, 8.64 s | 4, 8.62 s |
| converged | no (3 iterations used, last step 0.0117 / 0.0062 FS) | yes |
| loop's own view of the suppression | 54.0 dB (-62.7 to -116.7 dBFS at the RX) | 50.6 dB |
| suppression seen at J2 | 30.6 dB | 36.1 dB |

(`product.json`, `product_d3.json`, `compare`.) Two points: the difference of 6.9 dB at the lowest gain is outside the proposed tolerance but inside the reading scatter of the FSU method (the FSU reference of this comparison, -40.5 dBm, is itself one scattering reading; its search median was -37.5), and a 6 dB tolerance cannot be decided on single readings. The loop sees a residual 54 / 51 dB below its uncorrected line while J2 shows 31 / 36 dB: the loop's residual is 15-23 dB lower than what J2 shows. Either J2 is limited by something the loop does not see (a direct TX-LO coupling into the RX, the DAC step of 1/128 FS, the drift between bursts), or the loop's reading is low by its own noise; this is not separated. The method takes 8.6 s in these runs (a Python process per capture; the Modem layer can do it in under a second, `docs/hardware/sx1255-tx-calibration.md` section 3). The method does not need the FSU, J2 is driven during the loop and has to sit on its pads or a load.

## C.6 Scripts and tests
`tools/raspi-board/hat0088/`, `bench/hat_txcal.py`, `tools/sx1255_txcal.py`, `tests/test_hat_txcal.py` (simulated chip and FSU; the full pytest was not run for this report). Results: this folder.

## C.7 What remains
* Group 6 (EVM) needs the correction applied in the stream: the `Modem` layer (a constant added before the I2S words, scaled with the gain). Not done.
* Group 5 (delays): the calibration changes nothing.
* On air: this report measures at J2 only. At the lowest gain the uncorrected carrier at J2 is -3.1 dBm, against a full-scale tone of -0.34 dBm; corrected it is about -35 .. -40 dBm (-37 .. -40 dBc at the lowest gain, about -45 .. -48 dBc at dac 3, from the medians; the best readings are 7-10 dB better). The level at the antenna depends on the PA chain, which was not measured here, and the X1 question is separate. The figure to judge the on-air step is the median residual of about -45 .. -48 dBc at dac 3, not the best reading of -56.6 dBc.

## Answers to the task's owner questions
1. Cabling used for C.1 and C.3: J2 -> attenuators of 20 dB, rated at least 1 W (`pads_db` 20, `pads_watt` 1) -> FSU RF input, FSU input attenuation 20 dB; J1 terminated 50 ohm; JP1 open; the level offset of the FSU set to the pads so every reading is the level at J2.
2. The chip has no correction register, so a digital constant in the TX stream is the only possible correction. Recommendation: yes, accept it as the product's correction (the Lime's way, ADR 0011): a per-board stored value (one (I, Q) at a reference gain and frequency, not in the ID EEPROM), scaled with c(g) = c0 x 10^(-(g - g0)/20) and applied by the `Modem` layer to every TX sample including idle.

## Open points
* Semtech questions 14-18 (`docs/hardware/semtech-questions.md`): correction registers (14), DAC word format and LSB (15), mixer tank registers (16), RF loopback enables (17: measured here, MODE 0x0F needed, J2 driven), `TXLO` condition and leakage after calibration (18). Question 17 can be marked answered by this measurement; 14, 15, 16, 18 stay open.
* The tolerance of C.5 (6 dB proposed): the owner decides; given the scatter of the FSU readings an absolute target (e.g. residual at J2 below -35 dBm at the lowest gain, median of at least 5 readings) is easier to test than a difference.
* The scatter of the FSU readings (standard deviation 3.9 .. 4.4 dB at the same correction): reduce by averaging the linear power of 5 to 10 sweeps per correction, and by a longer burst per reading; not done. The search would then use fewer, better readings; today it ends at `max_readings` (32) without converging.
* Whether the floor is the 8-bit DAC step (hypothesis in C.3, not tested), and the 15-23 dB gap between the loop's and J2's residual in C.5.
* Headroom cost at the lowest gain: 6.9 dB of peak range per component (C.4); a higher TX gain with a lower stream level costs less (1.9 dB at dac 3). The owner decides the operating point.
* The mixer codes are not verified with corrected readings; the mixer steps are not 2.00 dB.

**Cabling now:** J2 -> 20 dB -> FSU, J1 50 ohm; may return to J2 -> 40 dB -> J1.

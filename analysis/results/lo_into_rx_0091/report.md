<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0091 L: does the chip's TX leak into its own receiver?

## For the owner
**Number: +16 dB.** With the chip's TX enabled and idle (driver on, MODE 0x0F, VBAT3 on), the receiver needs about 16 dB more signal. This was measured through the board path alone: J2 into 50 ohm, the HAT's RX at (1,15). The correction does not change it: uncorrected +15.9 dB, corrected +16.1 dB (QPSK 1/2, 50 % PER points). **With the TX driver off (MODE 0x07, TX PLL and mixer still enabled) the change is 0 dB** (+0.1 dB measured).

**Verdict: (b), a loss.** The TX bits may stay on during receive only with the driver off. Recommended: the product keeps `tx_enable` on, turns the driver on at a TX start and off after it.
- Measured cost: at most 0.2 ms settling plus one SPI write per TX start, against the 7.1 ms turn-around budget per TX start.
- **Goodput effect: 0 kbit/s.**
- VBAT3 alone (the PA supply on, TX bits off) changes nothing (+0.0 dB).

The cause is not the LO line. It is the noise of the TX driver, which raises the whole receive channel by +16 dB (board path) or +35 dB (with the 40 dB loop cable). The corrected and uncorrected states give the same rise.

**A second, larger finding: neither receiver removes DC.**
- The HAT's own RX DC (-54.6 dBFS at RX (1,15), with the TX off) is enough to stop the detection of weak bursts when the RX LO sits on the carrier. The raw captures gave **0 decodes**; the same captures with the mean removed gave 33.
- The measurement above used a 10-sample moving-average DC block on the captures. The product receiver needs one of these, or RX LO offset tuning; the C++ code was not changed.
- Simulation (section 3): a DC line costs 1 dB at -10 dBc (QPSK 1/2) and at -25 dBc (64-QAM 5/6).
- **Your decision (question 3 of the main report):** DC removal in the receiver (recommended), or offset tuning.

**The extra cabling step (question 1) was done** as the "board" session: J2 into 50 ohm directly, J1 from the Lime through 40 dB, cabled by the owner on 2026-12-11. Afterwards the owner re-cabled the loop (J2 -> 40 dB -> J1) for U.

## Limits (written before the first run)
- J1 at most -30 dBm.
- J2 at most +10 dBm with the 40 dB pads (group 4). `txcal.sh` checks every predicted J2 level before the TX bits are set.
- The chip's TX only inside `hat_pa run --tx`. Every board step ends with MODE 0x01 (TX bits off) and GPIO22 / GPIO23 low. The ID EEPROM is untouched.
- 430.000 MHz, 150 kS/s, conducted only. The Lime is muted except during its bursts.
- The Lime level at J1 is at most -79.7 dBm (64-QAM sweep, top level).

Placement: i2s_rec / i2s_duplex on core 2 or 3 at SCHED_FIFO 80; SPI and `hat_pa` on cores 0-1; isolcpus=2-3 irqaffinity=0-1 read from the board; no other load. **This is a measurement of the radio, not of the CPU**, so the receiver threads did not run alongside.

Existing: `bench/hat_0089.py` (the path model), `bench/hat_0090.py` (BoardRunner, ladder files), `tools/raspi-board/hat0088/txcal.sh` (`rxfloor`, `play --starts`), `analysis/lo_effect_0089.py` (LO effect at the transmitter), `analysis/results/hat_txcal_0090/` (the correction).
Reused: those, unchanged except for the new options (`rxfloor --save`, `play --driver-toggle`, `--xrun-continue`).
New:
- `bench/hat_0091_lo.py`: the states;
- `bench/hat_0091_weak.py`: the weak-signal sweep;
- `bench/hat_0091_drv.py`: driver settling;
- `analysis/rx_dc_line_0091.py`: the DC-line simulation;
- the tests `tests/test_hat_0091_{lo,weak}.py` and `tests/test_rx_dc_line_0091.py`.

Redundancy check: no protocol change.

## 1. The RX stream per state (L.1, L.2: floor, DC line)
At least 60 s per state: 6 captures of 10 s in the loop session, 3 in the board session. The tables give these columns:
- **floor**: the median of the Welch PSD at ±1..17 kHz;
- **rise**: the floor change against state A;
- **flat**: the in-band spread of the PSD;
- **J1**: the DC line referred to J1 through the path model of `hat_0089`.

The floor convention here reads 6.7 dB above that of the group 3 / 0088 reports (-134.3 dBFS/Hz). The rises are not affected. The chip has no AGC; the RX gain is fixed per state.

**Board path alone** (J2 -> 50 ohm, J1 -> 40 dB -> the muted Lime), RX (1,15), offset 0:
| state | what | DC (dBFS) | DC at J1 (dBm) | floor (dBFS/Hz) | rise (dB) |
|---|---|---|---|---|---|
| A | TX bits 0, VBAT3 off | -54.6 | -92.0 | -127.6 | 0 |
| A2 | TX bits 0, VBAT3 on | -54.5 | -91.9 | -127.6 | +0.0 |
| B | (3,4) enabled-idle, uncorrected | -25.5 | -62.9 | -111.4 | **+16.2** |
| C | (3,4) enabled-idle, corrected (the product's idle) | -50.7 (-52.7..-49.3) | -88.1 | -111.9 | **+15.7** |
| Bt | (3,4) tx_enable, driver off, uncorrected | -55.1 | -92.5 | -127.3 | +0.3 |
| Ct | (3,4) tx_enable, driver off, corrected | -54.8 | -92.2 | -127.2 | +0.4 |
| D7 | (3,7) enabled-idle, corrected (the highest allowed gain) | -44.8 | -82.2 | -111.1 | +16.5 |
| A_2 | A again at the end | -54.5 | -91.9 | -127.5 | +0.1 |

**Loop cabling** (J2 -> 40 dB -> J1, the cable path plus the board path), RX (1,15):
| state | what | DC (dBFS) | floor (dBFS/Hz) | rise (dB), offset 0 | rise (dB), RX offset +20 kHz |
|---|---|---|---|---|---|
| A / A2 | TX off / VBAT3 on | -54.5 / -54.5 | -127.6 | 0 / +0.0 | 0 |
| B | enabled-idle, uncorrected | -5.9 | -92.3 | +35.2 | +32.5 |
| C | enabled-idle, corrected | -44.8 (-55.1..-36.8 second by second) | -92.4 | +35.2 | +32.5 |
| Bt / Ct | driver off | -55.4 / -54.0 | -127.2 / -127.3 | +0.4 / +0.3 | - |
| D0 / D2 / D7 | (3,0) / (3,2) / (3,7) corrected | -41.4 / -36.8 / -28.8 | -92.3 / -92.4 / -92.4 | +35.2 each | D7 +32.5 |
| D7u | (3,7) uncorrected, RX (2,15) | -12.3 | -98.7 | +34.9 | - |
| E | (3,4) corrected, 64-QAM 5/6 bursts playing, RX (1,5) | -58.8 | -76.9 (the bursts) | - | - |

The E row's line and spectrum are in `lo_states_loop.json` (`psd_1khz_dbfs_hz`). With the bursts on, the DC reading is -58.8 dBFS at the lower RX gain (1,5); the bursts dominate the spectrum, so this row gives no floor rise.

Readings:
1. **The rise is the same at every TX gain** ((3,0) to (3,7)) and with or without the correction. It is the TX driver's output noise, not the LO line. With the RX tuned 20 kHz away it is 2.7 dB lower, so the noise peaks around the TX carrier.
2. **The board's own isolation** is about 60 dB: the uncorrected line is -25.5 dBFS through the board against -5.9 dBFS through the 40 dB cable. Group 4c read 60.7 dB.
3. **The DC line** at the product's idle (C) is -50.7 dBFS on the board path. That is 4 dB above the chip's own RX DC (-54.6 dBFS). It wanders by ±2 dB second by second (±10 dB through the loop cable), because the correction leaves the line close to its noise.

## 2. The sensitivity effect (L.2: weak-signal sweep and ACK reception)
Lime v1 bursts at J1 (board-path cabling), 1 dB steps, about 215 bursts per point. Both receivers decode: C++ (`modem_server`) and Python (`rx_v1`). A **10-sample moving-average DC block** is applied to the captures before decoding (section 3; raw: 0 decodes). The files are `weak_summary_LAq+HBq_dcma10.*` and `weak_summary_LA64+HB64_dcma10.*`; `weak_summary_LAq+HBq.*` is the raw run.

| mode | state | 50 % PER (abs dBFS) | at J1 (dBm) | change against A (dB) |
|---|---|---|---|---|
| QPSK 1/2 | A (TX off) | -25.05 | -114.7 | - |
| QPSK 1/2 | Bt (driver off) | -24.92 | -114.6 | **+0.1** |
| QPSK 1/2 | B (enabled-idle, uncorrected) | -9.16 | -98.8 | **+15.9** |
| QPSK 1/2 | C (enabled-idle, corrected) | -9.00 | -98.7 | **+16.1** |
| ACK (receiving an ACK while the TX is enabled-idle) | B / C against A | about +14 at PER 80 % | | Bt = A |
| 64-QAM 5/6 | all states | PER 100 % at every level (top -79.7 dBm at J1) | | bound only |

Notes:
- The 10 % points lie just above the swept range: state A had PER 15 % at its top level, and the B / C sweeps ended at 18-19 %. The 50 % points are the measure; the curves have the same shape in every state.
- The 64-QAM sweep was too low. The Lime gain step was not 1 dB per unit: +20 units gave about +10.6 dB at the RX. It is not repeated because the cabling has changed. The floor rise of section 1 applies to every mode in the same way.

## 3. The receiver and a DC line (L.3)
Neither receiver removes DC:
- `cpp/src/rx`, `cpp/tools/rx_chain.h` and `analysis/rx_v1.py` have unit DC gain;
- the blanker's detector looks at a side band;
- `rx_v1`'s `OFFSET_LS` / `OFFSET_POST` is off (ADR 0021) and not ported.

Simulation (`rx_dc_line/summary.md`): AWGN, 250 B, 200 bursts per point, the C++ receiver, a line of random phase at the receiver's DC, both stations' CFO drawn (±2.5 kHz). Penalty at 10 % PER, in dB:
| line (dBc) | QPSK 1/2 | 64-QAM 5/6 |
|---|---|---|
| -35 | <0.05 | 0.10 |
| -25 | 0.10 | 0.95 |
| -20 | 0.10 | 3.65 |
| -15 | 0.30 | no 10 % point |
| -10 | 0.85 | no 10 % point |
| 0 | PER floor 40 % | no 10 % point |

The required suppression of the HAT's own RX DC against a signal at the threshold is about 51 dB (QPSK) and 41 dB (64-QAM). On the bench, the raw captures at RX LO = carrier gave **0 detections** at every weak level. With the mean or a 10-sample moving average removed, the same captures decode (33 PAYLOAD_DECODED in the first check).

Not measured: the SX1255's own RX DC behaviour beyond its level and stability (-54.6 dBFS ±0.2 dB at (1,15), stable over 60 s in every TX-off state).

## 4. Decision input (L.4)
**No sensitivity target in dBm exists in the repo.** ADR 0005 gives Es/N0 targets, and `docs/test-plan.md` has none in dBm. So the comparison is relative: the enabled-idle driver costs 16 dB of link margin, which is more than any mode step of the ladder.

Remedies and costs:
| remedy | effect | cost |
|---|---|---|
| **TX driver off during RX** (MODE 0x07 ↔ 0x0F at the TX start / end; tx_enable and the TX PLL stay on) | +0.1 dB, i.e. none | **settled within 0.2 ms** (10-90 % rise ≤ 0.2 ms; to 0.1 dB / 1° ≤ 0.2 ms; off to -40 dB ≤ 0.2 ms; -72 dB with the driver off; ripple after 10 ms 0.05 dB / 0.33°; `driver_settle.json`, 20 starts) plus one SPI write; inside the 7.1 ms per TX start: **0 kbit/s** |
| TX bits off during RX (MODE 0x03) | as above | the TX PLL relocks at every start, not measured; not needed |
| VBAT3 (the PA supply) on during RX | +0.0 dB | none; allowed |
| a constant TX offset trimmed to null the line at the RX | does nothing against the noise rise | not pursued |
| a TX-side attenuator before J2 | the board path (60 dB) stays | does not help the board path |
| **DC removal in the receiver** (or RX LO offset tuning, as with the Lime) | needed in any TX state; without it a weak burst is not detected at all | a DC block in the chain at 226.4 kS/s (cost not measured yet; a one-pole high-pass or block-mean subtraction is a few operations per sample); **owner's decision** |

Open, for later tasks:
- whether the driver noise falls when the PA stage is fitted and the TX runs at the product level (the rise was the same at every chip gain, so probably not);
- the DC block in C++ (owner's go).

## Files
- `lo_plan_{loop,board}.json`, `lo_run_{loop,board}.json`, `lo_states_{loop,board}.json`: the states (`python3 -m bench.hat_0091_lo analyse`).
- `weak_plan*.json`, `weak_run_*.json`, `weak_summary_*`: the sweep. The raw captures stay in `bench/hat_0091_caps/` (gitignored).
- `driver_settle_run.json`, `driver_settle.json`: driver settling.
- `rx_dc_line/`: the simulation.
- Capture overruns of `i2s_rec` (rc 3, core 3 FIFO 80): 7 in about 130 captures of 10 s with the TX off. Each was retried once and counted. The U run handles the I/O behaviour.

## Addendum (task 0092 H.1, 2026-12-13)
Section 2 was measured with the Lime's LO line uncorrected at 430 MHz (-12.6 dBc, at -760 Hz in the HAT channel) and with a **10 ms** (1500-sample) moving average, not a 10-sample one. The Lime line was the cause of the 64-QAM failure at every level and of about 3.5 dB on the QPSK 50 % points (-114.7 dBm here). With the Lime nulled at 430 MHz and the receivers' own DC removal (task 0092 A), the 10 % PER points at J1 are **QPSK 1/2 -116.2 dBm, 64-QAM 5/6 -100.2 dBm**, an end-to-end NF of 9.9-10.1 dB; driver off +0.1 .. +0.3 dB, driver on (B / C) more than +20 dB (QPSK) and +34 dB (64-QAM). The level axis of `bench/hat_0091_weak.py` assumes 1 dB per Lime gain unit; the H.1 numbers are referred to the RX instead (`analysis/results/update80_0092/h1_weak.md`).

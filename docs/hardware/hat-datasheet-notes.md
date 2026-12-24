<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# HAT "little PA" V1.3: datasheet notes (task 0084 item 0, 2026-12-05)

Written for: the owner (decisions in sections 4 and 5) and the planning chat.
Existing: `hat-with-pa-review.md` (board, ports, RX input range of the SX1255, section 7), `sxxcvr-notes.md`. New: the values of U4, X1 and FL1, the PA control as delivered, the attenuation plan.
Sources (all in the owner's `docs/manuals/`, not tracked): `TQP3M9036 Data Sheet.pdf` (Qorvo, 2018-11-27), `TA0655A _Rev.1.0_.pdf` (Tai-Saw, 2007), `LFCN-490+.pdf` (Mini-Circuits, rev. N), `SX1255_DS_Rev3.0.pdf`, `HAT with PA.pdf` (schematic V1.3; read from a 300 dpi render, not a netlist). Page numbers are the PDF pages.

## 1. X1 TA0655A (RX filter, J1 -> SX1255 RFI)
* A **430 MHz SAW band-pass**: passband 428.0-432.0 MHz, insertion loss 2.0 typ / 3.6 max dB there, ripple 0.5 typ; attenuation 40 min / 51 typ dB at 455-600 MHz and 10-415 MHz; group delay 130 ns at fc; 50 ohm in and out; **maximum input power +10 dBm**; DC 3 V max (p. 2).
* **437.700 MHz is 5.7 MHz above the passband edge, in the transition band, which the specification does not cover.** Read from the sample plot (p. 3, 10 dB/div, span 100 MHz): about **-28 dB** at 437.7 MHz (uncertainty about +-3 dB in the reading; one sample, temperature coefficient -36 ppm/K), against -1.6 dB at 430 MHz; the -10 dB point is at about 434.9 MHz (lower plot, span 16 MHz).
* **Effect:** a passive loss before the LNA adds to the noise figure dB for dB: about 4.5 + 1.6 = 6 dB in the passband (SX1255 NF typ 4.5 dB at maximum LNA gain, `hat-with-pa-review.md` section 7) against about 4.5 + 28 = 32 dB at 437.7 MHz: **about 26 dB of sensitivity lost** at the test frequency. Group 3 measures it (task 0084); what it costs the ladder in kbit/s goes into the report once measured.
* **Decided (owner, 2026-12-05):** cabled tests at 430.000 MHz (inside the passband); 437.700 MHz only on air, so X1 at 437.700 MHz still matters for the on-air tests and group 3 measures it. Options that were offered: a test frequency inside 428-432 MHz (the filter as designed; the band plan is the owner's call), or bypass / replace X1 for 437.7 MHz (a hardware change; it removes the 40-50 dB protection against strong out-of-band signals, which only matters with an antenna).

## 2. U4 TQP3M9036 (TX amplifier, SX1255 RFO_P -> J2)
* A 50-2000 MHz **low-noise amplifier used as a TX driver**, internally matched 50 ohm, unconditionally stable (p. 1).
* **Gain at 437.7 MHz about 24.4 dB** (S21 at 5 V: 24.8 dB at 400 MHz, 22.5 at 600 MHz, linear interpolation; p. 3). Output P1dB: +20 dBm typ in the specification table at 900 MHz (p. 2), +23.5 dBm typ at 600 MHz in the evaluation board table (p. 6); OIP3 +36 dBm; NF 0.4 dB; 68 mA typ (90 max) at 5 V. Absolute maximum RF input +22 dBm CW (p. 2): the SX1255 cannot reach it (TX saturated +7 dBm typ).
* **Saturated output power is not in the datasheet.** I use **+25 dBm at J2 as the upper bound for planning** (P1dB +23.5 plus about 2 dB to saturation, minus FL1 0.8 dB, rounded up): an estimate, replaced by the group 4 measurement.
* **Shutdown pin 6 is not connected on the HAT** (schematic: "X" on pin 6), and the datasheet says the amplifier is ON with no shutdown resistors (p. 4 note 6). **U4 is always on** whenever the Pi has 5 V, independent of U3 / Q1 / JP1.
* With nothing at its input, U4 still puts out its own amplified noise: about -174 + 24.4 + 0.4 = **-149 dBm/Hz at J2**, about -104 dBm in 34 kHz. That is far below anything the FSU or a partner board would notice. Whatever the SX1255 leaks at RFO_P with its TX supply off is not in the datasheet: group 4 measures it, first with the chip's TX disabled.
* RFO_N is grounded through C17 (single-ended drive); the SX1255 output figures are for 100 ohm differential (SX1255 p. 10), so the real drive into U4 is lower by an unknown amount (about 3 dB if the halves are symmetric): not computed, measured.

## 3. FL1 LFCN-490+ (low-pass after U4)
* DC-490 MHz passband, insertion loss 1.2 dB max; **0.82 dB typ at 490 MHz** (p. 3), so about 0.8 dB at 437.7 MHz; 3 dB cut-off 650 MHz; 20 dB at 800 MHz, 40 dB at 880-2500 MHz (2nd harmonic 875 MHz: about 45-48 dB down); 8.5 W max (p. 1).

## 4. PA control as delivered (the owner's decision before group 4)
**Schematic (p. 1, read from the image):** U3 74LVC1G74: CP = H_PCM_FS (R5 330R), D = H_PCM_DOUT (R6 330R), **/SD (pin 7) = ALLOW_RX** (header pin 16, GPIO23; R12 330R; R11 1 Mohm to ground), **/RD (pin 6) = ALLOW_TX** (header pin 15, GPIO22; R8 330R; R13 1 Mohm to ground), /Q (pin 3) -> R7 0R -> net `~PA_EN`, Q (pin 5) open. `~PA_EN` drives the gate of Q1 BSS84 (P-FET) through R30 330R and the **red TX LED D1** (from +3V3 through R33 1K5: **lit = `~PA_EN` low**). Q1 switches +3V3 (through R31 1R) to `SX_VBAT3`, which the SX1255 datasheet names "VBAT supply for TX amplifier" (pin 32, p. 7). JP1 (solder bridge) shorts Q1 source and drain.

**Truth table of the 74LVC1G74:** Nexperia datasheet Rev. 18 (22 September 2025, `docs/manuals/74LVC1G74.pdf`, not tracked), asynchronous function table Table 4 and synchronous Table 5 (both p. 4), checked line by line: /SD low only: Q H, /Q L; /RD low only: Q L, /Q H; **both low: Q H and /Q H** (the third row of Table 4, no footnote); both high: clocked, at the rising CP edge Q = D and /Q = not D, otherwise held. The table agrees with the rows below. **Pins (Table 3, p. 4; pinout figures p. 3):** CP 1, D 2, **pin 3 = the complement output** (the datasheet's overlined Q, our /Q), GND 4, **pin 5 = Q**, /RD 6, /SD 7, VCC 8. All five packages (TSSOP8 SOT505-2, VSSOP8 SOT765-1, XSON8 SOT833-1, SOT1116, SOT1203; p. 1 and p. 3) have the same pin order, so the pin numbers of the schematic hold for whichever package is fitted; the schematic does not tell the package. **Not in the datasheet:** it does not call "both low" stable or unstable and gives no state after /SD and /RD are released together (there is no power-up, floating-input or both-released text at all; the part is a plain CMOS flip-flop with Schmitt-trigger inputs, p. 1, VIL max 0.8 V at VCC 2.7-3.6 V, p. 6). Inputs held low by the 1 Mohm pull-downs are therefore valid low levels (the datasheet gives only leakage currents, no pull-down requirement).

| ALLOW_TX (GPIO22, /RD) | ALLOW_RX (GPIO23, /SD) | Q / /Q | `~PA_EN` | VBAT3 (chip TX amplifier supply) | D1 |
|---|---|---|---|---|---|
| low | low | H / H (both set and reset active) | high | **off** | dark |
| high | low | H / L (set) | low | **on** | lit |
| low | high | L / H (reset) | high | **off** | dark |
| high | high | clocked: at each rising FS edge /Q = not D | follows the data | **on when the data bit at the FS edge is 1** | follows |

* **Power-up and boot:** both lines have 1 Mohm pull-downs on the HAT, and the Pi's GPIO22 / 23 are inputs with pull-down after reset (BCM2711 default pulls: not from a document in the repo). **Read on the board (22:18, 2026-12-05, before the 1 h run):** `pinctrl get 22,23` gave `22: ip pd | lo` and `23: ip pd | lo` (inputs, pull-down, low). **JP1 is open (owner, 2026-12-05 22:08).** So the state is row 1: **chip TX supply off, D1 dark, with the Pi off, while it boots and while no program drives the lines.** `image/raspi` holds both lines as inputs with pull-down (`gpio=22,23=ip,pd`, task 0084 item 2), so it stays that way. **Groups 0-3 are safe as delivered.** U4 stays on regardless (section 2).
* **Our pure I/Q stream only matters in row 4** (both lines high). In the other rows the asynchronous inputs win and the stream has no effect.
* **Correction to the task's option (b):** driving the lines needs **no stream bit**. Holding ALLOW_RX low and switching ALLOW_TX gives a plain GPIO switch of the chip's TX supply (rows 1 and 2).
* **Options:**
  (a) **close JP1:** VBAT3 always on; the chip's `MODE` bits (`tx_enable` bit 2, `driver_enable` bit 3) are the only TX control; D1 no longer shows the TX supply. Reversible (solder bridge).
  (b) **GPIO22 as TX-supply switch, GPIO23 held low** (rows 1 / 2): no soldering. A second, independent off switch next to the `MODE` bits, a visible LED, and off by hardware default. Needs a GPIO driver in the tools (and later in the modem). Relies on the "both low = Q and /Q both high" row of the flop (Table 4, p. 4), which the datasheet specifies as a row but not as a state that persists after release: in (b) /SD stays low and only /RD moves (row 1 <-> row 2, both defined, /Q high <-> low), so the unspecified both-released transition never happens as long as GPIO23 is never driven high; with GPIO23 high and GPIO22 low the part is in the reset row (row 3), also defined. Only the simultaneous release of both lines (row 1 -> row 4) leaves the output undefined, so the tools must not do that without a defined D / CP.
  (c) remove U3 / Q1 (soldering), as planned for the H3.
  **Decided (owner, 2026-12-05): (b).** My recommendation was (b) for the bench: It needs no rework, it keeps a hardware off state at power-up, and it does not tie the PA to the data. The planning chat recommended (a). Either way U4 is always on.
* **Not in the datasheet:** whether the SX1255 tolerates VBAT1 / VBAT2 powered with VBAT3 off. The sxxcvr design runs that way. It is a question for the Semtech list if it matters.

## 5. Attenuation plan (planning values; group 4 replaces them by measurement)
| quantity | value | source |
|---|---|---|
| J2, chip TX disabled | about -104 dBm in 34 kHz plus unknown leakage | section 2 |
| J2, lowest chip TX gain, full-scale tone | about -8 dBm (estimate: +7 dBm saturated - 39 dB gain range (`tx_dac_gain` 9 dB + `tx_mixer_gain` 30 dB, SX1255 p. 34) + 24.4 - 0.8) | estimate |
| J2, upper bound | +25 dBm | section 2 |
| FSU limit | +30 dBm rated; at least 20 dB external + 20 dB FSU attenuation first (CLAUDE.md) | |
| X1 input limit / SX1255 RFI absolute maximum | +10 dBm / +6 dBm | section 1; SX1255 p. 9 |
| SX1255 linear at maximum LNA gain | well below IIP3 min -28 / typ -23 dBm | SX1255 p. 11 |

* **J2 -> FSU:** at least 20 dB, rated at least 1 W (+25 dBm into a 20 dB pad dissipates about 0.3 W); FSU input attenuation 20 dB or more; then at most about +5 dBm reaches the mixer of the FSU.
* **J2 -> J1 (group 4 loopback, later the two-board link):** **start with at least 80 dB.** At the +25 dBm bound that gives -55 dBm at J1, 27 dB below the minimum IIP3 at maximum LNA gain. At the lowest TX gain it gives about -88 dBm. Reduce only after the FSU reading of group 4. X1's 26 dB at 437.7 MHz is not counted on (it may be bypassed).
* **Lime -> J1 (group 3):** the task's limit of -30 dBm at J1 stays; with the Lime at minimum gain and 40 dB or more of attenuators it is far below that.

## 6. What the page images do not let me read
The labels of a few series resistors (as in `hat-with-pa-review.md` section 3 item 4). Whether JP1 is open on the delivered boards (the schematic says "Open, Standard schematic"; group 0 asks the owner). Whether U3, Q1 and R30 are populated (group 0). The saturated output of U4. X1 at 437.7 MHz beyond a plot reading.

## 7. The SX1255 datasheet and the TX driver noise (task 0092 section N, 2026-12-13; document only, no measurement)
Source: `docs/manuals/SX1255_DS_Rev3.0.pdf` (Semtech, Rev. 3.0, October 2013; local, not tracked), 43 pages; the PDF page number equals the printed one. Read with `pdftotext`; figures (block diagrams, the reference schematic) are images and were not read as drawings.

**What the datasheet gives**
| item | value | page |
|---|---|---|
| TX phase noise (Table 6; conditions p. 10: 3.3 V, 25 degC, 36 MHz crystal, 434 MHz, **output power -5 dBm** into 100 ohm differential) | -110 dBc/Hz at 10 kHz, -108 at 100 kHz, -128 at 1 MHz (typ) | 11 |
| TX output noise floor at 10 MHz offset | -135 dBc/Hz typ, -128 min | 11 |
| integrated DSB phase noise, 500 Hz to 125 kHz | 0.2 deg rms typ, 1.5 max | 11 |
| TX LO leakage "before DC offset calibration", ADC rms input -10 dBFS | -8 dBc typ | 11 |
| TX EVM | "tbd" | 11 |
| TX power: saturated +4 min / +7 typ dBm; P1dB +2 / +5; OIP3 +13 / +16 at -5 dBm average; peak output +5 dBm, "average greater than -5 dBm with 10 dB back-off", optimum load 100 ohm differential | | 11, 16-17 |
| RX noise figure: 4.5 typ / 7 max at maximum LNA gain; 6.5 / 9 at -6 dB; 38 / 40 at minimum gain; IIP3 -23 dBm typ at maximum gain | | 11 |
| supply: operating 2.7-3.6 V, absolute maximum 3.9 V (Table 2, 3); supply currents RX 18 mA typ, TX 60 mA typ / 90 max at -5 dBm | | 9-10 |
| supply strategy (3.1): "can be powered from any low-noise voltage source via pins VBAT1, VBAT2 and VBAT3"; decoupling capacitors "as suggested in the reference design" on VR_PA, VR_DIG, VR_ANA1, VR_ANA2 "to ensure a correct operation of the built-in voltage regulators" | | 13 |
| pins: VR_PA (1, regulated supply for the TX amplifier), VBAT1 (2), VR_ANA1 (3, analog TX), VR_DIG (5), VBAT2 (16), VR_ANA2 (25, analog RX), VBAT3 (32, "VBAT supply for TX amplifier") | | 8 |
| TX chain (Fig. 5, 3.4.2-3.4.4): DAC -> I/Q third-order Butterworth filters (remove DAC quantisation noise) -> I/Q mixer with programmable gain (RegTxGain) -> RF amplifier ("driver"); a second output of the amplifier feeds the RX during gain calibration / RF loopback | | 15-16, 22 |
| both VCOs at twice the RF frequency "to reduce LO leakage in receive mode ... and the pulling effects on the VCO during transmission" | | 14 |
| 8-bit TX DACs in 500 kHz; input a 1-bit noise-shaped 32-36 MS/s stream (external third-order sigma-delta, 6.3) or I2S | | 17, 38 |
| register bits: `driver_enable` (MODE bit 3), TXFE1 `tx_dac_gain` | | 33, 34 |
| reference design (Fig. 21) lists the decoupling components | image only | 39 |

**What it does not give**
* **No TX output noise in absolute terms with no signal, no noise versus TX gain code, no wideband noise density at the driver output.** The only noise figures are phase-noise and floor in dBc relative to a carrier at the -5 dBm test condition; with the carrier nulled (the corrected idle) they say nothing.
* **No TX-to-RX isolation** (the words "isolation", "coupling", "leakage into the receiver" do not occur apart from the VCO remark p. 14), no TX-to-RX leakage figure for full duplex.
* **No supply-noise or PSRR figure** for VBAT1/2/3 or for the built-in regulators, no ripple limit, no value of the decoupling capacitors in the text (only the reference schematic image), no statement on a noisy supply, no separate requirement for the VBAT3 / VR_PA supply of the driver beyond 2.7-3.6 V and "low-noise source".
* No driver-stage data (gain, noise, supply current of the driver alone, its settling); the 0.2 ms settling of the driver switch is measured (task 0091), not given.
* Conditions of the noise table: 36 MHz crystal and mode A; our chip runs 38.4 MHz in mode B2.

**The measured numbers against this**
* In-channel TX noise at J2 about -90 dBm/Hz with the driver on (`analysis/results/hat_txcal_0090/report.md` finding 2; checked in `rx-sensitivity-target.md` section 4: -88 .. -89 dBm/Hz by the two paths), **independent of tx_dac_gain, tx_mixer_gain and of the LO correction** (0091 L: +15.7 / +16.2 dB on the board path at every gain, corrected or not), +35 dB through the 40 dB loop cable, 2.7 dB lower with the RX tuned 20 kHz from the carrier.
* Referred to the chip's output RFO_P (U4 about 24.4 dB, FL1 about 0.8 dB, section 2 and 3; the C19 / C17 single-ended match is not known): about -113 dBm/Hz (+-1.5).
* **The datasheet's phase noise expressed in absolute terms at its test condition** (-5 dBm carrier): -115 dBm/Hz at 10 kHz, -113 at 100 kHz, -133 at 1 MHz, and the wideband floor -140 dBm/Hz at 10 MHz. The measured chip-referred noise is at the level of the 10-100 kHz phase-noise skirts of a -5 dBm carrier. But a phase-noise skirt scales with the carrier; our noise does not (the LO line is 33 dB lower with the correction, the noise is the same; the noise does not follow the TX gain). So the datasheet number matches in level, not in behaviour.
* **The planning assistant's reading, checked:** "a noise that does not follow the gain controls comes from a stage after them or from outside the signal path: the driver's own output noise, TX PLL / LO phase noise, or supply coupling". Two observations narrow it. (1) With `tx_enable` on and the driver off (MODE 0x07: TX PLL and mixer enabled) the RX floor does not rise (+0.3 / +0.4 dB, states Bt / Ct) and J2 falls to -73 dBm. So the noise is only present when the driver is on; the PLL and mixer being on is not enough. **But the driver off also removes the only path to J2, so a PLL or mixer noise that reaches J2 through the driver cannot be told apart from the driver's own noise by this test.** (2) The noise is the same with the LO leakage 33 dB lower, so it is not the phase noise of the LO leakage line. What stays: noise added in or after the mixer output that is independent of the DAC and mixer gain (the mixer's output noise, the driver's noise), the PLL noise passing through the driver as a wideband emission, and supply coupling that exists only while the driver draws current. The datasheet does not decide between these.

**The supply of the TX driver on this HAT (from the repo documents only; the schematic image was read in task 0068 / 0084, not re-read here)**
* The 5 V of the Pi header (J3 pins 2 and 4) goes through a ferrite bead to the **MCP1703A 3.3 V LDO** (`hat-with-pa-review.md` sections 1 and 2); the LDO output is the +3V3 rail.
* **VBAT3 (the chip's "VBAT supply for TX amplifier", pin 32) is +3V3 switched by Q1 (BSS84 P-FET) through R31 1 ohm** (`hat-datasheet-notes.md` section 4); with JP1 open (the delivered state, owner 2026-12-05) Q1 is in the path; the chip's internal regulator VR_PA (pin 1) follows VBAT3. **Not 5 V:** the task's wording ("VBAT3 via Q1 from the 5 V rail") and the repo differ; the chip's absolute maximum is 3.9 V (p. 9), so a 5 V feed is not possible, and the repo documents give +3V3. The 5 V only supplies U4 (through L4 68 nH, C30 1 uF and C31 100 pF).
* Filtering the repo documents name: the ferrite bead on the 5 V, the LDO, R31 1 ohm in the VBAT3 path, C30 / C31 at U4. Not named: the decoupling at VBAT1/2/3, VR_PA, VR_ANA1/2, VR_DIG (not read in the documents); the LDO's PSRR (the MCP1703A datasheet is not in `docs/manuals/`, listed in `docs/documents-needed.md`); the ripple and the switching frequencies of the Pi 4 / CM4 5 V regulation (not in the repo; nothing is assumed).
* The chip's own VR_PA regulator sits between VBAT3 and the driver; its PSRR is not given.

**The experiment for the hardware optimisation round (described, not run; the owner does the cabling; conducted only, as the HAT rules)**
1. Baseline: RX floor in the 28.3 kHz channel with the driver on (MODE 0x0F) and off (0x07) on the Pi rail, as in task 0091 L (`bench/hat_0091_lo.py`), and the RX spectrum over the full 150 kS/s with a longer capture (resolution 1 Hz or finer) for narrow lines.
2. Ripple lines: the same spectra, looking for lines at the Pi regulator frequencies (to be taken from the Pi's measurement, a scope on +3V3, VBAT3 and the 5 V at U4 with the driver on and off, AC-coupled, bandwidth 20 MHz: ripple amplitude and frequency), and for lines that appear only with the driver on.
3. Clean supply: the 5 V of the HAT (header pins 2 / 4) from a lab supply with the Pi's rail disconnected from the HAT (ground common; how this is done without a soldered change is a question for the owner: the 5 V pin of the header is also what powers the HAT; the Pi would then be powered by its own USB-C), or the +3V3 rail from a lab supply bypassing the LDO (a board change, owner's decision). Repeat step 1. A drop of the driver-on floor (+16 dB) would show the supply as the path; no change excludes it.
4. Discriminate the other candidates: with the driver on, tune the TX LO away from the RX LO by 1 MHz (`tools/sx1255_ctl.py`, TX offset): a phase-noise skirt falls by about 20 dB from 100 kHz to 1 MHz (datasheet -108 -> -128 dBc/Hz), a wideband noise stays. This gives the shape of the noise against offset, which the one 20 kHz point does not.
5. With the PA stage fitted (task 0090 T plan): the same, at the antenna port through the isolation state.
Record the results as input to the hardware optimisation update; nothing is changed or ordered here.

**Open questions for Semtech:** `docs/hardware/semtech-questions.md` section F (questions 20-24; nothing sent).

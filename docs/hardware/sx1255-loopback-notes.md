# SX1255 loopbacks, LO offset, zero input, start-up: what the datasheet says (task 0066 item 2)

Source: Semtech SX1255 datasheet, Rev. 3.0, October 2013 (`docs/manuals/SX1255_DS_Rev3.0.pdf`, not committed). Page numbers are the printed numbers; they equal the PDF page index. Read in full for the sections below; figures 1, 8 and 11 checked visually. Nothing here is measured. "derived:" marks a number computed from printed values.

**Summary for a start-up check.** The chip has two loopback bits in `CK_SEL` (0x10): `dig_loopback_en` (bit 3) and `rf_loopback_en` (bit 2). The datasheet gives one sentence for the digital loopback and one for the RF loopback, no levels, no timing and no use in I2S mode B. It does not say that the digital loopback works at I2S level, so a known-pattern slot test with it is **unproven**. TX and RX have separate PLLs and separate carrier registers, so an LO offset of about 20 kHz is possible by register (derived step 35.2 Hz); whether it works with the RF loopback on is not stated. The TX LO leakage tone is only specified as -8 dBc typ before calibration under an odd condition. The chip is I2S master, so the I2S clocks start with the mode bits, not with the SoC. Start-up delays are given (10 ms after power-on reset, 5 ms after manual reset, 300 to 500 us oscillator); the RX data delay is not.

## (a) Digital loopback
| question | answer | page |
|---|---|---|
| register bit | `CK_SEL` (0x10) bit 3 `dig_loopback_en`, rw, reset 0x00: "Enables the digital loop back mode of the frontend" | 35 |
| what loops | "connection of the input and output I and Q baseband bit streams prior to processing by the SX1255"; "enables the validation of the transmitter and receiver baseband processing paths" | 21 |
| where in the chain | Figure 11 draws a blue "Digital Loop-Back" box joining the I_IN / Q_IN lines to the I_OUT / Q_OUT lines on the pin side of the DACs and ADCs. It does not show whether the digital bridge (decimator, interpolator, I2S block, figure 15) is inside the loop | 22, 27 |
| direction of the loop | not found (the wording "input and output" implies pin I_IN to pin I_OUT and Q_IN to Q_OUT; not stated) | - |
| I2S mode B1 / B2 | not found. Mode A is "the one which is implemented" (p.24); the loop is described only at bit-stream level | 24, 21 |
| sample rates, slots | not found. B2 slot width and rates come from the tables 17 / 18 (192 kS/s at XTAL 36.864 MHz: R 192, CLK_OUT/XTAL 4, 24 bit) and are the same for any path | 32 |
| do I and Q keep their slots | not found. In B2 one pin carries both (`IQ_IN` pin 13, `IQ_OUT` pin 15), WS = 0 is I, WS = 1 is Q (fig. 17); the loop is not described for B2 | 25, 28-29 |
| usable as slot-assignment check with a known pattern | **not supported by the datasheet.** Only if the loop runs at I2S word level in B2 would a pattern in the I slot come back in the I slot. Even then it checks the SoC TX slot against the SoC RX slot (the same combined phase as our wired loopback), not each alone | 21, 22 |

## (b) RF loopback
| question | answer | page |
|---|---|---|
| register bit | `CK_SEL` (0x10) bit 2 `rf_loopback_en`, rw, reset 0x00: "Enables the RF loop back mode of the frontend" | 35 |
| what loops | "connects the balanced RF output signal of the transmitter driver stage to the output of the differential mixer of the receiver" (wording as printed; figure 8 shows the tap "RF Loop-Back (From TX)" on the differential node between balun and mixer, bypassing the LNA) | 22, 19 |
| tap point | figure 1: block "ATT" between the driver output and the RX mixer input (before the balun to RFOUT_P / RFOUT_M); figure 11 the same. The TX amplifier "provides two differential outputs": RF_OP / RF_ON and "a second output ... to the receiver during RX gain calibration" | 6, 16, 22 |
| does the TX output pin stay active | **not found, and not guaranteed by the chip.** The tap hangs on the same driver that feeds RFOUT_P / RFOUT_M (figures 1, 11). `MODE` (0x00) bit 3 `driver_enable` "enables the PA driver"; bit 2 `tx enable` "enables the complete TX part of the frontend (except the PA)". So a separate enable for the driver exists, but the datasheet does not say whether the loopback signal needs it, nor that `rf_loopback_en` mutes the pin | 33, 35 |
| consequence | emission control must be external (termination or switch at RFOUT, or no antenna) until Semtech answers | - |
| attenuation, level at the RX mixer | not found (the "ATT" block has no value). Absolute max RF input at RF_IN +6 dBm, operating 0 dBm: these are for the pin, not for the internal path | 6, 9 |
| TX gain registers | `TXFE1` (0x08): `tx_dac_gain(2:0)` steps of 3 dB, 011 = "Max gain, 0 dBFS -> rail-to-rail signal" (100 to 111 test modes, not recommended); `tx_mixer_gain(3:0)` "Actual gain = -37.5 dB + 2.tx_mixer_gain", reset 0x0E. derived: 0x0F gives -7.5 dB, 0x00 gives -37.5 dB | 34 |
| RX gain registers | `RXFE1` (0x0C): `rx_lna_gain(2:0)` 001 = 0 dB to 110 = -48 dB (000, 111 not used); `rx_pga_gain(3:0)` "Gain = lowest gain + 2 dB * rx_pga_gain"; PGA range -24 to +6 dB | 34, 20 |
| maximum TX gain for the loopback, overload limit | not found (TX power at the pin: sat. +7 dBm typ, P1dB +5 dBm typ) | 11 |
| uses of the loop named | RX I/Q gain and phase mismatch, TX I/Q gain and phase mismatch, TX DC offset. Nothing on a start-up or slot check | 22 |

## (c) Separate TX and RX PLLs, LO offset about 20 kHz
| question | answer | page |
|---|---|---|
| two PLLs | "two separate state of the art fractional-N PLLs for the TX and RX circuit blocks"; figure 1 shows RX PLL to the RX mixers, TX PLL to the TX mixers | 14, 6 |
| carrier registers | RX: `FRFH_RX` 0x01, `FRFM_RX` 0x02, `FRFL_RX` 0x03 (`freq_rf_rx(23:0)`); TX: `FRFH_TX` 0x04, `FRFM_TX` 0x05, `FRFL_TX` 0x06 (`freq_rf_tx(23:0)`). f = F(XOSC) x freq / 2^20. Applied only when `FRFL_xx` is written or on leaving sleep (`ref_enable` 0 to 1) | 33 |
| step | printed: F_STEP = F_XOSC / 2^20, 30.5 / 34.3 / 35.16 Hz (min / typ / max), "34.3323 Hz if F(XOSC) = 36 MHz". derived: 36.864 MHz / 2^20 = 35.156 Hz | 10, 14, 33 |
| 20 kHz offset in registers | derived: 20 000 / 35.156 = 568.9, so 569 steps = 20 005 Hz. Any offset below the channel width is a register difference | 33 |
| TX LO different from RX LO | allowed by the register layout (both can be written independently, half and full duplex "possible"). **Not stated for the RF-loopback case**, not stated whether two VCOs 20 kHz apart (both near 1.9 GHz, twice RF) pull each other | 6, 14, 29 |
| lock time | no figure for a cold lock. RX synthesizer wake-up `TS_FS` typ 50 us, max 150 us (crystal on); TX wake-up `TS_TR` typ 120 us (synthesizer enabled); hop time `TS_HOP_RX/TX` typ 20 us for 200 / 400 kHz steps "to within 10 kHz of target"; auto-sequencer manages PLL start; VCO calibration time is included. Lock flags `pll_lock_rx` / `pll_lock_tx` in `STAT` (0x11) bits 1 / 0 and on DIO pins | 10, 11, 14, 15, 36 |
| PLL bandwidth | `tx_pll_bw` `TXFE3` (0x0A) bits 6-5, `rx_pll_bw` `RXFE3` (0x0E) bits 2:1, reset 0x03: "PLL BW = (rx_pll_bw + 1)*75 KHz" (printed for the TX register too, a typo) | 34, 35 |
| LO leakage spec | `TXLO` "TX LO Leakage (Before DC offset Calibration)": typ -8 dBc, condition "ADC rms input: -10 dBFS". No min or max. The condition names an ADC in the TX table and is unclear | 11 |
| leakage tone seen in RX baseband at the offset | not stated; physics (derived: RX baseband frequency = f_TXLO - f_RXLO) | - |

## (d) TX with zero input
| question | answer | page |
|---|---|---|
| what is sent for all-zero I2S data | not found. Interpolation and sigma-delta modulation are internal in mode B ("interpolated and sigma-delta modulated before being fed to the FIR_DACs"); the idle pattern and the DAC offset are not given. Mode A needs an external 3rd-order sigma-delta modulator that should be stable below -3 dBFS | 27, 38 |
| TX DC offset / LO leakage at zero input | no absolute figure; the only number is -8 dBc typ (c) relative to a carrier at -10 dBFS input. "TX DC offset" is one of the calibration items of the RF loopback | 11, 22 |
| image rejection spec | **not found as a number.** Only mismatch: TX gain 0.5 dB typ / 1 dB max, TX phase 1 deg typ / 3 deg max; RX gain 0.5 / 1 dB, RX phase 0.5 / 3 deg (TXGM, TXPM, RXGM, RXPM). derived: IRR about (e^2 + p^2) / 4 gives -30 dB at 0.5 dB and 1 deg, -24 dB at 1 dB and 3 deg (matches the 30 / 24 dB in `sx1255-interface.md`) | 11, 12 |
| TX I2S off | `IISM` (0x12) bit 6 `iism_tx_disable` "disable IISM Tx (during RX mode)"; bit 7 `iism_rx_disable` | 36 |
| TX gain to keep leakage visible | `tx_dac_gain`, `tx_mixer_gain` as in (b); effect on leakage not given | 34 |

## (e) Start-up sequence and delays
| question | answer | page |
|---|---|---|
| power-on reset | automatic. "wait for 10 ms from the end of the POR cycle before commencing communications over the SPI bus"; RESET (pin 9) floating during POR; `xosc_ready` on DIO2 shows readiness | 37 |
| manual reset | pin 9 "pulled high for a hundred microseconds, and then released", then "wait for 5 ms"; up to 10 mA extra while high | 38 |
| crystal | `TS_OS` from sleep: typ 300 us, max 500 us; built-in sequencer starts the PLL when the XO is stable; `STAT` (0x11) bit 2 `xosc_ready`; `CLK_OUT` appears only when the XO is stable | 10, 13, 36 |
| mode register | `MODE` (0x00): bit 0 `ref_enable` (reset 1, PDS and XOSC), bit 1 `rx_enable`, bit 2 `tx enable`, bit 3 `driver_enable`. "StandbyEnable Mode (RegMode = 0x01)" | 33, 20 |
| order of configuration | not stated as a sequence. Facts: frequency applies on `FRFL_xx` write or sleep exit; `CK_SEL` bit 1 `ckout_enable` reset 1 | 33, 35 |
| mode B2 setting | `IISM` (0x12) bits 5-4 `iism_mode` 10 = B2, bits 3-0 `iism_clk_div` (XTAL / CLK_OUT: 0010 = 4); `DIG_BRIDGE` (0x13): bit 7 `int_dec_mantisse` (0 = mant 8), bit 6 `int_dec_m_parameter`, bits 5-3 `int_dec_n_parameter`; bit 2 truncation; bit 1 `IISM_status_flag` = 1 means "error, IISM off" for a forbidden combination. R = 192 (set 1, m 1, n 3) with divider 4 gives 24 bit (table 17) | 36, 32 |
| when I2S runs | "The digital bridge and the I2S interface are automatically started in Tx and Rx mode as soon as the corresponding modes are activated." The chip is I2S master (CLK_OUT = BCLK, WS on DIO2); "WS is one CLK_OUT clock period ahead of time" | 27, 29 |
| RX data valid after the clock starts | not found. `TS_RE` (receiver wake-up, synthesizer enabled) is printed "tbd"; decimator group delay and filter settling are not given | 12 |
| full duplex | possible, same factors both ways | 29 |

## (f) What a check cannot see
A loopback that goes through TX and RX (wired, digital loop in the chip, or RF loop) sees only the combination of the TX and RX slot phase: a one-slot shift in either direction, or in both, looks the same or cancels. An absolute reference for the RX phase alone must come from a signal that does not pass the SoC TX path. The candidate is the TX LO leakage tone: it sits at the TX LO frequency whatever the I2S TX data is, so with the TX LO set about 20 kHz above the RX LO (c) it appears in the RX baseband at +20 kHz, and the sign of that frequency tells whether the RX I and Q slots are swapped (a swap mirrors it to -20 kHz). Then a known complex tone from the SoC through TX, seen by the now-known RX, gives the TX phase. The datasheet **supports** this by two independent PLLs and carrier registers (p.6, 14, 33), an RF loopback from the driver to the RX mixer (p.22), a leakage spec (p.11) and a mode that allows full duplex (p.29). It **does not confirm** it: RF loopback with different TX and RX LO is not described, VCO pulling between two nearby LOs is not described, the leakage level with TX enabled and zero input is not given (only -8 dBc against a -10 dBFS carrier), and the loopback level and the TX pin emission are not given (b). Tone level and emission at the antenna port must therefore be measured, with a termination or switch on RFOUT. Mirroring by the chip itself (I and Q wired swapped on board or inside the chip, see Contradictions 3) is part of what the leakage test would show.

## Questions for Semtech (new; the existing ones are 1 to 5 in `sx1255-interface.md` section 7)
6. Digital loopback (`dig_loopback_en`): exact tap points, direction, and whether it works in mode B2 at I2S word level with the I and Q slots kept (existing question 1 asks whether B2 works at all).
7. RF loopback (`rf_loopback_en`): is RF_OP / RF_ON muted, or still driven, and does the loop need `driver_enable`? Attenuation of the "ATT" block, level at the RX mixer for `tx_dac_gain` 011 and `tx_mixer_gain` 0x0F, safe RX gain settings.
   **Measured 2026-12-07 (task 0088 C.1, `analysis/results/hat_txcal_0088/report.md`):** the loop needs `driver_enable` (MODE 0x0F) and VBAT3 on; with MODE 0x07 the RX sees no loop line (a line 67 dB lower at PGA 15) and J2 falls to the floor (-73 dBm); with the driver on J2 stays driven (LO leakage -3.2 dBm at every TX gain). The LO line in the RX at TX LO offset +20 kHz is -77.5 / -62.6 / -49.6 dBFS at PGA 0 / 8 / 15, independent of the LNA code and of `tx_dac_gain`; safe RX gain: any of these (no clipping). Still open for Semtech: the "ATT" block value.
8. May TX and RX carriers differ by about 20 kHz in full duplex and with the RF loopback on? Any VCO pulling? Absolute TX LO leakage level (dBm or dBc to a stated carrier) with TX enabled and I2S TX data zero, before and after calibration.
   **Measured 2026-12-07 (task 0088 C.1/C.3):** the 20 kHz offset with the RF loopback works (line at +20 kHz, mirror 52 dB lower; offset 0 puts the line on the RX's own DC and is unusable). Absolute TX LO leakage with TX enabled and I2S zeros: -3.1 dBm at J2 at every gain (about 2.7 dB below a full-scale tone at the lowest gain); after the digital correction a median residual of about -35 .. -40 dBm (`report.md`, C.3). VCO pulling in full duplex was not examined.
9. Time from `rx_enable` / `tx enable` to valid I2S data (`TS_RE` "tbd"); decimator and interpolator delay in samples (adds to existing question 2); PLL cold lock time.
10. First WS / slot after enabling the I2S block: is WS = 0 (I) always the first word, with RX and TX frames aligned (adds to existing question 4)?
11. TX output with all-zero I2S data (idle pattern, DAC offset).

## Contradictions with `sx1255-interface.md` and inside the datasheet
1. No contradiction in numbers. Row "calibration help" gives pages 21-22, 35: right. The row "TX ... LO leakage -8 dBc" gives pages 11, 17: the figure is on page 11 only (p.17 is the DAC section). The image rejection "30 dB typ, 24 dB" is not printed in the datasheet; it is derived from the mismatch values (section 1 of the interface note says "about", consistent).
2. The interface note calls the RF loopback "TX driver to RX mixer"; the datasheet text (p.22) says "to the output of the differential mixer of the receiver", while figures 8 and 11 draw it into the mixer input. Wording problem in the datasheet.
3. Datasheet internal: the pin table (p.8 table 1, pins 12-15) describes `Q_IN` as the I-channel DAC input and `I_IN` as the Q-channel input, and `Q_OUT` / `I_OUT` the same crossed way; table 12 (p.25) and figure 11 (p.22) use the natural names. In B2 only pins 13 and 15 are used and WS = 0 is I (p.28), but this crossing is a possible I/Q swap on the board or in the chip: ask in question 6.
4. Datasheet internal: figure 8 (p.19) labels the RX LO source "TX Fractional-N Frequency Synthesizer"; figure 1 (p.6) shows an RX PLL for the RX mixers. Read as a label error; the whole LO-offset method depends on it (question 8).
5. Datasheet internal: the register text of `tx_pll_bw` says "(rx_pll_bw + 1)*75 KHz" (p.34).

## Note 2026-12-09 (task 0089 C.2, `analysis/results/hat_txcal_0089/paths.json`): the J1 path is not in the RF-loopback reading
With `rf_loopback_en` set (MODE 0x0F) the RX reading of the TX line does not depend on the RX LNA code: -62.79 dBFS at LNA code 6 and -62.76 dBFS at code 3 (RX PGA 8, 0.03 dB difference; a J1 cable path would have changed by 36 dB). So the loop enters after the LNA and replaces the RX input: the cable J2 -> 40 dB -> J1 and the on-board TX -> RX leakage do not add to the loop line. Without `rf_loopback_en` the same TX state reads -65.64 dBFS at RX 6,8 (model -67.4) and -14.50 dBFS at RX 1,11 (model -13.83): the cable path alone, 2.85 dB below the loop reading at 6,8. Consequence: the loop calibration does not depend on what is connected to J1; a loop reading needs no termination at J1. Also: with the loop, an all-zero stream gives the same LO line at `tx_dac_gain` 3 (-62.79 dBFS) as at the lowest gain (-62.6 dBFS, 0088 C.1).

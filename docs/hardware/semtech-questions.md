# Questions for Semtech about the SX1255 (ready to send; consolidated 2026-11-15)

**Internal note for the owner (delete this block before sending):** this page replaces the scattered lists (`sx1255-interface.md` section 7 questions 1-5 and `sx1255-loopback-notes.md` questions 6-11). Nothing has been sent. Sections A and B are the ones that decide the design; C and D are useful. Question A1 was partly answered by the community project tejeez/sxxcvr (it runs mode B2 with 32-bit slots since 2023, `sxxcvr-notes.md`), but the official statement and the 24-bit-slot behaviour are still open. Datasheet references are to Rev 3.0, October 2013.

**Update 58 (owner, 2026-11-15): "lets see how many we can answer our self when we have the chip".** Nothing is sent now. Which question the bench answers (steps of `sx1255-first-bench-plan.md`; the HAT with PA, `hat-with-pa-review.md`):
| Q | answered by | what stays for Semtech |
|---|---|---|
| 1 mode B2 | steps 2, 5 | the official statement and an erratum (the datasheet contradicts itself) |
| 2 slot width | steps 2, 5 (5 needs the si5351 for 192 kS/s) | why 24-bit slots fail, if they do |
| 3 decimator / interpolator | step 9 (Lime, FSU) | the coefficient set |
| 4 TX EVM, leakage, image | steps 7, 8, 10 (FSU) | nothing if measured |
| 5 I2S timing and alignment | steps 4, 11 | the first-word rule |
| 6 start-up times | steps 1, 2 (time stamps) | nothing if measured |
| 7 changing settings while running | step 4 (enable toggle) | the official sequence |
| 8 digital loopback | step 6 | tap points |
| 9 RF loopback | step 7 | nothing if measured |
| 10 carriers 20 kHz apart | step 8 | nothing if measured |
| 11 XTAL 38.4 MHz | steps 1, 2 on this board (one chip) | limits over temperature and parts |
| 12 phase noise and spurs | only with an FSU phase-noise function (not checked) | datasheet values |
| 13 evaluation hardware, errata, revision | step 1 reads register 0x07 | errata list |
Send only what remains after the bench, and then as a short list.

**Application (for the cover text):** a narrowband amateur-radio data modem (QAM, 34 kHz channel, 144 MHz band via an external mixer and 430 MHz directly), the SX1255 on I2S in mode B2 as I2S master to an Allwinner H3 (slave), full duplex, XTAL 36.864 MHz (or 32 to 36.864 MHz).

## A. Decisive for the design
1. **Mode B2 (I2S, I and Q multiplexed by WS):** is it functional and production-tested? Page 1 and the register map (`iism_mode`, p. 36) offer it, section 4.4.1 (p. 24) says only mode A "is implemented". Which is right, and is there an erratum?
2. **Slot width in mode B2:** is `iism_clk_div` = XTAL / 4 with R = 192 (24-bit slots, BCLK 9.216 MHz at 36.864 MHz, 192 kS/s) a supported combination? We have seen reports that 24-bit slots did not work while 32-bit slots (R = 256, clk_div 4) do. Which slot widths are supported in B2, and where does the sample sit in the slot (the truncation bit, `DIG_BRIDGE` bit 2)?
3. **Decimator and interpolator (mode B):** passband ripple and droop at +-17 kHz, alias rejection (dB against offset from the carrier up to the first fold) and image rejection, and the **group delay in samples, RX and TX**, for R = 192, 256 and 128 at XTAL 36.864 MHz. Is a measured response or the coefficient set available?
4. **TX EVM in mode B** (datasheet "tbd", p. 11) for a 64-QAM-class signal of 34 kHz bandwidth, the TX LO leakage and DC offset in absolute terms (dBm, or dBc to a stated carrier power) before and after the RF-loopback calibration (-8 dBc before it, p. 17), and the image rejection (24 to 30 dB typical) after calibration.
5. **I2S timing and alignment with the SX1255 as master:** BCLK / WS / data setup and hold, WS-to-data alignment (I2S standard or left-justified), the first WS and first slot after the I2S block is enabled (is the first word always I, are the RX and TX frames aligned, one WS and one BCLK for both directions, p. 29)?

## B. Start-up and loopbacks
6. **Time from `rx_enable` / `tx_enable` to valid I2S data** (`TS_RE` "tbd") and the PLL cold lock times (RX and TX).
7. **Changing `iism` or `DIG_BRIDGE` settings while the streams run:** is there a required sequence (disable RX / TX first)? Can the order of the I and Q words be disturbed by it?
8. **Digital loopback** (`dig_loopback_en`): the exact tap points and direction, and does it work in mode B2 at the I2S word level with I and Q keeping their slots?
9. **RF loopback** (`rf_loopback_en`): are RF_OP / RF_ON muted during it or still driven? Does it need `driver_enable`? Attenuation of the loopback path, the level at the RX mixer for `tx_dac_gain` 011 and `tx_mixer_gain` 0x0F, and safe RX gain settings.
10. **TX and RX carriers 20 kHz apart** in full duplex and with the RF loopback on: any VCO pulling or limits? What does the TX output contain when the I2S TX data is all zero (idle pattern, DAC offset)?

## C. Clock
11. **XTAL range:** the datasheet says 32 to 36.864 MHz (pp. 13, 29). Is 38.4 MHz tolerated (a community project runs it with an ADC trim of 6 instead of 7), and what are the limits?
12. Phase noise and spurs of the TX and RX synthesisers at 20 kHz to 1 MHz offset for 144 MHz and 430 MHz output (RX sensitivity of the narrowband mode depends on it).

## E. TX calibration (task 0088 C.2, `analysis/results/hat_txcal_0088/datasheet_registers.md`; the datasheet has no TX DC / I/Q correction register)
14. **TX DC offset and I/Q correction.** Does the SX1255 have any register, trim or test setting that corrects TX DC offset, TX LO leakage, TX or RX I/Q gain or phase imbalance? The datasheet (p. 22) says the RF loop-back lets "the external baseband processor implement a calibration". Is that host-side correction (a digital offset and an I/Q matrix on the I2S samples) the intended method, and what residual LO leakage and image rejection do your own tests reach with it (dBc, with the conditions)? On our board the LO leakage at the lowest TX gain is -2.8 dBm at the output, 2.5 dB below a full-scale tone, with an all-zero stream.
15. **TX DAC input word (mode B2).** The number format (two's complement or offset binary), how many of the transmitted 8-32 bits reach the interpolator and sigma-delta modulator, the DAC LSB (volts at the mixer, or dBc to full scale at `tx_dac_gain` = 011), whether a DC offset below one 8-bit LSB can be realised in band, and what the TX output contains for an all-zero I2S input.
16. **Mixer tank registers.** Do `tx_mixer_tank_cap` / `tx_mixer_tank_res` (TXFE2) change TX LO leakage, image rejection or gain flatness at 430 MHz, and which values do you recommend for a 34 kHz channel?
17. **(answered by measurement, 0088 C.1: MODE 0x0F; see the table below) RF loopback enables** (extends 9): which `MODE` bits `rf_loopback_en` needs (`tx enable`, `driver_enable`, `rx_enable`), whether RFOUT stays driven, the loop attenuation (the "ATT" block of figure 1) and the level at the RX mixer.
18. **`TXLO` condition** (extends 4): table 6 gives -8 dBc typ "before DC offset calibration" with "ADC rms input: -10 dBFS". Is that the DAC input level, at which TX gain codes and in which mode, and what is the figure after calibration?

**Measured answers, task 0089 C.2 (2026-12-09; board `hat-4206e123`, conducted, J2 -> 40 dB -> J1, 430.000 MHz, RF loopback with TX LO offset +20 kHz; `analysis/results/hat_txcal_0089/report.md`, JSONs in that folder).** Medians and spreads, not best readings.
| Q | what was measured | the answer | what stays open |
|---|---|---|---|
| 14 correction register / image | datasheet read (register map 0x00-0x13: no TX DC, LO leakage or I/Q correction register, `datasheet_registers.md`); stream-side I/Q gain and phase on a +10 kHz tone at (dac 3, mixer 4), 5 x 5 coarse and 5 x 5 fine grid (`image.json`); DC correction residual (`scatter.json`, `drift.json`) | A measurement cannot show that no register exists; the map has none. **The stream-side matrix works:** TX image 44.7 dB -> 81.6 dB (best single reading; fit prediction 70.0 dB) at +0.031 dB gain / +0.40 deg phase; the null is narrow (0.075 dB or 0.5 deg away: 44 dB). The uncorrected image is already 44.7 dB (43.4-46.8 dB at +4 / +14 kHz). DC residual with the FSU's null: 33.1 dB median (pattern bursts, std 2.0 dB), limit about 41 dB by the burst-to-burst jitter of 0.87 % of the LO amplitude | Whether an undocumented trim exists; Semtech's own residual figures; repeatability of the image null (one reading), other tone frequencies |
| 15 DAC word | zero-word stream (`paths.json`); +-3/128 and +-2.5/128 FS offsets (`dacfmt.json`); 1/1024 FS steps -24..+24 around the optimum on I and Q (`dacstep.json`) | **Two's complement** (zero word = zero DC: LO line -62.79 dBFS at dac 3, the same as at the lowest gain; plus and minus responses equal and opposite, ratio 0.1 dB (I) and 1.2 dB (Q), no offset-binary signature). **A staircase of 1/128 FS is excluded** (fit rms 0.21-0.23 steps with one-step quantum, 2.1-2.2 for 8 steps); the response is linear to 1/1024 FS (slope 1.002), so at least 10 bits of the 32-bit slot reach the DC path and **an offset below one 8-bit step is realisable in band**; null depth 48.8 dB below the uncorrected line in a single burst. TX output for an all-zero stream: the LO line only (-3.1 dBm at J2, the same at all gains) | The exact word width and the DAC LSB in volts; sign-magnitude cannot be separated from two's complement by this test |
| 16 mixer tank | TXFE2 cap 1, 2, 4, 5 (stopped after cap 5 by the run's jump rule) and res 0..6 against the reset, two tones +4 / +14 kHz (`tank.json`, `tank_res.json`) | Cap and res are a **gain trim of the whole TX path**: LO line and tones move together (within 0.1 dB), about +1.2 dB per cap code and about +0.35 dB per res code (res 0: -2.5 dB); TX images (46.2-47.1 / 42.7-43.6 dB at +4 / +14 kHz), the flatness over 10 kHz (0.00 dB) and the LO-to-tone ratio do not change. **No setting beats the reset value 0x1F** for a 34 kHz channel at 430 MHz | Flatness over 428-432 MHz (carrier sweep needs the Lime or FSU); cap above 5; the recommended values for 144 MHz |
| 17 RF loopback enables | 0088 C.1 (`rfloop.json`), 0089 `paths.json` | **Answered (0088):** `rf_loopback_en` needs MODE 0x0F (`driver_enable`); J2 stays driven with the full leakage (-3.1 dBm); with MODE 0x07 no loop line (67 dB lower). 0089: the loop reading does not depend on the LNA code (0.03 dB) and the J1 cable path is not in it | The loop attenuation (the "ATT" block) in dB at the mixer |
| 18 `TXLO` | 0088 numbers: full-scale tone -0.34 dBm at the lowest gain, +3 dB per dac code, mixer steps 1.22 / 2.38 / 1.93 / 1.90 dB (`mixer.json`), LO line -3.1 dBm at all gains | Uncorrected LO against a tone at -10 dBFS: **+7.2 dBc at the lowest gain** (15 dB above the datasheet's -8 dBc typ), -1.6 dBc at (3,0), **-9.1 dBc at (3,4), in agreement with -8 dBc typ**. The LO does not scale with the gain, so the figure only has a meaning with a gain; the datasheet's condition fits a high TX gain (inference). After our calibration: -27 / -35 / -43 dBc at (0,0) / (3,0) / (3,4) | At which TX gain codes and which mode the -8 dBc was specified; Semtech's figure after calibration |

**New observation, reset values differ from the datasheet (task 0089, 2026-12-09).** After a hardware reset the board reads **TXFE2 = 0x1F** (`tx_mixer_tank_cap` 3, `tx_mixer_tank_res` 7), the datasheet and the `sxxcvr` notes give 0x24 (cap 4, res 4); the parent also reports **TXFE1 = 0x2C** against the map's 0x2E (`tx_dac_gain` 2 in both, `tx_mixer_gain` 12 against 14; this reading is not in the 0089 JSONs and is to be confirmed). Every 0088 measurement ran at TXFE2 0x1F; the scripts restore 0x1F. Question 19 below.

19. **Reset values.** On our chip (silicon revision from register 0x07: to be quoted when read) a hardware reset gives TXFE2 = 0x1F and TXFE1 = 0x2C, the datasheet (Rev 3.0, p. 34) gives 0x24 and 0x2E. Are the reset values of these registers revision- or lot-dependent, and is there a current register map? (Short question; nothing in the design depends on it, the scripts write the registers explicitly.)

**To send to Semtech (only what measurement cannot settle; nothing sent):**
1. **Q14:** Is there any undocumented TX DC / LO-leakage / I/Q trim register? With a host-side constant offset we reach a median LO suppression of 33 dB (single readings 30-39 dB, the limit from burst-to-burst variation of the residual 0.87 % rms of the LO amplitude, about 41 dB) at 430 MHz; which residual does Semtech reach with its own calibration?
2. **Q15:** The DAC follows DC steps of 1/1024 FS linearly (fit rms 0.2 step); what are the real word width and the DAC LSB at the mixer input (dBc or volts at `tx_dac_gain` = 3)?
3. **Q16:** The tank registers act as a gain trim of 1.2 dB per cap code and 0.35 dB per res code at 430 MHz (LO and tone together); which settings do you recommend at 144 MHz and at the band edges 428 / 432 MHz, and how does the tank centre move with the cap code?
4. **Q17 (rest):** The attenuation of the loopback path at the RX mixer (the loop line is -62.6 dBFS at RX LNA 6 / PGA 8 for a -3.1 dBm TX leakage: about 74 dB from J2 to the ADC at that RX gain).
5. **Q18:** At which TX gain codes was `TXLO` -8 dBc typ specified? On our chip the LO leakage is -3.1 dBm independent of the gain, which gives +7.2 dBc against a -10 dBFS tone at the lowest gain and -9.1 dBc at `tx_dac_gain` 3 / `tx_mixer_gain` 4.
6. **Q19:** The reset values above.

## F. TX driver noise and supply (task 0092 section N; questions only, nothing sent)
Context: with `driver_enable` on and the TX idle, the RX floor of the same chip rises by 15.7-16.2 dB in the channel (board path), independent of `tx_dac_gain`, `tx_mixer_gain` and of the LO correction; with the driver off (TX PLL and mixer on) the rise is 0.3 dB. At the chip output (RFO_P) the noise is about -113 dBm/Hz in the channel, 2.7 dB lower 20 kHz from the carrier (`docs/hardware/hat-datasheet-notes.md` section 7, `analysis/results/lo_into_rx_0091/report.md`). Ask these only if the owner decides to write.
20. **TX noise with no signal.** What is the TX output noise density (dBm/Hz at RF_OP / RF_ON) at 10, 20, 100 kHz offset from the carrier with `driver_enable` on and a zero or no baseband input, and does it depend on `tx_dac_gain`, `tx_mixer_gain`, TXFE1/2 or the DAC bandwidth? The phase-noise figures of Table 6 (p. 11) are in dBc at -5 dBm output: do they hold as an additive noise floor independent of the output level?
21. **Noise of the driver stage.** Is the driver ("RF amplifier", p. 16) noise an expected, specified part of the TX noise, and how does it depend on the supply (VBAT3 / VR_PA) and on `driver_enable` current?
22. **Supply requirements.** The datasheet asks for a "low-noise voltage source" on VBAT1/2/3 (p. 13): what ripple or noise (amplitude, frequency range) is tolerated, what is the PSRR of the VR_PA, VR_ANA1/2 and VR_DIG regulators, and is the VBAT3 supply of the TX amplifier more critical than VBAT1/2? Can VBAT3 be supplied from a switched 3.3 V (P-FET with 1 ohm) as on our board, and with what decoupling?
23. **TX to RX isolation** with both PLLs on, the same frequency and the driver on or off (full duplex, same carrier): any figure on the TX leakage into the RX path on chip (our board measures the whole path at about 60.7 dB from J2 to J1 and an unknown share on chip)?
24. **RX noise figure at 430 MHz in mode B2** with a 38.4 MHz clock, and the dependence of the noise floor on the offset from the LO (our in-channel floor is -127.6 dBFS/Hz within 17 kHz and falls to -134 at 40 kHz): is the digital filter shape documented?

## D. Support
13. **Evaluation hardware** for mode B and **reference register settings for B2**; known errata, and how to read the silicon revision (register 0x07).

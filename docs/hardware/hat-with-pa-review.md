# Test PCB "HAT little PA" V1.3: schematic review (planning update 58, 2026-11-15)

Source: the owner's schematic `HAT_with_PA.pdf` (KiCad, sheet title "HAT little PA", "Modified SXceiver", revision V1.3, dated 2026-04-08; a Raspberry Pi HAT derived from tejeez/sxxcvr, `sxxcvr-notes.md`). The PDF lives in the owner's `docs/manuals/`, not in the mirror. **This is the planning assistant's reading of a page image, not a netlist check**; the owner confirmed J2 = TX out and that two boards will be joined by two cables with two attenuators.
Status: the owner **will modify the boards when they arrive** (see section 4) and send the new schematic; this page is then re-reviewed. Existing: `sx1255-first-bench-plan.md` ("what the first board must provide"), `sx1255-rate-slot-options.md`, `sxxcvr-notes.md`. New: everything below.

## 1. What is on the board
SX1255 (IC1) with a 38.4 MHz TCXO, a receive filter and a transmit amplifier with low-pass, a 3.3 V LDO (MCP1703A from the 5 V of the header), a 24LC256 ID EEPROM, a 40-pin Raspberry Pi header (J3), a flip-flop and a P-FET for PA control (U3, Q1), LEDs.

## 2. RF paths (no T/R switch: two separate ports)
| port | path as drawn | note |
|---|---|---|
| **J1 (U.FL) = RX in** | J1 -> X1 TA0655A (filter) -> L3 39 n / L2 82 n match -> SX1255 RFI | passband of X1 **unknown** (datasheet follows) |
| **J2 (U.FL) = TX out** | SX1255 RFO_P / RFO_N -> C19 -> U4 TQP3M9036 (amplifier, +5 V through L4 68 nH) -> C28 -> FL1 LFCN-490 (490 MHz low-pass) -> J2 | gain, P1dB and idle current of U4 **unknown** (datasheet follows) |
* U4 is **always powered** (5 V through L4); `PA_EN` only switches the chip's own `VBAT3` through the P-FET Q1 (JP1 closed bypasses Q1, R30 and U3). So between bursts U4 amplifies whatever the chip's TX leaves (LO leakage, DAC noise), by its gain (unknown until the datasheet is in). The effect on the other board's noise floor in a cable link is a measurement (link plan step C3).
* The band is **70 cm only** (SX1255 400-510 MHz, FL1 cut-off 490 MHz). 2 m stays with the Lime path; this board does not change the "2 m first" plan of the PC-side work.
* **Safety until the datasheets are in:** treat J2 as able to exceed the FSU limit (rated 30 dBm, at least 20 dB attenuation first, CLAUDE.md). J2 is never connected to J1 or to an instrument without attenuators sized from the datasheet and a first level measurement on the FSU; no antenna; the cabling is the owner's (CLAUDE.md: ask before connecting any PA).

## 3. Digital interface (HAT J3 -> NanoPi NEO Core)
| signal | SX1255 pin | HAT J3 pin | NEO Core pin | note |
|---|---|---|---|---|
| I2S bit clock (chip = master) | CK_OUT (10) | 12 (H_PCM_CLK) | J2 pin 17 (PA19 BCLK) | 9.6 MHz at XTAL 38.4 MHz / clk_div 4 |
| I2S frame sync / WS | DIO2 (23), 33 ohm series | 35 (H_PCM_FS) | J2 pin 15 (PA18 LRCK) | |
| data host -> chip | I_IN (13) | 40 (H_PCM_DOUT) | J2 pin 19 (PA20 SDOUT) | |
| data chip -> host | I_OUT (15) | 38 (H_PCM_DIN) | J2 pin 21 (PA21 SDIN) | |
| SPI MOSI / MISO / SCK / CE0 | MOSI, MISO, SCK, NSS | 19 / 21 / 23 / 24 | J1 pin 19 (PC0, SPI0_MOSI) / 21 (PC1, SPI0_MISO) / 23 (PC2, SPI0_CLK) / 24 (PC3, SPI0_CS) | NSS has a 10 k pull-up to 3.3 V |
| chip reset | RESET (9) | 29 (H_GPIO5) | J1 pin 13 (PA2, GPIOA2; alternatives J1 pin 15 PA3, J1 pin 7 PG11; never J1 pin 12 = PA6 = PTT) | a chip reset without a power cycle (bench plan steps 1, 4) |
| 5 V, GND | | 2, 4 / 6, 9, 14, ... | 5 V: J1 pins 2, 4 (J2 pin 22 as well); GND: J1 pins 6, 9, 14, 20 (J2 pins 23, 24) | 5 V through a ferrite bead to the LDO |
* NEO Core pins read from the NEO Core schematic V1.1 (`docs/manuals/Nanopi_neo_core-v1.1-1802.pdf`, PDF page 10 = sheet 11, headers J1 and J2; SoC pin names PDF page 5), task 0068 item 3. J1 pins 19 / 21 / 23 / 24 are in the same positions as on the Pi header. The HAT also takes **3.3 V from the host at J3 pin 17 (H_3V3_2)** for the NSS pull-up R25 and the EEPROM: J1 pin 1 or 17. SPI0 (PC0-PC3) shares only the NAND function of the pins; the eMMC uses PC5, PC6, PC8-PC16 (SDC2), no pin conflict. SPI0 and the reset GPIO need an overlay / pin group in `image/nanopi/` (owner applies).
* CK_IN and Q_IN (pins 11, 12) are tied to ground and Q_OUT (14) is open: the I and Q words travel on the I line pair (mode B2), the chip is the clock master, the XTAL path is the TCXO on **XTB (pin 8), XTA open**.
* A Pi HAT is not pin compatible with the NEO Core: about 16 jumper wires (5 V, **3.3 V**, GND, four SPI lines, reset, four I2S lines, and what section 4 leaves of the PA control). BCLK 9.6 MHz and FS on wires: **as short as possible**, bench plan step 11 measures the edges. Series resistors on the board are 33 ohm and 330 ohm (labels hard to read on the image).
* Other header uses: GPIO12 / 13 / 26 LEDs, ID EEPROM on H_ID_SD / H_ID_SC (not needed).

**Check against the schematic PDF (`docs/manuals/HAT with PA.pdf`, text layer and image crops; task 0068 item 3).** Matches sections 2, 3 and 5 in the pin numbers, the TCXO, the RF chains and the PA_EN / U3 / Q1 / JP1 structure. Differences from my reading of the image (planning chat):
1. **3.3 V from the host is needed** (J3 pin 17, net H_3V3_2; pin 1 not connected): it feeds the NSS pull-up R25 and the EEPROM. Without the wire NSS floats. Wire J1 pin 1 or 17.
2. Only **RFO_P** goes through C19 to the PA U4; **RFO_N goes to ground through C17 (100 pF)**: single-ended PA input (section 2 said "RFO_P / RFO_N -> C19").
3. Not mentioned before: SRV05-4 ESD array U5 on SCLK, MISO, MOSI, CE0; 1 MOhm bleed resistors R26 (J1) and R27 (J2) to ground; C30 1 uF and C31 100 pF on the U4 supply.
4. Series resistors as read: RESET 33R, CK_OUT 33R, I_OUT 33R, I_IN 330R, CK_IN and Q_IN 330R (to ground); SPI NSS 330R, MOSI 33R, MISO 330R, SCK 330R (the SPI assignment is hard to read: uncertain).
5. RX chain as in section 2 (J1 -> X1 pin 2 -> pin 5 -> L3 39 nH series, L2 82 nH to ground -> RFI); the passband of X1 is not readable (datasheet missing).

## 4. Special functions that go away (owner decision, 2026-11-15)
U3 (74LVC1G74: D = H_PCM_DOUT, clock = H_PCM_FS, /Q = `PA_EN`, async inputs from `ALLOW_TX` / `ALLOW_RX` on header pins 15 / 16 with 1 Mohm pull-downs), Q1 and the TX LED let the **TX data stream switch the PA** (a bit sampled at the frame-sync edge). **The owner removes this**: the final product does not do it, and the I2S stream must stay pure I/Q (no stolen bit in the TX adapter; `radio-interface-requirements.md` needs no PA bit). I did not check the truth table of U3's asynchronous inputs and need not: it is removed.
Open for the modified schematic: **who switches the PA / the TX path in the final product** (a GPIO, the chip's `tx_enable`, the supply of U4)? The software side needs it for: LBT (RX must be quiet while the PA is off), the blind time after own TX (`blind_s`), and the start-up self-test "nothing on the air" (bench plan step 7). **Task 0093 (design note step 2): whatever the hardware answer, the switching is driven by the `BurstTransceiver`'s TX thread.**

## 5. Clock: 38.4 MHz as built, si5351 later
* Y1 is a 38.4 MHz TCXO, "clipped sine, 0.5-1 ppm", on the net `TCXO` (R2 0 R, R1 10 k, C6 10 p around it). 38.4 MHz is **outside** the datasheet XTAL range (32 to 36.864 MHz); sxxcvr runs it (`sxxcvr-notes.md`). Risk: spec limits of the chip PLL / ADC clock, tested by bench plan steps 1 (PLL lock, `xosc_ready`) and 2.
* **Rates at 38.4 MHz** (arithmetic of `sx1255-rate-slot-options.md` section 2, column 38.4): R = 256, clk_div 4, 32-bit slots -> **150 kS/s** (registers 0x12 = 0x22, 0x13 = 0x2C, sxxcvr's own values; adapter 566/375); R = 192, clk_div 4, 24-bit -> 200 kS/s (the sxxcvr failure class); R = 128, clk_div 2, 32-bit -> 300 kS/s; **192 kS/s does not exist** (it would need R = 200). The owner's decision: **the first tests use the 38.4 MHz as built** (bench step 2 = candidate (4) of the rate page).
* **si5351 later (owner's option):** replace Y1 at the `TCXO` net. 36.864 MHz gives 192 kS/s (our plan, R = 192, 24-bit slots) and 144 kS/s. To be weighed then: phase noise and jitter of a synthesiser against a TCXO (EVM at 64-QAM, bench step 10), the frequency accuracy (a si5351 on its own crystal loses the 0.5-1 ppm; a variant with a CLKIN input could be fed from a TCXO: **to be checked in the si5351 datasheet, not in the repo**), and the clipped-sine level the XTB pin expects.
* Accuracy in the link: 0.5-1 ppm is at most about 0.4 kHz at 435 MHz and 1 ppm of sample clock per board, so two boards differ by up to about 2 ppm and 0.9 kHz: a **benign end of the design range** (+-5 kHz, +-50 ppm). A deliberate offset (si5351, or the Lime as partner) tests the tracking range.

## 6. Check list for the modified schematic
1. TX control: what switches U4 and the chip's TX, the default state at power-up and at a Linux boot (GPIO pins float before the kernel drives them), the idle output of the TX port.
2. I2S and SPI lines unchanged, series resistors, no LEDs or other load on DIO lines used as I2S.
3. XTB drive: level, coupling, the si5351 output type.
4. RX input: protection against the TX of the same board and against the partner's level (SX1255 maximum RX input from the datasheet), X1's passband against the test frequency.
5. Header or wiring to the NEO Core.
Documents to come from the owner (`documents-needed.md`): TQP3M9036 and TA0655A datasheets, the modified schematic.

## 7. RX input range (task 0068 item 3)
Source: `docs/manuals/SX1255_DS_Rev3.0.pdf` (Rev. 3.0, October 2013); page numbers are the printed ones (equal to the PDF pages).
* **Absolute maximum RF input level: +6 dBm** (Table 2, p. 9). Above it the chip may fail permanently.
* **IIP3** (Table 7, p. 11; tones 2 MHz and 3.8 MHz above the LO): LNA at maximum gain: min -28, typ -23 dBm; maximum gain - 6 dB: min -21, typ -16 dBm; **minimum LNA gain: min +10, typ +20 dBm**. The table does not say which PGA setting these hold for.
* **Not in the datasheet:** an input 1 dB compression point (P1dB) of the receiver, the input level at ADC full scale, and a gain-versus-input-level table. (A rule of thumb P1dB about IIP3 - 10 dB would be an estimate, not a datasheet value.) Noise figure (Table 7, p. 11): 4.5 dB typ at maximum LNA gain (max 7), 6.5 typ at maximum - 6 dB (max 9), 38 typ at minimum LNA gain (max 40). RX gain range 70 dB in 2 dB steps (p. 11); the LNA alone has a 48 dB range (section 3.6.2, p. 19). Check: the register fields below add up to 48 + 30 = 78 dB, not 70.
* **Gain registers, RXFE1 (0x0C, p. 34):** `rx_lna_gain` bits 7-5: 001 = G1 highest gain (reset value), 010 = G1 - 6 dB, 011 = -12 dB, 100 = -24 dB, 101 = -36 dB, 110 = -48 dB (000 and 111 not used). `rx_pga_gain` bits 4-1: gain = lowest gain + 2 dB x value (reset 0x0F, i.e. +30 dB above the lowest PGA gain; the absolute PGA gain is not given). **`rx_zin_200` bit 0: reset 1 = 200 ohm input impedance, 0 = 50 ohm** (section 3.6.2, p. 19 and p. 34); the HAT's 50 ohm filter X1 needs the 50 ohm setting.
* **What it means for the link plan:** at the highest LNA gain the datasheet only supports linear operation well below -23 dBm typ IIP3 (a signal at the IIP3 level is not usable), and the absolute limit is +6 dBm. A level of the partner's TQP3M9036 chain at the RX port must therefore be brought below the maximum (+6 dBm) with margin by the attenuators, and in practice to a level at which LNA gain G2 to G6 keep the chip linear (G6 = minimum gain, IIP3 typ +20 dBm). The needed attenuation is not computable until the TQP3M9036 gain and output level are known (datasheet to come). The pass level for the chosen gain must be measured (bench plan, RX level step), not taken from this section.

# H3 datasheet notes for full-duplex 192 kS/s I2S (task 0064)

Source: `docs/manuals/Allwinner_H3_Datasheet_V1.2.pdf` (Revision 1.2) and the NanoPi NEO Core schematic V1.1 for the pins. Method: `pdftotext` to a scratch folder, `grep`, then reading only the hits; the PDF is not tracked and not copied. Page numbers are the printed manual pages (the printed number equals the PDF page number, checked at p. 523). "not found" means the manual has nothing; "(not from the manual)" marks anything added from elsewhere. Earlier notes: `docs/hardware/sx1255-interface.md` sections 4a to 4c (not repeated).

## Answer table

| question | answer (own words) | page / section |
|---|---|---|
| Start phase: is the first slot after enable sent or received at the next LRCK edge or at once? | **not found.** The manual only says: set TXEN / RXEN, "after that" set GEN. No text on the first LRCK edge, on slot 0 at start, or on start alignment. The one-slot shift seen in task 0063 is not explained by the manual. | 8.6.5.3, p. 527 |
| Enable order | TXEN (bit 2) and RXEN (bit 1) first, then GEN (bit 0). Disable: write GEN = 0. "A disable on this bit overrides any other block or channel enables." The counters TXCNT / RXCNT are plain sample counters, with no start function. | p. 527, 529, 537 |
| Init before use | Clear GEN, TXEN, RXEN; flush both FIFOs (FCTL bits 25:24); write 0 to TXCNT and RXCNT. | 8.6.5.1, p. 527 |
| FIFO content at start / stop | **not found** beyond the flush and counter clear above. Nothing on whether the TX FIFO is emitted, held or discarded when GEN falls, or on RX data after stop. | - |
| Left / right and slot 0 | In I2S, left-justified and right-justified: LRCK_POLARITY 0 = "Left channel when LRCK is low", 1 = left when LRCK is high. In PCM mode the bit chooses the edge at which the sync is asserted. The timing figures number slots 0, 2, 4, 6 on the left half and 1, 3, 5, 7 on the right half (8-slot TDM), so slot 0 is left. First word written to TXFIFO / read from RXFIFO is the left sample. | FMT0 p. 530; figs 8-9 to 8-12 p. 525-526; p. 533, 536 |
| I2S vs left-justified | One field, CTL MODE_SEL: 0 PCM, 1 "Left mode", 2 right-justified. In mode 1 the data offset (TXn_OFFSET / RX_OFFSET) decides: offset 0 = left-justified, offset 1 = I2S. In mode 0: offset 0 = DSP_B, offset 1 = DSP_A. | CTL p. 529 |
| Slave mode | CTL BCLK_OUT (bit 18) and LRCK_OUT (bit 17): 0 = input, 1 = output. Reset value is 1 and 1, so the reset state is **master**; slave needs both cleared. Feature list: "Support Master / Slave mode". **No** limit on the external BCLK, no resynchronisation text, no latency, no setup / hold. Only figures: "clock up to 100MHz" and sample rate "from 8KHz to 192KHz". | CTL p. 528; features p. 523 |
| LOOP bit | CTL bit 3. "When set '1', connecting the SDO0 with the SDI." Nothing more. | p. 529 |
| DMA interrupt | One interrupt for all 12 channels: number 82, "DMA channel interrupt". Per-channel pending bits sit in two shared registers. | p. 190, 193-198, 208 |
| DRQ ports | I2S/PCM0 RX = source port 3; I2S/PCM0 TX = destination port 3. | Table 4-1, p. 191 |
| GIC affinity | **not found.** The GIC chapter lists sources and says "refer to the GIC PL400 technical reference manual". No target-CPU or distribution text. | 4.12, p. 206-209 |
| I2S0 interrupt | number 45 ("I2S/PCM-0"). | p. 207 |
| Audio PLL | `PLL_AUDIO = (24 MHz * N) / (M * P)`; reset 0x00035514 gives 24.571 MHz ("Its default is 24.571MHz"). Settings for exactly 24.576 or 22.5792 MHz: not found (the I2S chapter only says the PLL gives those two clocks). | 4.3.5.2, p. 93; 8.6.2.2, p. 524 |
| I2S timing table | **not found.** Chapter 9 has absolute maximum, operating conditions, DC characteristics, oscillator and power sequence only. No AC table for I2S. | ch. 9, p. 607-; DC p. 609 |

## (a) I2S/PCM registers (I2S0 base 0x01C22000; I2S1 0x01C22400; I2S2 0x01C22800 for HDMI)

All 32 bit. List on p. 528, descriptions p. 528-541.

| offset | name | reset | what |
|---|---|---|---|
| 0x00 | CTL | 0x00060000 | control |
| 0x04 | FMT0 | 0x00000033 | frame / slot format |
| 0x08 | FMT1 | 0x00000030 | MSB/LSB first, sign extend, companding |
| 0x0C | ISTA | 0x00000010 | interrupt status (TXE bit 4 set at reset) |
| 0x10 | RXFIFO | 0 | read: one sample, left first |
| 0x14 | FCTL | 0x000400F0 | FIFO control |
| 0x18 | FSTA | 0x10800000 | FIFO status |
| 0x1C | INT | 0 | DRQ and interrupt enables |
| 0x20 | TXFIFO | 0 | write: one sample, left first |
| 0x24 | CLKD | 0 | MCLK / BCLK divider |
| 0x28 | TXCNT | 0 | TX sample counter |
| 0x2C | RXCNT | 0 | RX sample counter |
| 0x30 | CHCFG | 0 | slot counts, Hi-Z options |
| 0x34 + n*4 | TXnCHSEL (n = 0..3) | 0 | TX slot count, offset, enables |
| 0x44 + n*4 | TXnCHMAP (n = 0..3) | 0 | TX slot to sample mapping |
| 0x54 | RXCHSEL | 0 | RX slot count and offset |
| 0x58 | RXCHMAP | 0 | RX slot to sample mapping |

Manual defect: the list on p. 528 calls the register at 0x34 "TX0CHCFG" and prints "TX0CHMAP" four times for 0x44..0x50. The descriptions (p. 538-539) give `TXnCHSEL` at 0x34 + n*4 and `TXnCHMAP` at 0x44 + n*4; those names are used here.

**CTL (0x00, p. 528-529).** Bit 18 BCLK_OUT (1 = output, reset 1). Bit 17 LRCK_OUT (reset 1). Bit 16 LRCKR_OUT (reset 0). Bit 8 SDO0_EN (0 = Hi-Z, reset 0; no enables for SDO1..3 are described). Bit 6 OUT Mute (1 = force DOUT to 0). Bits 5:4 MODE_SEL. Bit 3 LOOP. Bit 2 TXEN, bit 1 RXEN, bit 0 GEN. Bits 11, 10, 9 are listed with no description.

**FMT0 (0x04, p. 530-531).**
* Bit 31 SDI_SYNC_SEL (0 = SDI uses LRCK, 1 = LRCKR). Bit 30 LRCK_WIDTH (PCM mode only: 0 = 1 BCLK, 1 = 2 BCLK).
* Bits 29:20 LRCKR_PERIOD and 17:8 LRCK_PERIOD: "N+1" BCLKs. In I2S / LJ / RJ mode this is the BCLK count of **each** channel; in PCM mode it is left plus right. Example in the manual: 7 = 8 BCLK.
* Bit 19 LRCK_POLARITY. Bit 7 BCLK_POLARITY (0 = drive on falling edge, sample on rising edge). Bit 3 EDGE_TRANSFER (0 = SDO drive and SDI sample on different edges, 1 = same edge).
* Bits 6:4 SR (sample resolution) and 2:0 SW (slot width): 1 = 8, 2 = 12, 3 = 16, 4 = 20, 5 = 24, 6 = 28, 7 = 32 bit. Reset 3 (16 bit) for both.

**FMT1 (0x08, p. 531-532).** Bit 7 RX MLS, bit 6 TX MLS (0 = MSB first). Bits 5:4 SEXT (reset 3 = "Transfer 0 after each sample in each slot"; 0 = zeros or audio gain padding at the LSB; 1 = sign extension at the MSB). Bits 3:2 RX_PDM, 1:0 TX_PDM (0 linear PCM, 2 u-law, 3 A-law).

**ISTA (0x0C, p. 532-533).** Write 1 to clear. Bit 6 TXU (TX underrun), 5 TXO (TX overrun), 4 TXE (TX FIFO below trigger level; self-clears), 2 RXU, 1 RXO, 0 RXA (RX above trigger level; self-clears).

**FCTL (0x14, p. 533-534).**
* Bit 31 HUB_EN (audio hub enable; no more text).
* Bit 25 FTX: write 1 to flush the TX FIFO, self-clears. Bit 24 FRX: same for RX. No rule on when a flush is allowed beyond the init sequence of p. 527.
* Bits 18:12 TXTL: TX empty trigger level for interrupt and DMA request, "Trigger Level = TXTL"; reset 0x40 (64 of 128 words).
* Bits 9:4 RXTL: "Trigger Level = RXTL + 1"; reset 0xF (16 of 64 words).
* Bit 2 TXIM (valid data at MSB or LSB of the TX register). Bits 1:0 RXOM (0 zeros at LSB, 1 sign extension, 2 high half-word, 3 low half-word sign-extended). They decide how a 24 bit sample sits in the 32 bit word.

**FSTA (0x18, p. 534).** Bit 28 TXE (room for at least one word). Bits 23:16 TXE_CNT free words (reset 0x80 = 128). Bit 8 RXA. Bits 6:0 RXA_CNT words available.

**INT (0x1C, p. 535).** Bit 7 TX_DRQ (TX FIFO empty DRQ enable). Bit 6 TXUI_EN, 5 TXOI_EN, 4 TXEI_EN. Bit 3 RX_DRQ ("RXFIFO DMA Request line is asserted if Data is available in RX FIFO"). Bit 2 RXUI_EN, 1 RXOI_EN, 0 RXAI_EN. All reset 0.

**CLKD (0x24, p. 536-537).**
* Bit 8 MCLKO_EN: "Whether in Slave or Master mode, when this bit is set to 1, MCLK should be output." (Not needed for the SX1255, which has its own crystal.)
* Bits 7:4 BCLKDIV "BCLK Divide Ratio from PLL2" and bits 3:0 MCLKDIV "MCLK Divide Ratio from PLL2 Output", same table: 1 = /1, 2 = /2, 3 = /4, 4 = /6, 5 = /8, 6 = /12, 7 = /16, 8 = /24, 9 = /32, 10 = /48, 11 = /64, 12 = /96, 13 = /128, 14 = /176, 15 = /192; 0 reserved.
* A slave-mode limit on the divider or clocks: **not found**.

**TXCNT / RXCNT (0x28 / 0x2C, p. 537).** Count samples put into the TX FIFO (DMA or host) and written into the RX FIFO. Writable to any value at any time; counting continues from it.

**CHCFG (0x30, p. 537-538).** Bit 9 TX_SLOT_HIZ (1 = Hi-Z for the last half BCLK of each slot). Bit 8 TXn_STATE (0 = level 0 in slots not transferred, 1 = Hi-Z). Bits 6:4 RX_SLOT_NUM and 2:0 TX_SLOT_NUM: "0: 1 channel or slot ... 7: 8 channels or slots", the count between CPU / DMA and the FIFO. Reset 0 means **1 slot**; stereo needs 1 (= 2 slots).

**TXnCHSEL (p. 538).** Bits 13:12 TXn_OFFSET (data offset to LRCK in BCLKs; 0 = none). Bits 11:4 TXn_CHEN (one enable per slot, bit 4 = slot 0). Bits 2:0 TXn_CHSEL (slot count, 0 = 1 ... 7 = 8). Reset 0: **no slot enabled**.

**RXCHSEL (0x54, p. 540).** Bits 13:12 RX_OFFSET, bits 2:0 RX_CHSEL (slot count). **No** per-slot enable for RX.

**TXnCHMAP / RXCHMAP (p. 539-541).** One 3 bit field per slot: bits 2:0 slot 0, 6:4 slot 1, 10:8 slot 2, up to 30:28 slot 7. The value 0 to 7 is "1st sample ... 8th sample", that is which sample of the FIFO group goes to (or comes from) that slot. Reset 0 for all fields: **every slot maps to the 1st sample**. At reset, slots 0 and 1 would both carry sample 0. For distinct I and Q, slot 1 must be set to 1. The manual gives no example. (RX_CH1_MAP is described with the typo "TX Channel1 Mapping".)

## (b) DMA controller (chapter 4.11, p. 190-205)

* Base 0x01C02000 (memory map p. 85 area, list p. 192). 12 channels; channel N registers at 0x100 + N*0x40.
* Interrupt number **82**, "DMA channel interrupt" (p. 208). All 12 channels share this one line. The cause is read from DMA_IRQ_PEND_REG0 (0x10, channels 0-7) and REG1 (0x14, channels 8-11); enables in DMA_IRQ_EN_REG0 / REG1 (0x00, 0x04). Three events per channel: half package, package end, queue end.
* Descriptor based: source, destination, byte count, parameter, link; link value 0xfffff800 ends the chain; "The configuration must be word-aligning."
* DMA_CFG_REG (+0x0C, p. 203-204): data width 8, 16, 32 or **64** bit (source and destination); burst length 1, 4, 8 or **16**; address mode linear or IO; 5 bit DRQ type per side. The fields are labelled "RO" although they configure the channel (a manual defect).
* DMA_PARA_REG (+0x1C): WAIT_CYC. DMA_PAU_REG (+0x04): pause.
* Burst against FIFO size: the manual states no link between burst length, trigger level and FIFO size. Burst 16 words fits both FIFOs; RXTL + 1 = 16 and TXTL = 64 are the reset trigger levels. This is arithmetic, not a manual statement.
* DMA_AUTO_GATE_REG (0x28): bit 0 channel circuit, bit 1 common circuit, bit 2 MCLK interface; 0 = auto gating enabled.
* "SRAM or DRAM DRQ signal is always high."

**DRQ table 4-1 (p. 191)**, source / destination (same port number both ways):

| port | source | destination |
|---|---|---|
| 0, 1 | SRAM, SDRAM | SRAM, SDRAM |
| 2 | none | OWA_TX |
| 3 | I2S/PCM 0_RX | I2S/PCM 0_TX |
| 4 | I2S/PCM 1_RX | I2S/PCM 1_TX |
| 5 | NAND | NAND |
| 6, 7, 8, 9 | UART0..UART3 RX | UART0..UART3 TX |
| 15 | Audio Codec | Audio Codec |
| 17 to 20 | USB OTG device EP1 to EP4 | same |
| 23, 24 | SPI0_RX, SPI1_RX | SPI0_TX, SPI1_TX |
| 27 | none | I2S/PCM 2_TX |

Ports 10-14, 16, 21, 22, 25, 26, 28-30 are blank or "/". TWI, EMAC, SD/MMC and the thermal sensor are not in the table.

## (c) Interrupt numbers (chapter 4.12, p. 206-209)

The manual's "Interrupt number" counts the 16 SGIs and 16 PPIs first, so peripherals start at 32 (UART0 = 32). The GIC has 16 SGIs, 16 PPIs and 125 SPIs (p. 58). The number a device tree writes as SPI is the manual number minus 32 (not from the manual).

| source | manual number |
|---|---|
| UART0 / 1 / 2 / 3 | 32 / 33 / 34 / 35 |
| TWI0 / 1 / 2 | 38 / 39 / 40 |
| PA_EINT / PG_EINT | 43 / 49 |
| OWA | 44 |
| I2S/PCM-0 / -1 / -2 | 45 / 46 / 47 |
| Timer 0 / 1, Watchdog | 50 / 51 / 57 |
| Audio codec | 61 |
| Thermal sensor (THS) | 63 |
| DMA | 82 |
| SD/MMC0 / 1 / 2 | 92 / 93 / 94 |
| SPI0 / SPI1 | 97 / 98 |
| USB OTG device / OTG EHCI0 / OTG OHCI0 | 103 / 104 / 105 |
| USB EHCI1, OHCI1, EHCI2, OHCI2, EHCI3, OHCI3 | 106 to 111 |
| EMAC | 114 |

GIC base: distributor 0x01C80000 + 0x1000, CPU interface 0x01C80000 + 0x2000 (memory map, p. 85). Affinity and distribution to CPUs: **not found**.

## (d) Clock and reset (CCU base 0x01C20000)

* **PLL_AUDIO_CTRL_REG** (0x0008, p. 93). Bit 31 PLL_ENABLE. Bit 28 LOCK (1 = "stable"). Bit 24 PLL_SDM_EN (then only the low 4 bits of N count). Bits 19:16 POSTDIV P (P = field + 1, 1..16). Bits 14:8 N (field + 1, 1..128). Bits 4:0 PREDIV M (field + 1, 1..32). Formulas: `PLL_AUDIO = 24 MHz * N / (M * P)`; `PLL_AUDIO(8X) = 24 MHz * N * 2 / M`; (4X) = (8X)/2; (2X) = (4X)/2. "The PLL output clock must be in the range of 20MHz~200MHz." Reset 0x00035514 = N 86, M 21, P 4 = 24.571 MHz.
* N / M / P for 24.576 and 22.5792 MHz: **not found** (formula only). Pattern register `PLL_AUDIO_PAT_CTRL_REG` (0x0284, p. 131: sigma-delta enable, spread mode, wave step, frequency, wave bottom) exists; its use for audio rates is not described.
* Lock time: `PLL_STABLE_TIME_REG0` (0x0200, p. 125), 16 bit, unit us, reset 0xFF (255 us): "When any PLL (except PLL_CPU) is enabled or changed, the corresponding PLL lock bit will be set after the PLL STABLE Time." Sequence in 8.6.5.1: reset the PLL with PLL_ENABLE, set the frequency, wait for LOCK, then open the module clock. PLL_AUDIO "dynamic frequency scaling is not supported" (p. 89).
* **I2S/PCM0_CLK_REG** (0x00B0, p. 115): bit 31 SCLK_GATING (max clock 200 MHz); bits 17:16 CLK_SRC_SEL: 00 = PLL_AUDIO(8X), 01 = PLL_AUDIO(8X)/2, 10 = PLL_AUDIO(8X)/4, 11 = PLL_AUDIO (the "1x" output). The text line "SCLK = Clock Source PLL_AUDIO/Divider M" has no M field. I2S1 at 0x00B4, I2S2 at 0x00B8.
* **Bus clock gating** BUS_CLK_GATING_REG2 (0x0068, p. 106): bit 12 I2S/PCM0, 13 I2S/PCM1, 14 I2S/PCM2 (1 = pass). DMA: BUS_CLK_GATING_REG0 bit 6 (p. 103).
* **Bus soft reset** BUS_SOFT_RST_REG3 (0x02D0, p. 137-138): bit 12 I2S/PCM0, 13 I2S/PCM1, 14 I2S/PCM2 (0 = assert, 1 = de-assert). DMA: BUS_SOFT_RST_REG0 (0x02C0, p. 134) bit 6 DMA_RST. Inconsistency: 8.6.5.1 (p. 527) says "bit[13:12]" for the I2S pair; the register tables give bit 12 = I2S0, bit 13 = I2S1.
* Slave-mode clock path (external BCLK / LRCK resynchronised? latency? maximum input frequency?): **not found.** The block diagram (p. 524) shows PLL2 -> clock divide -> MCLK / BCLK -> engine and a SYNC block, with no text.

## (e) Pins

Port controller base 0x01C20800. PA_CFG2_REG (0x08, p. 319-320), pin table p. 74:

| pin | function 010 | function 011 | other |
|---|---|---|---|
| PA18 | PCM0_SYNC (LRCK / WS) | TWI1_SCK | 110 PA_EINT18 |
| PA19 | PCM0_CLK (BCLK) | TWI1_SDA | 110 PA_EINT19 |
| PA20 | PCM0_DOUT | SIM_VPPEN | 110 PA_EINT20 |
| PA21 | PCM0_DIN | SIM_VPPPP | 110 PA_EINT21 |

000 input, 001 output, 111 IO disabled (the reset value of all four fields). PA18 and PA19 therefore cannot be I2C1 and I2S0 at once. Naming: the port table calls PA19 "PCM0_CLK", chapter 2 (p. 79) names the signal PCM0_BCLK, and the I2S chapter pin list (p. 523) describes "PCMx_CLK" as the MCLK output. The NanoPi schematic names the net `PCM0_CLK/I2S0_BCK` on PA19, so PA19 is BCLK on this board.

NanoPi NEO Core schematic V1.1: SoC pins A13 / B14 etc. (PDF page 5); header pins (PDF page 10): 15 = PCM0_SYNC / I2S0_LRCK (PA18), 17 = PCM0_CLK / I2S0_BCK (PA19), 19 = PCM0_DOUT / I2S0_SDOUT (PA20), 21 = PCM0_DIN / I2S0_SDIN (PA21); 18 and 20 are UART0_RX / TX, 22 is VDD_5V. The text extract does not print the header's reference name; `sx1255-interface.md` calls it J2.

Pad control for port A (p. 321): PA_DRV0_REG (0x14, PA0-15, 2 bits per pin, reset 0x55555555 = level 1), PA_DRV1_REG (0x18, PA16-21, reset 0x00000555 = level 1), levels 0 to 3; the manual gives no mA per level. PA_PULL0_REG (0x1C) and PA_PULL1_REG (0x20, PA16-21), 2 bits per pin: 00 off, 01 pull-up, 10 pull-down, reset 0. DC table (p. 609): VIH min 0.7 * VCC_IO, VIL max 0.3 * VCC_IO, VOH min VCC_IO - 0.2 V, VOL max 0.2 V, internal pull resistors 50 / 100 / 150 kOhm. **I2S timing (setup / hold, BCLK period): not found.**

## (f) Other points for full-duplex 192 kS/s

* Features (p. 523): master / slave, "up to 8 slots", slot width 8 to 32 bit, 8 to 192 kHz, "One 128 x 32-bit width FIFO for data transmit, one 64 x 32-bit width FIFO for data receive". 64 RX words = 32 stereo frames = 167 us at 192 kHz (as in 4b).
* TX and RX share one GEN bit, one BCLK and one LRCK. What a TXEN or RXEN write does to a link that is already running (start alignment): not found.
* SDI_SYNC_SEL (FMT0 bit 31) lets SDI use a second frame clock LRCKR; LRCKR_OUT and LRCKR_PERIOD belong to it. Not described further; keep the reset values for a shared WS.
* **Errata or known issues for I2S: not found.** The datasheet has no errata chapter. "Slave" appears only in the feature list, the CTL bits and the MCLKO_EN note.
* 8.6.5.2 (p. 527) says "you can only configure I2S/PCM of master and slave though the I2C" (sic; the text seems to mean the register setup, not the I2C bus) and that the module supports "three methods to transfer the data" but names only DMA.
* 24 bit samples and 24 bit slots are supported (SR = 5, SW = 5); SEXT chooses zero padding or sign extension inside a wider slot. LRCK_PERIOD must equal the slot width (24 or 32) for a half frame (arithmetic, not from the manual).

## Open points for the owner

1. First slot after enable and the L/R shift (task 0063 / 0064): the manual is silent. Remaining routes: the driver's start path and register dumps (task 0064 item 2).
2. TXnCHMAP / RXCHMAP reset: all slots map to sample 0. Check what the driver writes for slot 1; a missing mapping would show as a duplicated left channel, not as a swap.
3. Slave-mode input limits and I2S timing: not in this datasheet. Question for Semtech is already in section 7 of `sx1255-interface.md`.

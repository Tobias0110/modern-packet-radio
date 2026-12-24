# SX1255 mode B2: rate and slot options (task 0067 item 1, 2026-11-15)

Existing: `sx1255-interface.md` section 3 (first rate table, slot = R / 8 for one divider), `sxxcvr-notes.md` (b), (c), (e), `h3-manual-notes.md`, `image/nanopi/i2s/*.dts`. New: all (R, clk_div) combinations with the H3 slot widths, the ratio to the core rate, and the three bench candidates with their numbers.
Status: arithmetic from the datasheet plus read-only notes; **nothing measured**. The core rate is 226.4 kS/s and the plan is 192 kS/s at the device (CLAUDE.md). This page recommends; **the bench decides the rate**.

## 1. How the slot width follows from R and clk_div
* Datasheet SX1255 Rev 3.0: fs = XTAL / R, R = MANT x 3^m x 2^n, MANT 8 (set 1) or 9 (set 2), m 0/1, n 0..6 (p. 29-30; Tables 13/14 p. 30). Register 0x13 `DIG_BRIDGE` bit 7 = set, bit 6 = m, bits 5:3 = n (p. 36).
* BCLK (`CLK_OUT`) = XTAL / clk_div. Register 0x12 `IISM` bits 3:0, divisors **1, 2, 4, 8, 12, 16, 24, 32, 48** (codes 0000..1000, p. 36). Bits 5:4 = 10 is B2.
* B2: one I/Q sample per WS period (p. 30). One frame = R / clk_div BCLK, two slots (I, Q): **slot width = R / (2 clk_div)**.
* Check: I parsed Tables 17 and 18 (p. 32, all 2 x 14 x 9 = 252 cells): every cell equals R / (2 clk_div) when this is an integer from 8 to 32, otherwise "NA" (the chip refuses and sets `IISM_status_flag`, 0x13 bit 1). sxxcvr: R = 256, div 4 gives 32 bit (runs); R = 192, div 4 gives 24 bit. **The relation holds; no deviation.**
* XTAL: datasheet 32 to 36.864 MHz (p. 13, Table 19 p. 37); 36 MHz typical; "other frequencies between 32 and 36.9 MHz can be used with any factor" (p. 30). 38.4 MHz is outside, used by sxxcvr.
* The H3 offers slot widths 8, 12, 16, 20, 24, 28, 32 bit (`h3-manual-notes.md`: FMT0 SW). RX FIFO 64 x 32 bit, TX FIFO 128 x 32 bit; one FIFO word per slot whatever the slot width. So **64 words = 32 stereo frames** (RX); TX 128 words = 64 frames.

## 2. All valid combinations that the H3 can take
Chip-valid combinations: 252 cells of Tables 17/18 minus the NA ones; those with an H3 slot width and fs of 96 to 300 kS/s at one of the three crystals are below (14 rows, all set 1 except one). Not listed: other rates (40 more combinations at 18 to 2133 kS/s, and all set-2 combinations with 9, 18, 27 bit: 18 and 27 bit are no H3 slot widths, so R = 144 / 216 / 108 with div 4 or 2 can **not** be used on the H3 at any crystal). Slot widths 8 and 12 bit give fewer bits than the 13-bit ADC output, listed only for completeness.
"ALSA": `sun4i-i2s` takes the standard rates up to 192 kHz; a plain 144000 or 250000 request is probably refused (driver rate switch not re-read here), so the sxxcvr "dummy rate" (always 192000 to ALSA, real rate from register 0x12/0x13; `sxxcvr-notes.md` (b)) is needed. Slave mode needs `mclk-fs` only. ALSA durations are then wrong by real/dummy rate; the I/O layer counts frames itself.

| R (set) | div | slot | fs kS/s: 32.000 / 36.864 / 38.4 MHz | BCLK MHz | L/M = 226400/fs | ALSA at 36.864 | evidence |
|---|---|---|---|---|---|---|---|
| 128 (1) | 2 | 32 | 250 / 288 / 300 | 16 / 18.432 / 19.2 | 566/625 ; 283/360 ; 283/375 | dummy | sxxcvr runs (at its 32 and 38.4 MHz) |
| 256 (1) | 4 | 32 | 125 / 144 / 150 | 8 / 9.216 / 9.6 | 1132/625 ; 283/180 ; 566/375 | dummy | sxxcvr runs (32, 38.4 MHz; 36.864 not used by it) |
| 192 (1) | 4 | 24 | 166.667 / 192 / 200 | 8 / 9.216 / 9.6 | 849/625 ; 283/240 ; 283/250 | direct | sxxcvr: failed |
| 384 (1) | 8 | 24 | 83.333 / 96 / 100 | 4 / 4.608 / 4.8 | 1698/625 ; 283/120 ; 283/125 | direct | sxxcvr: failed |
| 128 (1) | 4 | 16 | 250 / 288 / 300 | 8 / 9.216 / 9.6 | 566/625 ; 283/360 ; 283/375 | dummy | none |
| 256 (1) | 8 | 16 | 125 / 144 / 150 | 4 / 4.608 / 4.8 | 1132/625 ; 283/180 ; 566/375 | dummy | none |
| 384 (1) | 12 | 16 | 83.333 / 96 / 100 | 2.667 / 3.072 / 3.2 | 1698/625 ; 283/120 ; 283/125 | direct | none |
| 192 (1) | 8 | 12 | 166.667 / 192 / 200 | 4 / 4.608 / 4.8 | 849/625 ; 283/240 ; 283/250 | direct | none |
| 288 (2) | 12 | 12 | 111.111 / 128 / 133.333 | 2.667 / 3.072 / 3.2 | 2547/1250 ; 283/160 ; 849/500 | dummy | none |
| 384 (1) | 16 | 12 | 83.333 / 96 / 100 | 2 / 2.304 / 2.4 | 1698/625 ; 283/120 ; 283/125 | direct | none |
| 128 (1) | 8 | 8 | 250 / 288 / 300 | 4 / 4.608 / 4.8 | 566/625 ; 283/360 ; 283/375 | dummy | none |
| 192 (1) | 12 | 8 | 166.667 / 192 / 200 | 2.667 / 3.072 / 3.2 | 849/625 ; 283/240 ; 283/250 | direct | none |
| 256 (1) | 16 | 8 | 125 / 144 / 150 | 2 / 2.304 / 2.4 | 1132/625 ; 283/180 ; 566/375 | dummy | none |
| 384 (1) | 24 | 8 | 83.333 / 96 / 100 | 1.333 / 1.536 / 1.6 | 1698/625 ; 283/120 ; 283/125 | direct | none |

Facts from the table: (a) **192 kS/s with 32-bit slots does not exist** (it needs div 3); 192 kS/s needs 24-bit slots (or 16 / 12 / 8 bit). (b) 226.4 kS/s: only R = 144 at 32.6016 MHz (18-bit slot, not an H3 width); R = 128 would need 28.98 MHz, below the XTAL range: no combination. (c) sxxcvr's 24-bit failures: R = 384 div 8, 192 div 4 (our plan), 96 div 2, 48 div 1, and 16 bit with R = 32 div 1.

## 3. The three bench candidates (order of task 0067)
All at 36.864 MHz except (3). Register values are derived from p. 36 with `IISM_truncation` = 1 as in sxxcvr (not measured).
| | (1) 192 kS/s, R = 192, div 4 | (2) 144 kS/s, R = 256, div 4 | (3) 250 kS/s, XTAL 32.000, R = 128, div 2 |
|---|---|---|---|
| slot / frame | 24 bit / 48 BCLK | 32 bit / 64 BCLK | 32 bit / 64 BCLK |
| registers 0x12 / 0x13 | 0x22 / 0x5C | 0x22 / 0x2C (sxxcvr's values) | 0x21 / 0x24 |
| BCLK = I2S bit rate per line | 9.216 MHz | 9.216 MHz | 16 MHz |
| DMA period 128 frames | 0.667 ms | 0.889 ms | 0.512 ms |
| RX FIFO, 64 words = 32 frames | 167 us | 222 us | 128 us (TX FIFO 128 words: 333 / 444 / 256 us) |
| ALSA rate | 192000 direct | dummy 192000 (144000 probably refused) | dummy 192000, real rate above the 192 kHz limit |
| overlay | `sx1255-i2s0.dts` as is: `dai-tdm-slot-width = <24>`, `mclk-fs = <128>` | `dai-tdm-slot-width = <32>` (as `sx1255-i2s0-loopback.dts`), `mclk-fs = <128>` | same as (2); BCLK 16 MHz in slave mode is untested (manual: "clock up to 100 MHz") |
| evidence | sxxcvr: failed | sxxcvr's register values; its XTAL 36.864 not used | sxxcvr lists 250 kS/s at 32 MHz (early boards) |
| core adapter | 283/240 | 283/180 | 566/625 |
The loopback overlay (32-bit slots, H3 master) proves only the DMA and the 32-bit slot path; the main overlay `sx1255-i2s0.dts` is the 24-bit one. With slot 24 the driver's BCLK check passes (24.576 MHz / 192 kHz / 24 / 2 = 2, `sx1255-interface.md` 4a); with 32 bit it is 2 as well. mclk-fs 128 is not valid for 12 and 20-bit slots (quotient 5 and 3 not in the divider list: arithmetic, driver not re-read).

**Better combination?** None for the target. One variant is worth a line: **(2b) R = 256, div 8, 16-bit slots, 144 kS/s**, BCLK 4.608 MHz, 32 BCLK per frame, DMA period and adapter as (2). It halves the bit rate (easier on wires and a breakout), and 16 bit is above the 13-bit RX resolution (datasheet pp. 11, 19, 34 as quoted in `sx1255-interface.md` section 1; the ADC text says 13 bit after decimation by an external processor, so mode B is not stated: check on the bench); the TX DAC gives "8 bits of resolution in a 500 kHz bandwidth" (p. 17). No evidence for it; try it only if (2) fails at the pins. For the rates above 192 kS/s (250, 288, 300) the larger bandwidth gains nothing: the signal is 34 kHz wide.

## 4. Contradictions found (not resolved)
1. Datasheet: the list of tables (front matter) names Table 17 = 2nd set and Table 18 = 1st set, the body (p. 32) the reverse; two tables carry the label "Table 15". I used the body labels; the arithmetic (R / (2 div), cells match) decides for the body.
2. Datasheet column heading "CLK_OUT / XTAL" in Tables 15-18 contains the **divisors** (XTAL / CLK_OUT, as register 0x12 says); `sx1255-interface.md` section 3 and `sx1255-loopback-notes.md` copy the inverted wording.
3. `sx1255-interface.md` section 3 gives slot = R / 8 (valid only for div 4) and lists 18-bit and 27-bit slots without saying that the H3 has no such slot widths; `sxxcvr-notes.md` (b) says it. Corrections: see the reply of this task (section 3 proposal).
4. `sx1255-interface.md` 4a calls the 250 kS/s row "not accepted by the driver"; sxxcvr's dummy rate suggests that it can pass `hw_params` in slave mode (not tested). Both are open.
5. Datasheet p. 24 (only mode A implemented) against sxxcvr's three years of B2 (already in `sxxcvr-notes.md`).
6. The task text says the loopback overlay already uses 32-bit slots; true, but the main overlay `sx1255-i2s0.dts` uses 24.

## 5. Update 58: the first board runs XTAL 38.4 MHz (candidate 4)
The HAT with PA (`hat-with-pa-review.md`) has a 38.4 MHz TCXO; the owner starts with it. The 38.4 MHz column of the table in section 2 applies: **candidate (4) = 150 kS/s, R = 256, clk_div 4, 32-bit slots, registers 0x12 = 0x22 / 0x13 = 0x2C** (identical to candidate 2 in the registers, XTAL 38.4 instead of 36.864 MHz), BCLK 9.6 MHz, adapter 566/375, ALSA dummy rate 192000, overlay as candidate 2. Evidence: sxxcvr runs exactly this at 38.4 MHz. 192 kS/s needs R = 200, which does not exist (R = MANT x 3^m x 2^n with MANT 8 or 9); 200 kS/s (R = 192, 24-bit) is the sxxcvr failure class. Order for the bench: (4) on the board as built, then (1) 192 kS/s or (2) 144 kS/s after the si5351 gives 36.864 MHz. Datasheet range: 38.4 MHz is outside 32-36.864 MHz (bench step 1 tests the lock).
**Adapters for these rates (task 0068 item 2, `analysis/results/rate_adapter_0067/report.md`):**
| rate | adapter (16 taps per phase) | TX adapter cost (scaled) | D1 at the 99.99 % | chip decimator must reject (>= 91 dB final, 62 dB today) |
|---|---|---|---|---|
| 150 kS/s (candidate 4, as built) | 566/375, cut-off 52 kHz; all requirements with >= 10 dB margin, all bursts decode | 2.8 % | 7.0 ms | 133 ... 167 kHz |
| 200 kS/s (38.4 MHz, 24-bit) | 283/250, cut-off 52 kHz; same | 3.7 % | 7.3 ms | 183 ... 217 kHz |

# SX1255 as the radio of the final modem: interface to the SoC (planning update 51, 2026-11-08)

Status: **analysis of the datasheet and of public prior art; nothing is measured yet.** Datasheet: Semtech SX1255 Rev 3.0, October 2013 (owner copy in `docs/manuals/`, not committed; page numbers below are its pages). Prior art looked at (idea only, no code, no design files copied): the LinHT hardware of the M17 project (https://github.com/M17-Project/LinHT-hw, article https://m17project.org/2025/11/20/linht-complete-m17-transceiver/) and the M17 SX1255 PMOD board (https://m17project.org/2025/06/11/sx1255-pmod-boards/).
Target of the final hardware (owner, 2026-11-08): **SX1255 on 70 cm (2 m later through external mixers) connected to an Allwinner H3 (NanoPi class) through I2S; no USB SDR in the final hardware.** The C++ core stays independent of it (adapters, `docs/cpp-port/threading-model.md`); USB SDRs (Lime, HackRF, RTL-SDR) are for PCs.

## 1. What the datasheet gives us
| item | value | page |
|---|---|---|
| frequency range | 400-510 MHz (70 cm fits; 2 m needs external mixers) | 1, 10 |
| baseband bandwidth | at most 500 kHz per direction (1 MHz RF double sideband) | 6, 17, 20 |
| duplex | half or full; separate TX and RX PLLs and carrier registers | 1, 6, 33 |
| RX | zero-IF, 5th-order sigma-delta ADC, **13 bit after decimation**; noise figure 4.5 dB typ (max gain), gain range 70 dB in 2 dB steps by SPI (LNA 0 to -48 dB in 6 dB steps, PGA -24 to +6 dB); IIP3 -23 dBm at max gain, +20 dBm at min gain | 11, 19, 34 |
| TX | 8-bit DAC, max +7 dBm, P1dB +5 dBm; **TX EVM "tbd"**; LO leakage **-8 dBc before DC-offset calibration** | 11, 17 |
| I/Q errors | gain mismatch 0.5 dB typ (1 dB max), phase 0.5 deg typ (3 deg max) in RX, 1 deg typ (3 deg max) in TX: image about **30 dB typ, 24 dB at the maxima** | 11-12 |
| calibration help | **RF loopback** (TX driver to RX mixer) for RX/TX gain and phase mismatch and TX DC offset; digital loopback | 21-22, 35 |
| clock | one crystal or TCXO 32 to 36.864 MHz (36 MHz typical) feeds both PLLs and the decimator; `CLK_OUT` = XTAL / 1..48 | 13, 37, 36 |
| baseband interface | mode A: raw 1-bit sigma-delta streams at 32-36 MS/s; mode B: on-chip decimation / interpolation and sigma-delta, **B1** (I and Q on separate lines) and **B2** (plain I2S, I and Q multiplexed, WS polarity selects I or Q); the chip is the I2S master | 24-29 |
| full duplex in mode B | allowed, **decimation and interpolation factors must be identical** (same frame format both ways) | 29 |
| decimation | R = MANT x 3^m x 2^n, MANT 8 (set 1) or 9 (set 2), m 0/1, n 0..6; sample rate = XTAL / R; any XTAL between 32 and 36.9 MHz with any factor | 29-30 |
| SPI | 10 MHz max | 12, 23 |

**The datasheet contradicts itself on mode B.** Page 1 advertises "decimated I and Q under I2S format" and the register map has `iism_mode` (A / B1 / B2, page 36), but section 4.4.1 (page 24) says mode A "is the one which is implemented in the SX1255 circuit". Evidence from the field: LinHT sees the SX1255 as a sound device with I and Q as left and right channel (article above), and the M17 PMOD page says "the baseband interface is I2S compatible (full duplex)". The owner reads B2 as working on LinHT (the SoC of LinHT is an i.MX93 on a CompuLab module; no FPGA in the signal path is stated on the repository page). **Working assumption: B2 works. Confirmation: first bench contact (task 0061 item 5: what to ask / buy) or a written answer from Semtech.**

## 2. Decision: interface to the H3
| | **B2 (target)** | mode A + small FPGA / CPLD (fallback) |
|---|---|---|
| H3 sees | a standard full-duplex I2S codec (I = left, Q = right), ALSA capture / playback | an FPGA on I2S or SPI; the H3 cannot capture two 32 Mbit/s streams |
| extra parts | none | FPGA: CIC + half-band decimator, interpolator, 3rd-order sigma-delta TX modulator (datasheet p.38) |
| TX / RX alignment | same frame clock, **one sample counter for both** | same if the FPGA keeps it |
| risk | silicon (see above); H3 side (section 4) | cost, board area, FPGA firmware |
The core does not change either way: it takes sample blocks and gives sample blocks (`mdm_rx_push`, `mdm_tx_build`); everything below that is an adapter (`docs/cpp-port/threading-model.md`).

## 3. Sample-rate options (datasheet tables 13-18; B2 slot width = R / (2 x clk_div), clk_div = XTAL / CLK_OUT = 4 in every row below; all combinations and the H3 slot widths: `sx1255-rate-slot-options.md`, task 0067)
| XTAL | R | sample rate | slot | note |
|---|---|---|---|---|
| 36.864 MHz (common) | 192 (set 1, 8 x 3 x 2^3) | **192 kS/s** | 24 bit, BCLK 9.216 MHz | a standard audio format (192 kHz, 24 bit, stereo); 6.78 samples per symbol at 28.3 ksym/s, **adapter resamples to the core's 226.4 kS/s**; sxxcvr lists exactly this setting (R = 192, clk_div 4, 24-bit slots) as "did not work correctly" (`sxxcvr-notes.md` (c)): first bench test |
| 36.000 MHz | 144 (set 2, 9 x 2^4) | 250 kS/s | 18 bit, BCLK 9 MHz | **not usable on the H3: it has no 18-bit slot (8, 12, 16, 20, 24, 28, 32).** 250 kS/s with a usable slot is XTAL 32 MHz, R = 128, clk_div 2, 32-bit slots, BCLK 16 MHz (dummy-rate trick, untested); same rate as our RTL-SDR recordings |
| 36.000 MHz | 216 (set 2, 9 x 3 x 2^3) | 166.7 kS/s | 27 bit (no H3 slot width) | not usable on the H3; lower rate, resampler needed |
| 32.6016 MHz (custom TCXO) | 144 | 226.4 kS/s exactly | 18 bit (no H3 slot width) | no resampler, custom part, above 192 kHz, **and no H3 slot width** |
| 36.677 MHz (custom TCXO) | 216 | 169.8 kS/s = 6 samples per symbol | 27 bit (no H3 slot width) | no integer 8 samples per symbol, so the core's chain would change (ADR 0019, CLAUDE.md rule on the receiver rate) |
Recommendation for the first hardware: **192 kS/s at 36.864 MHz, resampler in the adapter**: no custom oscillator, a rate every audio stack knows, below the usual 192 kHz limit of I2S controllers (to be verified for the H3, item 4). The resampler cost (about 20 Mflop/s in the Python chain) is measured in task 0061. A single TCXO drives carrier and sample clock, so the clock offset in ppm is the same number for both (the carried clock-offset estimates of task 0054 still apply).

## 3a. Rate adapters: RX and TX (owner, 2026-11-10: option A, core stays at 226.4 kS/s)
In mode B the SX1255 decimation (RX) and interpolation (TX) use **identical factors**, so both directions run at the I2S rate (192 kS/s at 36.864 MHz). The core keeps 226.4 kS/s (8 samples per symbol; ADR 0019, CLAUDE.md rule), so the adapter converts in both directions:
| direction | conversion | status |
|---|---|---|
| RX | 192 -> 226.4 kS/s (283/240, 16 taps per phase, 4528-tap Kaiser prototype) | measured: 39.4 ms scalar / 32.6 ms NEON per second of input = 3.3 to 3.9 % of one core |
| TX | 226.4 -> 192 kS/s (240/283, 16 taps per output, 3840-tap Kaiser prototype, cut-off 56.5 kHz) | measured (task 0063 item 3a): 35.8 ms per s of output = 3.6 % of one core, scalar; requirements met with >= 13 dB margin (item 3b, `radio-interface-requirements.md`) |
Both adapters add a constant group delay (counted in `rx_latency_s` / `tx_latency_s` and in the ACK chain D1), a passband ripple, an EVM floor and, for TX, image and aliasing products that must stay under the spectral mask. Requirements: `radio-interface-requirements.md` section "Rate adapter requirements". Alternatives rejected on 2026-11-10: whole modem at 192 kS/s (non-integer 6.78 samples per symbol, large retest, saves about 3.5 % of a core on RX), custom 32.6016 MHz oscillator (226.4 kS/s exactly, but above the 192 kHz of the driver).

## 4. Open points on the H3 side (nothing verified; not in the repo)
* Which I2S controller does the NanoPi NEO Core bring to its header, on which pins (schematic of the board is needed; not in the repo)?
* Does the mainline `sun4i-i2s` driver accept the SoC as I2S **slave** (the SX1255 is master) at 192 kHz, 24 bit, stereo, full duplex? Which rates and slot widths does it list? (Claude Code reads the driver and the device tree: task 0061 item 1.) The owner reads the H3 user manual (I2S/PCM chapter: slave mode, maximum bit clock, sample rates, FIFO and DMA).
* **Lesson from LinHT:** the article says GNU Radio could not use the SX1255 source and sink in one flowgraph and they went to a ZeroMQ proxy. Our adapter therefore opens **one duplex ALSA handle** (capture and playback with identical parameters, linked streams) and does not use separate processes for RX and TX.
* Buffering: the ALSA period size sets the latency (section 5).

## 4a. Answers from the board and the driver (task 0061 item 1, 2026-11-08; read, not measured)
Sources: the running board (`ssh nano`: `/proc/device-tree`, `/proc/config.gz`, `aplay -l`, `/boot/dtb/overlay`), the NanoPi NEO Core schematic V1.1 (public, FriendlyElec wiki; not copied), mainline `sound/soc/sunxi/sun4i-i2s.c` at tag v6.18 (the running kernel is 6.18.60; file read from kernel.org, not copied).

**Board and image**
| item | finding |
|---|---|
| I2S controllers | three, `i2s@1c22000` (I2S0), `i2s@1c22400` (I2S1), `i2s@1c22800` (I2S2, HDMI audio), compatible `allwinner,sun8i-h3-i2s`, **all `status = disabled`**; each has `dmas` / `dma-names` (DMA through `sun6i-dma`, `CONFIG_DMA_SUN6I=y`) |
| sound cards | none (`aplay -l`: no soundcards); the analog codec overlay is not enabled on the spike card |
| kernel config | `CONFIG_SND_SUN4I_I2S=y`, `CONFIG_SND_SIMPLE_CARD=y`, `CONFIG_SND_SOC_GENERIC_DMAENGINE_PCM=y`; dummy codecs as modules (`SND_SOC_SPDIF=m`, `SND_SOC_BT_SCO=m`); `CONFIG_PREEMPT_NONE=y`, `CONFIG_HZ=250`, `CONFIG_HIGH_RES_TIMERS=y` (no PREEMPT or PREEMPT_RT: relevant for criterion D) |
| Armbian overlays | `/boot/dtb/overlay/sun8i-h3-*`: analog-codec, spdif-out, i2c0-2, spi, uart1-3, pwm, usbhost0-3, ... **no I2S overlay**: enabling I2S0 needs a user overlay (I2S0 node `okay`, pinctrl `i2s0-pins`, a `simple-audio-card` with a dummy codec), installed by the owner (root) |
| pins | device-tree pin groups `i2s0-pins` = PA18 PA19 PA20 PA21, `i2s1-pins` = PG10-PG13. Schematic: **I2S0 is on header J2**: pin 15 = PA18 LRCK (WS), pin 17 = PA19 BCLK, pin 19 = PA20 SDOUT, pin 21 = PA21 SDIN (J2 also carries UART0 on 18/20 and 5 V on 22). PA18/PA19 are shared with TWI1 (i2c1 overlay, not enabled). **I2S1 is not usable**: PG12 is the USB0 OTG ID line, PG11 goes to a header as GPIO, PG10 / PG13 not found on a header. No MCLK pin is needed (the SX1255 has its own crystal). |

**Driver (`sun4i-i2s.c` v6.18, H3 variant `sun8i_h3_i2s_quirks`)**
| question | answer (quoted) |
|---|---|
| SoC as I2S slave? | **yes**: `case SND_SOC_DAIFMT_BC_FC: /* BCLK and LRCLK slave */ val = 0;` in `sun8i_i2s_set_soc_fmt` (master is `BP_FP`, `SUN8I_I2S_CTRL_BCLK_OUT | SUN8I_I2S_CTRL_LRCK_OUT`) |
| sample rates | `.rates = SNDRV_PCM_RATE_8000_192000` for capture and playback; `sun4i_i2s_set_clk_rate` accepts `case 192000:` (module clock 24.576 MHz). **192 kHz is the maximum; 250 kS/s and 226.4 kS/s (section 3) are not accepted** by the driver as it stands |
| sample formats | `SUN4I_FORMATS_H3 = SUN4I_FORMATS_ALL` = `S16_LE | S20_LE | S24_LE | S32_LE`; DMA physical width only 16 or 32 bit (`default: "Unsupported physical sample width"`), so 24-bit samples arrive in 32-bit words in memory |
| slot width | `sun8i_i2s_get_sr_wss`: 8, 12, 16, 20, 24, 28, 32 bit; the default slot width is the physical width (32); **a 24-bit slot (the SX1255 B2 frame, BCLK 9.216 MHz) needs `dai-tdm-slot-width = <24>`** in the card node |
| channels | `channels_min = 1`, `channels_max = 8` (TDM); I = left, Q = right is 2 channels |
| full duplex on one controller | yes: separate `SUN4I_I2S_CTRL_RX_EN` / `TX_EN` and `RX_DRQ_EN` / `TX_DRQ_EN`, separate `capture_dma_data` / `playback_dma_data`; `.symmetric_rate = 1` (the same rate both ways, which B2 requires anyway) |
| BCLK divider | `sun8i_i2s_clk_div`: 1, 2, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128, 176, 192 (maximum 192); only used when the SoC is master |
| **trap in slave mode** | `hw_params` always calls `sun4i_i2s_set_clk_rate`, which checks `oversample_rate = i2s->mclk_freq / rate` against `{128, 192, 256, 384, 512, 768}` and fails with "Unsupported oversample rate" if `mclk_freq` is 0. `mclk_freq` is only set by `set_sysclk`, so the card node **must set `mclk-fs` (for example 128)** even though no MCLK is wired. The BCLK divider check also runs: at 192 kHz, 2 x 24 bit it computes 24 576 000 / 192 000 / 24 / 2 = 2 (integer division), which is in the table, so it passes |

**Summary:** the H3 can be the I2S slave of the SX1255 at 192 kHz, 24-bit slots, stereo (I/Q), full duplex on I2S0, with DMA, using the mainline driver and a device-tree overlay (`simple-audio-card`, `bitclock-master` / `frame-master` on the codec side, `dai-tdm-slot-width = <24>`, `mclk-fs`). Not checked: the H3 user manual's limits on the slave BCLK (the owner reads it) and whether the dummy codec route works without a real codec driver (an SX1255 codec driver does not exist in mainline; a dummy DAI is the usual route). 250 kS/s would need a driver change.

## 4b. H3 datasheet V1.2, chapter 8.6 I2S/PCM (owner's pages 523-530, read by the planning assistant 2026-11-10)
* Features: master and slave, full duplex, 8 to 32 bit samples, up to 8 slots of 8 to 32 bit, sample rates 8 to 192 kHz, "clock up to 100 MHz", **RX FIFO 64 x 32 bit, TX FIFO 128 x 32 bit**, DMA and interrupt, loopback mode for test.
* No BCLK limit for the slave is stated; the 192 kHz is the stated sample-rate range (the master divider comes from the Audio PLL 24.576 / 22.5792 MHz). The mainline driver accepts at most 192 kHz (section 4a), so 226.4 or 250 kS/s would need a kernel change: not planned.
* `I2S/PCM_CTL` bit 3 **LOOP** connects SDO0 with SDI inside the SoC; bits 18 / 17 (BCLK_OUT, LRCK_OUT) select master or slave. Use: DMA and xrun test without wiring (task 0063 item 2a); it does not test the pins or the slave clocking.
* The RX FIFO holds 167 us at 192 kHz stereo: DMA with a ring of at least 20 ms is required (criterion D2).
* Pages after FMT0 (clock divide register and the rest) were not in the excerpt.

## 4c. Wired I2S loopback with the H3 as master (task 0063 item 2, 2026-11-10; measured)
`docs/cpp-port/board-spike-20261108.md` addendum 3, section C3. J2-19 to J2-21, 192 kHz, 2 x 32-bit slots, one linked duplex handle, period 128 frames, ring 20 ms.
* **D2 passes:** 0 xruns in 1 h with cores 0 and 1 loaded (twice; the second hour with every slot checked: 0 bit errors in 691 M frames) (the ring never filled beyond 27 %); 0 xruns for periods 64 / 128 / 256 with rings of 20 and 40 ms.
* **Slot phase at start is not fixed:** most starts came up with the capture shifted by one slot (L/R swapped); the round-trip delay changes with every start (12.5-33.5 frames). With the SX1255 that would swap I and Q. The I/O layer must check the slot phase after every start and xrun recovery (or the slave case must be shown to be deterministic).
* **I/O wake-up lateness up to 5.65 ms** (99.99 % 0.4-0.63 ms) on the isolated core 3, because the DMA interrupt is served on the loaded CPU0. It enters D1 (section 5).
* Clock: the H3 master rate is -3.1 ppm from 192 kHz (audio PLL ratio; same crystal as the system timer). In the real case the SX1255 sets the rate.
* Not proven by this test: slave mode, 24-bit slots at 9.216 MHz BCLK, pin timing, the SX1255 crystal, the slot phase with the SX1255 as master.

## 5. The ACK latency chain (requirement: header-only ACK 14 ms after the end of the burst, `docs/tnc-design.md`, `docs/cpp-port/module-interface.md` 2.4)
End of burst at the antenna -> RX chip filter group delay (**unknown, not in the datasheet**) -> I2S RX period -> decode tail (measured 6.9 ms scalar / 2.1 ms NEON at 500 B, BS A1/C1; streaming mode, batch decode is longer: `answers-to-open-questions-20261115.md` section 4) -> ACK build (8832 samples, 1.14 ms scalar / 1.46 ms NEON, BS A2) -> I2S TX queue -> TX chip interpolation delay -> start of the ACK at the antenna. All of it must fit in 14 ms. With one frame clock the delays are constants and go into `rx_latency_s` / `tx_latency_s` of the hardware profile; small ALSA periods (64 to 128 frames = 0.33 to 0.67 ms at 192 kHz) are needed. Budget split of `docs/cpp-port/performance-budget.md` section 5.

## 6. What the final hardware (and its bench model) has to settle
* **TX quality:** EVM "tbd", LO leakage -8 dBc, image 24-30 dB: needs the RF-loopback calibration with TX and RX running at the same time (the owner's self-calibration plan). Image at 30 dB costs about 0.4 dB on 64-QAM 5/6, at 24 dB about 1 dB (our equalizer is not widely linear). The own-transmission flag of the core is part of this (threading model).
* **RX headroom:** the front end is very sensitive and saturates (LinHT added a variable attenuator in rev B). Together with the ADC-headroom requirement of `radio-interface-requirements.md` (64-QAM tolerates about 2 % clipped samples): the adapter or link layer runs an **AGC loop over SPI** (gain steps 2 dB); a requirement on the loop speed follows from the field data (task 0059: level changes of 10-20 dB within seconds when moving). **Split (task 0093, design note step 4): the AGC policy (when and how far to change) stays in Python; the moment of a gain change (timed against the bursts of an exchange) belongs to the `BurstTransceiver`.**
* **Chip decimator:** passband droop and alias rejection of the on-chip decimator are unspecified; the 125-tap channel filter (ADR 0023) has to be checked against the measured response.
* **TX/RX switching** (one antenna): not decided; the chip is full duplex but a single antenna needs an RF switch or duplexer; LinHT uses an SPDT switch (idea only).

## 7. How to confirm B2 (task 0061 item 5; document only, nothing ordered)
**The questions for Semtech are now in one page, ready to send: `docs/hardware/semtech-questions.md` (update 57; 13 questions; nothing sent).** The first list (kept for history):
1. Is baseband mode B2 (`iism_mode`, page 36: I2S with I and Q multiplexed by WS) functional in production silicon? Section 4.4.1 (page 24) says only mode A "is implemented"; page 1 and the register map say otherwise. Which is right, and is there an erratum?
2. The on-chip decimator and interpolator (mode B): passband ripple, droop at 20 kHz and alias / image rejection for R = 192 (set 1, 8 x 3 x 2^3) at XTAL 36.864 MHz; group delay in samples, RX and TX (needed for the 14 ms ACK chain of section 5).
3. TX EVM in mode B (the datasheet says "tbd", page 11) with a 64-QAM-class signal of 34 kHz bandwidth, and the TX DC-offset / LO-leakage after the RF-loopback calibration (-8 dBc before it, page 17).
4. I2S timing when the SX1255 is master and the SoC (Allwinner H3, `sun4i-i2s`) is slave: BCLK / WS / data setup and hold, WS-to-data alignment (I2S standard or left-justified), slot width (24 bit at BCLK 9.216 MHz), and whether TX and RX share one WS / BCLK in full duplex (page 29).
5. Evaluation hardware for mode B (the datasheet asks to contact Semtech for evaluation boards) and a reference driver / register settings for B2.

**Options for a first bench contact** (no order; no design files copied):
| option | pros | cons |
|---|---|---|
| M17 project SX1255 PMOD board (public, https://github.com/M17-Project/SX1255; LinHT uses the chip with I/Q as an ALSA device) | open, small, cheap; 70 cm; people have run I2S on it; fits a 2.54 mm header (J2 pins 15/17/19/21 for I2S0, SPI on J2 too) | PMOD voltage / pinout to check against the NEO Core; no published decimator measurements; community support only |
| Semtech evaluation board | vendor-supported, documented register settings, answers question 5 | availability and price unknown; may be built around mode A and a PC interface |
| Own breakout (later) | exactly our crystal (36.864 MHz) and pinout | design effort and risk before B2 is confirmed |
Recommendation (for the owner's choice): send the five questions first; the PMOD board is the quickest bench contact if Semtech confirms B2 or does not answer.

## 4c. I2S slot phase at start (update 54)
Loopback with the H3 as master (task 0063): the capture came up shifted by one 32-bit slot (L/R swapped) in 27 of 28 starts, delay 12.5 to 33.5 frames. Cause not known: task 0064 item 2 reads the driver's start path, runs separate RX-start and TX-start experiments and compares register dumps, then proposes a fix (configuration, start sequence, or driver change as the last resort). The slave case (SX1255 as master) must be checked again with the chip. Requirement for the I/O layer: `docs/cpp-port/threading-model.md` section 6.

**Task 0064 result** (`docs/cpp-port/board-spike-20261108.md` addendum 4 S1/S2, manual notes `docs/hardware/h3-manual-notes.md`): in place on the first stream after every reboot, shifted by one slot on every later start; capture-only and playback-only restarts, start order, prefill and S24_LE do not change it; all configuration registers identical (owner's dumps). The manual gives no rule for the first slot after an enable and names the enable order "TXEN / RXEN, then GEN", the driver does the opposite (GEN at stream open). Fix ladder: no configuration fix; check-and-correct in the I/O layer (one word); driver change only as the last resort. Slave mode with the SX1255: repeat E1, E2 and E4 when the chip is on the bench.
## 4d. Start-up self-test and the sxxcvr project (update 56, proposal)
Proposed start-up sequence (nothing on air): reset and configure the chip (SPI, mode B2, factors for 192 kS/s), warm-up stream on the H3 side, start the linked stream, **check the slot phase and the spectrum sign** with the chip's loopback (RX absolute reference by the TX LO leakage tone at an LO offset, then a known TX tone; or the digital loopback with a known pattern if it exists), correct by one word, verify, then start the receiver. Notes on what the chip offers: `sx1255-loopback-notes.md` (task 0066 item 2). The owner found **tejeez/sxxcvr** (SX1255 on a Raspberry Pi, SoapySDR module `SoapySX`, TETRA, SX1255 as I2S master, timestamps; MIT label on its page): read-only study in `sxxcvr-notes.md` (task 0066 item 3), no code copied.

**Task 0066 result: start-up self-test sequence (proposal, to be tried when the chip is on the bench)**
1. Reset the chip, configure by SPI: mode B2, decimation / interpolation for 192 kS/s, TX and RX PLL on the channel, lowest TX gain, PA off.
   **Task 0067 (bench test needed):** step 1 has three variants, in the bench order of `sx1255-first-bench-plan.md`: (a) 192 kS/s, R = 192, clk_div 4, 24-bit slots (0x12 = 0x22, 0x13 = 0x5C; the plan, failing in sxxcvr); (b) 144 kS/s at 36.864 MHz, R = 256, clk_div 4, **32-bit slots** (0x22 / 0x2C, sxxcvr's values; overlay slot width 32, ALSA dummy rate 192000); (b2) the same with clk_div 8 and 16-bit slots; (c) 250 kS/s at 32 MHz, R = 128, clk_div 2, 32-bit slots (dummy rate). Adapters for each: `analysis/results/rate_adapter_0067/report.md`. Register values derived from the datasheet (p. 36), not measured.
2. H3 side: warm-up stream W2 (start and stop the linked stream once, 7.6 ms; measured in master mode, `cpp-spike/results/i2s-20261115-e7-warmup.md`), then start the real linked stream.
3. RX absolute phase (detector 1): TX LO offset +20 kHz (569 PLL steps), TX zeros, `rf_loopback_en` on; 16384 samples (85 ms), mean removed, matched DFT at +-20 kHz; the leakage tone must be on the + side. "No tone" (larger bin not 10 dB above the noise estimate) aborts with an error, never a guess. Correct RX by one word if needed and repeat once; two agreeing observations.
4. TX phase (detector 2): TX LO back on the RX LO, known tone at +20 kHz from the H3, same decision; correct TX by one word if needed.
5. Loopback off, TX back to its idle state, start the receiver. Total about 0.3-0.5 s plus PLL settling (unknown). Detector design and tables: `docs/cpp-port/slotphase-detector-notes.md`; I/O-layer rules: `docs/cpp-port/threading-model.md` section 6.
Preconditions from the datasheet notes (`sx1255-loopback-notes.md`): the TX pin must be shown quiet during the RF loopback (not guaranteed; Semtech question), the leakage level (only -8 dBc relative is specified) and the PLL interaction 20 kHz apart are unknown. If the digital loopback works at I2S level in B2 (unproven; sxxcvr: "did not seem to work"), a known pattern gives the combined TX x RX phase as a cheaper first check, but not each side alone.

**Fixes for a slot shift, three candidates (task 0067; each needs a bench test in slave mode):** (1) the one-word correction in the I/O layer (drop one word on RX / insert one zero word on TX; proven in master mode, task 0065); (2) the warm-up W2 after every H3 block reset, so that the shift is static (proven in master mode, task 0066); (3) **the chip-side enable toggle**: clear and set `rx_enable` / `tx enable` (`MODE` 0x00 bits 1 / 2), which restarts the chip's frame; sxxcvr's cure for an L / R swap after a rate change while running (`sxxcvr-notes.md`). Not known whether (3) also helps against the H3-side shift at stream start; tried in step 4 of the bench plan.

**Contradictions found (report, not resolved):** (a) sxxcvr comments out every 24-bit-slot rate, including **R = 192, our 192 kS/s setting (option A)**, as "did not work correctly", and uses only 32-bit slots (R = 256 and others); our plan relies on 24-bit slots. The first bench test should try 24-bit slots at 192 kS/s early. (b) Question 1 of section 7 (does mode B2 work, against the datasheet p. 24) is answered "works" by sxxcvr in practice (32-bit slots, SX1255 as master); the question to Semtech is still useful for 24-bit slots.

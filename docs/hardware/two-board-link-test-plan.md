# Two boards, two NanoPis, cable link: test plan (earlier variant; the Raspberry Pi 4 restatement is below) (planning update 58, 2026-11-15; proposal)

## Restatement for two Raspberry Pi 4 (task 0080 item 4c, owner 2026-11-27)
The host of the product is the Raspberry Pi family (CLAUDE.md, amended 2026-11-27); the owner will have a second Pi 4. The NanoPi text below is the **earlier variant** and stays readable; **the stages, steps, cabling rules and measurements are unchanged**. Only the host side changes:

| item | two NanoPis (earlier variant) | two Raspberry Pi 4 |
|---|---|---|
| OS tree and apply step | `image/nanopi/`, `apply.sh` (frozen) | `image/raspi/`, `apply.sh` run by the owner as root; one board at a time, the second Pi needs the same tree applied (`image/raspi/README.md`, `docs/raspi-board-procedure.md`) |
| I2S overlay | NanoPi slave-mode overlay (task 0068 item 4) | `image/raspi/i2s/sx1255-i2s-slave32.dts`, installed with `apply.sh --with-i2s-slave32` (only with the HAT fitted and powered; exclusive with `--with-i2s-loopback`, which is the Pi master loopback of task 0079 and not used on the link) |
| I2S pins | H3 I2S0 pins of the NanoPi header | Pi 40-pin header, HAT pins of `docs/hardware/pi-i2s-notes.md`: pin 12 (GPIO18) PCM_CLK = BCLK, pin 35 (GPIO19) PCM_FS, pin 38 (GPIO20) PCM_DIN, pin 40 (GPIO21) PCM_DOUT; SPI0 on pins 19 / 21 / 23 / 24 (CE0 = chip NSS), reset on pin 29 (GPIO5); the HAT fits the header as drawn, no jumper wires. Do not enable spi1, PWM audio on GPIO18/19, `i2s-gpio28-31` or a GPCLK output on GPIO20/21 together with this overlay (pi-i2s-notes, point 2) |
| Host names and tools | `nano`, `tools/nano-board/` | `raspi` (host name on the board `modem`) and the second Pi (name to be set by the owner), `tools/raspi-board/` |
| Clock mode | SoC master loopback measured on the H3 | the Pi is clock consumer (BCLK and FS from the chip), as in stage A; the master loopback of 0079 does not cover this (`pi_i2s_loopback_0079/report.md`, "What the loopback does not prove") |
| Presets of stage C4 | `h3_batch_neon` / `h3_batch_scalar` | **`pi4_hat150`** (the product profile since the owner's decision of 2026-12-16, the image default of `image/raspi`; `pi4_batch_neon` is the Pi before the HAT; unknown peer: `pi4_unknown_peer`; `tnc/hwprofile.py`, `docs/hardware/hw-profiles.md`); the C4 text below names the H3 presets as written for the earlier variant |

What stays: the two test PCBs (`hat-with-pa-review.md`; XTAL 38.4 MHz TCXO, 150 kS/s with 32-bit slots), J1 = RX in, J2 = TX out, the attenuator cabling and levels, the PA rule (U4 always powered: nothing connected without attenuators and an FSU level check), conducted only, the stages A to C5, the six measurements, the C4 starting values and the Python link layer. The slot-phase strategy (warm-up, check) was measured on the H3 and on the Pi master loopback (500 of 500 starts at phase 0); its slave-mode behaviour is a stage A question in both variants.

---
**Earlier variant (two NanoPis), text as written 2026-11-15:**

Owner (2026-11-15): two test PCBs (`hat-with-pa-review.md`) with two NanoPi NEO Cores give a real RF link over cables: J2 (TX) of each board through an attenuator to J1 (RX) of the other. The first tests run on the 38.4 MHz TCXO as built (150 kS/s, 32-bit slots), the si5351 comes later. The C++ port starts in the meantime.
Existing (linked, not repeated): `sx1255-first-bench-plan.md` (single board, 12 steps), `sx1255-rate-slot-options.md`, `docs/cpp-port/threading-model.md`, `cpp-spike/src/i2s_duplex.cpp` (I2S spike), `tnc/radio_ack.py` and `min_ack_delay_s` (`analysis/results/ack_delay_0047/report.md`), `sounder.tx --conducted`. New: the staging, the cable rules, what each stage measures.
**Rules:** conducted only, no antenna; every cabling change is the owner's; callsign identification is waived only for `--conducted` bench runs (ADR 0008); PA not connected to anything before the datasheet is in and the FSU has measured the level on J2 through at least 20 dB.

## Stages (each stage needs the one before)
| stage | what | software | answers |
|---|---|---|---|
| **A** | one board alone: bench plan steps 1-4 at 38.4 MHz (SPI, PLL lock, B2 stream at 150 kS/s, I/Q order with the Lime tone, slot phase in slave mode) | spike programs, new slave-mode overlay (task 0068 item 4) | does the chip run B2 with our overlay; the phase strategy in slave mode |
| **B** | capture and replay: RX I/Q from the chip written to a file on the NanoPi, copied to the PC and decoded by the **Python receiver**; TX: a burst I/Q file made by the existing transmitter (dry run) is played into the chip and measured on the FSU / Lime | file record and play: `i2s_rec` / `i2s_play` / `stageb_convert` (task 0075 item 4, `i2s-file-format.md`; first-run ask in `sx1255-first-bench-plan.md` update 64), existing Python tools | chip response and EVM on real data before the port exists |
| **C1** | one way: board A transmits the ladder (all 11 modes, `sounder` bursts as file), board B records; decode on the PC | as B | chip-to-chip EVM and PER per mode against attenuation |
| **C2** | the other way (B transmits, A records) | as B | symmetry; the two TCXOs (relative offset up to about 2 ppm) |
| **C3** | both boards transmit and receive at once (different bursts, full duplex) with the PA idle state of both | as B | own-TX leakage into the own RX (J1 terminated), the partner's idle noise from U4 |
| **C4** | closed loop: the C++ modem (batch payload mode) on both NanoPis, Python link layer, ACK on the air by policy A (ACK as soon as the decode is ready; preset `h3_batch_neon` on both boards, `h3_batch_scalar` if a scalar build runs; k 1.0, m 10 ms, floor TA/2, `min_ack_delay_s` 0; task 0071) | C++ port modules 1-7 (`docs/cpp-port/answers-to-open-questions-20261115.md` section 5) | real D1 with the chip filter delays, ACK timing, goodput in the measured column |
| **C5** | the same with streaming payload mode | streaming payload stage | `min_ack_delay_s` back to 0; the 14 ms ACK |

**C4 starting values (task 0069, `analysis/results/ack_ready_0069/report.md` sections 4-6):** policy A (ACK as soon as the decode is ready), sender time-out T = TA + ACK + m + max(0, f x (1 + k) - TA/2), k 1.0, m 10 ms, floor TA/2 = 7.1 ms (`min_ack_delay_s` 0 unless a HackRF is the peer; the SX1255 turn-around measured here may become the floor). **TX start latency (owner 2026-11-17, batch build accepted for now):** the stage logs the time from the ACK arriving to the first sample of the next burst at the chip (batch build 31-128 ms for 7936 B on the H3); the goal of the streaming stage is "TX start = first block". Set it with the native keys `K_HW_PROFILE` (9, preset name `h3_batch_neon` / `h3_batch_scalar`) and, for fitted coefficients, `K_DECODE_MODEL` (10; native protocol version 1, task 0073), or `python3 -m tnc.server --hw-profile NAME` (`tnc/hwprofile.py`, task 0071). f = c0 + c1 x info bits + c2 x symbols, NEON: c0 5.76 ms, c1 0.374 us/bit, c2 4.30 / 7.10 / 12.69 us per symbol at 28.3 / 14.15 / 7.08 ksym/s. The stage measures r - end of burst for every burst (log from the `decode_ready` event) to fit the coefficients and the spread s (model assumes 0.10, safe to 0.25; k may then drop to 0.5), see report section 8.

## Cabling and levels (the owner's work; the numbers wait for the datasheets)
* Two cables: TX_A (J2) -> attenuator -> RX_B (J1), TX_B (J2) -> attenuator -> RX_A (J1). A third path for measuring: J2 -> at least 20 dB -> FSU (CLAUDE.md), before the first connection to a J1.
* Attenuation: from the measured J2 level (FSU) and the SX1255 RX input range (datasheet, to be taken by Claude Code), so that the RX is well below overload with the chip's TX at the lowest gain; then the SNR sweep comes from the TX gain registers and an extra step attenuator if the owner has one, not from rewiring.
* Test frequency: 70 cm, a frequency inside X1's passband (datasheet pending); conducted, so no band-plan question, but nothing is radiated and no antenna is ever added without the owner's explicit go.
* Terminate the free ports (J1 of the transmitting board when its own leakage is measured).

## What the link measures (new information only the chips can give)
1. EVM and PER per ladder mode against attenuation (the first real chip-to-chip transmitter and receiver chain; `tx-spectrum.md` targets).
2. Carrier and sample-clock offset between two independent TCXOs (expected under 1 kHz and 2 ppm).
3. TX-to-own-RX leakage through the PCB and the idle noise of the transmit chain (U4 always powered) against the partner's receiver noise floor.
4. Real turn-around: end of burst at the antenna port to start of the ACK (D1 with the chip delays; budget 14 ms, 6.7 ms left for the chip filters).
5. Goodput in the **measured** column of the exchange convention (`docs/tnc-design.md` section 3), batch and then streaming; the effect of `min_ack_delay_s` in kbit/s (`answers-to-open-questions-20261115.md` section 4).
6. Slot phase in slave mode over many starts on both boards (bench plan step 4 repeated on the link).

## Not planned here
Antenna or radiating tests, the PA with an antenna, 2 m (the SX1255 does not reach it), the si5351 (separate step after stage A passes; the modified schematic comes first).

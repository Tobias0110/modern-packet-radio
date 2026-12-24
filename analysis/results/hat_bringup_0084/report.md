<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# Task 0084: bring-up of the SX1255 HAT on the Raspberry Pi 4 (in progress; groups 0-5 done)

Written for: the owner and the planning chat. Plan: `tasks/0084-update72-hat-bringup-on-the-pi.md`; datasheet notes: `docs/hardware/hat-datasheet-notes.md`; scripts and cabling: `tools/raspi-board/hat0084/`.
Reused: `image/raspi/` (apply.sh / verify.sh, extended by `--with-hat`), `tools/raspi-board/raspi-run`, the slave overlay `image/raspi/i2s/sx1255-i2s-slave32.dts` of task 0079.
Owner decisions (2026-12-05): cabled tests at 430.000 MHz (inside the X1 passband), 437.700 MHz only on air; PA control option (b) (GPIO22 switches the chip's TX supply, GPIO23 held low).

## Before group 0: the overlay of task 0079 (incident, 2026-12-05)
The HAT was fitted and powered from 19:26 with the `i2s-loopback` overlay of task 0079 still in `config.txt` (Pi as I2S clock master; the SX1255 drives `CLK_OUT` on the same line once its oscillator runs, datasheet p. 13). Possible contention on header pins 12 (and 35) for about 38 minutes through the 33 ohm series resistors; whether the Pi's PCM block drives the pins with no stream open could not be read without root. Found by a read-only check at 20:00; the owner removed the overlay (`apply.sh --without-i2s`) and rebooted at 20:04. `apply.sh` now refuses `--with-i2s-loopback` whenever the HAT is present or the HAT block is set. Groups 1 and 2 show whether the chip and the Pi's PCM pins are unharmed.

## Group 0: fit and power (2026-12-05 20:30, PASS)
Cabling (owner): HAT on the header, 50 ohm terminator on J1 (RX port), J2 unconnected. Pi off while fitting.

| item | result | value |
|---|---|---|
| fitted parts (owner) | as delivered | U3, Q1 and R30 fitted; JP1: not reported yet (needed before group 4: option (b) needs JP1 open) |
| TX LED D1 (owner) | dark | `~PA_EN` high: the chip's TX supply VBAT3 is off, as `hat-datasheet-notes.md` section 4 predicts for GPIO22 / 23 not driven |
| boot, supply | PASS | `vcgencmd get_throttled` = 0x0 (no under-voltage, no throttling since boot) |
| kernel messages | PASS | no kernel line about spi, i2s, hat, under-voltage or sx1255 since boot |
| HAT ID EEPROM (read only) | PASS, **not blank** | vendor OH2EAT, product SXceiver, product_id 0x1255, product_ver 0x0102, uuid 4206e123-301a-41dd-ac42-44835b072184. It carries sxxcvr's device-tree blob: SPI0 with two chip selects (`spidev0.0`, `0.1`) and a card `SX1255` (`simple-audio-card`, chip = bit clock and frame master, 2 x 32-bit slots, no GPIO hogs). `image/raspi --with-hat` sets `force_eeprom_read=0` so that only our tree defines SPI0 and the card. |
| 3.3 V / 5 V | PASS (indirect) | the EEPROM on the HAT's 3.3 V from header pin 17 answered; the Pi runs without under-voltage |
| pins | not read | `pinctrl` needs group `gpio` (after `apply.sh --with-hat`) |
| temperature | **note** | 60.8 degC idle (load 0.00, 1.5 GHz), against about 38 degC idle in the earlier Pi runs without the HAT (`analysis/results/pi_i2s_loopback_0079/`). The HAT sits over the SoC and adds its own heat (U4 alone about 0.34 W). The soft throttle limit is 80 degC; a long run under the product load (group 2) may reach it. A throttled run is discarded (CLAUDE.md). |

Placement: no timing in group 0. Kernel 6.18.60+rpt-rpi-v8 (the image README says 6.18.50: updated since task 0078). Raw: `hat0084_group0.log`, `hat0084_group0_summary.json`.

## Group 1: SPI and chip alive (2026-12-05 20:38, PASS)
Cabling: as group 0 (J1 terminated, J2 unconnected). Before it: the owner applied `apply.sh --with-hat` and rebooted (20:34); `verify.sh`: the board matches the tree (one `spidev0.0`, klaus in `spi` and `gpio`, GPIO5 input without pull, GPIO22 / 23 input, pull-down, low, the EEPROM blob ignored, no card from it). One `verify.sh` fix: the block compare now ignores the `[all]` line that `apply.sh` writes into the block.

| item | result | value |
|---|---|---|
| reset (GPIO5 pulse, then input) | PASS | |
| `VERSION` | PASS | 0x11 (datasheet: V1A) |
| SPI write / read-back / restore (`FRFM_RX`) | PASS | 0xA5 and 0x5A read back, old 0xE3 restored |
| `STAT.xosc_ready` | PASS | 1 (38.4 MHz TCXO, above the datasheet's 36.864 MHz maximum) |
| RX PLL lock at 430.000 MHz (cabled frequency; FRF 0xB32AAB = 430 000 012 Hz) | **PASS** | `STAT` 0x06 with `MODE` 0x03 (ref + rx) |
| RX PLL lock at 437.700 MHz (on-air frequency) | **PASS** | |
| TX PLL lock | moved to group 4 | needs `MODE.tx_enable`, which stays 0 before group 4 |
| `TXFE1` = 0x00 (lowest TX gain), `MODE` TX bits 0 at the end | PASS | `MODE` 0x03, `TXFE1` 0x00 |

* **First run (20:36): 2 FAIL, understood.** The script read the PLL locks with `MODE` 0x01 (reference only); the synthesisers run only with their front end enabled. Fixed (`MODE` 0x03 before the RX check; TX lock deferred), second run all PASS. The chip and its SPI / reset lines show no sign of harm from the overlay incident; the I2S pins are checked by group 2.
* **Parked item "lock at 38.4 MHz" (Semtech question 11):** answered for the RX synthesiser on this chip at 430 and 437.7 MHz; the TX synthesiser follows in group 4.

Placement: no timing in group 1 (the tool runs on cores 0-1, `SCHED_OTHER`). Temperature 59.9 degC after the run. Raw: `hat0084_group1.log`, `hat0084_group1_summary.json`.

## Group 2: B2 stream, RX only (2026-12-05; 10 s PASS 20:41; first 1 h attempt stopped by the temperature watch 20:50; **1 h run with a fan PASS 22:18-23:18**, task 0085 item 0)
Cabling: as group 0. Before it: the owner applied `apply.sh --with-hat --with-i2s-slave32` and rebooted (20:40); `verify.sh`: board matches the tree, card `sx1255` (capture device `hw:1,0`). Chip: `init-rx-b2` (`MODE` 0x03 ref + rx, `IISM` 0x22 = mode B2, clk_div 4, `DIG_BRIDGE` 0x2C = R 256, LSB truncation, `RXFE1.rx_zin_200` 0 = 50 ohm, `TXFE1` 0x00), no frequency written: after the reset at the start of the group the RX synthesiser runs at the reset value 0xC0E38E, which is 434 MHz at 36 MHz and 462.9 MHz with the 38.4 MHz TCXO. With J1 terminated the frequency does not matter; group 3 sets 430.000 MHz.

| item | 10 s, idle board | 1 h with the product load, no fan (stopped after 101.5 s) | **1 h with the product load, fan fitted** |
|---|---|---|---|
| frames | 1 500 000 of 1 500 000 | 15 226 518 (stopped by the watch) | **540 000 000 of 540 000 000** |
| overruns (xruns) | 0 | **0** | **0** |
| real rate (frames over wall time; ALSA opened at the placeholder 192000) | 149 791 /s over 10.014 s (includes the stream start) | **149 976 /s over 101.527 s** | **149 999 /s over 3600.030 s** |
| DMA interrupts (I2S RX channel, IRQ 19) | 11 719, all on core 0 (= 1 500 000 / 128-frame periods) | 118 958, all on core 0 | 4 218 750, all on core 0 (= 540 000 000 / 128) |
| `IISM_status_flag` before / after | 0 / 0 | 0 / 0 | 0 / 0 |
| `xosc_ready` after | 1 | 1 | 1 (`STAT` 0x06: RX PLL locked) |
| `MODE` TX bits / `TXFE1` at the end | 0 / 0x00 | 0 / 0x00 | 0 / 0x00 |
| temperature | 60.4 -> 60.3 degC | **59.9 -> 76.0 degC in 101 s** (stop limit 75 degC, 5 below the soft throttle limit; no throttle bit) | **35.1 at the start (idle with fan), 48.2 after 10 min, 48.7 / 47.7 / 47.7 / 47.7 at 20 / 30 / 40 / 50 min, 47.7 at the end; maximum 49.7 degC (22:38)**; no throttle bit; `vcgencmd get_throttled` 0x0 at the end |

* **B2 on our chip with the Pi as clock consumer works** (the untested part of task 0079): BCLK / WS from the chip at the computed 150 kS/s (the frame count over wall time, within 0.02 % over 101 s, which the 0.5-1 ppm TCXO and the start-up latency bound), no overrun at FIFO 80 on core 2 under the 0079 load, the DMA interrupt on core 0 as in 0079 (`irqaffinity=0-1`). The I2S pins also show no harm from the overlay incident.
* **Words:** the 10 s file (not committed) has a DC offset per slot (mean +13 762 and -8 870 in 24-bit units) and about 650 units rms of noise with J1 terminated, as expected with no signal at J1 and the LNA at its reset gain; the levels are judged in group 3.
* **First attempt (20:43): `i2s_rec` could not open ALSA at 150000** ("Invalid argument"): the capture stub codec `spdif-dir` offers only the standard rates. The overlay's own comment says the application opens ALSA at the placeholder 192000; with `ALSA_RATE=192000` the stream runs and the real rate is the chip's. Understood, not a fault.
* **Temperature: the 1 h run needs a fan** (owner, 2026-12-05: stop near the limit, a fan comes then). With the HAT over the SoC the Pi idles at 60 degC and reaches 76 degC within 101 s of the product load (cores 0-1 memory load, core 3 idle_bench FIFO 70, core 2 demod_bench). The watch (`group2.sh`, on core 0, every 10 s, stop at 75 degC or any throttle bit) stopped the recording and the loads; the stop path was tested beforehand with a 50 degC limit. **1 h run after the fan (owner fitted it; started 2026-12-05 22:18, task 0085 item 0): PASS**, all 13 checks: 0 overruns, every frame, 149 999 frames/s over 3600 s (the frame count over wall time agrees with 150 kS/s within 10 ppm (540 000 000 / 3600.030 s = 149 998.8 /s; the wall time includes the stream start)), DMA interrupts all on core 0, `IISM_status_flag` 0, no throttle bit. **The fan keeps the board 25 degC below the stop value** under the full product load (plateau 47.7-48.7 degC, maximum 49.7 degC, against 76 degC after 101 s without it). Nothing else ran on the Pi during the hour (the library work of task 0085 ran on the PC). Pass criteria as in task 0085 item 0: all met.

Placement: `i2s_rec` (I/O thread) on core 2, `SCHED_FIFO` 80 (`board_placement.sh`), loads as in task 0079 (cores 0-1 `jitter --memload` SCHED_OTHER, core 3 `idle_bench` FIFO 70, core 2 `demod_bench` SCHED_OTHER), SPI tool and temperature watch on cores 0-1 SCHED_OTHER; kernel arguments read from the board: `isolcpus=2-3 irqaffinity=0-1`; product configuration: yes. Raw: `hat0084_group2_10s.log`, `hat0084_group2_long_stopped.log`, `hat0084_group2_long_temp.log`, `hat0084_group2_1h.log`, `hat0084_group2_1h_temp.log` (one line per minute of the 10 s log, last line added). The 1 h run has the same placement (`Placement:` line of its log: i2s_rec core 2 SCHED_FIFO 80, memory load cores 0-1, idle_bench core 3 FIFO 70, demod_bench core 2 SCHED_OTHER, kernel arguments `isolcpus=2-3 irqaffinity=0-1` read from the board; product configuration: yes).

## PA control checked against the 74LVC1G74 datasheet; JP1 (task 0085 item E, 2026-12-05)
Checked against the Nexperia 74LVC1G74 datasheet (Rev. 18, `docs/manuals/74LVC1G74.pdf`, tables 3-5, pp. 3-4): **the reading of `docs/hardware/hat-datasheet-notes.md` section 4 is confirmed, nothing to correct.** Pins /SD 7, /RD 6, /Q 3, Q 5 (the same in every listed package); function table: /SD low only gives Q H, /Q L; /RD low only Q L, /Q H; **both low Q H and /Q H**. Read on the board at 22:18 (before the 1 h run, read only): GPIO22 and GPIO23 `ip pd | lo`. **JP1 is open (owner, 2026-12-05 22:08).** So at power-up and boot /Q is high, Q1 off, the chip's TX supply VBAT3 off. Option (b) holds GPIO23 (/SD) low and moves only GPIO22 (/RD): rows 1 and 2, both specified. The datasheet does not specify the state after both asynchronous inputs are released together; option (b) never does that (the GPIO command for group 4 must keep that rule).

## Group 3: slot phase, I/Q, X1 passband (task 0086 item E, 2026-12-06 18:15-19:20, PASS)
Scripts: `tools/raspi-board/hat0084/group3.sh` (board), `g3_analyse.py` (analysis, `tests/test_hat_group3.py`), `bench/hat_group3.py` (PC: Lime and FSU). Results: `group3/{cal_att20,cal,board,starts_*}.json`.
**Cabling (owner):** (1) Lime TX -> 40 dB of attenuators -> FSU (combiner port 2 terminated); the owner swapped the first attenuator (new to the bench) for a known-good one and the calibration was repeated: both agree within 0.2 dB. (2) The same attenuator output -> **J1**; J2 unconnected, JP1 open, the chip's TX off (`MODE` TX bits 0 and `TXFE1` 0 read back after every step). Lime: minimum TX gain, CW 10 kHz above its LO, LO = the chip's RX LO (no Lime LO offset), uncorrected (no stored DC null at 430 MHz: LO leak -12.7 dBc, outside the measurement).
**Level calibration:** first at 20 dB FSU attenuation (every reading at the FSU floor, max -88.3 dBm), then 0 dB attenuation, reference -50 dBm, RBW 100 Hz: **tone -101.7 dBm (-102.1 to -101.3) at the attenuator output over 424-441 MHz**, at +10 kHz from the LO (the FSU sees +9.5 kHz: Lime against FSU about 1 ppm); the Lime's 10 dB level step reads 10.06 dB. **Level at J1: -101.7 dBm, 72 dB below the -30 dBm limit.**

| item | result | value |
|---|---|---|
| tone sign (430.000 MHz, both LOs equal) | **PASS** | tone at **+9.26 kHz** in the I/Q stream (not -9.26): slot 0 = I is right. With the chip's LO 20 kHz higher the tone is at -10.72 kHz, as it must be. The 0.74 kHz are the chip's TCXO against the Lime's (about 1.7 ppm at 430 MHz) |
| image (chip LO 20 kHz above the Lime's, so the Lime's own image falls at -30 kHz) | **PASS** | **48.6 dB down** (limit >= 24 dB; datasheet about 30 dB typ). With equal LOs (the Lime's image, -43 dBc, on top): 46-56 dB over 426.5-434.5 MHz |
| linearity at 430.000 MHz | PASS | the chip sees 10.04 dB for the Lime's 10.06 dB step |
| levels (LNA / PGA as `init-rx-b2` leaves them: `rx_lna_gain` 1 = maximum, `rx_pga_gain` 15) | INFO | -101.7 dBm at J1 -> **-64.3 dBFS** (full scale about -37.4 dBm at J1 at this gain, X1 included); floor **-133.9 dBFS/Hz** (the median bias of the first runs corrected: +1.59 dB); DC -54.5 dBFS |
| chip spurs | INFO | lines of -107 to -110 dBFS near +-8..11 kHz and +15.4 kHz, also with J1 terminated (chip / board side, 25-30 dB above the floor per Hz; no effect on decoding at these levels; reported) |
| **X1 at 437.700 MHz relative to 430.000 MHz** | **-19.4 dB** | run 1 -19.5, run 2 -19.4 (spread over the whole sweep at most 1.0 dB, at 437.7 MHz 0.1 dB). **The datasheet's sample plot gave about -26.4 dB** (-28 against -1.6 at 430): this part is about 7 dB better than the plot |
| slot phase, 500 plain starts (each a new `i2s_rec` process and ALSA stream start, the chip running on) | **PASS** | **500 of 500 at phase 0** (tone at +offset), 0 undecided |
| 500 starts, each after a W2-like warm-up (one start and stop of 128 frames) | **PASS** | 500 of 500 at phase 0 |
| 100 starts, each after a chip reset + `init-rx-b2` + frequency | **PASS** | 100 of 100 at phase 0 |
| 100 starts with the chip-side enable toggle (`MODE` 0x03 -> 0x01 -> 0x03 0.3 s into a 0.6 s capture) | **PASS** | 100 of 100 at phase 0 before and after the toggle. **Finding:** the toggle interrupts the chip's clocks (the board is the clock slave): some captures ended with 60 672 of 90 000 frames while `i2s_rec` still exited 0; the I/O layer must count frames against time, not trust the read's end (for the `Modem` layer's I/O thread) |

**X1 response** (relative to 430.000 MHz, chip dBFS minus the FSU level at the same frequency, LNA / PGA unchanged; 36 points, `group3/board.json`): flat within +-1 dB over **426.5-432.5 MHz**; -3 dB at about 426.0 and 434.4 MHz; 435.0 -5.4; 436.0 -11.3; 436.5 -17.2; **437.0 -13.9 (a ripple bump)**; 437.5 -18.4; **437.7 -19.4**; 438.0 -20.8; 439.0 -28.7; 440.0 -34.8 dB; on the low side 425.0 -15.3 and 424.0 -24.1 dB. The datasheet's specification (428-432 MHz, IL 2.0 typ / 3.6 max) is met in shape; the absolute insertion loss is not measured here (the measurement is relative; the chip's gain is not known separately).

**Slot phase in slave mode: static** in all 1200 starts (plain, warm-up, chip re-init, enable toggle): no fix is needed for the start; the start-up check of `threading-model.md` section 6 stays as a guard. The clock lines show no fault (no edge measurement needed, owner 2026-12-05).

**Sensitivity at 437.700 MHz:** X1 is passive and before the LNA, so its extra loss adds to the noise figure dB for dB: **about 19.4 dB of sensitivity lost** against an on-air frequency inside the passband (the receiver noise dominates; external noise at 437 MHz would lower the loss only where it is well above the receiver's, which a measurement with an antenna would show). In goodput (existing model `analysis/items123_goodput.py`: 254-byte messages, AWGN, the real-threshold PER curves, 90 ms exchange, the default hardware profile; ADR 0005 names no reference SNR values, so the SNR grid below is my choice):

| SNR in 34 kHz at 430 MHz | 0 | 5 | 10 | 15 | 20 | 25 | 30 | 35 | 40 dB |
|---|---|---|---|---|---|---|---|---|---|
| goodput inside the passband, kbit/s | 4.59 | 9.95 | 11.74 | 13.35 | 14.15 | 14.33 | 14.33 | 14.33 | 14.33 |
| the same signal at 437.700 MHz (19.4 dB less), kbit/s | 0 | 0 | 0 | 0 | 5.58 | 9.95 | 11.74 | 13.58 | 14.15 |
| **cost of X1 at 437.700 MHz, kbit/s** | **-4.6** | **-10.0** | **-11.7** | **-13.4** | **-8.6** | **-4.4** | **-2.6** | **-0.8** | **-0.2** |

(Message goodput of the short-message model; the file-transfer goodput with long bursts is higher, the loss in dB is the same.)
**Options for the owner (the decision is the owner's):** (a) keep X1 and use an on-air frequency inside 426.5-432.5 MHz (no loss, the filter's out-of-band protection kept; band plan the owner's call); (b) keep 437.700 MHz and bypass X1 (a 0 ohm link or a through-line; gains the 19.4 dB, loses the 40-50 dB rejection of strong out-of-band signals, which only a measurement with an antenna can size: its own go); (c) replace X1 by a SAW whose passband includes 437.7 MHz (hardware change); (d) keep both as they are (costs the table above).

**Profile fields:** group 3 measures no delay; the chip and filter delays stay the H3-era assumption until group 5. Nothing changes in `tnc/hwprofile.py`.

Placement (every step): `i2s_rec` (I/O thread) on core 2, `SCHED_FIFO` 80 (`board_placement.sh` re-executes the script), SPI tool and the analysis on cores 0-1 SCHED_OTHER, nothing else running on the Pi (the C++ work ran on the PC); kernel arguments read from the board: `isolcpus=2-3 irqaffinity=0-1`; governor performance; `get_throttled` 0x0 at every start and end; temperature 36.5-38.9 degC (fan fitted; the temperature watch ran in every start series). Nothing here is a timing number.

**Groups 4 to 6 wait for the owner's go** (group 4 only with the PA-control rule "never release both asynchronous inputs together" in its script). **Cabling after group 3: J1 to be terminated again** (the owner; the Lime and the FSU back to the combiner bench as the owner wants).

## Group 4: TX level, then loopback (task 0087 item D, 2026-12-07 11:28-12:05, PASS with three findings)
Scripts: `tools/hat_pa.py` (PA control, option (b) built in; `tests/test_hat_pa.py`), `tools/raspi-board/hat0084/group4.sh`, `g4_tone.py`, `bench/hat_group4.py`, tests in `tests/test_hat_group4.py`; results `group4/{idle,tx,rfloop,loop}.json`. Frequency 430.000 MHz (RX and TX LO). Conducted only, the owner cabled each step; nothing radiated, J2 never on an antenna. **Limits computed before the first step** (hat-datasheet-notes section 5): J2 with the chip TX off at most -30 dBm; J2 in 4b at most +10 dBm (estimate at full scale -8 dBm, planning bound +25 dBm; with 20 dB pad + 20 dB FSU attenuation the FSU mixer sees at most -30 dBm), a 3 dB step rising more than 5 dB stops; J1 at most -30 dBm less 3 dB; the first loopback with at least 80 dB. No reading came near a limit.
**Placement:** `i2s_play` on core 2 SCHED_FIFO 80, `i2s_rec` (loop) on core 3 SCHED_FIFO 80; the script, `hat_pa` and the SPI tool on cores 0-1 SCHED_OTHER; `isolcpus=2-3 irqaffinity=0-1` read from the board; never throttled; Pi 36.5-38.9 degC (fan). Nothing here is a timing number.

| step | cabling | result |
|---|---|---|
| 4a idle, chip TX off, GPIO22 low | J1 50 ohm; J2 -> 20 dB (>= 1 W) -> FSU, FSU att 20 dB | everything at the FSU floor: +-100 kHz (RBW 100 Hz) max -82.6 dBm, median -88.6; +-10 MHz (RBW 10 kHz) max -64.1; 860 / 1290 MHz max -64.7 / -62.6 dBm (J2 levels) |
| 4a, GPIO22 high (VBAT3 on), chip TX bits 0 | same | unchanged (max -82.6 / -64.2 / -62.4 / -63.9 dBm); **the LED marked "PA" (D1 of the schematic; the silk screen says PA) lit while GPIO22 was high**, dark otherwise (owner) |
| 4b zeros, chip TX on, lowest gain (TXFE1 0) | same | **LO leakage -2.8 dBm at J2** (no tone, image floor) |
| 4b tone +10 kHz, -30 .. 0 dBFS in 3 dB | same | **J2 = -0.34 dBm + 1.000 x (stream level in dBFS)**, residual 0.04 dB over 11 steps; full scale -0.3 dBm (estimate -8 dBm: 7.7 dB more); repeat at -12 dBFS within 0.1 dB; image -49.4 .. -58 dBm (49 dB below the tone at full scale); 2nd / 3rd harmonic at the floor (<= -64 dBm, >= 64 dB below); LO leakage -2.7 .. -3.0 dBm in every step; tone at +10 250 Hz on the FSU (the TCXO against the FSU's reference, 0.58 ppm; the chip's own RX sees +10 000 Hz) |
| 4c chip rf loopback (`rf_loopback_en`), GPIO22 low | same | **not "nothing on air":** J2 max -73.0 dBm at the LO (baseline -83.7): the LO leakage with VBAT3 off, 70 dB below 4b; **the chip received no tone** through its own loopback (-112 dBFS, at the floor): with the TX supply off the internal loopback does not work |
| 4c cable loopback, 80 dB | J2 -> 80 dB -> J1 | tone -34.9 dBFS at +10 000 Hz, 20 dB above the prediction (-54.9) |
| leak check (same burst) | J1 50 ohm; J2 -> 80 dB -> 50 ohm | **tone -35.2 dBFS: on-board / on-chip TX -> RX leakage**, about 60 dB below J2 referred to J1 (J2 -12.3 dBm, group 3: 37.4 dB from dBm at J1 to dBFS); DC -26 dBFS (the LO leakage) |
| 4c cable loopback, 40 dB, -12 and -24 dBFS | J2 -> 40 dB -> J1 | tone -15.6 / -27.6 dBFS (prediction from 4b and group 3: -14.9 / -26.9; **-0.7 dB** both, implied pads 40.7 dB); 12 dB step gives 12.0 dB; image 52.1 / 52.8 dB down; strongest line at J1 -42.8 dBm (limit -33) |

Every script ended with the chip's TX bits off, GPIO22 low and both lines released as inputs (`hat_pa.py status` row 1), also the two that stopped early (below).
**Pass:** levels stated with their spread, nothing above the computed limit, TX quiet at the end of every script and after the interrupted ones, the digital tone at the output where the stream level says (1.000 dB/dB, 0 dBFS -> -0.3 dBm at the lowest gain).

**Findings:**
1. **LO leakage about -2.8 dBm at J2 at the lowest TX gain, independent of the stream** (zeros or tone): only 2.5 dB below a full-scale tone, and above the tone below -3 dBFS. A QAM stream at a usual RMS level (peak to mean 5-7 dB) would sit near or below the carrier at this gain. Whether it scales with the TX gain is not measured (only the lowest gain was used). It is the TX side's DC / LO problem, as `docs/hardware/lime-dc-offset.md` was for the Lime: **a TX DC correction (a constant added to the stream, or the chip's own calibration if it has one) is needed before group 6 (EVM) and before any on-air step**; no work started (CLAUDE.md: no new DC calibration work without the owner's request).
2. **TX -> RX leakage on the board: about 60 dB isolation** (a tone at J2 appears at the chip as if -73 dBm were at J1). Harmless for a half-duplex modem (RX does not decode while it transmits), but a loopback test needs at most about 60 dB of pads to see the cable path, and the two-board link test has to keep the partner's level 20 dB above this.
3. **The chip's rf loopback is not a "nothing on air" start-up check with option (b)**: with VBAT3 off it receives nothing and still leaks the LO (-73 dBm at J2). For the slot-phase check of `threading-model.md` section 6 the digital loopback (`dig_loopback_en`) or the cable path remain; an on-air guard would need VBAT3 on and the PA path terminated. A decision for later (no code).

**Problems found on the board and fixed before the readings** (commits `1d511a7`, `410b9f6`): a freed BCM2711 GPIO line keeps its direction (GPIO23 stayed an output after the release): `hat_pa` now switches every line to an input before it frees it, and its docstring says that only `hat_pa.py safe` restores the lines after a SIGKILL; `_burst` refused by the placement check (it runs as `hat_pa`'s child on cores 0-1); `_burst` did not inherit the playback device and ended 0.75 s after TX on (the trap turned TX off, GPIO22 low: the safety path worked); it now refuses without the device names before any TX bit. The first D1 look was invalid (the supply step had refused to start); the second, with `pinctrl` showing GPIO22 high, is the one recorded.
**Cabling now:** J2 -> 40 dB -> J1 (the owner may return to J2 unconnected and J1 terminated, or keep it for group 5).


## TX calibration (task 0088)
Report: `analysis/results/hat_txcal_0088/report.md` (conducted, J2 -> 20 dB -> FSU, J1 50 ohm, 2026-12-07).
* **Correction to group 4c:** the statement "the chip's RF loopback does not work" holds for VBAT3 off only. With VBAT3 on (GPIO22 high) and MODE 0x0F (`driver_enable`) the loop works: the LO line is at -77.5 / -62.6 / -49.6 dBFS in the RX at PGA 0 / 8 / 15 (TX LO offset +20 kHz); with MODE 0x07 it does not; J2 stays driven in the loop (-3.2 dBm).
* Always-on (VBAT3 on, TX bits 0): the RX floor and DC are unchanged (within 0.06 dB); the LO leakage with TX enabled and idle is -3.1 dBm at J2.
* The chip has no correction register; the correction is a constant (I, Q) in the TX stream: (+0.535, +0.484) FS at the lowest gain, residual about -35 .. -40 dBm (best single reading -44 dBm; the FSU readings scatter by about 4 dB). It scales with the gain as 10^(-g/20) (dac 3: (+0.189, +0.174) FS), holds over 428.5-431.5 MHz, stream levels and a power-cycle, and the chip's own loopback finds it within 7 dB (lowest gain) and 1 dB (dac 3) of the FSU result.
* Group 6 needs the correction in the stream (the `Modem` layer); group 5 is not changed.

## Group 5: delays (task 0089 item C.1, 2026-12-09, PASS; owner away: no re-cabling, no FSU)
Cabling as the owner left it: J2 -> 40 dB -> J1, J1 not terminated, fan on; 430.000 MHz, lowest TX gain, TX LO offset +20 kHz, J1 -40.5 dBm. Data `group5/*.json`, tools `bench/hat_group5.py`, `tools/raspi-board/hat0088/g5_delay.py`, `i2s_duplex --play-file / --cap-file` (linked ALSA start). Full text: `analysis/results/hat_txcal_0089/report.md` section C.1.
**Placement:** i2s_duplex (I/O thread) on core 2 SCHED_FIFO 80; scripts on core 2 FIFO 80 via `board_placement.sh`; SPI tool, `hat_pa` and analysis on cores 0-1 SCHED_OTHER; kernel arguments read from the board `isolcpus=2-3 irqaffinity=0-1`; neighbours none (idle board); 36.5-38.5 degC, not throttled. The delays are stream-index differences, not timing numbers.

| path | starts | TX stream -> RX stream delay, samples median (std) | ms at 150 kS/s | slot phase | det 1 / det 2 right | TNR in 100 Hz, min |
|---|---|---|---|---|---|---|
| RF loopback (MODE 0x0F) | 100 / 100 | 4.588 (0.443) | 0.0306 | 0 in 100 | 100 / 100 | 57.0 dB |
| cable J2 -> 40 dB -> J1 | 100 / 100 | 4.702 (0.377) | 0.0313 | 0 in 100 | 100 / 100 | 61.4 dB |

* **The chip delay is 0.031 ms in total, not the 7 ms of the H3-era simulations.** The RF loopback and the cable agree (-0.11 samples).
* New preset `pi4_hat150` (`tnc/hwprofile.py`): `pi4_batch_neon` with the I2S periods at 150 kS/s (c0 + 0.373 ms). No default changed. `image/raspi/verify.sh` knows the name; no OS change.
* **Not run:** the digital loopback, because with MODE 0x03 the TX PLL does not lock.
* **Skipped (needs the Lime or a scope):** the TX / RX split of the delay, the decimator droop and the alias rejection.

### Group 5 rest: decimator droop and alias rejection (task 0090 H3, 2026-12-09 23:12-23:20, PASS)

- **Cabling (owner):** Lime TX -> 40 dB pads -> J1, as in group 3.
- **Signal:** a Lime tone at minimum TX gain. The prediction at J1 was -101.3 dBm, against the -30 dBm limit.
- **Settings:** 430.000 MHz. The chip's TX stays off (MODE 1, TXFE1 = 0 at the end).
- **Measurement:** 3 repeats at 58 points. The Lime's frequency offset, measured and corrected, is -751 Hz.
- **Data:** `group5/h3_droop_alias.json`. Driver: `bench/hat_0090_lime.py`.

**Placement:** the capture is `i2s_rec` / `i2s_duplex` on core 2, SCHED_FIFO 80. The Lime and the analysis run on the PC. Kernel arguments read
from the board: `isolcpus=2-3 irqaffinity=0-1`. No neighbours. 37 degC at the start, not throttled.

**Droop against the centre (the RX chain at 150 kS/s):**

| offset | +-10 kHz | +-17 kHz | +-20 kHz | +-30 kHz | +-70 kHz |
|---|---|---|---|---|---|
| droop | -0.1 dB | **-0.88 dB** | -1.37 dB | -3.4 dB | -21.6 dB |

- The spread is 0.01-0.05 dB, and the drift over the run 0.1 dB.
- At the channel edge (+-17 kHz) the slope is 0.88 dB. That is smooth, and the 15-tap T/2 equaliser absorbs it.

**Alias rejection:**
- Every alias that falls into the channel is at least 42.7 dB down. That figure is the measurement's limit.
- The transition band is weak: a tone at -80 kHz still shows 7.5 dB of rejection only.
- H1 put its signal at +20 kHz (3..37 kHz). That gave up to about -5 dB of tilt across the burst, which the equaliser absorbed.
  **The product keeps the signal centred.**

The TX / RX split of the delay stays skipped: it needs a scope.

## Group 6: the ladder through the HAT's own TX and RX (task 0090 items H1 and H5, 2026-12-09 / 10, PASS with one finding)

**Cabling:** J2 -> 40 dB pads -> J1, the loop cabling. It was used for H1 and H5, and the owner restored it as H4 after H2 and H3. Fan on.
430.000 MHz, TX offset +20 kHz.

**Limits:**
- J1 at most -30 dBm. Every file was scaled to 0.405 (stream mean -19.8 dBFS), and the RX gain was chosen so that the model peak stays at or
  below -12 dBFS.
- The J2 level was predicted before every step. A step that rises by more than the nominal step + 2 dB would have stopped the run.
- Every step ended with MODE 3, TX bits off, TXFE1 = 0, GPIO22 and GPIO23 low (row 1).

**Placement:** `i2s_duplex` (linked TX/RX stream) on core 2, SCHED_FIFO 80, without mlock. The receivers run on the PC, offline (C++
`modem_server` and Python `rx_v1`). Kernel arguments read from the board: `isolcpus=2-3 irqaffinity=0-1`. Governor: performance. No
neighbours, except in H5's first attempt (below). These are not timing numbers.

**H1** (method, tables and findings: `analysis/results/hat_txcal_0090/report.md`):
- At the working point (3,4) with the stored correction, **all 11 modes decode with PER 0 in 200 + 200 bursts each** (two passes), in both
  receivers. SINR is 28.7-32.8 dB.
- Without the correction only QPSK gets through: the LO line is as strong as the signal.
- At the lowest gain (0,0) 64-QAM fails (16-94 %), because the TX noise floor leaves 17 dB.
- **The HAT's TX supports 64-QAM 5/6 with about 10 dB of margin** at this reduced stream level.

**H5, the 1 h run, unattended:**

*First attempt (23:38-23:44):*
- Set-up: the ladder with the C++ receiver load `a1_bench` in the product layout (RX core thread on core 3 FIFO 70, decode worker on core 2
  SCHED_OTHER, monitor on core 1).
- **It stopped in its first cycle: one playback underrun (xrun) of `i2s_duplex` in the third start of mode 6.** The stream stopped cleanly
  (`i2s_duplex` exit 3) and the end state was safe.
- In the same window `a1_bench` passed every case: decode fraction 0.07-0.11, lag at most 0.03 s, nothing dropped.
- **Finding, open:** the I/O thread (FIFO 80) and the decode worker (SCHED_OTHER) share core 2 in the product layout, and the I/O thread does
  not lock its memory. One underrun in about 14 s of linked stream is not yet a rate. **Next round:** an `i2s_duplex` run with mlock and
  the worker load, counted over an hour.
- Data: `h1_run_h5_c1.json`.

*Second attempt (23:45-00:51), without the receiver load:*
- 9 cycles of the corrected ladder, 66 min.
- **19,800 bursts (1,800 per mode, all 11 modes): 0 lost in C++, 0 lost in Python.**
- SINR (C++, per cycle median) 28.3-32.9 dB, SNR in the gaps 33.1-34.1 dB, LO line 30.4-47.0 dB below the burst mean.
- No xrun, Pi 37.5-39.4 degC, not throttled. End: HAT in row 1, TX supply off, nothing left running.
- Data: `analysis/results/hat_txcal_0090/h5_summary.json`, and `h1_run_h5b_c*.json` / `h1_summary_h5b_c*.md` per cycle.

**Not done:** the TX / RX delay split (needs a scope).

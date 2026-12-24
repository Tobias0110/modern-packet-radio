<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) 2026 Tobias Ecker and Matthias Preymann -->
# Task 0084: run scripts of the HAT bring-up on the Pi (`raspi`)

Scripts run ON THE BOARD as `klaus`, started detached from the PC with `raspi-run` (log `work/NAME.log`, exit code `work/NAME.rc`, poll with `raspi-run --status NAME`, no retry loops). Each script ends with `SUMMARY groupN: OK|FAILED (n pass, n fail)`, the FAIL lines, and the file `work/hat0084_groupN_summary.json` (items with PASS / FAIL / INFO and a detail text); fetch with `tools/raspi-board/raspi-sync-down hat0084_groupN_summary.json`. `lib.sh` holds the shared helpers. Nothing here uses `--allow-tx`: the chip's TX stays off in every script of groups 0-2. **Scripts are started only after the owner's go for the group; the owner does all cabling.**

| script | what | writes | needs |
|---|---|---|---|
| `group0.sh` | read only: uname, uptime, `vcgencmd get_throttled` / temperature / clock, `/proc/device-tree/hat/*` (item `hat_eeprom`: product_id 0x1255), the marked blocks and every `dtoverlay=`/`dtparam=`/`gpio=` line of `config.txt`, cmdline, loaded overlays, spidev nodes, ALSA cards, `pinctrl get 5,8-11,18-23` (only readable with group `gpio`; GPIO22/23 must read input, pull-down, low), kernel messages about spi / i2s / hat / under-voltage when readable | nothing on the chip, no SPI, no GPIO write | nothing applied yet |
| `group1.sh` | `sx1255_ctl reset`, `read VERSION` (0x11), `rwcheck`, `status` (`xosc_ready`), `freq --rx 430.0 --tx 430.0` (`FREQ_MHZ`; cabled tests inside the X1 passband, owner 2026-12-05), 1 s, `status` (both PLL locks), `dump`; end state: `TXFE1 = 0x00`, MODE bits 2-3 (tx_enable, driver_enable) read back 0 | SPI registers, GPIO5 pulse | `apply.sh --with-hat`, reboot, new login (`/dev/spidev0.0`, groups spi and gpio) |
| `group2.sh [--long] [--seconds N]` | the card `sx1255` must exist; `reset`, `init-rx-b2`, IISM status flag (register DIG_BRIDGE, bit 1) before; `i2s_rec --slave --rate 150000 --period 128` on that card's capture device for 10 s (file `work/hat0084/g2_10s.i2s`, about 12 MB, not committed; word statistics of both slots are printed); after: overruns, frames against the wanted number, status flag, `xosc_ready`, interrupts per core of the PCM DMA lines (as in task 0079, expected on core 0), end state MODE `0x01` (chip clocks off, TX off). `--long`: 3600 s with the product load of 0079 (memory load cores 0-1, `idle_bench` loop core 3 FIFO 70, one resident `demod_bench` core 2), streamed to `/dev/null` | SPI registers, I2S capture | `apply.sh --with-hat --with-i2s-slave32`, reboot, new login; the binaries synced as in the script header (`cpp-spike/build-a64/bin` has `i2s_rec`; `jitter`, `idle_bench`, `demod_bench` are in `cpp/build-pi78/stage/neon` on the board already) |

`group2.sh` prints a **`Placement:`** line (core 2, SCHED_FIFO 80 through `cpp/tools/board_placement.sh`, which refuses without `isolcpus=2-3`; kernel arguments read from the board; neighbours) and the `#info vcgencmd_throttled` lines before and after: a run with a throttled reading is discarded. Groups 0 and 1 time nothing (no Placement line).

Start lines (from the repository root on the PC):

    tools/raspi-board/raspi-run --sync tools/raspi-board/hat0084 hat0084_group0 bash tools/raspi-board/hat0084/group0.sh
    tools/raspi-board/raspi-run --sync tools/raspi-board/hat0084 --sync tools/sx1255_ctl.py hat0084_group1 bash tools/raspi-board/hat0084/group1.sh
    tools/raspi-board/raspi-run --sync tools/raspi-board/hat0084 --sync tools/sx1255_ctl.py --sync cpp-spike/build-a64/bin hat0084_group2 bash tools/raspi-board/hat0084/group2.sh
    ... the same with --long for the hour (poll every ~10 min)

## Cabling per group (owner; Claude Code only names it and waits)
| group | J1 (RX in) | J2 (TX out) |
|---|---|---|
| 0, 1, 2 | terminated, 50 ohm | **unconnected** |
| 3 (slot phase, I/Q, X1 passband) | the Lime through attenuators, level at J1 <= -30 dBm (the Lime's gain minimal) | unconnected |
| 4 (TX level, then loopback) | terminated first | to >= 20 dB (rated >= 1 W) and the FSU; later J2 -> >= 80 dB -> J1, until the measurement has sized the attenuation. The PA stage U4 is always powered: nothing on J2 without the attenuators and an FSU level check first |
| 5 (delays) | as 3 | as 4 |
| 6 (real exchange) | as 3 | as 4 |

## Group 3 (task 0086 item E): `group3.sh` (board) and `bench/hat_group3.py` (PC: the Lime tone, the FSU)
`group3.sh setup | tone --freq MHZ --label L | starts --mode plain|warmup|reinit|toggle --n N | end` on the board (Placement line, summary JSON, temperature watch in `starts`, the chip's TX never enabled; ALSA opened at the placeholder 192000 as in group 2); `g3_analyse.py` finds the tone at +-10 kHz (sign = slot phase), its level in dBFS, the image, the floor (tests: `tests/test_hat_group3.py`). The PC driver sets the Lime (minimum TX gain, CW 10 kHz above its LO, LO = the chip's LO) and calls the board steps:

    python3 -m bench.hat_group3 cal    --cabling lime-pads-fsu --pads-db <dB>   (1) level calibration at the pad output: refuses above -33 dBm
    python3 -m bench.hat_group3 board  --cabling lime-pads-j1                   (2) tone sign, image, X1 sweep 424-441 MHz, linearity step
    python3 -m bench.hat_group3 starts --cabling lime-pads-j1 --mode plain  --n 500   (3) slot phase over 500 starts, then --mode warmup,
                                                                                       --mode reinit --n 100, --mode toggle --n 100

**Cabling of group 3 (the owner; Claude Code asks for each change):**
1. Calibration: Lime TX (the cable that today goes to the 30 dB pad A at combiner port 2) -> the attenuators -> **FSU RF input** (the FSU input is on the HackRF via 38 dB today: that cable is moved); combiner port 2 gets a 50 ohm load (unused-port rule of the combiner bench). Lime at minimum gain; the FSU at 20 dB input attenuation.
2. Then, with the Lime muted: the attenuator output moves from the FSU to **J1** (J1's terminator off). **J2 stays unconnected, JP1 open, the chip's TX off.** Level at J1 = the FSU reading of step 1 (same path), at most -30 dBm (the driver refuses above -33 dBm).
3. After group 3: J1 terminated again, the Lime and the FSU back to the combiner bench as before (or as the owner wants for group 4).

**The scripts of groups 5-6 come later** (each with its own go). Group 4 is below.

## Group 4 (task 0087 item D): `group4.sh` (board) and `bench/hat_group4.py` (PC: the FSU at J2)
The only group that switches the chip's TX: `--allow-tx` appears only inside `group4.sh _burst`, which runs only as the child of `hat_pa.py run [--tx]` (GPIO23 low, GPIO22 high only for a burst; `pinctrl get 22,23` evidence, refusal otherwise); every step ends with the TX bits off and `hat_pa.py safe` (top-level trap, installed before the step dispatch). Bursts are at most 10 s; the Pi's temperature is read at the start and end of every burst (stop at 75 degC). `g4_tone.py` writes the TX stream files (tone at +10 kHz at X dBFS, or zeros). Board steps: `setup | supply --seconds S | tx --dbfs X | tx --zeros | loop --dbfs X | rfloop --dbfs X | end` (`--seconds S`, `--swap-slots`).

    python3 -m bench.hat_group4 idle   --cabling j2-pads-fsu --pads-db 20 --pads-watt 1          4a: idle level, spectrum, floor; then GPIO22 high (D1)
    python3 -m bench.hat_group4 idle   --cabling j2-pads-fsu --pads-db 20 --pads-watt 1 --d1 lit --record-only     the owner's report on D1
    python3 -m bench.hat_group4 tx     --cabling j2-pads-fsu --pads-db 20 --pads-watt 1          4b: zeros, tone steps -30 .. 0 dBFS in 3 dB
    python3 -m bench.hat_group4 rfloop --cabling j2-pads-fsu --pads-db 20 --pads-watt 1 --dbfs -12   4c: the chip's own loopback, GPIO22 low, J2 on the FSU
    python3 -m bench.hat_group4 loop   --cabling j2-pads-j1  --pads-db 80 --pads-watt 1 --dbfs -12   4c: cable loopback (needs tx.json; at least 80 dB first)

**Cabling of group 4 (the owner; Claude Code asks for each change and waits):**
1. **4a and 4b (and rfloop):** J1 terminated 50 ohm (the Lime chain of group 3 removed: no signal into J1); **J2 -> attenuators of at least 20 dB, rated at least 1 W (the user confirms with `--pads-watt`) -> FSU RF input**, FSU input attenuation 20 dB (the driver refuses less). JP1 open. Nothing else on J2; the FSU is the only thing on the pads' output. The PA stage U4 is always powered: J2 is never connected without the pads.
2. **4c cable loopback:** J2 -> attenuators of **at least 80 dB for the first run** (rated at least 1 W at the J2 end) -> J1. The FSU is **not** in this chain (assumption: no coupler; the level at J1 is computed from the 4b readings of J2 minus the pads, and the driver refuses above -33 dBm). If the owner has a directional coupler or a tee, the FSU may read the pad output as an extra check; this is not needed by the scripts. Lower attenuation only after a first loop reading (then the driver allows it against the J1 limit).
3. After group 4: J2 unconnected, J1 terminated, or as the owner wants for group 5.

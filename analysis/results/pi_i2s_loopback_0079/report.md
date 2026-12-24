<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
Written for: the project owner, Matthias and the planning chat (task 0079 item 3c).

# Raspberry Pi 4 I2S master loopback: integrity, start shift, rate change, xruns and lateness, DMA interrupt (2 x 32-bit and 2 x 24-bit slots)

**Nothing transmitted; no radio, no HAT. Redundancy check: no protocol field changed. Goodput: no effect (a test of the I/O path; no receiver, waveform or timing change).**

Reused: `cpp-spike/src/i2s_duplex.cpp` (tasks 0063-0066; extended in this task with `--play-device` / `--cap-device` and a non-fatal `snd_pcm_link` failure), the start-check and W2 warm-up design of `docs/cpp-port/threading-model.md` section 6, `cpp/tools/board_placement.sh`, the 0078 Pi binaries `idle_bench`, `demod_bench`, `jitter` (`cpp/build-pi78/stage/neon`) as loads, `tools/raspi-board/`.
New: the overlay `image/raspi/i2s/i2s-loopback.dts` with `apply.sh --with-i2s-loopback [--slot-width 24]`, the board script `cpp-spike/run_board_i2s_loop_pi.sh` (steps integrity, starts, ratechange, long, irq; `LOADS` / `DECODE` knobs for the diagnosis), the cross build `cpp-spike/build.sh cross-a64`.

**Placement:** `i2s_duplex` I/O thread on core 2, SCHED_FIFO 80 (the script itself pinned there through `board_placement.sh`: "product_configuration yes"); its checker thread on core 1, SCHED_OTHER; long run neighbours: `jitter --memload` on cores 0 and 1 (SCHED_OTHER), `idle_bench idle` in a loop on core 3 SCHED_FIFO 70 (the RX core thread's load), `demod_bench` 7936 B QPSK 1/2 on core 2 SCHED_OTHER (the decode worker of `threading-model.md` 2c, variant A). Kernel arguments read from the board: `isolcpus=2-3 irqaffinity=0-1`, isolated 2-3, RT runtime 950 000 / 1 000 000 us; governor performance, 1500 MHz at every reading; `vcgencmd get_throttled` 0x0 before and after every run; 38-53 deg C. Raspberry Pi 4 Model B Rev 1.1, kernel `6.18.60+rpt-rpi-v8` (`CONFIG_PREEMPT=y`, not RT).

Set-up: one jumper header pin 40 (GPIO21, PCM_DOUT) -> pin 38 (GPIO20, PCM_DIN), wired by the owner; pins 12 / 35 (BCLK / FS, Pi outputs) unconnected. Card `i2sloop`: **device 0 = capture, device 1 = playback** (read on the board; `hw:i2sloop,1` / `hw:i2sloop,0`); only this card was opened, no GPIO configured by our tools. 192 000 S/s (plld_per / 61.03516: fractional divider, exact on average), S32_LE, 2 slots x 32 bit, period 128 frames, buffer 3840 frames (20 ms), streams linked (`snd_pcm_link` works on the Pi: `"linked":true` in every line). 24-bit runs: overlay parameter `slot_width=24` (applied by the owner 2026-11-27, reboot; live tree slot width 24, `verify.sh` PASS except the known root file system), S24_LE, BCLK 48 x 192 kHz = 9.216 MHz, everything else the same.

Logs: `board_starts.log` (step 2), `board_short.log` (first integrity attempt with the hash pattern, step 3, step 5), `board_long.log` (step 1, step 4 first hour), `board_long_diag.log` (three 5-min diagnosis runs), `board_long_persist.log` (step 4, hour with the persistent decode), `board_s24.log` (24-bit: steps 2, 1, 3, 5, 4 in that order, the start test first after the reboot). `starts.csv`: one row per start (phase, steady phase, lag, mismatches, xruns; 2606 starts, 32 and 24 bit); the per-start JSON lines were cut from the committed `board_starts.log` / `board_short.log` / `board_s24.log` (full logs in `raw/`, not tracked).

## Results (2 x 32-bit slots)

| test | result | criterion |
|---|---|---|
| (1) integrity, 60 s, marker pattern (24-bit word per slot: 0xA5 = left = I / 0x5A = right = Q in its bits 23-16, frame counter in bits 15-0; in the S32 word bits 31-8) | 11.51 M frames verified, **0 mismatches, 0 bit errors**, slot shift 0 (left arrives as left), 0 xruns; then 3 linked starts at phase 0 | bit-exact, L = I: **pass** |
| (2) slot shift at start, 500 starts without warm-up (first process after boot, uptime 99 s) | **500 of 500 at phase 0**, 0 mismatches, 0 xruns, lag 44-53 frames | H3: shift at every start after the first |
| (2) 500 starts with the W2 warm-up | **500 of 500 at phase 0**, 0 mismatches, 0 xruns, lag 44-48 frames | |
| (3) rate change while stopped, 20 rounds 192 / 96 / 192 kS/s, 5 starts each, new process each time | **300 of 300 at phase 0**, 0 mismatches, 0 xruns, lag 44-130 frames, 0 fatal | sxxcvr's swap after a rate change: **not seen** |
| (4) 1 h, full product load, decode as a new `demod_bench` process every 5 s | 691 M frames verified, **0 mismatches, 0 xruns**; lateness max **10.1 ms**, p99.99 5.1 ms, p99.9 95 us, **594 wake-ups > 5 ms**, 2221 > 1.5 ms; I/O thread CPU 0.186 of core 2 (max 0.234 in a second) | D2 0 xruns: **pass**; D1 <= 5 ms: **fail** (see diagnosis) |
| (4) 1 h, full product load, decode as **one resident process** (decoding back to back, core 2 100 % SCHED_OTHER; the product's worker is resident too) | 691 M frames verified, **0 mismatches, 0 xruns**; lateness max **5.023 ms**, p99.99 0.29 ms, p99.9 76 us, **4 wake-ups > 5 ms**, 458 > 1.5 ms; I/O thread CPU 0.219 of core 2 (max 0.227 in a second); 39 -> 54 deg C, never throttled | D2: **pass**; D1: **fail by 23 us** (4 events in the hour) |
| (5) DMA interrupt | PCM DMA lines 16 and 17 (GICv2 116 / 117), **1500 interrupts/s each = one per 128-frame period per direction, all on core 0**; affinity list 0-1, effective 0 (every DMA line) | product: cores 0-1: **as wanted** |

Clock: 192 kHz frame count against `CLOCK_MONOTONIC_RAW` +0.010 ppm over the hour (the board's crystal clocks both: a consistency check, not an accuracy figure).

### Diagnosis of the lateness (5 min each, same placement, 0 xruns and 0 mismatches in every run)

| loads | max | p99.99 | > 1.5 ms | > 5 ms |
|---|---:|---:|---:|---:|
| memory load cores 0-1 + RX load core 3, no decode | 4.95 ms | 0.21 ms | 34 | 0 |
| decode only, a new process every 5 s | 2.66 ms | 1.97 ms | 60 | 0 |
| decode only, one process decoding back to back (core 2 100 % SCHED_OTHER) | **0.32 ms** | 0.05 ms | 0 | 0 |

Reading: a SCHED_OTHER **process start and exit on core 2** (exec, mapping and freeing the 12.75 MB arena and the burst) delays the FIFO 80 I/O thread of the same core by up to 2.7 ms although the kernel is preemptible (kernel paths that hold preemption off: page-table teardown, page freeing; inference, not traced). The memory load on the bookkeeping cores alone reaches 4.95 ms (the DMA interrupt is on core 0, which carries the memory load; inference). Together they reached 10 ms. A **resident** decode, which is what the product has (`threading-model.md` 2c: a worker thread fed with bursts, its arena allocated once), does not do this even at 100 % load. The first hour therefore measured the bench's process churn, not the product; the deciding number is the row "one resident process" above: **max 5.023 ms, 4 wake-ups per hour above 5 ms**. The remaining tail has the size of the memory-load-only run (4.95 ms in 5 min): the load on the bookkeeping cores, where core 0 also serves the PCM DMA interrupt, is the likely source (inference; not traced, root tracing would be an owner action).

**For the owner (D1):** strictly D1 is not met (5.023 ms against 5 ms, 4 times in the hour; 24 bit: 5.041 ms, 2 times); the H3 had 5.27 ms in the same test (task 0065). The 20 ms buffer absorbs it (0 xruns, D2 met), so nothing is lost and **goodput is unaffected (0 kbit/s)**. Options, none done: (a) accept D1 as met in substance (tail = H3 level); (b) re-run with the memory load at a level the product really has on cores 0-1 (the `jitter --memload` load is a saturating worst case); (c) trace the 4 events (`perf sched` / ftrace with root). The H3 numbers were taken with the same memory load.

H3 for comparison (task 0065 step 8a, same criteria): 1 h 0 xruns, lateness p99.99 0.73 ms, max 5.27 ms.

## Results (2 x 24-bit slots, S24_LE; same placement, never throttled, 39-53 deg C)

| test | result | 32-bit result |
|---|---|---|
| (1) integrity, 60 s, marker pattern (with a 24-bit slot the whole slot carries the pattern and is compared) | 11.51 M frames verified, **0 mismatches**, slot shift 0, 0 xruns; 3 linked starts at phase 0 | same |
| (2) 500 starts without warm-up (first stream after the reboot) / 500 with W2 | **500 of 500 / 500 of 500 at phase 0**, 0 mismatches, 0 xruns, lag 44-49 / 44-48 frames | same |
| (3) rate change, 20 rounds 192 / 96 / 192 kS/s, 5 starts each | **300 of 300 at phase 0**, 0 mismatches, 0 xruns, lag 44-136 frames | same |
| (4) 1 h, full product load, resident decode | 691 M frames verified, **0 mismatches, 0 xruns**; lateness max **5.041 ms**, p99.99 0.31 ms, p99.9 77 us, **2 wake-ups > 5 ms**, 429 > 1.5 ms; I/O CPU 0.215 of core 2 (max 0.224) | max 5.023 ms, 4 > 5 ms |
| (5) DMA interrupt | lines 16 / 17, 1500/s each, all on core 0; affinity 0-1, effective 0 | same |

**24-bit slots work on the Pi as master**: the sxxcvr "did not work correctly" at 24 bit is not a property of the Pi's PCM block or driver (the explanation in `pi-i2s-notes.md`, a 32-bit slot width in the overlay against the chip's 48-BCLK frame, stays the candidate; to confirm with the chip). D1 / D2 as for 32 bit: D2 met, D1 missed by 41 us (2 events in the hour).

## What had to change for ALSA on the Pi (item 3b)
* Playback and capture are **two PCM devices** of one card (one dai-link each, because the Pi's stub codecs are one-directional); the H3 had one duplex device. `i2s_duplex` got `--play-device` / `--cap-device` (default `--device`, every H3 command line unchanged).
* `snd_pcm_link` across the two devices **works** (same card, same PCM block); a failure would now be a `#warning` and an unlinked run instead of exit 2. Known gap of the unlinked fallback: the W2 warm-up starts only the capture stream (not reached on the Pi).
* The **hash pattern of the H3 runs never locks on the Pi** (233 acquisition failures in 10 s, 1400 in 60 s, no xrun, `board_short.log`), while the marker pattern locks at once with 0 mismatches. Open tool point: not investigated (the H3 runs used the same build; the difference is in the stream, not the tool's logic, or in an assumption of the acquisition about the H3's start state). The marker pattern checks all 24 bits it sends and the slot order, so the tests above do not depend on it.
* Build: AArch64 cross build with `libasound.so.2` dynamic (`cross-a64`, `libasound2-dev:arm64` in `Dockerfile.raspi`).

## What the loopback does not prove
* **Slave mode against the SX1255**: here the Pi is the clock master; the product runs the Pi as clock consumer (BCLK and FS from the chip), with the FIFO-clear-needs-a-clock behaviour of the driver (`pi-i2s-notes.md`). Start shift, FIFO alignment and the RXSYNC / TXSYNC flags in consumer mode stay HAT tests.
* **The chip's side**: TX-to-RX leakage, the chip's filter and decimator delays, the chip restarting its I2S block while the Pi runs (the sxxcvr swap explanation), the chip's real rate (192 kS/s only at 36.864 MHz with 24-bit slots; 150 kS/s at the HAT's 38.4 MHz TCXO).
* **The low 8 bits of a 32-bit slot**: with S32_LE the tool sends the 24-bit pattern in bits 31-8 (`to_sample`: `v << 8`) and compares bits 31-8; bits 7-0 go out as zero and are not compared (the chip's MSB-aligned 24-bit samples sit in bits 31-8, so this is the part that carries data).
* **Edge quality and BCLK limits** on header wires at 9.6-38.4 MHz (here 12.3 MHz BCLK over one short jumper).

## Open
* D1 (owner decision, above): 5.023 ms (32 bit) and 5.041 ms (24 bit) against 5 ms.
* The loopback overlay stays applied (24-bit) until the owner runs `apply.sh --without-i2s` or `--with-i2s-loopback` (32 bit).
* The hash pattern lock failure on the Pi (tool point, above).
* HAT tests: see `docs/hardware/pi-i2s-notes.md` "Open points".

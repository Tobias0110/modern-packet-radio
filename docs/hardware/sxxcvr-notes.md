# Notes on tejeez/sxxcvr (SX1255 on a Raspberry Pi, SoapySDR module SoapySX)

Source: https://github.com/tejeez/sxxcvr, commit `9705147dd8c189625071f3f163ea56119bda4a05` (2026-04-03, 69 commits, first commit 2023-01-16). Cloned read-only on 2026-11-15; not built, not run; treated as untrusted data. Task 0066 item 3. References `SoapySX.cpp:N` are lines of `SoapySX/SoapySX.cpp` in that commit. Nothing was copied; only short quotations.
The repository has one software line and three hardware versions of the "SXXCVR" HAT (v1.0, v1.1, v1.2; `dts/README.md`, `dts/Makefile:15-28`). The code differs between them only in the two GPIO numbers of the TX / RX control lines (v1.0: 12 / 13, later: 22 / 23; `SoapySX.cpp:684-694`, commit `5173ff9`, 2023-10-01). Nothing else about the versions is in the repository (no schematic, no board files).

## Licence
The file `LICENSE` is the MIT licence:

> MIT License
>
> Copyright (c) 2023 Tatu Peltola
>
> Permission is hereby granted, free of charge, to any person obtaining a copy
> of this software and associated documentation files (the "Software"), to deal
> in the Software without restriction, including without limitation the rights
> to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
> copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all
> copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
> IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
> LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
> OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
> SOFTWARE.

It would allow us to use, copy, modify and redistribute the code, as long as the copyright and permission notice stay with every copy; it is compatible with any licence the project may choose later. Nothing was copied anyway: the project rule (no code copied until our licence is chosen) stays, MIT would not block it, but we keep notes only. The source files carry `SPDX-License-Identifier: MIT` as well.

## (a) Hardware: found (partly)
* **Pi model:** the README says only "Raspberry Pi" (`README.md:1`). The device-tree overlay targets `compatible = "brcm,bcm2835"` (`dts/sx1255_raspberrypi.dts:18`) and commit `b8a7045` (2024-08-14) is "Fix device tree for Raspberry Pi 5". So: the 40-pin Pi family including the Pi 5; no model is named as the reference. Not in the code: kernel version, OS image.
* **I2S pins:** not in the code. The overlay uses the Pi's own I2S node (`i2s_clk_consumer`, `dts:21`), so the pins are those of the Pi's standard I2S function; the HAT schematic is not published here.
* **Crystal:** 32.0 MHz on the early boards (`SoapySX.cpp:673`), 38.4 MHz since commit `c30ca11` (2026-03-19, "Change default clock to 38.4 MHz"). The module detects it at start by trying to tune to 510 MHz and 330 MHz and reading the PLL-lock bits of register 0x11 (`:629-668`; commit `116d680` made the wait longer after a report of failures). **38.4 MHz is outside the datasheet range of 32 to 36.864 MHz** (datasheet pp. 13, 29) and works for them (the comment at `:163-164` mentions ADC trim for 38.4 MHz).
* **I2S master or slave:** the SX1255 is master, the Pi is clock consumer: `bitclock-master = <&sac_codec_rx>; frame-master = <&sac_codec_rx>;` and the CPU DAI is `i2s_clk_consumer` (`dts:51-53, 65-67`). This matches the datasheet ("In B mode, the I2S interface is master", p. 27) and confirms the owner's reading.
* **SPI:** user space `spidev` (`/dev/spidev0.0`, `:676`, ioctl `SPI_IOC_MESSAGE`, 10 MHz, `:245`); the overlay says so: "SX1255 is configured from userspace through SPIDEV, so there is no codec to control" (`dts:5`). Reset, TX and RX control lines through `/dev/gpiochip0` (reset is GPIO 5, `:678-681`).
* **Overlay:** `simple-audio-card` named "SX1255" with two dai-links on the one Pi I2S block, format `i2s`, `dai-tdm-slot-num = <2>`, `dai-tdm-slot-width = <32>` (`dts:49-76`). Codecs are the dummy `spdif-dir` (capture) and `spdif-dit` (playback) (`dts:30-38`), no real codec driver. **No `mclk-fs`, no rate list in the overlay** (not needed for a clock consumer on the Pi); the rates come from the Pi driver and the dummy codecs and are not in the repository.

## (b) Sample rates: found
* Rates are `masterClock / R` for R = 1536, 768, 512, 256, 128, 64 (`:196-205`): at 38.4 MHz 25, 50, 75, 150, 300, 600 kS/s; at 32 MHz 20.8, 41.7, 62.5, 125, 250, 500 kS/s. Examples use 75 kS/s (`example/linear_repeater.py:13`, tests) and 300 kS/s (`example/plot_rxtx_response.py`). **"TETRA" appears nowhere in the repository** (grep over all files and the git log); the TETRA use is not documented here.
* **How a non-standard rate passes ALSA:** it does not have to. The module always asks ALSA for 192000 Hz and says why: "Sample rate given to ALSA does not affect the actual sample rate, so just use a fixed 'dummy' value." (`:475-477`). The real rate is set only by registers 0x12 / 0x13 of the chip. ALSA's own notion of time (`snd_pcm_delay`, periods in seconds) is therefore off by the ratio of real to dummy rate; the module counts frames and converts with the real rate itself (see (f)).
* **Compare with the H3:** `sun4i-i2s` also lists 8 to 192 kHz (`sx1255-interface.md` 4a) and, as a slave, only needs `mclk-fs` so that its oversample check passes. The same trick (a dummy ALSA rate of 192000 with a different real rate) would probably pass `hw_params` on the H3 as well, but that is not tested and not shown by this code (the Pi driver differs). It would not make 226.4 kS/s cheap: the exact rate needs a custom 32.6016 MHz oscillator, and the B2 slot at R = 144 is 18 bit, which the H3 slot-width list (8, 12, 16, 20, 24, 28, 32 bit) does not contain. Saving: the two rate adapters (3.3 to 3.9 % of a core each, plus their delay and EVM floor).
* **Report:** nothing here is a much cheaper way than option A. Option A (192 kS/s on the board, adapters at the I/O boundary) stays. One thing to remember for later: the "dummy rate" trick is an argument that the 192 kHz ALSA limit is soft in slave mode.

## (c) Register settings: found, and the first evidence for B2
Init values (`:145-176`) written in one SPI burst for 0x00 to 0x13 (`:620-627`), decoded with datasheet pp. 33-36:
| reg | value | meaning |
|---|---|---|
| 0x00 | 0x01, then 0x0F | `ref_enable` (XOSC); `init_chip` then sets bits 3:1 = rx_enable, tx_enable, driver_enable "just for initial testing" (`:625`); sleep on exit (`:728-733`) |
| 0x01-0x03 | D8 F5 C3 | RX carrier, 0xD8F5C3 x 32 MHz / 2^20 = 433.92 MHz |
| 0x04-0x06 | D8 F5 C3 | TX carrier, same |
| 0x08 | 0x2E | tx_dac_gain 2 (max - 3 dB), tx_mixer_gain 14 (reset values) |
| 0x09, 0x0B | 0x24, 0x02 | reset values (tank cap / res; FIR-DAC taps 40) |
| 0x0A | 0x30 | tx_pll_bw 1, tx_filter_bw 16; the code calls it "default value from datasheet", the reset column of the datasheet reads 0x60 (pll_bw 3, filter_bw 0): to check, no reason given |
| 0x0C | 0x3F | LNA G1 (0 dB, highest gain), PGA 15 (max), 200 ohm input (reset values) |
| 0x0D | 0x3B | rx_adc_bw 1, **rx_adc_trim 6**, rx_pga_bw 3 (500 kHz DSB); "ADCTRIM value of 7 minimized ADC spurs but maybe 6 worked better with 38.4 MHz" (`:162-164`) |
| 0x0E | 0x06 | rx_pll_bw 3 (reset) |
| 0x0F, 0x10 | 0x00, 0x02 | IO map reset; CLK_OUT enabled, **no loopback** |
| **0x12** | **0x22** | iism_rx_disable 0, iism_tx_disable 0, **iism_mode = 10 = mode B2**, iism_clk_div = 0010 = XTAL / 4 |
| **0x13** | **0x2C** | mantissa 0 (8), m = 0, n = 5: R = 8 x 2^5 = 256; **IISM_truncation = 1: LSB truncated, alignment on MSB** (so S32_LE holds the sample in the top bits, `:101-103`) |
Per-rate changes write only bits of 0x12 (clk_div) and 0x13 (mant, m, n) (`:1200-1204`); TX and RX always share the factors (as the datasheet requires, p. 29). With R and clk_div every listed rate gives exactly **32 bit per slot** (R / div / 2 = 32: 1536 / 24, 768 / 12, 512 / 8, 256 / 4, 128 / 2, 64 / 1), BCLK = 64 x fs.
**What it shows:** the author runs mode B2 (register 0x12 bits 5:4 = 10), full duplex, SX1255 as master, plain I2S format, six rates, I on the first and Q on the second slot, from 2023 to 2026 with a hardware product (HAT). That is independent evidence that **B2 works in silicon** and that section 4.4.1 of the datasheet (only mode A implemented) is not true for the chips he used. Limits of the evidence: there are no measurements in the repository (no spectra, EVM, decimator response); the author does not say which chip revision (register 0x07 is not read); and the failing combinations below.
**Important for us: the 24-bit-slot rates are commented out as failing** (`:200-207`): `{ 384 ...}`, `{ 192, 0b0010, 0, 1, 3 }`, `{ 96 ...}`, `{ 48 ...}` all with "24 bit samples (did not work correctly)", and `{ 32 ...}` "16 bit samples (did not work)". The line for R = 192 is exactly our plan (XTAL / 4, 8 x 3 x 2^3 = 192, 24-bit slots, `sx1255-interface.md` section 3). The code does not say what "did not work correctly" meant. It may be the chip or the Pi side: the overlay fixes the slot width at 32 bit for all rates (`dts:59`), so a 24-bit-slot frame (48 BCLK) meets a controller configured for 64 BCLK frames. Not in the code which of the two it was. See the questions in (h).

## (d) I/Q order, mirroring, slot phase: found (one mention)
* **I and Q:** the interleaved S32_LE buffer is read as (I, Q) = (first word, second word) per frame (`convert_rx_buffer`, `:103-113`); TX writes `dest_[i] = vi, dest_[i+1] = vq` (`:116-139`). I = left slot (first after WS in format `i2s`). **No swap, inversion or conjugation anywhere.** Nothing says whether the spectrum came out the right way round; no mirrored-spectrum remark in code, README or commit messages (grep: swap, shift, mirror, invert, conj, align).
* **The one mention of a slot problem:** `SoapySX.cpp:1192-1196` and commit `081c25d` (2024-03-26, "Turn RX/TX off while changing sample rate"): "Changing sample rate while RX/TX was running sometimes seemed to break ordering of data over I2S, causing things like swapped left and right channels or otherwise corrupted data. This seems to fix the problem." The fix is on the chip side: clear rx_enable and tx_enable (0x00 bits 2:1), write 0x12 / 0x13, set them again (`:1197-1207`).
* **Detection and correction:** none. There is no check of the slot phase, no word drop or insert, no start-up alignment code. The only precaution is that the ALSA devices are opened after the chip clocks run ("I am not sure if this makes any difference but just in case", `:718-719`). The author never mentions a swap after a plain ALSA stream start or restart; whether it happens on the Pi with the chip as master is not in the code (only that it happened once after a chip-side restart).
* **For us:** this is a different case from ours (the H3 as master, shift at every stream start after the first). It shows that with the chip as master a swap can come from the chip side (restarting its I2S block while the receiver keeps running). The author's cure, toggling `rx_enable` / `tx_enable` of the chip, is a possible third fix next to the one-word correction; the chip restarts its frame, so the H3 slave sees a new alignment. It needs a check in slave mode (E1, E2, E4 of addendum 4).
* **TX/RX switching by sample bits:** the second lowest bit of each I word is the PA enable, set when the sample magnitude is above a threshold (`:121-135`, default 1e-3, `:767`); the hardware behind it (a decoder on the HAT) is not in the repository. A time-exact antenna-switch control inside the sample stream is an idea for our one-antenna design; it needs spare LSBs below the resolution the chip uses (not checked here) and the HAT logic, which is not published.

## (e) ALSA usage: found
| item | sxxcvr (SoapySX) | our `cpp-spike/src/i2s_duplex.cpp` |
|---|---|---|
| handles | two (`hw:CARD=SX1255,DEV=1` capture, `DEV=0` playback, `:698-699`) on one Pi I2S block, linked with `snd_pcm_link` when both streams exist (`:785-787`) | two handles of one duplex device (`hw:loopback,0`), `snd_pcm_link` (`i2s_duplex.cpp:671`) |
| format, channels | S32_LE, 2 ch, interleaved read / write (`:473-478`), converted to CF32 | S32_LE (S24_LE selectable), 2 ch |
| period / buffer | period 256 default or the stream argument "period"; buffer = 65536 / period x period frames, the maximum (`:451-466`; 0.87 s at 75 kS/s) | period 128 (0.67 ms), buffer 20 ms (30 periods) |
| mmap | removed 2026-03-19 (`d7caac3`: "did not improve performance in the end") | no mmap |
| access | `snd_pcm_readi` / `writei` in the caller's thread, `snd_pcm_wait` only for TX space (`:1062`) | blocking read of one period, then write; own I/O thread |
| priority, threads | none in the module; the example sets `SCHED_RR` 10 (`linear_repeater.py:121`) | SCHED_FIFO 80 on the isolated I/O core, RX consumer SCHED_OTHER, DMA interrupt placement tuned |
| start | first `snd_pcm_start` on the linked pair when the first stream is activated (`:821-824`); a "link" mode starts both with the first TX write | prefill the whole playback ring, then start (start threshold = 4 x buffer) |
| stop / xrun | normal mode: stop threshold = boundary, so ALSA never stops; silence fills a TX underrun (`:493-497`); RX overrun is detected by avail > buffer and skipped with `snd_pcm_forward`, rounded to periods plus margin (`:910-925`); TX underrun likewise (`:1031-1037`); `-EPIPE` becomes SoapySDR OVERFLOW / UNDERFLOW (`:339-358`). Link mode: stop threshold = buffer, an xrun stops both (`:498-500`). **No `snd_pcm_recover`, no phase check after an xrun** | stop threshold = buffer; xrun recovery = prepare, prefill, start, phase check, one-word correction |
| stop of the streams | when both are deactivated: drop, prepare, `snd_pcm_reset` (`:419-431, 835-840`); the chip is not touched | drop and close of both handles after each run; the task 0066 plan adds a warm-up stream before the modem starts |
The big buffer and the position-based writes (below) make the Pi implementation insensitive to scheduling, at the price of latency that the caller controls with timestamps. Our small ring with a real-time thread aims at a fixed latency without timestamps. Nothing in their handling would make our D2 (0 xruns in 1 h) easier.

## (f) Timestamps and latency: found
* **Device time:** a frame counter per stream, `position`, zero at every `reset()` (`:419-431`), advanced by every read, write and forward; time = frames / (real sample rate) (`:562-571`). RX: `timeNs = samples_to_timestamp(stream->position)` of the first frame of the read (`:950`). `getHardwareTime` returns the TX position minus `snd_pcm_delay` (`:1107-1134`), i.e. the frame being played now. RX and TX share the zero because the PCMs are linked and share the I2S frame clock (the code says "RX and TX streams should give similar results", `:1110`).
* **TX time to sample index:** `write_position = timestamp_to_samples(timeNs)` (`:1012`); if it is behind the playback position the samples are discarded with a warning (`:1017-1022`); otherwise `snd_pcm_forward` moves the write pointer to that frame (the skipped area plays silence) and the samples are written there (`:1041-1072`). Without timestamp, the write continues where the last one ended and skips ahead after an underrun (`:1024-1037`).
* **Latency figures:** none measured in the repository. The repeater example transmits each block at RX time + 3 x 256 samples at 75 kS/s = 10.24 ms (`linear_repeater.py:13, 40, 43`), the timestamp test uses 10 ms (`test_timestamps.py:13`). Chip filter delays (decimator, interpolator): not in the code.
* **Compare:** the model is the same as ours (frame counter of the I2S stream, RX and TX on one clock, constant offset). Their latency is an application choice of whole periods, 10.24 ms at 75 kS/s; ours is one RX period (0.67 ms) plus the I/O wake-up at the 99.99 % (D1: 7.3 ms measured of 14 ms). The unknown part of D1 (SX1255 filter delays) is not answered here.

## (g) Calibration and loopback: found (little)
* **No DC offset, image or LO-leakage calibration, no AGC.** Gains are set over SPI on request only (`setGain`, `:1308-1397`): RX LNA 0 to -48 dB and PGA, TX DAC and mixer; the combined gain keeps the PGA near 12 dB (`:1370-1385`). No automatic loop. The example repeater has no AGC either ("no AGC is implemented for now", `linear_repeater.py`) and removes DC with a 100 Hz high-pass in software.
* **RF loopback:** exposed as RX antenna "LB" (register 0x10 bit 2, `:1425-1427`), listed (`:1405-1406`). No example uses it.
* **Digital loopback:** the code is there but not listed: "Digital loopback did not seem to work, so do not list it" (`:1407`). My reading, not tested: `setAntenna("DLB")` writes the two-bit value 3 into bits 3:2 of 0x10 (`:1428-1431`), which sets the digital and the RF loopback bit together (datasheet p. 35: bit 3 dig_loopback_en, bit 2 rf_loopback_en); value 2 would be digital only. The decoder in `getAntenna` (`:1452-1458`) tests bit 3 for "DLB". So the failure may be a code issue and is no proof that the chip's digital loopback is broken.
* **TX to RX response measurement:** `example/plot_rxtx_response.py` (commit `e3f2898`, 2026-04-03) does **not** use the chip loopback. It sets the TX carrier to f and the RX carrier to f - IF (IF = 4.6875 kHz at 300 kS/s), transmits a constant sample 1+1j, waits 5 ms for the PLLs to settle (using `getHardwareTime` and the RX time stamps) and correlates the RX stream with a tone at the IF, for 30 frequencies from 432.1 MHz in 0.2 MHz steps. The RF connection between the TX and RX ports (cable, coupler or antenna) is not described; no result is stored. This is the same idea as the planned absolute RX reference of update 56 (a TX tone seen at an LO offset); the script only measures power, not the sign of the spectrum.
* **Start-up actions:** reset pulse on GPIO 5 (1 ms, then 5 ms), register burst, clock detection, open ALSA (`:610-627, 639-668, 715-721`). No stream check, no alignment check, no self-test.

## (h) What transfers to the H3, and what to ask
Transfers (as ideas and as evidence, not as code):
* The register set for B2: 0x12 = 0x22 and 0x13 = 0x2C style values (mode bits 10, clk_div, factors, MSB alignment), identical factors for TX and RX, 32-bit slots, SX1255 master; working across six rates.
* `spidev` for the chip and `simple-audio-card` with dummy codecs and `bitclock-master` / `frame-master` on the codec side (our overlay is the same structure; the H3 additionally needs `mclk-fs`, section 4a).
* Disable the chip's RX / TX enable around any change of rate or I2S setting, and open the ALSA devices only after the chip clocks run.
* The frame-counter time model with a per-stream zero, and writing at a position with a forward of the write pointer.
* The measurement idea (TX constant, RX LO offset) for the start-up check.
Does not transfer or is open on the H3:
* The Pi driver `bcm2835-i2s` as clock consumer has no `mclk-fs` check, no 192 kHz limit and its start behaviour is unknown; `sun4i-i2s` has all three. Whether the Pi shows our one-slot shift at stream start is not known (never mentioned).
* The large 65536-frame buffer and the missing real-time handling do not meet our D1 and D2.
* 24-bit slots at 192 kS/s: reported as failing here; our plan uses exactly that setting. If it fails, slot widths of 32 bit need R = 64 x div, for example XTAL 36.864 MHz with R = 256 gives 144 kS/s (not a plan, only the arithmetic).
* The TX / RX control by sample LSBs depends on the HAT logic, which is not published.
**What to ask the author (or whoever runs the project's community):**
1. What exactly "did not work correctly" with 24-bit slots (R = 192, 96, 384, 48)? Noise, shifted data, no data? Did the Pi overlay with `dai-tdm-slot-width = <32>` play a role, and was a 24-bit overlay tried?
2. Does the L / R swap also appear after a plain stream stop and start, after an xrun, or only after a chip-side restart? How often? Is there a check or a cure other than toggling `rx_enable` / `tx_enable`?
3. Is the spectrum the right way round (I on the first slot), checked with a known tone? Any use of the chip's WS polarity?
4. Which chip revisions (register 0x07), crystals (32, 36.864, 38.4 MHz outside the datasheet range) and Pi models and kernels were tested? Which Pi I2S pins and what HAT schematic?
5. Measured decimator passband, group delay in samples (RX and TX), EVM of the B2 TX, TX LO leakage and image before and after any calibration.
6. What failed with the digital loopback (see the note on value 3 above)? Has the RF loopback been used for calibration?
7. Why the values 0x30 for register 0x0A and ADC trim 6, and what does the HAT logic do with the PA bit in the I word?
8. Where does the TETRA application live (the repository does not mention TETRA), and which latency was measured end to end with the timestamps?

## Summary for the owner
* Worth reading, not worth a deeper code study: the repository is one 1656-line file, one overlay and small examples; the useful content is the register values and a few comments.
* **Mode B2 works in silicon** for the author: register 0x12 = 0x22 (mode bits 10, XTAL / 4), 0x13 = 0x2C (R = 256, MSB alignment), SX1255 as master, full duplex, six rates, 32-bit slots, over three years. This is the evidence we wanted for `sx1255-interface.md` section 7 (question 1); the datasheet statement on p. 24 is wrong for these chips. No measurements are published.
* **Warning for option A:** the 24-bit-slot rates, including our 192 kS/s (R = 192, XTAL / 4), are commented out as "did not work correctly". Cause unknown (chip or the Pi's fixed 32-bit slot overlay). The first bench test must try 24-bit slots at 192 kS/s early and keep the 32-bit alternatives in mind.
* **Slot shift:** one comment (L / R swapped when the rate was changed while running, fixed by switching the chip's RX / TX enable off and on). No detection, no correction, no mention of a shift at stream start. Our one-word correction and warm-up strategy are not contradicted; a chip-side restart is a possible additional tool in slave mode.
* The ALSA rate is a dummy (192000) while the chip sets the real rate: a hint that the 192 kHz driver limit is soft in slave mode. It does not make 226.4 kS/s cheap (18-bit slots, custom oscillator); option A stays.
* Digital loopback: probably a code issue (value 3 sets both loopback bits), so do not take "did not work" as a chip fact. The TX-constant plus RX-LO-offset measurement is the same method as our start-up check.
* No effect on goodput or on the decisions of update 56; no change to ADRs. Next step stays the bench contact with the chip (PMOD board) and the questions above.

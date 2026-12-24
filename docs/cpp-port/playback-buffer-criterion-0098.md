<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Playback buffer criterion (task 0098 C), stated before the runs

Owner, 2026-12-20: the playback buffer is made as small as xruns allow, measured in 1 h runs of the layer with the realistic product load; the TX output latency that remains goes into `pi4_hat150`.

## The runs
* Candidates (periods of 128 frames; time at the true 150 kS/s): **12 periods = 1536 frames = 10.2 ms, 8 = 1024 = 6.8 ms, 4 = 512 = 3.4 ms**; the present prefill (3840 frames = 25.6 ms) only if all three fail. Order 12, 8, 4; going smaller stops at the first buffer that fails.
* One run = 1 h (3600 s of stream) of the **layer in worker mode** (the product's four threads, `IoBackend::ALSA`, HAT front end with the driver switched per burst and the PA through the state machine), product placement (RX core 3 FIFO 70, TX core 2 FIFO 70, I/O core 2 FIFO 80, decode core 2 normal; `isolcpus=2-3 irqaffinity=0-1`), `mlockall` under the 512 MiB limit, one board binary for all runs, cabling J2 -> 40 dB -> J1 as it is, TX gain / LO correction at the working point of task 0097 E.3.
* **Load:** the layer answers itself through the cable: a primary and an auxiliary local call, own-transmission marking off; every cycle submits one data burst (mode 10, 2048 user bytes, ACK requested) to the auxiliary call, the layer decodes it, answers with an ACK, the ACK is received back and the exchange ends; the next cycle starts at once. This is a file transfer at full speed on one board (the RX chain runs continuously, the decode worker decodes every burst, the TX thread builds and the front end switches the driver / PA per burst and per ACK). The tool prints the load (bursts per hour, TX duty, per-thread CPU) with the result.
* Fixed per run: driver lead 3.0 ms (L of the SPI criterion), PA lead 5.0 ms, tail 5 ms (the values of E.3), the ACK model of `pi4_hat150` unchanged for the three runs.

## The criterion
The **smallest buffer** with
1. playback + capture xruns per hour **not above 2** (the 20 ms reference of the 0092 H.2 run, 2 per hour), and `STREAM_FAULT` events counted as xruns,
2. the A1 check (`run_board_a1.sh`, 18 cases, two passes, product placement) on the same binary below **0.95** in the highest real-time second (0.255 at 0097),
3. every front-end action executed (no failed action), no lost critical event, `rx_overflows` 0.
If two buffers tie the smaller wins. If none of 12 / 8 / 4 meets 1-3, the present prefill is run; if it fails too the question goes to the owner with the cost in kbit/s.

## What is measured besides
Late ACKs (`acks_moved_late`, planned against actual start), the ACK lateness (actual start minus planned), exchanges completed / timed out, front-end lateness (`front_end_late_actions`, max lateness), temperature and clock before / after (a throttled run is discarded and repeated), the per-run wall time. Whether the run contains whole exchanges (self-answer through the cable) is stated in the report; if the layer cannot answer itself the ACK lateness is taken from the event times (ready sample against on-air sample).

## Time
Three runs of 1 h plus A1 (about 10 min each), 3.5 - 4 h of board time when 12 / 8 / 4 all pass; 1.5 h when 12 passes and 8 fails.

## Profile value (C.3)
`tx_output_latency` = chosen buffer + one period; the front end's lead (`max(driver lead, PA lead)` = 5 ms) is a separate floor on an ACK's start (`TxPath::ack_floor`): when it exceeds buffer + period it, not the buffer, limits the ACK, and the report says so with the kbit/s.

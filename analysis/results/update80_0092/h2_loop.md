<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0092 H.2: the 1 h continuous i2s_duplex start with the product load

Existing: the 0091 U run (`bench/hat_0091_u.sh`, `analysis/results/u_run_0091/report.md`: 704 starts per hour, 1 playback xrun in each of two hours), the i2s_duplex loop mode (spike commit 37fe83d), `txcal.sh play`, `bench/hat_0090.py run / decode`.
Reused: all of these; the U load command unchanged.
New: `txcal.sh play --loop-seconds` (one start, 60..3700 s, temperature watchdog every 5 s, threads of cores 2 / 3 every 300 s), `hat_0090 run --loop-seconds`, the driver `bench/hat_0092_loop.sh` (commits 983f0cd, c434f6a).

**Placement:** i2s_duplex (the product's I/O thread) on core 2 SCHED_FIFO 80, one start for the hour, `mlockall` held (13.96 MiB locked; memlock 131072 kB from `image/raspi`, task 0092 D, read on the board); the load `run_board_a1.sh cpp/build-pi91/stage/new - 8` in repeated passes: RX core thread core 3 FIFO 70, decode worker core 2 SCHED_OTHER, TX build proxy core 2 FIFO 70, I/O proxy core 2 FIFO 80, housekeeping duty 0.5 on cores 0 / 1, 100 % channel occupancy; control shell, hat_pa and the watchdog on cores 0-1; kernel arguments read from the board: `isolcpus=2-3 irqaffinity=0-1`; governor performance (read on the board after the run). The load is the update-79 receiver (4096 blocks, V3b on), heavier than the update-80 1024-block receiver (A1 highest second 0.321 against 0.251) and, like U's second hour, above the product on core 2 (an I/O proxy at FIFO 80 next to the real I/O thread) and on cores 0-1.

Cabling J2 -> 40 dB -> J1, fan on (owner, 2026-12-13); the corrected ladder at TX gain (3, 4), RX (1, 8), 64-QAM 5/6 (mode 10, 8 bursts, 0.71 s file, played cyclically). Run 2026-12-13 13:30:47 to 14:31:31 (+01:00).

| quantity | this run (one start, 1 h) | 0091 U, hour 2 (704 starts) |
|---|---|---|
| wall in the start | 3599.6 s, 5075 file cycles, exit 0 | 704 starts of about 1.2 s |
| mlock | held (1) | held in every start |
| xruns | **2 playback, 0 capture** (at 1521.9 s and 3052.4 s of the stream, 43.3 / 44.3 °C), both recovered inside i2s_duplex | 1 playback |
| temperature | 39.4 °C before, 43.3 at the end of the start, 45.3 after; throttled 0x0 | 43-44 °C |
| data (15 snapshots of one file cycle, every 240 s, none with an xrun inside) | 120 bursts, PER 0 (C++), SINR median 33.6 dB, EVM 2.1 % | 11263 of 11264 |

Readings:
- **The xruns are not a start-up effect.** In one continuous start they still come, about two per hour, both on the playback side, at no load pass boundary (pass 4 started 282 s before the first, pass 8 108 s before the second). So the 0091 U xruns were not caused by the starts either; the rate is of the same order (1-2 per hour).
- **Thread states:** the 300 s listings (`#loop_ps`) show on core 2 only i2s_duplex (FIFO 80, 2.5 %) and on core 3 the load's a1_bench (FIFO 70) plus its bash; the listing is too coarse to catch the moment (the nearest listings are 22 s and 52 s away from the xruns), and the per-thread names of a1_bench are not set, so its core-2 threads do not show by name. No foreign real-time thread was seen on core 2.
- **The suspect** (not proven): the load's I/O proxy at FIFO 80 on core 2, the same priority as the real I/O thread (SCHED_FIFO does not time-slice equal priorities); the product has one I/O thread, so this load is above the product here. The experiment that settles it: the same hour with the load's I/O proxy below the real I/O thread (a1_bench `--io-fifo` below 80; `run_board_a1.sh` passes 80) and, separately, a 20 ms -> 40 ms playback buffer (`--buffer-ms`), each 1 h, with a time-stamped per-thread trace on cores 2 / 3 at each xrun. Not run (one hour each; the owner's call).
- **What a playback xrun costs in the product:** a gap in the TX stream; during a burst that burst is lost (one retry: about one exchange per xrun), at idle nothing. At two per hour the goodput effect is negligible (well below 0.01 kbit/s on the published rows); the effect is on the link's retry statistics.

Files: `analysis/results/hat_txcal_0090/h1_run_h2_92.json` (run record, xrun events, thread listings), `h1_decode_h2_92.json`, `h1_summary_h2_92.md`; the 60 s check `h1_run_h2_92t.json`. Captures in `bench/hat_0090_caps/h2_92/` (not in git).

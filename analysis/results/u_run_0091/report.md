# Task 0091 U: two hours of i2s_duplex with mlock and a realistic load

**Owner summary.**
- **Result:** 1 xrun per hour in both hours (a playback xrun, in both cases at the start of one of the 704 i2s_duplex starts). The memory lock held in every start (1408 of 1408). 11263 of 11264 ladder bursts decoded in C++. The one lost burst is in the capture with the playback xrun of hour 2.
- **First hour:** it found a fault in the test tool, not the product. `txcal.sh` ran its own control shell on core 2 (the I/O core) at SCHED_FIFO 80, so its Python helpers held the I/O core for 80-150 ms per call. The fix moves the shell and helpers to cores 0-1; it was confirmed by experiment.
- **Second hour (after the fix):** the load is at the product's on a fully occupied channel, with the margin listed below.
- **Layout proposal:** no change to the product thread layout. Two owner items:
  - (1) the product's memlock limit in `image/raspi` (below);
  - (2) whether a later run should use one continuous duplex start, which would remove the per-start launch the product does not have.

Reused: `bench/hat_0090.py` (run / decode), `tools/raspi-board/hat0088/txcal.sh`, `tools/raspi-board/hat0084/lib.sh`, `cpp/tools/run_board_a1.sh` (the A1 load of tasks 0080 / 0090), `analysis/a1_load_0091.py`.
New: `bench/hat_0091_u.sh` (the driver), `--xrun-continue` / `--duplex-other` in `txcal.sh` and `bench/hat_0090.py`, the stall experiments `bench/u_stall_0091.sh` and `bench/u_stall_real_0091.sh`, and this summary (`analysis/u_run_0091.py`, `summary.json`).

Placement: i2s_duplex on core 2, SCHED_FIFO 80 (the product's I/O thread). a1_bench (load) is the RX core thread on core 3 at SCHED_FIFO 70. Its TX build is on core 2 at FIFO 70, its I/O proxy on core 2 at FIFO 80, its decode worker on core 2 at SCHED_OTHER, its monitor on core 1, and the housekeeping load on cores 0-1 at a duty of 0.5. The txcal control shell is on cores 0,1 at SCHED_FIFO 1 (hour 2; hour 1: core 2 FIFO 80). hat_pa, the SPI tool and the analysis run on cores 0-1 at SCHED_OTHER. Kernel arguments from the board: `isolcpus=2-3 irqaffinity=0-1`. Governor performance, temperature 42.8-44.8 °C, `throttled=0x0` in every cycle. Note: the per-mode Placement text in the run records still says "neighbours: none (idle board)", the default of `txcal.sh`. For these runs the neighbours are the a1_bench load given here.

## 1. The load (printed by the driver)

```
on the board, repeated passes:  bash cpp/tools/run_board_a1.sh cpp/build-pi91/stage/new - 8
a1_bench --span 8 --tx-core 2 --tx-fifo 70 --io-fifo 80 --load-cores 0,1 --load-duty 0.5 \
         --worker-core 2 --worker-policy other --monitor-core 1          (xorshift noise, V3b on, block 4096, scan 10 ms)
```

| | hour 1 (`u`) | hour 2 (`u2`) |
|---|---|---|
| a1_bench cases / passes | 314 / 18 | 321 / 18 |
| A1 highest real-time second (limit 0.95) | 0.333, all PASS | 0.327, all PASS |
| CPU per core, max (mean): core 0 | 0.499 (0.436) | 0.498 (0.418) |
| core 1 | 0.500 (0.434) | 0.500 (0.417) |
| core 2 (TX build, I/O, worker; plus i2s_duplex at 2 %) | 0.139 (0.098) | 0.141 (0.098) |
| core 3 (RX core thread) | 0.271 (0.126) | 0.271 (0.126) |
| decode fraction of the RX thread, max (mean) | 0.146 (0.121) | 0.146 (0.121) |
| channel occupancy | 100 % (exchanges back to back: burst + 14.2 ms turn-around + 39.05 ms ACK slot); burst share of the exchange 0.28-0.98 | same |
| decodes in a1_bench | 9616 / 9627 (11 dropped) | 9786 / 9786 |
| I/O proxy late per case: median / > 20 ms / max | 150.8 ms / 310 of 314 / 157.7 ms | 8.1 ms / 3 of 321 / 48.6 ms |

**Load against the product (one line):** in hour 2, on a fully occupied channel, the load is at the product's on cores 2-3 (the same RX core thread, TX build and decode at 100 % occupancy) and above it on cores 0-1 (housekeeping duty 0.5 kept as a margin) and on core 2 (the a1 I/O proxy runs in addition to the real i2s_duplex I/O). Hour 1 was further above the product because of the tool fault of section 3.

## 2. The I2S chain (`bench.hat_0090 run --conditions corr --rx 1,8 --rx-offset-db -8 --xrun-continue`, 16 cycles of about 4 min per hour)

| | hour 1 | hour 2 |
|---|---|---|
| elapsed | 3682 s | 3786 s |
| i2s_duplex starts (8-burst ladder file, 1.05-1.2 s each) | 704 | 704 |
| mlock held (`mlockall` rc 0) | 704 / 704 | 704 / 704 |
| xruns (counted without stopping) | 1 playback (cycle 2, mode 2, start 0, 43.8 °C) | 1 playback (cycle 8, mode 0, start 2, 43.3 °C) |
| ladder bursts decoded (C++) | 5632 / 5632 | 5631 / 5632 |
| SINR median / 5 % point | 31.9 / 28.5 dB | 30.9 / 27.7 dB |

**Xruns per hour: 1 and 1.**
- The lost burst of hour 2 is in the xrun capture: its SINR is 5.7 dB, and the other seven bursts of that capture decoded at 29.9-34.3 dB. So the playback gap hit that burst.
- The hour-1 xrun fell outside the bursts: all 8 decoded.
- At the hour-2 xrun (hour 1 ran before the thread listing was added), the threads on cores 2 and 3 (`#xrun_ps`) were the kernel threads and the load's a1_bench / bash at FIFO 70 on core 3. There was no foreign real-time thread on core 2.

## 3. Cause, by experiment

The first hour showed late I/O in the load (150 ms median) and 11 dropped decodes. Short runs with the real chain (44 starts each, `bench/u_stall_real_0091.sh`) and with a simulated device (`bench/u_stall_0091.sh`) isolated the cause:

| variant | change | I/O proxy late max | dropped decodes | xruns |
|---|---|---|---|---|
| A | as hour 1 (i2s_duplex FIFO 80, txcal shell on core 2 FIFO 80) | 153.5 ms | 1 | 1 (capture) |
| B | i2s_duplex without chrt | 155.2 ms | 0 | 0 |
| Afix | txcal Python helpers (`jf`, `finish`, JSON parses) moved to cores 0-1 SCHED_OTHER | ≤ 75 ms | 2 | 0 |
| Bfix | Afix, i2s_duplex without chrt | ≤ 75 ms | 0 | 0 |
| Afix2 | the txcal control shell itself on cores 0,1 at FIFO 1 (`PLACE_CPU=0,1 PLACE_FIFO=1`) | ≤ 9.6 ms | 0 | 0 |

- **Cause:** `board_placement.sh` re-executed the test's control shell on core 2 at SCHED_FIFO 80, so every fork and Python call of the test tool ran there above the a1 TX build and the I/O proxy. This is a test-tool artefact. In the product, core 2 holds only the TX build and the I/O thread.
- **Not the cause:** whether i2s_duplex uses chrt (A against B).
- **What remains, ≤ 10 ms typical, 48.6 ms once in an hour:** the per-start launch of i2s_duplex, a fresh process with mlock and an ALSA open every 1.2 s. With the simulated device the launch alone made the proxy late by 13-21 ms. The product's I/O thread starts once.
- **The two xruns** are both playback xruns inside a start. One xrun per hour is too few to bisect within this task. The experiment that settles it is one continuous duplex start for an hour. That needs a long stream file, which needs a memlock limit above the 8 MB of user `klaus` (section 4).

**Proposal (no change made):** no change to the product thread layout of `docs/cpp-port/threading-model.md`. The fix is in the test tool and is committed (`txcal.sh`, `lib.sh`).

## 4. Memory lock (owner item)

- `mlockall(MCL_CURRENT)` fails with ENOMEM above the 8 MB memlock limit of user `klaus`.
- The libraries take about 4 MB (libc 1.7, libasound 1.2, libm 0.6). Stream file plus capture must therefore stay under about 3 MB, so the runs used 8-burst ladder files (1.05-1.2 s).
- The product process holds the Demodulator alone at 18.7 MB (review package 0091, question 4).
- **Owner item:** the product's modem service needs a memlock limit above its resident size, for example `LimitMEMLOCK=64M` in its unit, set in `image/raspi/`. It is not written yet; it waits for your go and the value.

## 5. Goodput and redundancy

- Goodput: no change (test tool and measurement only): 0 kbit/s.
- Redundancy check: no protocol change.

Files: `summary.json` (both hours: chain, load, I/O lateness). The per-cycle run / decode records (`analysis/results/hat_txcal_0090/h1_*_u*_c*.json`, `h1_run_ustr_*.json`, 2.9 MB) and the captures (`bench/hat_0090_caps/u*/`) are kept locally and not tracked. The load logs are on the board (`work/u91load.log`, `work/u291load.log`).

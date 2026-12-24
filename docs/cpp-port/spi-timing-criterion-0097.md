# SPI timing criterion for the HAT front end (task 0097 E.2)

Stated before the run (owner's condition of 2026-12-18, design question 6, Matthias's condition in `reply-20261217.md` answer 6): the TX thread switches the front end (SX1255 driver bit, later the PA and gain writes); the time a mode-register write blocks and the lateness against the due sample are measured on the Pi in the product configuration. This file fixes what counts as "well inside the budget" **before** the numbers exist. Tool: `cpp/tools/spi_timing.cpp` (it prints the verdict from exactly these formulas).

## What is measured
The library's own `FrontEnd` (HAT back end, `cpp/src/transceiver/front_end.*`, `hat_spi.*`): `perform()` queues the action with its due device sample, the thread sleeps until `next_due_mono_ns()`, `run_due()` carries it out. One mode-register write is one `SPI_IOC_MESSAGE` ioctl of 2 bytes (`HatSpi::write_mode`: MODE 0x0F driver on / 0x07 driver off, as task 0091).

* **block** = the time `run_due()` is in the call, seen from outside with `CLOCK_MONOTONIC_RAW` (the SPI ioctl plus the front end's bookkeeping).
* **lateness** = start of the action minus its due time (CLOCK_MONOTONIC; includes the wake-up latency of the sleep and the scheduling of the TX thread).
* **completion** = end of the action minus its due time = lateness + block. This is the quantity the criterion bounds: the driver is really on only after the write has completed.
* 100000 writes, alternately driver on / off, one every 10 ms (about 17 minutes), the PA control idle (no GPIO line is requested or driven: `use_pa = false`), no RF (the TX stream is silence), `--allow-hardware --allow-tx` given by the owner's go.

Product configuration (CLAUDE.md "Test board"): the measuring thread plays the TX thread: **core 2, SCHED_FIFO 70, memory locked** (`--placement product`); the other threads run: the layer in worker mode on a recorded HAT stream (`--load-file`, looped, real time): I/O thread core 2 FIFO 80, decode worker core 2 SCHED_OTHER, RX core 3 FIFO 70, which is the A1-like load of the RX core. The kernel arguments (`isolcpus=2-3 irqaffinity=0-1`) are read from `/proc/cmdline` and printed in the `Placement:` line. A run on a throttled board is discarded and repeated (temperature and frequency before and after).

## The numbers of the budget
| Symbol | Value | Source |
|---|---|---|
| L, driver lead | **3.0 ms** (a proposal: the profile has no `driver_lead` field yet; configuration value `TransceiverConfig::driver_lead`, 450 device samples at 150 kS/s) | design part 7: lead = SPI write + 0.2 ms settling + margin, inside the 7.1 ms turn-around; 3.0 ms leaves 4.1 ms of the 7.1 ms |
| S, driver settling | 0.2 ms | task 0091 (`analysis/results/update79_0091/report.md`) |
| M, mapping error | one I2S period: **0.853 ms** at 128 frames / 150 kS/s (0.427 ms at 64 frames) | `counter_time_map.h`: the I/O thread's (counter, time) pair is stamped once per period, so the conversion of a due sample to a time errs by at most one period (plus 50 ppm times the extrapolation distance, 50 us at one second ahead) |
| T, turn-around | 7.1 ms | `HwProfile.ack_floor`, requirement 2 |

The mapping error cannot be measured by the tool (it is its own clock, the mapping is exact); it is a stated bound that the criterion adds. It is measured for real in part G with the ALSA back end (counter stamps against the clock).

## The criterion (all must hold)
* **C1** max(completion) + M < (L - S) / 2: the worst case plus the mapping error stays inside half the lead budget. With the numbers above: max(completion) < 0.547 ms (0.973 ms with 64-frame periods).
* **C2** p99.99(completion) < (L - S) / 4 = 0.70 ms: the tail is well inside.
* **C3** L + M + max(completion) <= T = 7.1 ms: lead and errors stay inside the turn-around budget.
* **C4** at least 100000 writes, no failed write, no write that started before its due time; the loaded layer ran without `rx_errors` / `rx_overflows`.

**If any item is missed: stop part E, report the distribution, and the owner reopens design question 6** (the alternative of design part 7: the I/O thread carries out the actions at the period that contains the sample; or a dedicated switching thread). A pass means: the TX thread switches the front end in the product, with the lead L = 3.0 ms (or the smaller lead that the measured worst case allows; the lead is a configuration value).

## Reading the result
`SPI_TIMING {...}` (also written with `--out`): for block, lateness and completion: min, p50, p99, p99.9, p99.99, max (ns) and the histogram (buckets below 10, 20, 50, 100, 200, 500 us, 1, 2, 3, 5, 7.1 ms and above); the load's counters; the criterion with its inputs and each item's verdict. The number that decides is `max(completion_ns)`; `p99.99` is the tail.

## How to run (the lead, on the board, after the owner's go)
```
spi_timing --allow-hardware --allow-tx --placement product --load-file /home/klaus/work/hat_stream.cf32 --device-rate 150000 --out /home/klaus/work/spi_timing.json
```
The load file is a recorded HAT I2S stream converted with `stageb_convert IN.i2sf OUT.cf32 --no-adapter`. Needs the rights for SCHED_FIFO and `mlockall` (the product's limits). The tool restores the driver bit to off (MODE 0x07) at its end.

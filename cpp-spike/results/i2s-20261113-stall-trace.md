# I2S stall: root trace and confirmation (2026-11-13, owner decision 2 of task 0064)

Trace: `cpp-spike/board-scripts/i2s_stall_trace.sh`, run by the owner as root (read-only `perf record -a -g`, 20 s of a
FIFO 70 minute; sched, workqueue, softirq, irq, timer, ipi events; 520 240 events). Analysis:
`cpp-spike/board-scripts/stall_trace_analyse.py stall_trace.txt.gz` (raw trace stays on the board, 4.6 MB gzip, not
committed). Load as in `i2s-20261113-step6-cpu0-probes.md`; DMA interrupt on CPU0. That minute: 43 capture xruns, max
43 ms. Fair server cpu3: runtime 50 ms per 1000 ms; `sched_rt_runtime_us` 950000 per 1000000.

## Cause: RT bandwidth throttling on core 3
- **RT time on core 3 per 1 s window: 950 ms in every full window** (19 of 19; I/O thread `i2s_duplex` FIFO 80 +
  receive proxy FIFO 70). Then the kernel throttles every RT task on core 3 for the rest of the second.
- **CPU share on core 3** over the 20 s: `i2s_duplex` 47.6 %, `proxy_load` (receive) 47.4 %, idle 4.9 %.
- **I/O thread gaps > 3 ms: 27 in 20 s**, of which 20 are 40-51 ms, about one per second. In each long gap core 3 is
  **idle** (`swapper/3`) although the I/O thread has been woken (`sched_wakeup ... target_cpu=003` 0.6 ms into the
  gap) and the receive proxy is runnable (`prev_state=R`); at the end of the gap an IPI and the switch back to
  `i2s_duplex`. The kernel logs `sched: RT throttling activated`.
- `ksoftirqd/3` and `kworker/3:0` (the only work item on core 3: `psi_avgs_work`, 29 times) are starved as a side
  effect; nothing on the I2S path waits for them.
- Why busy housekeeping cores are needed: the spike I/O thread hashes every sample, about 0.21 core on an idle board
  but 0.48 core with spin + memcpy on cores 0-1 (memory contention, likely). With idle housekeeping cores the RT sum on
  core 3 stays below 0.95 and nothing is throttled.

## Confirmation without root: lighter receive proxy, still FIFO 70 (`RXT`, `i2s_step4_probe.sh`, `i2s_step4.sh`)
| receive proxy FIFO 70 target (measured CPU) | duration | capture xruns | read lateness 99.99 % / max |
|---|---|---:|---|
| 0.43 (0.47) | 5 x 60 s | 39-43 per minute | 700-735 µs / 7.5-50.1 ms |
| 0.40 (0.43) | 60 s | 0 | 662 µs / 1.13 ms |
| 0.30 (0.33) | 60 s | 0 | 756 µs / 0.90 ms |
| **0.40 (0.42)** | **1 h** (`i2s-20261113-step7-fifo-rxt040.txt`) | **101** (+8 playback), 0 bit errors | 609 µs / **18.0 ms** |

The hour: core 3 idle 8.6 % (RT about 0.91 core on average). First 25 min: 1 xrun but maxima of 8-17 ms (short
throttle windows absorbed by the 20 ms ring); after that 10-18 xruns per 5 minutes, temperature 64-70 °C, 1296 MHz
throughout. An average of 0.91 leaves too little margin: some 1 s windows still reach 0.95.

## Consequence
The RT work on core 3 (I/O thread + receive DSP) must stay clearly below 0.95 of the core **in every second**, under
the full housekeeping load, or the RT limit has to be lifted (`kernel.sched_rt_runtime_us = -1`, an image change the
owner decides). The spike I/O thread (hashing, 0.48 core under load) is pessimistic; the real I/O thread only copies,
its share under load is not measured. With the receive thread at SCHED_OTHER no RT throttling occurs (1 h: 0 xruns,
max 6.67 ms; that 6.67 ms has another cause, not traced).

# I2S stall probes with the DMA interrupt back on CPU0 (2026-11-13, owner decision 1 of task 0064)

Board state: `i2s-dma-irq-core3.service` disabled by the owner, rebooted; DMA IRQ 30 effective affinity 0; `ksoftirqd/3`
back at SCHED_OTHER; kernel 6.18.60, `isolcpus=2-3 irqaffinity=0-1`, governor `performance`, 1296 MHz throughout,
30-61 °C. Load as in addendum 4 S3: spin on cores 0 and 1, memcpy on core 1, transmit proxy (`proxy_load tx`, FIFO 70,
core 2, burst + ACK + adapter every 0.5 s), I/O thread `i2s_duplex` FIFO 80 on core 3, period 128, ring 20 ms, 60 s
each (`cpp-spike/board-scripts/i2s_step4_probe.sh`, variant = receive proxy `proxy_load rx` on core 3, 0.43 core).

| receive proxy on core 3 | runs | capture / playback xruns per 60 s | read lateness 99.99 % | max |
|---|---:|---|---|---|
| none | 1 | 0 / 0 | 715 µs | 0.96 ms |
| SCHED_OTHER | 1 | 0 / 0 | 733 µs | 1.23 ms |
| SCHED_OTHER, **1 h** (`i2s_step4.sh` with `RXFIFO=0`; `i2s-20261113-step6-cpu0-rxother.txt`) | 1 | 0 / 0 (0 bit errors in 691 M frames, ring at most 1280 of 3840 frames) | 602 µs | **6.67 ms** |
| SCHED_FIFO 70 | 5 | 39-43 / 1-3 | 700-735 µs | 7.5, 17.7, 50.1, 50.1, 50.1 ms |

The hour: better than step 4 (interrupt on core 3, same load, 9.36 ms); D1 (NEON) = 6.55 + 6.67 = **13.2 ms, 0.8 ms left**.

FIFO 70: same as with the interrupt on core 3 (2026-11-12: 56-59 per minute). **The stall does not depend on where the DMA
interrupt runs.** With the interrupt on CPU0 `ksoftirqd/3` gets 0-1 ticks per minute, so the DMA softirq is not on
core 3 at all; yet the stall stays.

## Who waits on core 3 (`core3snap.sh`, schedstat before and after one FIFO 70 minute; no root)

| thread (SCHED_OTHER, bound to core 3) | run time | time runnable but waiting | times run |
|---|---|---|---|
| `ksoftirqd/3` | 6.6 ms | 18 789 ms | 42 |
| `kworker/3:0-events` | 4.4 ms | 9 638 ms | 33 |
| other core-3 threads | 0 | 0 | 0 |

The minute had 42 segments (39 + 2 xruns + start). The FIFO receive proxy starves both per-CPU kernel threads for
about 0.3-0.45 s at a time; they get to run about once per stall. Several maxima are 50.1 ms, the SCHED_OTHER share
the kernel keeps per second (`sched_rt_runtime_us` 950000 of 1000000; on 6.18 the fair server); the kernel logged
`sched: RT throttling activated` once on 2026-11-12. The likely chain: the FIFO receive thread starves a per-CPU work
item or softirq on core 3; something on the I2S path waits for it (directly, or through a flush that a busy
housekeeping core runs); after up to a second the 50 ms reserve runs it. Why saturated housekeeping cores are needed
is open: unbound workqueues are limited to cores 0-1 (`/sys/devices/virtual/workqueue/cpumask` = 3).

**Not yet proven:** which work item and which waiter. Root trace: `cpp-spike/board-scripts/i2s_stall_trace.sh` (owner
runs it with sudo; read-only, `perf record` of sched, workqueue, softirq, irq, timer and ipi events with kernel call
chains over 20 s of a failing minute).

Raw logs: `/home/klaus/work/step6probe*.log`, `step6p_*.log`, `step6snap.log` on the board (not committed; the
`"final"` lines are reproduced in the table).

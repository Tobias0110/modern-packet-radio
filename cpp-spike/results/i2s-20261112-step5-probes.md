# I2S probes with the DMA interrupt on core 3 (task 0064 item 3b/3c), 2026-11-12, 60 s each
Wired loopback, H3 master, period 128, ring 20 ms; I/O thread = `i2s_duplex` SCHED_FIFO 80 (it hashes every sample: 0.21 core alone);
receive proxy = `proxy_load rx` (about 0.42-0.50 core, gated idle second + burst decodes); transmit proxy = `proxy_load tx` on core 2, FIFO 70, every 0.5 s.
Scripts: `cpp-spike/board-scripts/i2s_step4_probe.sh` and inline commands of the session. Board: `isolcpus=2-3 irqaffinity=0-1`, DMA interrupt 30 on core 3.

| ksoftirqd/3 | I/O core | receive proxy (core 3) | transmit proxy (core 2) | cores 0 / 1 | capture xruns / 60 s | read lateness max / 99.99 % |
|---|---|---|---|---|---:|---|
| SCHED_OTHER (step 4) | 3 | none | FIFO 70 | spin / spin + memcpy | 0 | 1403 / 677 µs |
| SCHED_OTHER | 3 | SCHED_OTHER | FIFO 70 | spin / spin + memcpy | 0 | 1369 / 820 µs |
| SCHED_OTHER | 3 | **FIFO 70** | FIFO 70 | spin / spin + memcpy | **56** | 50131 / 933 µs |
| FIFO 75 (step 5b) | 3 | **FIFO 70** | FIFO 70 | spin / spin + memcpy | **59** | 1577 / 566 µs |
| FIFO 75 | 3 | FIFO 70, 0.25 target (runs at 0.42) | FIFO 70 | spin / spin + memcpy | **59** | 1425 / 630 µs |
| FIFO 75 | 2 | FIFO 70 | none | idle / idle | 0 | 209 / 74 µs |
| FIFO 75 | 3 | FIFO 70 | none | idle / idle | 0 | 130 / 68 µs |
| FIFO 75 | 3 | FIFO 1 | none | idle / idle | 0 | 155 / 66 µs |
| FIFO 75 | 3 | FIFO 69 | none | idle / idle | 0 | 314 / 70 µs |
| FIFO 75 | 3 | FIFO 70 | FIFO 70 | idle / idle | 0 | 418 / 369 µs |
| FIFO 75 | 3 | FIFO 70 | none | spin / spin + memcpy | **58** | 50118 / 283 µs |
| FIFO 75 | 3 | FIFO 70 | none | spin / spin | **10** | 18738 / 12662 µs |
| FIFO 75 | 3 | FIFO 70 | none | idle / memcpy | 0 | 808 / 264 µs |
| FIFO 75 | 3 | FIFO 70 | none | spin / idle | 0 | 729 / 153 µs |
| FIFO 75 | 3 | FIFO 70 | none | spin / spin (2nd run, kernel threads sampled) | 16 | - |

Reading: the stall needs **both** conditions: a SCHED_FIFO receive thread on core 3 **and** both housekeeping cores (0, 1) saturated with
SCHED_OTHER work. Either alone gives 0 xruns. Raising `ksoftirqd/3` to FIFO 75 (step 5b) does not change it, so it is not (only) the
deferred softirq on core 3. The kernel logged `sched: RT throttling activated` once (at 231 s uptime, during the first FIFO-70 probe);
the RT load on core 3 is about 0.65 core, below the 0.95 limit, so throttling is not proven to be the cause. CPU time of kernel threads
over a failing minute: `rcu_sched` 7 ticks, `irq/152-ths` 6, kworkers on 0-1 3 each, `kworker/3:2-events` 1, `ksoftirqd/3` 1: none stands out.
Next diagnostic needs root (owner): `perf sched record` or `trace-cmd record -e sched_switch -e sched_wakeup -e irq` over a failing minute,
or a temporary `sysctl kernel.sched_rt_runtime_us=-1` to test the throttling hypothesis.

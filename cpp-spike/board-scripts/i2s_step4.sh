#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0064 item 3(b): I2S D2 with the real arrangement (jitter matrix step 4: DMA interrupt on core 3 by
# i2s-dma-irq-core3.service). 1 h, period 128, ring 20 ms. Core 3: I2S I/O thread SCHED_FIFO 80 above the receive
# proxy (proxy_load rx, FIFO 70, ~0.5 core). Core 2: transmit proxy (proxy_load tx, FIFO 70, burst + ACK + adapter every
# 0.5 s, long-running, never restarted). Cores 0 and 1: spin + memcpy (as addendum 3). Run from work/cpp-spike/build/cross/bin.
D=${D:-3600}
T(){ echo "#$1 temp $(cat /sys/class/thermal/thermal_zone0/temp) freq $(cat /sys/devices/system/cpu/cpu3/cpufreq/scaling_cur_freq) gov $(cat /sys/devices/system/cpu/cpu3/cpufreq/scaling_governor) uptime $(cut -d' ' -f1 /proc/uptime)"
     grep -E '^cpu[23] ' /proc/stat | sed 's/^/#stat /'; grep -E 'dma-controller|arch_timer|IPI[0-9]' /proc/interrupts | sed 's/^/#irq /'
     n=$(awk -F: '/1c02000\.dma-controller/ { gsub(/ /, "", $1); print $1; exit }' /proc/interrupts); echo "#dma irq $n effective $(cat /proc/irq/$n/effective_affinity_list)"; }
T before
# SPIN="0 1" (default, addendum 3 D2 load) or SPIN="" (step 5b hour: core 0 free; with both housekeeping cores saturated by
# SCHED_OTHER work and a SCHED_FIFO receive thread on core 3 the I2S path stalls, 10-58 xruns per minute, cause open)
for c in ${SPIN-0 1}; do taskset -c $c ./spin $((D+20)) >/dev/null & done
taskset -c 1 ./jitter --memload $((D+18)) >/dev/null &
./proxy_load rx $((D+15)) 3 ${RXFIFO:-0} ${RXT:-0.43} > rx_proxy.out &   # RXFIFO 0 = SCHED_OTHER (FIFO 70 starves ksoftirqd/3: probe 2026-11-12)
./proxy_load tx $((D+15)) 2 70 0.5 > tx_proxy.out &
sleep 5
./i2s_duplex --period 128 --buffer-ms 20 --seconds $D --core 3 --fifo 80 --report-s 300
echo "#rc $?"
T after; echo "#ksoftirqd/3 ticks $(awk "{print \$14+\$15}" /proc/$(pgrep -x ksoftirqd/3)/stat)"
wait
grep final rx_proxy.out tx_proxy.out | sed 's/^/#proxy /'

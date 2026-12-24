#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# DMA controller interrupt (1c02000.dma-controller, the only DMA engine of the H3; on this board its only user is I2S0,
# DRQ 3) to the core of the I2S I/O thread. Jitter matrix step 8b (task 0065 item 1b): I2S_DMA_IRQ_CPU=2, the I/O
# thread on core 2. Earlier step 4 (task 0064) used core 3: not better (addendum 4 S3, S7). The number is looked up by
# name, not hard-coded (IRQ 30 on 6.18.60). Every other interrupt stays on cores 0-1 (kernel argument irqaffinity=0-1).
# Settings: /etc/default/i2s-dma-irq
#   I2S_DMA_IRQ_CPU          core for the interrupt (default 2)
#   I2S_DMA_KSOFTIRQD_FIFO   empty (default): ksoftirqd/N stays SCHED_OTHER; a number: ksoftirqd/N to SCHED_FIFO with that
#                            priority (step 5b of task 0064 used 75 on core 3; it did not help)
# Usage: i2s-dma-irq.sh [--restore]   (--restore: interrupt back to cores 0-1, ksoftirqd/N back to SCHED_OTHER)
# Started by i2s-dma-irq.service, which apply.sh installs but does NOT enable (the owner enables it for a measurement).
set -eu
I2S_DMA_IRQ_CPU=2 I2S_DMA_KSOFTIRQD_FIFO=
[ -r /etc/default/i2s-dma-irq ] && . /etc/default/i2s-dma-irq
cpu=$I2S_DMA_IRQ_CPU
case "$cpu" in 0|1|2|3) ;; *) echo "i2s-dma-irq: I2S_DMA_IRQ_CPU=$cpu is not a core 0-3" >&2; exit 1 ;; esac
n=$(awk -F: '/1c02000\.dma-controller/ { gsub(/ /, "", $1); print $1; exit }' /proc/interrupts)
[ -n "$n" ] || { echo "i2s-dma-irq: 1c02000.dma-controller not in /proc/interrupts" >&2; exit 1; }
t=$(pgrep -x "ksoftirqd/$cpu") || { echo "i2s-dma-irq: ksoftirqd/$cpu not found" >&2; exit 1; }
if [ "${1:-}" = --restore ]; then
    echo 0-1 > "/proc/irq/$n/smp_affinity_list"
    chrt -o -p 0 "$t"
else
    echo "$cpu" > "/proc/irq/$n/smp_affinity_list"
    [ -n "$I2S_DMA_KSOFTIRQD_FIFO" ] && chrt -f -p "$I2S_DMA_KSOFTIRQD_FIFO" "$t"
fi
echo "i2s-dma-irq: IRQ $n affinity $(cat /proc/irq/$n/smp_affinity_list), effective $(cat /proc/irq/$n/effective_affinity_list 2>/dev/null); ksoftirqd/$cpu (pid $t) $(chrt -p "$t" | tr '\n' ' ')"

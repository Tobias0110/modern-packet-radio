#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0065 item 1(b)-(c) and item 2: jitter matrix steps 8a / 8b and the load curve. Run from
# work/cpp-spike/build/cross/bin as klaus. Arrangement: I2S I/O thread SCHED_FIFO 80 on core 2 (only copies; checker and
# pattern generator SCHED_OTHER on core CHK), transmit proxy FIFO 70 on core 2 (long-running, burst + ACK + adapter every
# 0.5 s), receive proxy FIFO 70 ALONE on core 3 at RXT core. Housekeeping load on cores 0 and 1: spin at DUTY on each and the
# memcpy load at DUTY on core 1 (DUTY 1 = the D2 load of tasks 0063 / 0064). The DMA interrupt is wherever the owner's
# i2s-dma-irq.service puts it (8a: service off, cores 0-1; 8b: service on, core 2): logged before and after.
# Env: D seconds (60), RXT receive-proxy load (0.43), DUTY (1.0), CHK checker core (0), CORR phase correction (rx),
#      FLOOD_AT / FLOOD_S flood phase of the receive proxy (item 1c; empty = none), CAP backlog cap in s of input (1.0;
#      task 0066 item 5), REPORT progress interval (60).
D=${D:-60} RXT=${RXT:-0.43} DUTY=${DUTY:-1.0} CHK=${CHK:-0} CORR=${CORR:-rx} REPORT=${REPORT:-60}
n=$(awk -F: '/1c02000\.dma-controller/ { gsub(/ /, "", $1); print $1; exit }' /proc/interrupts)
T(){ echo "#$1 temp $(cat /sys/class/thermal/thermal_zone0/temp) freq $(cat /sys/devices/system/cpu/cpu3/cpufreq/scaling_cur_freq) gov $(cat /sys/devices/system/cpu/cpu3/cpufreq/scaling_governor) uptime $(cut -d' ' -f1 /proc/uptime) dma_irq $n effective $(cat /proc/irq/$n/effective_affinity_list)"
     grep -E 'dma-controller' /proc/interrupts | sed 's/^/#irq /'
     for c in 0 1 2 3; do echo "#ksoftirqd/$c ticks $(awk '{print $14+$15}' /proc/$(pgrep -x ksoftirqd/$c)/stat)"; done; }
echo "#step8 D=$D RXT=$RXT DUTY=$DUTY CHK=$CHK CORR=$CORR FLOOD_AT=${FLOOD_AT:-} FLOOD_S=${FLOOD_S:-} CAP=${CAP:-1.0}"
T before
for c in 0 1; do taskset -c $c ./spin $((D+20)) "$DUTY" >/dev/null & done
taskset -c 1 ./jitter --memload $((D+18)) "$DUTY" >/dev/null &
./proxy_load rx $((D+15)) 3 70 "$RXT" ${FLOOD_AT:+$((FLOOD_AT+5)) $FLOOD_S 1.3 ${CAP:-1.0}} > rx_proxy.out &
./proxy_load tx $((D+15)) 2 70 0.5 > tx_proxy.out &
sleep 5
taskset -c 0 python3 rt_sampler.py "$D" rt_sampler.csv > rt_sampler.out &
./i2s_duplex --period 128 --buffer-ms 20 --seconds "$D" --core 2 --fifo 80 --checker-core "$CHK" --correct-phase "$CORR" --report-s "$REPORT"
echo "#rc $?"
T after
wait
cat rt_sampler.out
grep -h -E 'final|flood' rx_proxy.out tx_proxy.out | sed 's/^/#proxy /'

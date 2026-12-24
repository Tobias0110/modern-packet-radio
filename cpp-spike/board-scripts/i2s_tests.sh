#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0063 item 2b: wired I2S0 loopback (J2-19 to J2-21), H3 as clock master, 192 kHz, 2 x 32-bit slots, card hw:loopback,0.
# Run from work/cpp-spike/build/cross/bin. Board: isolcpus=2-3 irqaffinity=0-1, governor performance.
# Part 1: sweep period 64 / 128 / 256 frames x ring 20 / 40 ms, 120 s each, I/O thread SCHED_FIFO 80 on core 3, idle board.
# Part 2: criterion D2, 1 hour, period 128, ring 20 ms, core 3 FIFO 80, under load: spin on cores 0 and 1, memcpy on core 1.
T(){ echo "#temp $(cat /sys/class/thermal/thermal_zone0/temp) freq $(cat /sys/devices/system/cpu/cpu3/cpufreq/scaling_cur_freq) gov $(cat /sys/devices/system/cpu/cpu3/cpufreq/scaling_governor)"; }
T
for p in 64 128 256; do for b in 20 40; do
    echo "#sweep period $p ring $b"
    ./i2s_duplex --period $p --buffer-ms $b --seconds 120 --core 3 --fifo 80 --report-s 60
    echo "#rc $?"
done; done
T
D=3600
echo "#d2 period 128 ring 20 loaded $D s"
for c in 0 1; do taskset -c $c ./spin $((D+15)) >/dev/null & done
taskset -c 1 ./jitter --memload $((D+12)) &
sleep 3
./i2s_duplex --period 128 --buffer-ms 20 --seconds $D --core 3 --fifo 80 --report-s 300
echo "#rc $?"
wait; T
grep -E "i2s|dma" /proc/interrupts

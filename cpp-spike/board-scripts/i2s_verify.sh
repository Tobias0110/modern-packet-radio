#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0063 item 2b, second pass (2026-11-10): the first pass (i2s_tests.sh) had 0 xruns but never locked, because the
# linked start came up with L/R swapped (one slot); i2s_duplex now searches the delay in slots. This pass:
# Part 1: 20 starts of 5 s each (period 128, ring 20 ms) -> how often the slot shift occurs and the round-trip delay.
# Part 2: D2 again, 1 hour under load (spin on cores 0 and 1, memcpy on core 1), every slot checked.
# Run from work/cpp-spike/build/cross/bin. Board: isolcpus=2-3 irqaffinity=0-1, governor performance.
T(){ echo "#temp $(cat /sys/class/thermal/thermal_zone0/temp) freq $(cat /sys/devices/system/cpu/cpu3/cpufreq/scaling_cur_freq) gov $(cat /sys/devices/system/cpu/cpu3/cpufreq/scaling_governor)"; }
T
for i in $(seq 1 20); do
    echo "#start $i"
    ./i2s_duplex --period 128 --buffer-ms 20 --seconds 5 --core 3 --fifo 80 --report-s 10 | grep -E '"acquired"|"final"'
    echo "#rc $?"
done
T
D=${D:-3600}
echo "#d2 period 128 ring 20 loaded $D s"
for c in 0 1; do taskset -c $c ./spin $((D+15)) >/dev/null & done
taskset -c 1 ./jitter --memload $((D+12)) &
sleep 3
./i2s_duplex --period 128 --buffer-ms 20 --seconds $D --core 3 --fifo 80 --report-s 300
echo "#rc ${PIPESTATUS[0]}"
wait; T
grep -E "i2s|dma" /proc/interrupts

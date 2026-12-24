#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0063 item 1b, jitter matrix step 3 (isolcpus=2-3 irqaffinity=0-1). Run from work/cpp-spike/build/cross/bin.
# 3a: receive thread alone: jitter SCHED_FIFO 80 on core 3; spin on cores 0 and 1, memcpy load on core 1. 10 min.
# 3b: both threads: as 3a plus a second jitter (FIFO 80) on core 2 as the transmit thread and the transmit
#     work (bench_tx burst and ACK build, SCHED_OTHER, in a loop) on core 2. 10 min.
T(){ echo "#temp $(cat /sys/class/thermal/thermal_zone0/temp) freq $(cat /sys/devices/system/cpu/cpu3/cpufreq/scaling_cur_freq) gov $(cat /sys/devices/system/cpu/cpu3/cpufreq/scaling_governor)"; }
D=600
echo "#step 3a"; T
for c in 0 1; do taskset -c $c ./spin $((D+15)) >/dev/null & done
taskset -c 1 ./jitter --memload $((D+12)) &
sleep 3; ./jitter $D 3 1000; wait; T
grep -E "^ *(31|139|140|150):" /proc/interrupts
echo "#step 3b"; T
for c in 0 1; do taskset -c $c ./spin $((D+15)) >/dev/null & done
taskset -c 1 ./jitter --memload $((D+12)) &
( end=$((SECONDS+D+10)); while [ $SECONDS -lt $end ]; do taskset -c 2 ./bench_tx >/dev/null 2>&1; done ) &
sleep 3
./jitter $D 2 1000 | sed 's/"bench":"jitter"/"bench":"jitter","thread":"tx_core2"/' &
./jitter $D 3 1000 | sed 's/"bench":"jitter"/"bench":"jitter","thread":"rx_core3"/'
wait; T
grep -E "^ *(31|139|140|150):" /proc/interrupts

#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0091 U, the cause of the I/O-proxy lateness (up to 158 ms) and the dropped decodes of the 1 h run, by experiment ON THE BOARD (no radio, no HAT: i2s_duplex
# with the simulated devices null / loop:0): the a1 load of run_board_a1.sh (cases 10:512:0,6:2048:0, span 8) while i2s_duplex is started every 4.5 s on core 2 as
# txcal.sh starts it (A: `chrt -f 80` around it, so the file read and mlockall run at FIFO 80), or at SCHED_OTHER with i2s_duplex's own --fifo 80 after its mlockall (B),
# or not at all (C). Logs: /home/klaus/work/ustall_<variant>.log.
#   bash bench/u_stall_0091.sh        (on the PC: starts the board job ustall91)
set -u
cd "$(dirname "$0")/.."
tools/raspi-board/raspi-sync-up bench/hat_0090_files/corr_m00.i2sf >/dev/null
tools/raspi-board/raspi-run ustall91 bash -c '
B=cpp/build-pi91/stage/new; D=cpp-spike/build-a64/bin/i2s_duplex; F=bench/hat_0090_files/corr_m00.i2sf
starter() { while :; do sleep 4.5; case $1 in
    A) taskset -c 2 chrt -f 80 $D --play-file $F --cap-file /tmp/us.i2sf --summary /tmp/us.json --play-device null --cap-device loop:0 --period 128 --core 2 --fifo 80 --quiet ;;
    B) taskset -c 2 $D --play-file $F --cap-file /tmp/us.i2sf --summary /tmp/us.json --play-device null --cap-device loop:0 --period 128 --core 2 --fifo 80 --quiet ;;
    esac; echo "#start $1 $(date +%s.%N) $(grep -o "\"mlock\":[01]" /tmp/us.json)" >> ustall_starts.log; done; }
: > ustall_starts.log
for v in C A B; do
    while [ "$(cat /sys/class/thermal/thermal_zone0/temp)" -ge 50000 ]; do sleep 20; done
    echo "#variant $v $(date -Is)"
    if [ $v != C ]; then starter $v & sp=$!; fi
    bash cpp/tools/run_board_a1.sh $B - 8 "10:512:0,6:2048:0" > ustall_$v.log 2>&1
    [ $v != C ] && { kill $sp; wait $sp 2>/dev/null; }
    echo "#done $v rc $? $(date -Is)"
done
rm -f /tmp/us.i2sf /tmp/us.json; echo "#ustall done"'

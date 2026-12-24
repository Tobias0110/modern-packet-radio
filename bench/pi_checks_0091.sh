#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0091 V.4 / H.3 / H.4: the receiver load on the Pi in the product placement (run_board_a1.sh: RX core thread core 3 FIFO 70, decode worker core 2 SCHED_OTHER,
# TX build proxy core 2 FIFO 70, I/O proxy core 2 FIFO 80, housekeeping duty 0.5 on cores 0 / 1; two passes each), the current tree (cpp/build-pi91, V3b default on):
#   v3b_on     the defaults (scan 10 ms, 4096-sample blocks, V3b on)          V.4 "on", H.3 the 4096 reference, H.4 the hand-over term
#   v3b_off    MODEM_V3B=0                                                     V.4 "off"
#   blk1024    --block 1024 (scan 10 ms, V3b on)                               H.3
# Runs on the PC: starts one detached board job (tools/raspi-board/raspi-run pichk91); each variant waits until the board is idle (load < 0.3) and below 50 degC.
# Logs on the board: /home/klaus/work/pichk91_<variant>.log; fetched with raspi-sync-down. No radio, no HAT use (the HAT is idle with GPIO22 / 23 low).
set -u
cd "$(dirname "$0")/.."
R=tools/raspi-board
$R/raspi-run pichk91 bash -c '
cool() { while :; do t=$(cat /sys/class/thermal/thermal_zone0/temp); l=$(cut -d" " -f1 /proc/loadavg); if [ "$t" -lt 50000 ] && awk -v l="$l" "BEGIN{exit !(l < 0.3)}"; then break; fi; sleep 30; done; echo "#cool ok temp $t load $l $(date -Is)"; }
B=cpp/build-pi91/stage/new
cool; echo "#variant v3b_on";  bash cpp/tools/run_board_a1.sh $B - 8 > pichk91_v3b_on.log 2>&1;  echo "#rc $?"
cool; echo "#variant v3b_off"; MODEM_V3B=0 bash cpp/tools/run_board_a1.sh $B - 8 > pichk91_v3b_off.log 2>&1; echo "#rc $?"
cool; echo "#variant blk1024"; A1_EXTRA="--block 1024" bash cpp/tools/run_board_a1.sh $B - 8 > pichk91_blk1024.log 2>&1; echo "#rc $?"
echo "#pichk91 done $(date -Is)"'

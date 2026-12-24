#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0092 H.2: the 1 h CONTINUOUS i2s_duplex start (one start for the hour, the file cycled, mlockall held under the 128M memlock of D) with the
# product receiver load of the 0091 U run running on the board at the same time.
#  - cabling J2 -> 40 dB -> J1, fan on (the U cabling); the corrected ladder at (3,4), RX (1,8), 64-QAM 5/6 (mode 10, 8 bursts, 0.71 s per cycle)
#  - i2s_duplex on core 2 FIFO 80 (txcal.sh _burst --loop): xruns recovered, counted and time-stamped inside i2s_duplex; the threads of cores 2 / 3
#    every 300 s and at the end (#loop_ps); snapshots of one file cycle every 240 s (decoded on the PC: data integrity)
#  - the load: run_board_a1.sh with its defaults (RX core thread core 3 FIFO 70, decode worker core 2 SCHED_OTHER, TX build proxy core 2 FIFO 70,
#    I/O proxy core 2 FIFO 80, housekeeping duty 0.5 on cores 0 / 1, 100 % channel occupancy), the update-79 receiver (cpp/build-pi91: 4096 blocks,
#    V3b on; heavier than the 1024-block receiver of update 80: A1 highest second 0.321 against 0.251, so the conservative load)
#   bash bench/hat_0092_loop.sh [SECONDS] [LABEL]      (default 3600, h2_92); result analysis/results/hat_txcal_0090/h1_run_LABEL.json
set -u
cd "$(dirname "$0")/.."
R=tools/raspi-board
SECS=${1:-3600}
LAB=${2:-h2_92}
LOADCMD='bash cpp/tools/run_board_a1.sh cpp/build-pi91/stage/new - 8'
echo "#h2 load command (on the board, repeated passes): $LOADCMD   (A1_EXTRA empty: the defaults of run_board_a1.sh; MODEM_V3B unset: V3b on)"
ssh -o BatchMode=yes raspi 'echo "#h2 board before: temp $(cat /sys/class/thermal/thermal_zone0/temp) throttled $(vcgencmd get_throttled 2>/dev/null) load $(cat /proc/loadavg) memlock $(ulimit -l) cmdline $(tr " " "\n" < /proc/cmdline | grep -E "isolcpus|irqaffinity" | tr "\n" " ")"'
$R/raspi-run ${LAB}load bash -c 'end=$((SECONDS+'$((SECS+600))')); n=0; while [ $SECONDS -lt $end ]; do n=$((n+1)); echo "#h2load pass $n $(date -Is) temp $(cat /sys/class/thermal/thermal_zone0/temp)"; '"$LOADCMD"' || echo "#h2load rc $?"; done; echo "#h2load done $(date -Is)"'
sleep 20
ssh -o BatchMode=yes raspi 'echo "#h2 load threads:"; ps -eLo psr,cls,rtprio,pcpu,comm --sort=psr | awk "NR == 1 || /a1_bench/" | head -20'
t0=$(date +%s)
python3 -m bench.hat_0090 run --conditions corr --modes 10 --rx 1,8 --rx-offset-db -8 --label $LAB --caps-tag $LAB --loop-seconds "$SECS" --starts 50; rc=$?
echo "#h2 run rc $rc elapsed $(( $(date +%s) - t0 )) s $(date -Is)"
ssh -o BatchMode=yes raspi 'echo "#h2 board after: temp $(cat /sys/class/thermal/thermal_zone0/temp) throttled $(vcgencmd get_throttled 2>/dev/null) load $(cat /proc/loadavg)"'
# the patterns in brackets cannot match this ssh command line itself
ssh -o BatchMode=yes raspi 'pkill -f "[h]2load pass"; pkill -f "[r]un_board_a1"; pkill -f "[a]1_bench"; sleep 2; pgrep -af "[a]1_bench" || echo "#h2 load stopped"'
$R/raspi-run --status ${LAB}load | tail -3
ssh -o BatchMode=yes raspi 'cd work && python3 tools/hat_pa.py status'
exit $rc

#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0091 U: the 1 h i2s_duplex run, unattended, with the receiver load of the product on a fully occupied channel (the H5 driver of task 0090, changed).
#  - cabling J2 -> 40 dB -> J1 (owner, 2026-12-11), the corrected ladder at (3,4), RX (1,8), files of 8 bursts (<= 1.2 s: file + capture + the libraries
#    fit klaus's 8 MB memlock limit, so i2s_duplex's mlockall succeeds; "mlock":1 in every cap_*.json; 50-burst files of H5 gave "mlock":0)
#  - i2s_duplex on core 2 FIFO 80 (txcal.sh _burst); an xrun (exit 3) is counted and logged with the threads of cores 2 / 3 (--xrun-continue), the run goes on;
#    the run stops only on a safety condition (J2 / J1 prediction, clipping, the jump rule, 75 degC) or a board error
#  - the load: run_board_a1.sh with its defaults (RX core thread core 3 FIFO 70, decode worker core 2 SCHED_OTHER, TX build proxy core 2 FIFO 70,
#    I/O proxy core 2 FIFO 80, housekeeping duty 0.5 on cores 0 / 1, 100 % channel occupancy), the current tree (V3b on) cross-built in cpp/build-pi91
#   bash bench/hat_0091_u.sh [SECONDS] [LABEL]      (default 3600, u); log: stdout; per cycle analysis/results/hat_txcal_0090/h1_run_LABEL_cN.json
# Second hour (LABEL u2): after the fix of txcal.sh (the control shell on cores 0,1; it had blocked the I/O core for 16-150 ms: the first hour's load was above the product's).
set -u
cd "$(dirname "$0")/.."
R=tools/raspi-board
SECS=${1:-3600}
LAB=${2:-u}
LOADCMD='bash cpp/tools/run_board_a1.sh cpp/build-pi91/stage/new - 8'
echo "#u load command (on the board, repeated passes): $LOADCMD   (A1_EXTRA empty: the defaults of run_board_a1.sh; MODEM_V3B unset: V3b on)"
$R/raspi-run ${LAB}91load bash -c 'end=$((SECONDS+'$((SECS+300))')); n=0; while [ $SECONDS -lt $end ]; do n=$((n+1)); echo "#uload pass $n $(date -Is) temp $(cat /sys/class/thermal/thermal_zone0/temp)"; '"$LOADCMD"' || echo "#uload rc $?"; done; echo "#uload done $(date -Is) temp $(cat /sys/class/thermal/thermal_zone0/temp)"'
sleep 20
t0=$(date +%s)
c=0
while [ $(( $(date +%s) - t0 )) -lt "$SECS" ]; do
    c=$((c+1))
    echo "#u cycle $c start $(date -Is)"
    python3 -m bench.hat_0090 run --conditions corr --rx 1,8 --rx-offset-db -8 --label ${LAB}_c$c --caps-tag $LAB/c$c --xrun-continue || { echo "#u cycle $c FAILED"; break; }
    ssh -o BatchMode=yes raspi 'echo "#u temp $(cat /sys/class/thermal/thermal_zone0/temp) throttled $(vcgencmd get_throttled 2>/dev/null) load $(cat /proc/loadavg)"'
done
echo "#u cycles $c done $(date -Is) elapsed $(( $(date +%s) - t0 )) s"
# the patterns in brackets cannot match this ssh command line itself (a plain pkill -f killed its own shell in the first hour)
ssh -o BatchMode=yes raspi 'pkill -f "[u]load pass"; pkill -f "[r]un_board_a1"; pkill -f "[a]1_bench"; sleep 2; pgrep -af "[a]1_bench" || echo "#u load stopped"'
$R/raspi-run --status ${LAB}91load | tail -3
ssh -o BatchMode=yes raspi 'cd work && python3 tools/hat_pa.py status'

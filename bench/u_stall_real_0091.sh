#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0091 U, the cause of the I/O-proxy lateness of the 1 h run on the real chain (cabling J2 -> 40 dB -> J1 as for U): the a1 load (run_board_a1.sh defaults,
# cases 10:512:0 and 6:2048:0 repeated) while one ladder cycle runs with i2s_duplex started under `chrt -f 80` (A, as in U) and one with --duplex-other (B: started at
# SCHED_OTHER, its own FIFO 80 after mlockall). Board logs /home/klaus/work/ustr91_{A,B}.log; PC runs analysis/results/hat_txcal_0090/h1_run_ustr_{A,B}.json.
# Second round (TAG=fix, VARIANTS=A): after the fix of the helpers (python3 of jf / finish / the JSON parses on cores 0-1, SCHED_OTHER).
set -u
cd "$(dirname "$0")/.."
R=tools/raspi-board
for v in ${VARIANTS:-A B}; do   # VARIANTS, TAG (environment): which variants, a suffix of the labels and logs
    ssh -o BatchMode=yes raspi 'while [ "$(cat /sys/class/thermal/thermal_zone0/temp)" -ge 50000 ]; do sleep 20; done'
    $R/raspi-run ustr91_$v${TAG:-} bash -c 'for i in $(seq 1 30); do bash cpp/tools/run_board_a1.sh cpp/build-pi91/stage/new - 8 "10:512:0,6:2048:0"; done'
    sleep 15
    extra=(); [ $v = B ] && extra=(--duplex-other)
    python3 -m bench.hat_0090 run --conditions corr --rx 1,8 --rx-offset-db -8 --label ustr_$v${TAG:-} --caps-tag ustr/$v${TAG:-} --xrun-continue "${extra[@]}" || echo "#ustr $v FAILED"
    ssh -o BatchMode=yes raspi 'for p in $(pgrep -f run_board_a1.sh) $(pgrep -f "seq 1 30") $(pgrep a1_bench); do kill $p 2>/dev/null; done; sleep 2; pgrep a1_bench || echo "#ustr load stopped"'
done
ssh -o BatchMode=yes raspi 'cd work && python3 tools/hat_pa.py status'

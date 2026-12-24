#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0066 item 1(b)-(d) E7, run as klaus AFTER i2s_e7_root.sh (which ends with warm-up W4 + 20 starts), from
# work/cpp-spike/build/cross/bin. Wired loopback, H3 master, marker pattern, correction off, idle board.
#   (b) idle 10 min and then 1 h with no sound device open; runtime_status of the I2S device before / after; 5 starts each
#   (c) program restarts: 20 x (new process, warm-up W, one real start); 20 x (new process, one real start, no warm-up)
#   (d) one process: warm-up W, then 100 consecutive starts
# Env: W warm-up variant for (c) and (d) (W2), IDLE1 / IDLE2 seconds (600 / 3600), PARTS ("b c d").
W=${W:-W2} IDLE1=${IDLE1:-600} IDLE2=${IDLE2:-3600} PARTS=${PARTS:-b c d}
RS=/sys/devices/platform/soc/1c22000.i2s/power/runtime_status
C="--device hw:loopback,0 --rate 192000 --channels 2 --format S32_LE --period 128 --buffer-ms 20 --core 2 --fifo 80 --pattern marker --mode linked --start-seconds 5"
info(){ echo "#$1 uptime_s $(cut -d' ' -f1 /proc/uptime) temp $(cat /sys/class/thermal/thermal_zone0/temp) runtime_status $(cat $RS)"; }
run(){ ./i2s_duplex $C "$@" | grep -E '"warmup"|"start_result"|"start_summary"'; echo "#rc ${PIPESTATUS[0]}"; }
echo "#e7_user date $(date -Is) W=$W IDLE1=$IDLE1 IDLE2=$IDLE2 PARTS=$PARTS"
for p in $PARTS; do case $p in
b)  for idle in "$IDLE1" "$IDLE2"; do
        info "b_idle_start_$idle"; sleep "$idle"; info "b_idle_end_$idle"
        echo "#part b after idle $idle s: 5 starts"; run --starts 5
    done ;;
c)  for i in $(seq 20); do echo "#part c warm $i"; run --warmup "$W" --starts 1; done
    for i in $(seq 20); do echo "#part c plain $i"; run --starts 1; done ;;
d)  echo "#part d: warm-up $W, 100 starts"; run --warmup "$W" --starts 100 ;;
esac; done
info end

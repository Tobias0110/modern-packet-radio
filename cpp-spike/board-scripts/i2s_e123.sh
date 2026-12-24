#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0064 item 2(b) E1-E3: where does the one-slot shift arise? 20 starts per variant, marker pattern,
# idle board, wired loopback (H3 master). Run from work/cpp-spike/build/cross/bin.
C="--device hw:loopback,0 --rate 192000 --channels 2 --period 128 --buffer-ms 20 --core 3 --fifo 50 --pattern marker --starts 20 --start-seconds 2"
run(){ echo "#run $*"; timeout 300 ./i2s_duplex $C --format S32_LE "$@" | grep -E '"start_result"|"start_summary"|"start_config"'; echo "#rc ${PIPESTATUS[0]}"; }
echo "#temp $(cat /sys/class/thermal/thermal_zone0/temp) uptime $(cut -d' ' -f1 /proc/uptime)"
run --mode linked                                   # baseline: linked, full prefill (today)
run --mode rx-restart                               # E1: playback runs, capture restarted
run --mode tx-restart                               # E2: capture runs, playback restarted
run --mode tx-restart --prefill none 2>&1
run --mode tx-restart --prefill period
run --mode linked --order cap-first                 # E3: start order
run --mode linked --order play-first
run --mode linked --order play-first --prefill half
run --mode linked --order play-first --prefill period --start-threshold 128
echo "#run S24_LE linked"; timeout 300 ./i2s_duplex ${C/--period 128/--period 256} --format S24_LE --mode linked | grep -E '"start_summary"'; echo "#rc ${PIPESTATUS[0]}"
echo "#temp $(cat /sys/class/thermal/thermal_zone0/temp)"; grep dma-controller /proc/interrupts

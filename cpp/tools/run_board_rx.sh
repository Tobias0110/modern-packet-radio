#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0073 item 5e, runs ON THE BOARD (docs/nanopi-board-procedure.md: idle board, governor performance, temperature and frequency before and after;
# a throttled run is discarded). Started from the PC with tools/nano-board/nano-run (cross build: cpp/build.py cross --simd neon; nothing is transmitted).
#   bash cpp/tools/run_board_rx.sh BIN_DIR [REPS]
# rx_bench on one core, twice (the second pass is the throttling check): the FFT sizes (64, 128, 256, 1024, 2048 and the 481 x 128 coarse batch)
# and every module of the receive front end (decimate, edges, rank, coarse, fine, search_edge, refine, detect = the ungated idle second on noise).
# Compare: criterion A / idle search of docs/cpp-port/performance-budget.json (the ungated noise idle second; gate B and the fused filter are not
# written yet), BS A2 (PFFFT 1024 / 256 points 58 / 12 us NEON build, 62.9 / 12.75 us scalar build).
set -u
BIN="${1:?usage: run_board_rx.sh BIN_DIR [REPS]}"
REPS="${2:-21}"
temp() { cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo na; }
freq() { cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null || echo na; }
gov() { cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || echo na; }
info() { echo "#info $1 $2"; }
info host "$(hostname)"
info date_start "$(date -Is)"
info governor "$(gov)"
info freq_start_kHz "$(freq)"
info temp_start_mC "$(temp)"
info load_start "$(cut -d' ' -f1-3 /proc/loadavg)"
[ "$(gov)" = performance ] || echo "#warning governor is not performance: timing not valid (sudo cpupower frequency-set -g performance)"
rc=0
for pass in 1 2; do
    "$BIN/rx_bench" fft --reps "$REPS" || rc=1
    "$BIN/rx_bench" search --reps "$REPS" || rc=1
    info "temp_after_pass${pass}_mC" "$(temp)"
    info "freq_after_pass${pass}_kHz" "$(freq)"
done
info load_end "$(cut -d' ' -f1-3 /proc/loadavg)"
info date_end "$(date -Is)"
echo "#exit $rc"
exit $rc

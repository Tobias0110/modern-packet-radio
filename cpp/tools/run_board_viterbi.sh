#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0070 item 5c, runs ON THE BOARD (docs/nanopi-board-procedure.md: idle board, governor performance, temperature and
# frequency before and after; a throttled run is discarded). Started from the PC with tools/nano-board/nano-run (see cpp/README.md).
#   bash cpp/tools/run_board_viterbi.sh BIN_DIR [CODEWORDS] [SPEED_SECONDS]
# 1. speed of scalar / vext / neon / decode_codeword alone on one core (board otherwise idle), 2. bit-exact check of vext, neon and
# decode_codeword against scalar on CODEWORDS (default 2e6) random codewords in 4 parallel parts, 3. speed again (throttling check).
set -u
BIN="${1:?usage: run_board_viterbi.sh BIN_DIR [CODEWORDS] [SPEED_SECONDS]}"
N="${2:-2000000}"
SECS="${3:-10}"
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
"$BIN/viterbi_bench" --speed --seconds "$SECS"
info temp_after_speed1_mC "$(temp)"
info freq_after_speed1_kHz "$(freq)"
pids=()
for p in 0 1 2 3; do
    "$BIN/viterbi_bench" --check "$N" --part "$p" --parts 4 > "check_part$p.log" 2>&1 &
    pids+=($!)
done
rc=0
for p in "${pids[@]}"; do wait "$p" || rc=1; done
cat check_part*.log | grep -v "^viterbi_bench:"
info temp_after_check_mC "$(temp)"
info freq_after_check_kHz "$(freq)"
"$BIN/viterbi_bench" --speed --seconds "$SECS"
info temp_end_mC "$(temp)"
info freq_end_kHz "$(freq)"
info date_end "$(date -Is)"
echo "#check_exit $rc"
exit $rc

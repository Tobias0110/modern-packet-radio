#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0072 item 5f (iii), runs ON THE BOARD (docs/nanopi-board-procedure.md: idle board, governor performance, temperature and
# frequency before and after; a throttled run is discarded). Started from the PC with tools/nano-board/nano-run (see cpp/README.md).
#   bash cpp/tools/run_board_tx.sh [--not-product] BIN_DIR [REPS] [BYTES_LIST] [RATE_LIST]
# tx_bench (default: 7936 B burst, all 11 modes at 28.3 ksym/s) twice on one core, the second pass as the throttling check.
# Task 0075 item 1 (TX build model, t0 / t1 / t2): BYTES_LIST and RATE_LIST (comma-separated, e.g. "7936,2048,512,64" "0,1,2") run every
# size at every payload rate in each pass.
set -u
# product configuration (task 0076 item 1): pinned to core 2, SCHED_FIFO 70; first argument --not-product runs without it (cpp/tools/board_placement.sh)
PLACE_CPU=2 PLACE_FIFO=70; . "$(dirname "$0")/board_placement.sh"
BIN="${1:?usage: run_board_tx.sh BIN_DIR [REPS]}"
REPS="${2:-21}"
BYTES_LIST="${3:-7936}"
RATE_LIST="${4:-0}"
pass() {
    for b in ${BYTES_LIST//,/ }; do for r in ${RATE_LIST//,/ }; do
        "$BIN/tx_bench" --reps "$REPS" --bytes "$b" --rate "$r" || rc=1
    done; done
}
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
pass
info temp_after_pass1_mC "$(temp)"
place_vcgencmd_info after_pass1
info freq_after_pass1_kHz "$(freq)"
pass
info temp_end_mC "$(temp)"
place_vcgencmd_info end
info freq_end_kHz "$(freq)"
info load_end "$(cut -d' ' -f1-3 /proc/loadavg)"
info date_end "$(date -Is)"
echo "#exit $rc"
exit $rc

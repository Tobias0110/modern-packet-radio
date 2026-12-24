#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0075 item 3e (copied from run_board_tx.sh of task 0072 item 5f (iii)), runs ON THE BOARD (docs/nanopi-board-procedure.md: idle board, governor performance, temperature and
# frequency before and after; a throttled run is discarded). Started from the PC with tools/nano-board/nano-run (see cpp/README.md).
#   bash cpp/tools/run_board_demod.sh [--not-product] BIN_DIR [REPS] [BYTES_LIST] [RATE_LIST]
# demod_bench (Demodulator::demodulate, the C++ demodulator core: refine, header, clock grid, tracking, batch payload decode) for every size at every
# payload rate and all 11 modes, plus the header-only (ACK) candidate, twice (the second pass is the throttling check). Default sizes 7936,2048,512, rates 0,1,2.
# DEMOD_EXTRA (environment, task 0076 item 3): extra demod_bench options, e.g. DEMOD_EXTRA=--stages with a MODULE_STAGE_TIMING build (header-only skipped then)
set -u
# product configuration (task 0076 item 1): pinned to core 3, SCHED_FIFO 70; first argument --not-product runs without it (cpp/tools/board_placement.sh)
PLACE_CPU=${DEMOD_CPU:-3} PLACE_FIFO=70; . "$(dirname "$0")/board_placement.sh"   # DEMOD_CPU (task 0078): one pass on core 2
BIN="${1:?usage: run_board_demod.sh BIN_DIR [REPS]}"
REPS="${2:-5}"
BYTES_LIST="${3:-7936,2048,512}"
RATE_LIST="${4:-0,1,2}"
pass() {
    for b in ${BYTES_LIST//,/ }; do for r in ${RATE_LIST//,/ }; do
        "$BIN/demod_bench" --reps "$REPS" --bytes "$b" --rate "$r" ${DEMOD_EXTRA:-} || rc=1
    done; done
    [ -n "${DEMOD_EXTRA:-}" ] || "$BIN/demod_bench" --reps "$REPS" --header-only || rc=1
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

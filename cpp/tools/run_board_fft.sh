#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0074 item 3d, runs ON THE BOARD (docs/nanopi-board-procedure.md: idle board, governor performance, temperature and frequency before and
# after; a throttled run is discarded). Started from the PC with tools/nano-board/nano-run; nothing is transmitted.
#   bash cpp/tools/run_board_fft.sh [--not-product] BIN_DIR_NEON BIN_DIR_SCALAR [REPS]
# BIN_DIR_NEON   = cpp/build.py cross --simd neon  (PFFFT NEON)       BIN_DIR_SCALAR = cpp/build.py cross --simd scalar (PFFFT scalar)
# rx_bench fft on one core, per build the production kernel (PFFFT) and our scalar radix-2 kernel (--ref): every N of the survey (task 0076 item 2: 32 .. 4096 through Fft, 8192 .. 131072 through FftBank, memory line per size),
# and the coarse batch 481 x 128 (zero-padded from 64). Two passes, A/B/B/A order inside a pass; temperature and frequency after each.
set -u
# product configuration (task 0076 item 1): pinned to core 3, SCHED_FIFO 70; first argument --not-product runs without it (cpp/tools/board_placement.sh)
PLACE_CPU=3 PLACE_FIFO=70; . "$(dirname "$0")/board_placement.sh"
NEON="${1:?usage: run_board_fft.sh BIN_DIR_NEON BIN_DIR_SCALAR [REPS]}"
SCAL="${2:?usage: run_board_fft.sh BIN_DIR_NEON BIN_DIR_SCALAR [REPS]}"
REPS="${3:-31}"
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
    echo "#pass $pass build neon (PFFFT NEON)";   "$NEON/rx_bench" fft --reps "$REPS" || rc=1
    echo "#pass $pass build neon, scalar kernel"; "$NEON/rx_bench" fft --reps "$REPS" --ref || rc=1
    echo "#pass $pass build scalar (PFFFT scalar)"; "$SCAL/rx_bench" fft --reps "$REPS" || rc=1
    echo "#pass $pass build scalar, scalar kernel"; "$SCAL/rx_bench" fft --reps "$REPS" --ref || rc=1
    info "temp_after_pass${pass}_mC" "$(temp)"
    place_vcgencmd_info "after_pass${pass}"
    info "freq_after_pass${pass}_kHz" "$(freq)"
done
info load_end "$(cut -d' ' -f1-3 /proc/loadavg)"
info date_end "$(date -Is)"
echo "#exit $rc"
exit $rc

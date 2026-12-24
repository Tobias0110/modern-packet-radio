#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0074 item 4e, runs ON THE BOARD (docs/nanopi-board-procedure.md: idle board, governor performance, temperature and frequency before and after;
# a throttled run is discarded). Started from the PC with tools/nano-board/nano-run (cross build: cpp/build.py cross --simd neon; nothing is transmitted).
#   bash cpp/tools/run_board_idle.sh [--not-product] BIN_DIR NOISE_FILE [REPS] [ADAPTERS]
# ADAPTERS (task 0075 item 2c): comma-separated device rates, e.g. "0,192000,150000": each pass runs the chain once per entry (0 = without the RX rate
# adapter, else idle_bench --adapter RATE), then rate_adapter_bench (scalar / NEON / production kernel per rate, the 10 % rule). Default "0" = the 0074 run.
# BIN_DIR holds idle_bench (a cross build: cpp/build.py cross --simd neon|scalar --build-dir ...); one call = one build, two passes. The load check is only valid if nothing else ran on the board for
# about five minutes (the one-minute load average): wait before starting a second build. NOISE_FILE must not end in .cf32 (nano-sync-up skips that extension; the file used was *.iq32); NOISE_FILE is the recorded noise at 226.4 kS/s, complex float32, made on the PC by
#   python3 tools/make_idle_noise.py --out /tmp/idle_noise_226k.cf32      (tests/data/excerpts/noise_*, 3.5 s, 250 kS/s -> 226.4 kS/s)
# and copied with tools/nano-board/nano-sync-up. idle_bench idle runs the whole idle chain (impulse blanker, fused decimating filter, power edges, ranking, gate off / B / D, search on
# the edges that pass, merge) per second of input on (1) synthetic xorshift noise (12 and 27 power edges per second) and (2) the recorded noise, ms of CPU per second of input per module
# and in total (divide by 1000 for the core fraction; criterion 0.25), twice (the second pass is the throttling check). The idle check: the load average before the run
# must be below 0.3 (the board is otherwise idle); otherwise the run is not valid.
set -u
# product configuration (task 0076 item 1): pinned to core 3, SCHED_FIFO 70; first argument --not-product runs without it (cpp/tools/board_placement.sh)
PLACE_CPU=3 PLACE_FIFO=70; . "$(dirname "$0")/board_placement.sh"
BIN="${1:?usage: run_board_idle.sh BIN_DIR NOISE_FILE [REPS]}"
NOISE="${2:?usage: run_board_idle.sh BIN_DIR NOISE_FILE [REPS]}"
REPS="${3:-15}"
ADAPTERS="${4:-0}"
temp() { cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo na; }
freq() { cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null || echo na; }
gov() { cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || echo na; }
info() { echo "#info $1 $2"; }
[ -f "$NOISE" ] || { echo "#error noise file $NOISE not found"; exit 2; }
info host "$(hostname)"
info date_start "$(date -Is)"
info governor "$(gov)"
info freq_start_kHz "$(freq)"
info temp_start_mC "$(temp)"
load1="$(cut -d' ' -f1 /proc/loadavg)"
info load_start "$(cut -d' ' -f1-3 /proc/loadavg)"
info noise_file "$NOISE ($(stat -c %s "$NOISE" 2>/dev/null || echo na) bytes)"
[ "$(gov)" = performance ] || echo "#warning governor is not performance: timing not valid (sudo cpupower frequency-set -g performance)"
awk -v l="$load1" 'BEGIN { exit !(l >= 0.3) }' && echo "#warning load average $load1 >= 0.3: the board is not idle, the timing is not valid (idle check)"
rc=0
for pass in 1 2; do
    for a in ${ADAPTERS//,/ }; do
        echo "#adapter $a"
        if [ "$a" = 0 ]; then
            "$BIN/idle_bench" idle --reps "$REPS" --noise-file "$NOISE" --noise-name recorded_rtlsdr_noise || rc=1
        else
            "$BIN/idle_bench" idle --reps "$REPS" --noise-file "$NOISE" --noise-name recorded_rtlsdr_noise --adapter "$a" || rc=1
        fi
    done
    [ "$ADAPTERS" = 0 ] || "$BIN/rate_adapter_bench" || rc=1
    info "temp_after_pass${pass}_mC" "$(temp)"
    place_vcgencmd_info "after_pass${pass}"
    info "freq_after_pass${pass}_kHz" "$(freq)"
done
info load_end "$(cut -d' ' -f1-3 /proc/loadavg)"
info date_end "$(date -Is)"
echo "#exit $rc"
exit $rc

#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0076 item 4 (whole receiver, criterion A1), runs ON THE BOARD (docs/nanopi-board-procedure.md: idle board, governor performance, temperature and
# frequency before and after; a throttled run is discarded). Started from the PC with tools/nano-board/nano-run (cross build: cpp/build.py cross --simd neon
# --build-dir DIR; nothing is transmitted, no device is used).
#   bash cpp/tools/run_board_a1.sh [--not-product] BIN_DIR [NOISE_FILE|-] [SPAN_S] [CASES]
# The process is pinned to core 3 at SCHED_FIFO 70 by cpp/tools/board_placement.sh (the RX core thread of the product: idle chain and decode together); a1_bench starts
# by itself the neighbours of the product layout (step 8a of image/nanopi/jitter-matrix.md): the TX thread (burst build + the 226.4 -> 192 adapter proxy per
# exchange) on core 2 at SCHED_FIFO 70, the I/O proxy (a copy loop with a 128-frame wake-up) on core 2 at FIFO 80, a 50 % busy load on cores 0 and 1 (SCHED_OTHER).
# Task 0077: the decode runs in a WORKER thread on core 2 (default here: --worker-core 2 --worker-policy other, queue of 1 waiting burst; a monitor thread on core 1 samples
# the CPU clocks once per second for the RT load per second). A1_EXTRA (environment) is appended LAST, so its options override these defaults:
#   variant A (SCHED_OTHER, nice 0)   : (nothing)                           or A1_EXTRA="--worker-policy other"
#   variant B (SCHED_OTHER, nice -10) : A1_EXTRA="--worker-policy nice:-10"
#   variant C (SCHED_FIFO 60)         : A1_EXTRA="--worker-policy fifo:60"
#   single thread (the run of task 0076, decode on core 3): A1_EXTRA="--worker-core -1"
#   worker on core 1 (comparison): A1_EXTRA="--worker-core 1"
# Other examples: A1_EXTRA="--gate D" or A1_EXTRA="--tx-core -1 --load-duty 0" (RX alone: the comparison run).
# NOISE_FILE: recorded noise at 226.4 kS/s, complex float32 (python3 tools/make_idle_noise.py; not *.cf32 on the way to the board, see run_board_idle.sh); "-" or no
# argument: xorshift noise as idle_bench. CASES: a1_bench --cases list (default: the A1 sweep, see a1_bench.cpp). SPAN_S: seconds of exchanges per case (default 8).
# Run time: every case = lead 1 s + n exchanges (>= SPAN_S, at least 2) + tail (1 s + burst) in real time + about 1 s of stream generation: the default 18 cases take about
# 4.5 minutes per pass (task 0076: 8.3 minutes for both; the worker may finish its last decode after the tail: up to about 1.6 s more for the longest bursts), two passes
# (the second is the throttling check) about 9-10 minutes. Memory: about 100 MB peak per case plus 11.1 MB of burst buffers (worker mode).
set -u
# product configuration (task 0076 item 1): pinned to core 3, SCHED_FIFO 70; first argument --not-product runs without it (cpp/tools/board_placement.sh)
PLACE_CPU=3 PLACE_FIFO=70; . "$(dirname "$0")/board_placement.sh"
BIN="${1:?usage: run_board_a1.sh [--not-product] BIN_DIR [NOISE_FILE|-] [SPAN_S] [CASES]}"
NOISE="${2:--}"
SPAN="${3:-8}"
CASES="${4:-}"
temp() { cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo na; }
freq() { cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null || echo na; }
gov() { cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || echo na; }
info() { echo "#info $1 $2"; }
[ -x "$BIN/a1_bench" ] || { echo "#error $BIN/a1_bench not found"; exit 2; }
ARGS=(--span "$SPAN" --tx-core 2 --tx-fifo 70 --io-fifo 80 --load-cores 0,1 --load-duty 0.5 --worker-core 2 --worker-policy other --monitor-core 1)
if [ "$NOISE" != "-" ]; then
    [ -f "$NOISE" ] || { echo "#error noise file $NOISE not found"; exit 2; }
    ARGS+=(--noise-file "$NOISE")
    info noise_file "$NOISE ($(stat -c %s "$NOISE" 2>/dev/null || echo na) bytes)"
fi
[ -z "$CASES" ] || ARGS+=(--cases "$CASES")
# shellcheck disable=SC2206
ARGS+=(${A1_EXTRA:-})
info host "$(hostname)"
info date_start "$(date -Is)"
info governor "$(gov)"
info freq_start_kHz "$(freq)"
info temp_start_mC "$(temp)"
info load_start "$(cut -d' ' -f1-3 /proc/loadavg)"
info mem_available_kB "$(awk '/MemAvailable/ {print $2}' /proc/meminfo)"
info a1_bench_options "${ARGS[*]}"
load1="$(cut -d' ' -f1 /proc/loadavg)"
[ "$(gov)" = performance ] || echo "#warning governor is not performance: timing not valid (sudo cpupower frequency-set -g performance)"
awk -v l="$load1" 'BEGIN { exit !(l >= 0.3) }' && echo "#warning load average $load1 >= 0.3: the board is not idle, the timing is not valid (idle check)"
rc=0
for pass in 1 2; do
    echo "#pass $pass"
    "$BIN/a1_bench" "${ARGS[@]}" 2>&1 || rc=1
    info "temp_after_pass${pass}_mC" "$(temp)"
    place_vcgencmd_info "after_pass${pass}"
    info "freq_after_pass${pass}_kHz" "$(freq)"
done
info load_end "$(cut -d' ' -f1-3 /proc/loadavg)"
info date_end "$(date -Is)"
echo "#exit $rc"
exit $rc

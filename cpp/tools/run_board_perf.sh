#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0079 item 2a: instruction-class profile of demod_bench (Demodulator::demodulate) on the Raspberry Pi 4. Runs ON THE BOARD as klaus (perf, user
# space only: kernel.perf_event_paranoid 2 is enough, no root). Started from the PC with tools/raspi-board/raspi-run.
#   bash cpp/tools/run_board_perf.sh [--not-product] BIN_DIR OUT_DIR [REPS] [CELLS]
# CELLS: space-separated BYTES:RATE:MODE (default "7936:0:0 7936:0:10 512:0:0" = QPSK 1/2 and 64-QAM 5/6 at 7936 B, QPSK 1/2 at 512 B, rate 0).
# Placement: the script (and demod_bench) on core 3, SCHED_FIFO 70 (board_placement.sh, as run_board_demod.sh); the perf tool itself is moved to core 2,
# SCHED_OTHER, so its buffer reads do not run on the bench's core. Per cell:
#   1. perf stat, exact counts (user space): instructions, cycles and the Cortex-A72 speculative class events LD_SPEC r70, ST_SPEC r71, DP_SPEC r73,
#      ASE_SPEC r74 (Advanced SIMD = NEON), VFP_SPEC r75 (scalar FP), BR_IMMED_SPEC r78, BR_INDIRECT_SPEC r7a (two runs: at most 6 counters);
#      each with --reps REPS and --reps 1, so (REPS run - 1 run) / (REPS - 1) is one demodulate() without the burst generation of the bench.
#   2. perf record -e cycles:u and -e instructions:u (sampling every 20011 / 30011 events), folded on the board to "count ip" lines
#      (perf script -F ip | sort | uniq -c): OUT_DIR/<cell>.<event>.ips. The PC classifies each ip with the disassembly (analysis/perf_class_0079.py).
set -u
PLACE_CPU=3 PLACE_FIFO=70; . "$(dirname "$0")/board_placement.sh"
BIN="${1:?usage: run_board_perf.sh BIN_DIR OUT_DIR [REPS] [CELLS]}"
OUT="${2:?usage: run_board_perf.sh BIN_DIR OUT_DIR [REPS] [CELLS]}"
REPS="${3:-21}"
CELLS="${4:-7936:0:0 7936:0:10 512:0:0}"
mkdir -p "$OUT"
temp() { cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo na; }
freq() { cat /sys/devices/system/cpu/cpu3/cpufreq/scaling_cur_freq 2>/dev/null || echo na; }
gov() { cat /sys/devices/system/cpu/cpu3/cpufreq/scaling_governor 2>/dev/null || echo na; }
info() { echo "#info $1 $2"; }
info host "$(hostname)"
info date_start "$(date -Is)"
info governor "$(gov)"
info freq_start_kHz "$(freq)"
info temp_start_mC "$(temp)"
info load_start "$(cut -d' ' -f1-3 /proc/loadavg)"
info perf "$(perf --version 2>&1) paranoid $(cat /proc/sys/kernel/perf_event_paranoid)"
info bin_sha1 "$(sha1sum "$BIN/demod_bench" | cut -d' ' -f1)"
info perf_tool_placement "core 2, SCHED_OTHER (taskset -c 2 chrt -o 0); demod_bench core 3, SCHED_FIFO 70 (perf's child re-pinned)"
[ "$(gov)" = performance ] || echo "#warning governor is not performance: timing not valid"
rc=0
# perf on core 2 with SCHED_OTHER; the command it starts goes back to core 3, FIFO 70
P() { taskset -c 2 chrt -o 0 perf "$@"; }
B() { echo taskset -c 3 chrt -f 70 "$BIN/demod_bench"; }
EV1=instructions:u,cycles:u,r70:u,r71:u,r73:u,r74:u
EV2=instructions:u,cycles:u,r75:u,r78:u,r7a:u
for c in $CELLS; do
    IFS=: read -r by ra mo <<< "$c"
    name="b${by}_r${ra}_m${mo}"
    args="--bytes $by --rate $ra --mode $mo"
    for reps in "$REPS" 1; do
        for ev in "$EV1" "$EV2"; do
            echo "#stat $name reps $reps events $ev"
            P stat -x, -e "$ev" -- $(B) $args --reps "$reps" 2>&1 | sed "s/^/#stat_line $name $reps /" || rc=1
        done
    done
    for ev in cycles:u instructions:u; do
        per=20011; [ "$ev" = instructions:u ] && per=30011
        data="$OUT/$name.${ev%%:*}.data"
        P record -q -e "$ev" -c "$per" -o "$data" -- $(B) $args --reps "$REPS" > "$OUT/$name.${ev%%:*}.out" 2>&1 || rc=1
        P script -i "$data" -F ip 2>/dev/null | sort | uniq -c | sort -rn > "$OUT/$name.${ev%%:*}.ips" || rc=1
        echo "#samples $name $ev $(awk '{s += $1} END {print s}' "$OUT/$name.${ev%%:*}.ips") ips $(wc -l < "$OUT/$name.${ev%%:*}.ips")"
        rm -f "$data"
    done
    info "temp_after_${name}_mC" "$(temp)"
    info "freq_after_${name}_kHz" "$(freq)"
done
place_vcgencmd_info end
info temp_end_mC "$(temp)"
info freq_end_kHz "$(freq)"
info load_end "$(cut -d' ' -f1-3 /proc/loadavg)"
info date_end "$(date -Is)"
echo "#exit $rc"
exit $rc

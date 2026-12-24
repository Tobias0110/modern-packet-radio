#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Run all spike benchmarks and write ONE results file (task 0035).
#   By hand on the board:   ./run_board.sh                (runs in this folder; needs bin/ next to the script)
#   From the PC over ssh:   ./run_board.sh --ssh USER@HOST   (copies bin/ and the scripts, runs, copies the result back)
# Options: --bin DIR  directory with the binaries (default: ./bin if present, else build/cross/bin, else build/native/bin)
#          --out FILE results file (default results/results-<host>-<date>.txt)
#          --quick    very short runs (a check that everything works, numbers are not valid)
#          (a CPython extension check runs if pyext/spikeext*.so and pyext/check.py are next to the script; --ssh copies them from build/ext-cross)
#          --busy-s N seconds of the four-cores-busy run (default 40)
# The results file holds "#info" lines (board record), "#compile" lines (from compile.txt if present),
# "#disasm" lines and one JSON line per measurement. Parse it with parse_results.py.
# Rules: no radio, no USB, no network traffic apart from the optional ssh copy; the eMMC is not touched.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
SSH_TARGET=""
BIN=""
OUT=""
QUICK=0
BUSY_S=40
while [ $# -gt 0 ]; do
    case "$1" in
        --ssh) SSH_TARGET="$2"; shift 2 ;;
        --bin) BIN="$2"; shift 2 ;;
        --out) OUT="$2"; shift 2 ;;
        --quick) QUICK=1; shift ;;
        --busy-s) BUSY_S="$2"; shift 2 ;;
        *) echo "unknown option $1" >&2; exit 2 ;;
    esac
done
if [ -z "$BIN" ]; then
    for d in "$HERE/bin" "$HERE/build/cross/bin" "$HERE/build/native/bin"; do
        [ -x "$d/bench_fft" ] && BIN="$d" && break
    done
fi
[ -n "$BIN" ] || { echo "no binaries found: run ./build.sh first" >&2; exit 1; }

if [ -n "$SSH_TARGET" ]; then
    # copy a self-contained folder to the board, run it there, fetch the results file
    REMOTE="work/cpp-spike-run"   # below /home/klaus/work (docs/nanopi-board-procedure.md rule 4)
    STAMP="$(date +%Y%m%d-%H%M%S)"
    echo "copying to $SSH_TARGET:$REMOTE ..."
    ssh "$SSH_TARGET" "mkdir -p $REMOTE/bin $REMOTE/results" || exit 1
    scp -q "$BIN"/* "$SSH_TARGET:$REMOTE/bin/" || exit 1
    scp -q "$HERE/run_board.sh" "$HERE/disasm_check.sh" "$SSH_TARGET:$REMOTE/" || exit 1
    CDIR="$(dirname "$BIN")"
    # CPython extension check (task 0054 item 5a): only if the cross build of the extension exists
    EXTSO="$(ls "$HERE"/build/ext-cross/spikeext.cpython-*.so 2>/dev/null | head -1)"
    if [ -n "$EXTSO" ]; then
        ssh "$SSH_TARGET" "mkdir -p $REMOTE/pyext" && scp -q "$EXTSO" "$HERE/pyext/check.py" "$SSH_TARGET:$REMOTE/pyext/" || exit 1
    else
        echo "note: no build/ext-cross/spikeext*.so (sysroot missing?): the Python extension check is skipped"
    fi
    [ -f "$CDIR/compile.txt" ] && scp -q "$CDIR/compile.txt" "$SSH_TARGET:$REMOTE/cross-compile.txt"
    [ -f "$CDIR/disasm.txt" ] && scp -q "$CDIR/disasm.txt" "$SSH_TARGET:$REMOTE/cross-disasm.txt"
    ssh "$SSH_TARGET" "cd $REMOTE && ./run_board.sh --out results/results-$STAMP.txt --busy-s $BUSY_S $([ $QUICK = 1 ] && echo --quick)" || exit 1
    mkdir -p "$HERE/results"
    scp -q "$SSH_TARGET:$REMOTE/results/results-$STAMP.txt" "$HERE/results/" || exit 1
    echo "results file: $HERE/results/results-$STAMP.txt"
    exit 0
fi

mkdir -p "$HERE/results"
[ -n "$OUT" ] || OUT="$HERE/results/results-$(hostname)-$(date +%Y%m%d-%H%M%S).txt"
case "$OUT" in /*) ;; *) OUT="$PWD/$OUT" ;; esac
: > "$OUT"
info() { echo "#info $1: $2" >> "$OUT"; }

temp() { cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo na; }
freq() { cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null || echo na; }

info date "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
info host "$(hostname)"
info uname "$(uname -a)"
info image "$( (. /etc/armbian-release 2>/dev/null && echo "Armbian $VERSION $BOARD"; . /etc/os-release 2>/dev/null && echo "$PRETTY_NAME") | tr '\n' ' ')"
info cpu_model "$(grep -m1 -E 'model name|Hardware|Processor' /proc/cpuinfo)"
info cpu_part "$(grep -m1 'CPU part' /proc/cpuinfo)"
info cores "$(nproc)"
info gcc "$(gcc --version 2>/dev/null | head -1)"
info mem "$(free -m | awk '/Mem:/ {print "total_MB=" $2 " free_MB=" $4 " available_MB=" $7}')"
info governor "$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || echo na)"
info freq_start_kHz "$(freq)"
info freq_max_kHz "$(cat /sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq 2>/dev/null || echo na)"
info temp_start_mC "$(temp)"
info quick "$QUICK"
[ -f "$HERE/cross-compile.txt" ] && sed 's/^#compile /#compile cross: /' "$HERE/cross-compile.txt" >> "$OUT"
[ -f "$HERE/build/native/compile.txt" ] && cat "$HERE/build/native/compile.txt" >> "$OUT"
[ -f "$HERE/build/cross/compile.txt" ] && sed 's/^#compile /#compile cross: /' "$HERE/build/cross/compile.txt" >> "$OUT"

if [ "$QUICK" = 1 ]; then export BENCH_QUICK=1; fi
PIN=""
command -v taskset >/dev/null && PIN="taskset -c 0"

runb() {  # runb MODE PROGRAM
    local mode="$1" prog="$2"
    echo "   [$mode] $prog"
    BENCH_MODE="$mode" $PIN "$BIN/$prog" >> "$OUT" || echo "#error $prog failed" >> "$OUT"
}

echo "single core, other cores idle ..."
for p in bench_fft bench_fir bench_viterbi bench_linalg bench_pipeline bench_tx \
         bench_vec_strict bench_vec_fast bench_cmul_strict bench_cmul_limited bench_eigen_plain bench_eigen_eigen; do
    [ -x "$BIN/$p" ] && runb single "$p"
done
# Concurrency proxy (task 0061 item 2f): starts and pins its own threads (RX core 0, TX core 1, spinners cores 2-3), run once, not pinned here
if [ -x "$BIN/bench_concurrent" ] && [ "$(nproc)" -ge 4 ]; then
    echo "concurrency proxy (own threads on cores 0-3) ..."
    BENCH_MODE=concurrent "$BIN/bench_concurrent" >> "$OUT" || echo "#error bench_concurrent failed" >> "$OUT"
else
    echo "#info bench_concurrent skipped (binary or 4 cores missing)" >> "$OUT"
fi
info temp_after_single_mC "$(temp)"
info freq_after_single_kHz "$(freq)"

if command -v taskset >/dev/null && [ -x "$BIN/spin" ] && [ "$(nproc)" -ge 4 ]; then
    echo "all four cores busy (spin on cores 1-3 for ${BUSY_S} s, benchmark on core 0) ..."
    for c in 1 2 3; do taskset -c $c "$BIN/spin" "$BUSY_S" > /dev/null & done
    sleep 1
    for p in bench_fft bench_fir bench_viterbi bench_pipeline; do runb busy4 "$p"; done
    info temp_after_busy4_mC "$(temp)"
    info freq_after_busy4_kHz "$(freq)"
    wait
else
    echo "#info busy4 skipped (taskset, spin or 4 cores missing)" >> "$OUT"
fi

# CPython extension check (task 0054 item 5a): import works and the loop result is right (board's python3, no numpy needed)
PYEXT="$HERE/pyext"
[ -f "$PYEXT/check.py" ] || PYEXT=""
if [ -n "$PYEXT" ] && ls "$PYEXT"/spikeext*.so >/dev/null 2>&1; then
    info pyext_python "$(python3 --version 2>&1)"
    if PYX="$(python3 "$PYEXT/check.py" "$PYEXT" 2>&1)"; then
        info pyext_check "PASS $(echo "$PYX" | tail -1)"
    else
        info pyext_check "FAIL $(echo "$PYX" | tail -3 | tr '\n' ' ')"
        echo "#error pyext check failed" >> "$OUT"
    fi
else
    info pyext_check "skipped (no pyext/spikeext*.so next to the script)"
fi

# vectorisation check on the binaries that were run
if [ -f "$HERE/disasm_check.sh" ]; then
    "$HERE/disasm_check.sh" "$BIN" objdump >> "$OUT" 2>&1
    grep -q '^#disasm' "$OUT" || { [ -f "$HERE/cross-disasm.txt" ] && cat "$HERE/cross-disasm.txt" >> "$OUT"; }
fi
info temp_end_mC "$(temp)"
info freq_end_kHz "$(freq)"
echo "results file: $OUT"

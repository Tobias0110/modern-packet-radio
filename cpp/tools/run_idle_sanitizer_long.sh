#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0074 item 5 (sanitizer part): the ASan + UBSan build of idle_port_check (cpp/build.py build, PFFFT compiled with the same sanitizer flags when it is in the
# tree) on random cases of analysis/rx_port_0074.py: fused filter, power edges, ranking, gates B / D, full search, merge.
#   bash cpp/tools/run_idle_sanitizer_long.sh [LOG_DIR] [CASES] [JOBS] [BUILD_DIR]
# Defaults: LOG_DIR cpp/build-idle/idle_long, 10000 cases, 2 jobs (never more than cores - 2 while the Lime transmits from this PC), BUILD_DIR cpp/build-idle.
# Last line of run.log: PASS or FAIL. (The coverage of the whole receive chain incl. refine stays in run_rx_sanitizer_long.sh.)
set -u
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
BUILD="${4:-$REPO/cpp/build-idle}"
LOG="${1:-$BUILD/idle_long}"
N="${2:-10000}"
JOBS="${3:-2}"
mkdir -p "$LOG"
cd "$REPO" || exit 1
echo "== $(date -Is) ASan + UBSan build (log $LOG/build.log)"
python3 cpp/build.py build --simd vext --jobs 2 --build-dir "$BUILD" > "$LOG/build.log" 2>&1 || { tail -5 "$LOG/build.log"; echo FAIL; exit 1; }
grep -E "PFFFT flags" "$LOG/build.log" | head -1 | cut -c1-200
BIN="$BUILD/native-asan-vext/bin/idle_port_check"
echo "== $(date -Is) $N cases, $JOBS jobs"
ASAN_OPTIONS=detect_leaks=1:abort_on_error=0 python3 -m analysis.rx_port_0074 --cases "$N" --jobs "$JOBS" --binary "$BIN" \
    --out "$LOG/result" --keep-failed "$LOG/failed_chunks" > "$LOG/python.log" 2>&1
rc=$?
grep -E "^Result|^Cases|^\| (power_edge|gate_B|gate_D|cell_n0|candidate)" "$LOG/python.log" | cut -c1-260
echo "== $(date -Is) done, rc $rc"
if [ "$rc" = 0 ]; then echo PASS; else echo FAIL; exit 1; fi

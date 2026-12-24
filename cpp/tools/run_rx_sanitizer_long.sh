#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0073 item 5d (sanitizer part): the ASan + UBSan build of rx_port_check (cpp/build.py build) on random cases of analysis/rx_port_0073.py.
#   bash cpp/tools/run_rx_sanitizer_long.sh [LOG_DIR] [CASES] [JOBS]
# Defaults: LOG_DIR cpp/build/rx5d_long, 10000 cases, 2 jobs (never more than cores - 2 on the PC). Last line of run.log: PASS or FAIL.
set -u
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
LOG="${1:-$REPO/cpp/build/rx5d_long}"
N="${2:-10000}"
JOBS="${3:-2}"
mkdir -p "$LOG"
cd "$REPO" || exit 1
echo "== $(date -Is) ASan + UBSan build (log $LOG/build.log)"
python3 cpp/build.py build --simd vext --jobs 2 --build-dir cpp/build/rx5d > "$LOG/build.log" 2>&1 || { tail -5 "$LOG/build.log"; echo FAIL; exit 1; }
BIN="$REPO/cpp/build/rx5d/native-asan-vext/bin/rx_port_check"
echo "== $(date -Is) $N cases, $JOBS jobs"
ASAN_OPTIONS=detect_leaks=1:abort_on_error=0 python3 -m analysis.rx_port_0073 --cases "$N" --jobs "$JOBS" --binary "$BIN" \
    --out "$LOG/result" --keep-failed "$LOG/failed_chunks" > "$LOG/python.log" 2>&1
rc=$?
grep -E "^Result|near-ties|^Cases" "$LOG/python.log" | cut -c1-260
echo "== $(date -Is) done, rc $rc"
if [ "$rc" = 0 ]; then echo PASS; else echo FAIL; exit 1; fi

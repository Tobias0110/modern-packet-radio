#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0072 item 5f (ii): the long sanitizer run of the C++ TX chain on the PC. ASan + UBSan build (cpp/build.py build --build-dir cpp/build/tx5f:
# every program of cpp/tools/ with the sanitizers, including tx_port_check), then the random cases of analysis/tx_port_0072.py: Python builds the
# expected results, the sanitizer build of tx_port_check rebuilds every burst with the C++ chain and compares (bits, symbols, samples, pilot stage).
#   bash cpp/tools/run_tx_sanitizer_long.sh [LOG_DIR] [CASES] [JOBS]
# Defaults: LOG_DIR cpp/build/tx5f_long, 10000 cases, 2 jobs (the PC has 4 cores; never more than cores - 2). Case files go to $TMPDIR (tmpfs on this
# PC: deleted per chunk, a few MB). Result: LOG_DIR/run.log, LOG_DIR/result/{report.md,results.json}; the last line of run.log is PASS or FAIL.
set -u
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
LOG="${1:-$REPO/cpp/build/tx5f_long}"
N="${2:-10000}"
JOBS="${3:-2}"
mkdir -p "$LOG"
cd "$REPO" || exit 1
echo "== $(date -Is) ASan + UBSan build (log $LOG/build.log)"
python3 cpp/build.py build --simd vext --jobs 2 --build-dir cpp/build/tx5f > "$LOG/build.log" 2>&1 || { tail -5 "$LOG/build.log"; echo FAIL; exit 1; }
BIN="$REPO/cpp/build/tx5f/native-asan-vext/bin/tx_port_check"
echo "== $(date -Is) $N cases, $JOBS jobs"
ASAN_OPTIONS=detect_leaks=1:abort_on_error=0 python3 -m analysis.tx_port_0072 --cases "$N" --jobs "$JOBS" --binary "$BIN" \
    --out "$LOG/result" --keep-failed "$LOG/failed_chunks" > "$LOG/python.log" 2>&1
rc=$?
tail -22 "$LOG/python.log" | head -8
echo "== $(date -Is) done, rc $rc"
if [ "$rc" = 0 ]; then echo PASS; else echo FAIL; exit 1; fi

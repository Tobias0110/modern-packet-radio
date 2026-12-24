#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0070 item 5b: the long sanitizer run on the PC. ASan + UBSan build (MODEM_SIMD=vext, MODULE_DEBUG), every C++ test and every
# vector file of cpp/tests/vectors/ (whatever exists, including the fuzz sets of later items), then viterbi_stress with
# N codewords per mode (default 1e6) as 4 parallel processes over the 11 modes (groups 0-2, 3-5, 6-8, 9-10).
#   bash cpp/tools/run_sanitizer_long.sh [LOG_DIR] [CODEWORDS_PER_MODE]
# Logs: LOG_DIR/tests.log, LOG_DIR/stress_<group>.log; last line PASS / FAIL. Uses 4 cores (PC); nothing else should run heavy.
set -u
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
LOG="${1:-$REPO/cpp/build/sanitizer_long}"
N="${2:-1000000}"
mkdir -p "$LOG"
cd "$REPO" || exit 1
echo "== $(date -Is) tests and vectors (log $LOG/tests.log)"
python3 cpp/build.py test --simd vext --jobs 4 > "$LOG/tests.log" 2>&1
tests_rc=$?
tail -1 "$LOG/tests.log"
BIN="$REPO/cpp/build/native-asan-vext/bin/viterbi_stress"
echo "== $(date -Is) viterbi_stress $N codewords per mode, 4 processes"
pids=()
for g in 0,1,2 3,4,5 6,7,8 9,10; do
    "$BIN" --codewords-per-mode "$N" --modes "$g" > "$LOG/stress_${g//,/_}.log" 2>&1 &
    pids+=($!)
done
stress_rc=0
for p in "${pids[@]}"; do wait "$p" || stress_rc=1; done
grep -h "viterbi_stress:" "$LOG"/stress_*.log
echo "== $(date -Is) done: tests rc $tests_rc, stress rc $stress_rc"
if [ "$tests_rc" = 0 ] && [ "$stress_rc" = 0 ]; then echo PASS; else echo FAIL; exit 1; fi

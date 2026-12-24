#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0098 F.3: the C++ sender measured fairly in the two-modem loop (60 rows x 8 seeds = 480 transfers).
#   F.1 --feed-split: the feeds of a stream end at the station's next TX event (BurstTransceiver::next_tx_event);
#   F.2 --noise per_sample: the receiver noise is drawn per absolute device-sample block from the seed, whatever the feed cuts (the published table was made with per-feed draws:
#       the python exchange at per-sample noise is therefore a NEW reference, python_ps, and the fair comparison is cpp_ps against python_ps).
# Runs (one job at a time, --jobs 54 on the sim-box):
#   python_pub  python exchange, noise per feed  = the published strict table again (identity check of the default path)      -> compare.json against the published table
#   python_ps   python exchange, noise per sample                                                                                 (the fair reference)
#   cpp_ps      C++ exchange, noise per sample, feeds split at the TX event                                                       -> compared with python_ps (LOOP_REF)
#   sim-start loop0098 bash analysis/loop_rows_0098_run.sh
# Locally (a small subset): SUBSET="--scenarios ALPINE --sizes 1000,100000 --seeds 3 --jobs 2" MODEM_NATIVE_DIR=... bash analysis/loop_rows_0098_run.sh local
set -euo pipefail
R=analysis/results/update86_0098/loop_rows_fair
if [ "${1:-}" != "local" ]; then
  B=cpp/build-box98
  python3 cpp/build.py release --jobs 54 --build-dir $B
  export MODEM_NATIVE_DIR=/work/modern-packet-radio/$B/native-release-vext/lib
  SUBSET="--seeds 8 --sizes 1,1000,10000,100000,1000000 --jobs 54"
else
  R=${R}_local
fi
COMMON="--hw pi4_hat150 --ack-margin-ms 12.5 --decode pi_v3b --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0 $SUBSET --table1-scan 10/1024 --no-scan-table --attempt-log"
export MODEM_V3B=1 MODEM_DC=1
python3 tools/loop_table.py $COMMON --exchange python --out $R/python_pub
python3 tools/loop_table.py $COMMON --exchange python --noise per_sample --out $R/python_ps
python3 tools/loop_table.py $COMMON --exchange cpp --noise per_sample --feed-split --out $R/cpp_ps
python3 analysis/loop_rows_0097.py $R/python_pub                                    # the default path against the published table
LOOP_REF=$R/python_ps/table.json python3 analysis/loop_rows_0097.py $R/cpp_ps $R/python_ps    # the C++ sender against the python sender, same noise

#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0098 C.3: the strict loop table (python exchange, noise per feed, 60 rows x 8 seeds) with pi4_hat150 at tx_output_latency_s 0 (identity check against the published
# table: 0 differing transfers expected) and at 8.5333 ms (the 8-period buffer: what the owner would pay for the larger buffer). The 5 ms run is loop_rows_fair/python_pub.
#   sim-start loop0098l bash analysis/loop_rows_0098_latency_run.sh
set -euo pipefail
R=analysis/results/update86_0098/latency_runs
B=cpp/build-box98
export MODEM_NATIVE_DIR=/work/modern-packet-radio/$B/native-release-vext/lib
export MODEM_V3B=1 MODEM_DC=1
COMMON="--ack-margin-ms 12.5 --decode pi_v3b --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0 --seeds 8 --sizes 1,1000,10000,100000,1000000 --jobs 54 --table1-scan 10/1024 --no-scan-table --attempt-log"
for tag in l0 l853; do
  python3 tools/loop_table.py $COMMON --hw analysis/results/update86_0098/profiles/hat150_$tag.json --exchange python --out $R/python_$tag
done
python3 analysis/loop_rows_0097.py $R/python_l0

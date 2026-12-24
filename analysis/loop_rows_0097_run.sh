#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0097 D.5: the published strict loop rows (60 rows x 8 seeds = 480 transfers) with the sender's exchange in the layer (`--exchange cpp`), and the python exchange again on this
# tree (`--exchange python`, the identity check of the default path and the attempts for the first-divergence analysis); compared seed by seed by analysis/loop_rows_0097.py.
#   sim-start loop0097 bash analysis/loop_rows_0097_run.sh        (one job at a time, --jobs 54)
# Locally (a small subset, to find problems):  SUBSET="--scenarios ALPINE --sizes 1000,10000 --seeds 2 --jobs 2" MODEM_NATIVE_DIR=... bash analysis/loop_rows_0097_run.sh local
set -euo pipefail
R=analysis/results/update85_0097/loop_rows_cpp
if [ "${1:-}" != "local" ]; then
  B=cpp/build-box97
  python3 cpp/build.py release --jobs 54 --build-dir $B
  export MODEM_NATIVE_DIR=/work/modern-packet-radio/$B/native-release-vext/lib
  SUBSET="--seeds 8 --sizes 1,1000,10000,100000,1000000 --jobs 54"
else
  R=${R}_local
fi
COMMON="--hw pi4_hat150 --ack-margin-ms 12.5 --decode pi_v3b --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0 $SUBSET --table1-scan 10/1024 --no-scan-table --attempt-log"
MODEM_V3B=1 MODEM_DC=1 python3 tools/loop_table.py $COMMON --exchange python --out $R/python
MODEM_V3B=1 MODEM_DC=1 python3 tools/loop_table.py $COMMON --exchange cpp --out $R/cpp
python3 analysis/loop_rows_0097.py $R/cpp $R/python

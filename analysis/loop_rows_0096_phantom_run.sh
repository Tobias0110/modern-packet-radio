#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0096 D acceptance run: the published loop rows on the layer with --phantom-acks (the harness behaviour of 0086-0095 where the layer does not answer);
# compared seed by seed with the 0094 margin-12.5 table by analysis/loop_rows_0096.py. Needs cpp/build-box96 (loop_rows_0096_run.sh builds it).
set -euo pipefail
export MODEM_NATIVE_DIR=/work/modern-packet-radio/cpp/build-box96/native-release-vext/lib
R=analysis/results/update84_0096
MODEM_V3B=1 MODEM_DC=1 python3 tools/loop_table.py --hw pi4_hat150 --ack-margin-ms 12.5 --decode pi_v3b --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0 --seeds 8 --sizes 1,1000,10000,100000,1000000 --table1-scan 10/1024 --no-scan-table --jobs 54 --phantom-acks --out $R/loop_rows/table

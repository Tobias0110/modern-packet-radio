#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0096 D / E: build on the box, the slow sweeps after the change, then the published loop rows on the BurstTransceiver layer (step mode, ACK step 1 from the layer);
# compared seed by seed with the 0094 margin-12.5 table by analysis/loop_rows_0096.py.   sim-start loop0096 bash analysis/loop_rows_0096_run.sh
set -euo pipefail
B=cpp/build-box96
R=analysis/results/update84_0096
python3 cpp/build.py release --jobs 54 --build-dir $B
$B/native-release-vext/bin/modem_tests --suite LayoutSweep --suite HeaderSweep --only slow --data-cases=3000 > $R/slow_after_box.log 2>&1 || true
export MODEM_NATIVE_DIR=/work/modern-packet-radio/$B/native-release-vext/lib
MODEM_V3B=1 MODEM_DC=1 python3 tools/loop_table.py --hw pi4_hat150 --ack-margin-ms 12.5 --decode pi_v3b --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0 --seeds 8 --sizes 1,1000,10000,100000,1000000 --table1-scan 10/1024 --no-scan-table --jobs 54 --out $R/loop_rows/table

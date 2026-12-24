#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0096 D: the published loop rows with the layer's ACK decision FOLLOWED (no ACK on the air where the layer does not answer; the default after this task).
# The acceptance run of loop_rows_0096_run.sh was made before the switch existed (it behaved as --phantom-acks). Needs cpp/build-box96 (loop_rows_0096_run.sh).
set -euo pipefail
export MODEM_NATIVE_DIR=/work/modern-packet-radio/cpp/build-box96/native-release-vext/lib
R=analysis/results/update84_0096
MODEM_V3B=1 MODEM_DC=1 python3 tools/loop_table.py --hw pi4_hat150 --ack-margin-ms 12.5 --decode pi_v3b --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0 --seeds 8 --sizes 1,1000,10000,100000,1000000 --table1-scan 10/1024 --no-scan-table --jobs 54 --out $R/loop_rows_strict/table

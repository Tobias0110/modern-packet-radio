#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0094 B: the published loop table (pattern of loop_rows_0093_run.sh) with the ACK-ready margin 10 ms and 12.5 ms in the same job, profile pi4_hat150, scan 10/1024.
# sim-start margin0094 bash analysis/margin_0094_run.sh   (server: the build of task 0093, build-box93)
set -euo pipefail
S=/work/modern-packet-radio/cpp/build-box93/native-release-vext/bin/modem_server
R=analysis/results/update82_0094/margin
for M in 10 12.5; do
  MODEM_V3B=1 MODEM_DC=1 MODEM_SERVER=$S python3 tools/loop_table.py --hw pi4_hat150 --ack-margin-ms $M --decode pi_v3b --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0 --seeds 8 --sizes 1,1000,10000,100000,1000000 --table1-scan 10/1024 --no-scan-table --jobs 54 --out $R/m$M
done

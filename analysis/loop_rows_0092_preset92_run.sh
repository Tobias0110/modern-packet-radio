#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0092 B: run a again with the updated presets (hand-over 7.404 ms, commit b2b541d); no table 2. sim-start loop0092p bash analysis/loop_rows_0092_preset92_run.sh
set -euo pipefail
S=/work/modern-packet-radio/cpp/build-box-0092/native-release-vext/bin/modem_server
R=analysis/results/update80_0092/loop_rows
MODEM_V3B=1 MODEM_DC=1 MODEM_SERVER=$S python3 tools/loop_table.py --hw pi4_hat150 --decode pi_v3b --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0 --seeds 8 --sizes 1,1000,10000,100000,1000000 --table1-scan 10/1024 --no-scan-table --jobs 54 --out $R/table_dc1_preset92 --prev analysis/results/h4_rerun_0091/table_hat150_v3b_104096/table.json

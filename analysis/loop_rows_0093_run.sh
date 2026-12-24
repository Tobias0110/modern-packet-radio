#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0093 V: the published loop rows again after parts A (SSID header field) and E (RX_DC_FIT_TOL 0); compared with the 0092 preset-92 table. sim-start loop0093 bash analysis/loop_rows_0093_run.sh
set -euo pipefail
S=/work/modern-packet-radio/cpp/build-box93/native-release-vext/bin/modem_server
R=analysis/results/update81_0093/loop_rows
MODEM_V3B=1 MODEM_DC=1 MODEM_SERVER=$S python3 tools/loop_table.py --hw pi4_hat150 --decode pi_v3b --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0 --seeds 8 --sizes 1,1000,10000,100000,1000000 --table1-scan 10/1024 --no-scan-table --jobs 54 --out $R/table_dc1_preset92 --prev analysis/results/update80_0092/loop_rows/table_dc1_preset92/table.json

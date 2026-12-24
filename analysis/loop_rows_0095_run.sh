#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0095: the published loop rows after D-G (no behaviour change expected); compared seed by seed with the 0094 margin-12.5 table
# (the current published setting). sim-start loop0095 bash analysis/loop_rows_0095_run.sh  (after slow_run.sh after built cpp/build-box95after)
set -euo pipefail
S=/work/modern-packet-radio/cpp/build-box95after/native-release-vext/bin/modem_server
R=analysis/results/update83_0095/loop_rows
MODEM_V3B=1 MODEM_DC=1 MODEM_SERVER=$S python3 tools/loop_table.py --hw pi4_hat150 --ack-margin-ms 12.5 --decode pi_v3b --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0 --seeds 8 --sizes 1,1000,10000,100000,1000000 --table1-scan 10/1024 --no-scan-table --jobs 54 --out $R/table

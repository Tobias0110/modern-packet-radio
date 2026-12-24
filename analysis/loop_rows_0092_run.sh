#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0092: published loop rows at the product configuration (scan 10 ms / 1024-sample blocks, receiver DC removal on):
# a = MODEM_DC=1 (the product), b = MODEM_DC=0 (decomposition: the DC removal alone). Everything else as 0091 H.4
# (pi4_hat150, decode pi_v3b, chip 0.031 / 0 ms, 8 seeds). --prev of a = the published 10/4096 table of 0091.
# Build first on the box: python3 cpp/build.py release --build-dir cpp/build-box-0092 --jobs 20
# Run (sim-box, repo root): sim-start loop0092 bash analysis/loop_rows_0092_run.sh
set -euo pipefail
S=/work/modern-packet-radio/cpp/build-box-0092/native-release-vext/bin/modem_server
R=analysis/results/update80_0092/loop_rows
J=54
SIZES=1,1000,10000,100000,1000000
COMMON="--hw pi4_hat150 --decode pi_v3b --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0 --seeds 8 --sizes $SIZES --table1-scan 10/1024 --jobs $J"
t() { date +%s; }
a=$(t); echo "== a product: MODEM_DC=1, scan 10/1024"
MODEM_V3B=1 MODEM_DC=1 MODEM_SERVER=$S python3 tools/loop_table.py $COMMON --out $R/table_dc1 --prev analysis/results/h4_rerun_0091/table_hat150_v3b_104096/table.json
echo "a wall $(( $(t) - a )) s"; a=$(t); echo "== b decomposition: MODEM_DC=0, scan 10/1024"
MODEM_V3B=1 MODEM_DC=0 MODEM_SERVER=$S python3 tools/loop_table.py $COMMON --out $R/table_dc0 --prev $R/table_dc1/table.json
echo "b wall $(( $(t) - a )) s"

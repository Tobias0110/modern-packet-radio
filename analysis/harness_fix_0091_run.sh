#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0091 H.2: the re-made loop tables with the fixed IqEnv._find (run on the sim-box from the repo root: sim-start harnessfix0091 bash analysis/harness_fix_0091_run.sh).
# The servers are the prebuilt ones of task 0090 R1: OLD = tree 69de741^ (hand-over margin, scan default 100 ms = the receiver of tasks 0089 / 0090 P), NEW = tree 2f90875.
set -euo pipefail
OLD=/work/old-tree/cpp/build-old/native-release-vext/bin/modem_server
NEW=/work/modern-packet-radio/cpp/build-box-fix/native-release-vext/bin/modem_server
R=analysis/results/harness_fix_0091
J=54
SIZES=1,1000,10000,100000,1000000
t() { date +%s; }
a=$(t); echo "== a1 published table, config of loop_0089_g5 (pi4_batch_neon), old server"
MODEM_SERVER=$OLD python3 tools/loop_table.py --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0 --seeds 8 --sizes $SIZES --out $R/table_batch_neon --prev analysis/results/loop_0089_g5/table.json --jobs $J
echo "a1 wall $(( $(t) - a )) s"; a=$(t); echo "== a2 published table, pi4_hat150, old server"
MODEM_SERVER=$OLD python3 tools/loop_table.py --hw pi4_hat150 --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0 --seeds 8 --sizes $SIZES --out $R/table_hat150 --prev analysis/results/loop_0089_g5/table.json --jobs $J
echo "a2 wall $(( $(t) - a )) s"; a=$(t); echo "== b knobs, old server"
MODEM_SERVER=$OLD python3 analysis/loop_grid_0089.py knobs --out $R/knobs --jobs $J
echo "b wall $(( $(t) - a )) s"; a=$(t); echo "== c R1 scan rows, old / new server, with 10/1024"
OLD_SERVER=$OLD NEW_SERVER=$NEW python3 analysis/loop_scan_0090.py run --with-1024 --out $R/scan --jobs $J
echo "c wall $(( $(t) - a )) s"

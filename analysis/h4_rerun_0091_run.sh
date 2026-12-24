#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0091 H.4: re-run with the updated pi4 presets (hand-over 8.34 ms, pi4_hat150 with the V3b-on fit) and decode pi_v3b
# (sim-box, from the repo root: sim-start h4rerun0091 bash analysis/h4_rerun_0091_run.sh).
set -euo pipefail
S=/work/modern-packet-radio/cpp/build-box-v3b/native-release-vext/bin/modem_server
R=analysis/results/h4_rerun_0091
J=54
SIZES=1,1000,10000,100000,1000000
t() { date +%s; }
a=$(t); echo "== a published table, pi4_hat150 updated, V3b on, decode pi_v3b"
MODEM_V3B=1 MODEM_SERVER=$S python3 tools/loop_table.py --hw pi4_hat150 --decode pi_v3b --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0 --seeds 8 --sizes $SIZES --out $R/table_hat150_v3b --prev analysis/results/harness_fix_0091/table_hat150/table.json --jobs $J
echo "a wall $(( $(t) - a )) s"; a=$(t); echo "== a' decomposition: updated preset, V3b off, decode pi"
MODEM_V3B=0 MODEM_SERVER=$S python3 tools/loop_table.py --hw pi4_hat150 --decode pi --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0 --seeds 8 --sizes $SIZES --out $R/table_hat150_v3boff --prev analysis/results/harness_fix_0091/table_hat150/table.json --jobs $J
echo "a' wall $(( $(t) - a )) s"; a=$(t); echo "== b V.5 acceptance rows, ON = pi_v3b"
MODEM_SERVER=$S python3 analysis/v3b_loop_0091.py run --decode-on pi_v3b --decode-off pi --out $R/v3b --jobs $J
echo "b wall $(( $(t) - a )) s"

#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0091 V.5: V3b off / on in the two-modem loop, one server binary (run on the sim-box from the repo root: sim-start v3bloop0091 bash analysis/v3b_loop_0091_run.sh).
set -euo pipefail
B=cpp/build-box-v3b
R=analysis/results/v3b_loop_0091
t() { date +%s; }
a=$(t); echo "== build"
python3 cpp/build.py release --build-dir $B --jobs 54 > /dev/null
echo "build wall $(( $(t) - a )) s"
S=$PWD/$B/native-release-vext/bin/modem_server
ls -l "$S"
a=$(t); echo "== loop, off / on"
MODEM_SERVER=$S python3 analysis/v3b_loop_0091.py run --out $R --jobs 54
echo "loop wall $(( $(t) - a )) s"
python3 analysis/v3b_loop_0091.py summary --out $R

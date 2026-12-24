#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Regenerate all Monte-Carlo results and the throughput table of the design study.
set -e
cd "$(dirname "$0")"
for prof in ALPINE STRESS; do
  for g in -5 0 5 10 15 20 25 30 35; do
    python3 run3.py $prof 100 $g
    python3 cmp2.py $prof 100 $g
  done
done
python3 ana2.py part_par   # run3.py writes part_par_*.npz (parallel version, new random streams); the committed part_*.npz stay untouched
python3 dop.py
python3 uhf.py

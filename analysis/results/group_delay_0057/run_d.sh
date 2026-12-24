#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# two parallel workers (one per seed)
cd /home/tobias/modern-packet-radio; export PYTHONPATH=.
R=analysis/results/group_delay_0057
for seed in 31 41; do
 ( for cfg in "16-QAM 3/4|12.0|28300" "16-QAM 3/4|12.0|14150" "16-QAM 3/4|12.0|7075" "64-QAM 5/6|19.0|14150" "64-QAM 5/6|19.0|7075"; do
    IFS='|' read m e r <<< "$cfg"; f=$(echo "$m" | tr -c 'A-Za-z0-9\n' _)
    python3 -m analysis.group_delay_0057_extra --mode "$m" --esn0 $e --rate $r --seed $seed --out $R/d_${f}_${r}_s$seed.json > $R/d_${f}_${r}_s$seed.log 2>&1
   done ) &
done; wait

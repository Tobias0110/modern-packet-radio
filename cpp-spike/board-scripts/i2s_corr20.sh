#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0065 item 4(b): 20 separate stream starts with the one-word correction (--correct-phase rx), then one run with
# 5 provoked xruns (I/O thread stops reading for 30 ms). Idle board. Run from work/cpp-spike/build/cross/bin.
for n in $(seq 20); do
    printf '#start %d ' "$n"
    ./i2s_duplex --period 128 --buffer-ms 20 --seconds 10 --core 2 --fifo 80 --checker-core 0 --correct-phase rx |
        grep -E '"phase"|"final"' | tr '\n' ' '; echo; sleep 1
done
echo "#provoke 5"
./i2s_duplex --period 128 --buffer-ms 20 --seconds 60 --core 2 --fifo 80 --checker-core 0 --correct-phase rx --provoke-xruns 5 --report-s 60 | grep -E '"phase"|"final"|"end"'

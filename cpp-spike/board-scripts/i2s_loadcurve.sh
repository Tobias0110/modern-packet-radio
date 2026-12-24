#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0065 item 2: load curve. I2S read lateness against the housekeeping load on cores 0 and 1, with arrangement 8a
# (I/O thread FIFO 80 on core 2, DMA interrupt on cores 0-1, receive proxy FIFO 70 alone on core 3 at RXT, transmit proxy
# FIFO 70 on core 2). Each point runs i2s_step8.sh for D seconds with DUTY = spin duty on cores 0 and 1 and memcpy duty on
# core 1 (DUTY < 1: spin touches 8 kB, the memory traffic comes from the memcpy load; DUTY 1: spin over 1 MB as in D2).
# Run from work/cpp-spike/build/cross/bin.  Env: POINTS ("0 0.25 0.5 0.75 1.0"), D (300), RXT (0.43).
for d in ${POINTS:-0 0.25 0.5 0.75 1.0}; do
    echo "#point duty $d"
    D=${D:-300} RXT=${RXT:-0.43} DUTY=$d REPORT=${D:-300} ./i2s_step8.sh | grep -E '"final"|rt_sampler|^#(step8|before|after|rc)'
    sleep 10
done

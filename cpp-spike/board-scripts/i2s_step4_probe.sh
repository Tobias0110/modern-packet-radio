#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0064 item 3(b) probe: 60 s each, DMA interrupt on core 3; what starves the I2S path when the receive proxy runs
# on core 3? Variants of the receive proxy priority. Cores 0 and 1 busy as in D2; transmit proxy on core 2 (FIFO 70).
run(){ for rxfifo in "$@"; do echo "#variant rx_proxy_fifo=$rxfifo"
  for c in 0 1; do taskset -c $c ./spin 80 >/dev/null & done; taskset -c 1 ./jitter --memload 78 >/dev/null &
  [ "$rxfifo" != none ] && ./proxy_load rx 75 3 "$rxfifo" ${RXT:-0.43} > rx_probe.out &
  ./proxy_load tx 75 2 70 0.5 > tx_probe.out &
  s3=$(grep -E '^softirq' /proc/stat); k3=$(awk '{print $14+$15}' /proc/32/stat)
  sleep 3; ./i2s_duplex --period 128 --buffer-ms 20 --seconds 60 --core 3 --fifo 80 --report-s 60 | grep '"final"'
  echo "#ksoftirqd/3 utime+stime ticks: $k3 -> $(awk '{print $14+$15}' /proc/32/stat)"
  wait; done; }
run ${VARIANTS:-none 0 70}

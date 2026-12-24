#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0098 G.3: one burst per payload mode through the cable (J2 -> 40 dB -> J1) with the ONE fixed TX scale, as E.3 of task 0097 (worker_tx_check, TX bits taken back by the trap),
# with the RX / TX sample tap on so that bench/hat_0098_g3_levels.py can measure the mean level per mode at the RX. Runs on the board, detached via raspi-run.
#   bash bench/hat_0098_g3.sh "0 2 4 6 8 10"      (modes; 16 user bytes for mode 0, 200 for the others)
cd /home/klaus/work
C="python3 tools/sx1255_ctl.py"
restore() { $C --allow-tx write MODE 0x03 >/dev/null 2>&1; $C --allow-tx write TXFE1 0x00 >/dev/null 2>&1; $C write RXFE1 0x3E >/dev/null 2>&1; $C read MODE | sed 's/^/#final /'; $C read TXFE1 | sed 's/^/#final /'; }
trap restore EXIT TERM INT HUP
echo "#before: $(vcgencmd measure_temp) $(vcgencmd get_throttled) gov=$(cat /sys/devices/system/cpu/cpu2/cpufreq/scaling_governor)"
$C write RXFE1 0x70 | tail -1
$C --allow-tx write TXFE1 0x34 | tail -1
$C --allow-tx write MODE 0x07 | tail -1
for M in ${1:-0 4 8 10}; do
  N=200; [ "$M" = 0 ] && N=16
  echo "#mode $M n_user $N"
  ./cpp/build/aarch64-neon/bin/worker_tx_check --allow-hardware --allow-tx --use-pa --gpiochip /dev/gpiochip0 --spi-dev /dev/spidev0.0 \
     --capture-device hw:sx1255,0 --playback-device hw:sx1255,1 --alsa-rate 192000 --device-rate 150000 --period 128 \
     --driver-lead-ms 3.0 --pa-lead-ms 5.0 --tail-ms 5.0 --tx-dc 0.08177,0.07675 --mode "$M" --n-user "$N" --start-ahead-ms 500 --wait-s 5 \
     --tap-seconds 1.6 --tap-prefix "tap_g3_m$M" 2>&1 | grep -E "^TXCHECK|^worker_tx_check|error|exit"
  echo "exit $?"
done
echo "#after: $(vcgencmd measure_temp) $(vcgencmd get_throttled)"

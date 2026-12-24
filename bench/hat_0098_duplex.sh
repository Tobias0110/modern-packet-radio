#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0098 C: one run of worker_duplex_run (the layer in worker mode on the HAT, self-answered exchanges through the cable J2 -> 40 dB -> J1) at one playback buffer.
# Runs ON THE BOARD, started by tools/raspi-board/raspi-run (detached), working directory /home/klaus/work. The owner's go of 2026-12-19 (layer transmissions through this cabling
# at the working point) covers it. The TX bits of the chip are set here and ALWAYS taken back (trap): MODE 0x03, TXFE1 0x00, RXFE1 0x3E.
#   bash bench/hat_0098_duplex.sh BUFFER_PERIODS SECONDS [extra worker_duplex_run options]
# Working point of task 0097 E.3: TXFE1 0x34 (dac 3 / mixer 4), RXFE1 0x70, LO correction (0.08177, 0.07675) at 430 MHz (tools/hat_txcal_lookup.py), PA through the state machine.
# Temperature watchdog: the run is stopped (SIGINT) at 80 degC.
cd /home/klaus/work
C="python3 tools/sx1255_ctl.py"
PERIODS=${1:?buffer in periods of 128 frames}; SECONDS_RUN=${2:?seconds}; shift 2
FRAMES=$((PERIODS * 128))
restore() { $C --allow-tx write MODE 0x03 >/dev/null 2>&1; $C --allow-tx write TXFE1 0x00 >/dev/null 2>&1; $C write RXFE1 0x3E >/dev/null 2>&1; $C read MODE | sed 's/^/#final /'; $C read TXFE1 | sed 's/^/#final /'; $C read RXFE1 | sed 's/^/#final /'; }
trap restore EXIT TERM INT HUP
echo "#before: $(vcgencmd measure_temp) $(vcgencmd get_throttled) gov=$(cat /sys/devices/system/cpu/cpu2/cpufreq/scaling_governor) clk=$(vcgencmd measure_clock arm) cmdline=$(tr ' ' '\n' </proc/cmdline | grep -E 'isolcpus|irqaffinity' | tr '\n' ' ')"
echo "#buffer $PERIODS periods = $FRAMES frames; seconds $SECONDS_RUN"
$C write RXFE1 0x70 | tail -1
$C --allow-tx write TXFE1 0x34 | tail -1
$C --allow-tx write MODE 0x07 | tail -1
./cpp/build/aarch64-neon/bin/worker_duplex_run --allow-hardware --allow-tx --use-pa --gpiochip /dev/gpiochip0 --spi-dev /dev/spidev0.0 \
    --capture-device hw:sx1255,0 --playback-device hw:sx1255,1 --alsa-rate 192000 --device-rate 150000 --period 128 --alsa-buffer "$FRAMES" \
    --driver-lead-ms 3.0 --pa-lead-ms 5.0 --tail-ms 5.0 --tx-dc 0.08177,0.07675 --seconds "$SECONDS_RUN" --report-s 60 "$@" &
PID=$!
( while kill -0 $PID 2>/dev/null; do
    t=$(( $(cat /sys/class/thermal/thermal_zone0/temp) / 1000 ))
    if [ "$t" -ge 80 ]; then echo "#WATCHDOG temperature $t degC: stopping"; kill -INT $PID; fi
    sleep 5
  done ) &
wait $PID
echo "exit $?"
echo "#after: $(vcgencmd measure_temp) $(vcgencmd get_throttled) clk=$(vcgencmd measure_clock arm)"

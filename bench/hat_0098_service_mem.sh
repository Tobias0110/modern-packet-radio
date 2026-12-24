#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0098 E: the product process (modem-service: Python + modem_native + the link layer's imports, worker layer on ALSA, mlockall) under the memlock of the image, receive
# only (no TX bit, no chip write); prints VmLck / VmSize / VmRSS / VmHWM at start, every minute and at the end, and the limits of the process.
# Usage: bash bench/hat_0098_service_mem.sh [SECONDS] [ALSA_BUFFER_FRAMES]      (placement: the service pins its own threads; the board runs nothing else)
set -u
cd "$(dirname "$0")/.." || exit 1
SECONDS_RUN=${1:-660}; BUF=${2:-512}
echo "#info date $(date -Is)"; echo "#info cmdline $(cat /proc/cmdline)"; echo "#info memlock_soft_kB $(ulimit -l)"; echo "#info governor $(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor)"
export MODEM_HOME=$PWD MODEM_NATIVE_DIR=$PWD/cpp/build-0098-native/native-release-neon/lib MODEM_ALSA_BUFFER=$BUF MODEM_RUN_SECONDS=$SECONDS_RUN MODEM_HW_PROFILE=pi4_hat150
export PYTHONPATH=$PWD MODEM_BACKEND=${MODEM_BACKEND:-alsa}
python3 -c '
import numpy, runpy, sys
import tnc.hwprofile
try:
    import tnc.radio_ack                 # the link layer: needs scipy (sounder/frame_v1.py), which the Pi does not have (task 0098 E finding)
except ImportError as e:
    print("#info link layer not importable on this board:", e)
sys.argv = ["modem-service"]
runpy.run_path("image/raspi/files/usr/local/bin/modem-service", run_name="__main__")
' &
PID=$!
sleep 5
grep -E "VmLck|VmSize|VmRSS|VmHWM|Threads" /proc/$PID/status | sed 's/^/#proc5s /'
grep -E "Max locked memory" /proc/$PID/limits | sed 's/^/#limit /'
wait $PID; echo "#exit $?"
echo "#info temp $(cat /sys/class/thermal/thermal_zone0/temp) throttled $(vcgencmd get_throttled 2>/dev/null)"

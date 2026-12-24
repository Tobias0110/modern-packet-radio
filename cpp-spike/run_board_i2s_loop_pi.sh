#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0079 item 3b: I2S loopback tests on the Raspberry Pi 4 (Pi = clock master, overlay image/raspi/i2s/i2s-loopback.dts, one jumper header pin 40 ->
# pin 38). Runs ON THE BOARD as klaus (group audio), started with tools/raspi-board/raspi-run. Only the card "i2sloop" is opened (hw:i2sloop,1 playback,
# hw:i2sloop,0 capture: the device order read on the board); the Pi's HDMI and headphone devices are not touched; no GPIO is configured by this script.
#   bash cpp-spike/run_board_i2s_loop_pi.sh I2S_BIN_DIR CPP_BIN_DIR STEP [FORMAT]
#     I2S_BIN_DIR: cpp-spike build-a64/bin (i2s_duplex); CPP_BIN_DIR: the 0078 stage/neon folder (idle_bench, demod_bench, jitter) for the load step
#     STEP: integrity | starts | ratechange | long | irq     FORMAT: S32_LE (default, slot 32) or S24_LE (overlay parameter slot_width=24)
# Placement (product thread layout, docs/cpp-port/threading-model.md section 2): the I/O thread of i2s_duplex on core 2, SCHED_FIFO 80; its checker on
# core 1 (bookkeeping core, SCHED_OTHER); in "long": RX core load on core 3 (idle_bench, FIFO 70, in a loop), a decode worker on core 2 (demod_bench 7936 B
# QPSK 1/2 every 5 s, SCHED_OTHER), memory load on cores 0 and 1 (jitter --memload, as the 0078 jitter test). The script itself is placed on core 2 FIFO 80
# (board_placement.sh) and starts the loads with their own taskset / chrt.
set -u
PLACE_CPU=2 PLACE_FIFO=80; . "$(dirname "$0")/../cpp/tools/board_placement.sh"
I2S="${1:?usage: run_board_i2s_loop_pi.sh I2S_BIN_DIR CPP_BIN_DIR STEP [FORMAT]}"
CPP="${2:?}"
STEP="${3:?}"
FMT="${4:-S32_LE}"
RATE=${RATE:-192000}
D=("$I2S/i2s_duplex" --play-device hw:i2sloop,1 --cap-device hw:i2sloop,0 --format "$FMT" --period 128 --core 2 --fifo 80)
temp() { cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo na; }
info() { echo "#info $1 $2"; }
info host "$(hostname)"
info date_start "$(date -Is)"
info step "$STEP format $FMT rate $RATE"
info governor "$(cat /sys/devices/system/cpu/cpu2/cpufreq/scaling_governor)"
info temp_start_mC "$(temp)"
info load_start "$(cut -d' ' -f1-3 /proc/loadavg)"
info cards "$(tr '\n' ' ' < /proc/asound/cards)"
info slot_width_live "$(od -An -tu4 --endian=big /proc/device-tree/soc/sound/simple-audio-card,dai-link@0/cpu/dai-tdm-slot-width 2>/dev/null | tr -d ' ')"
grep -q '\[i2sloop' /proc/asound/cards || { echo "#error card i2sloop missing (overlay not applied?)"; exit 3; }
irqs() { grep -i -E "dma|pcm|i2s" /proc/interrupts | tr -s ' ' | sed 's/^/#irq /'; }
rc=0
case "$STEP" in
integrity)
    # (1) bit-exact loop, 60 s, marker pattern in the I/O-thread path (every slot: channel marker 0xA5 = left = I / 0x5A = right = Q in bits 23-16, frame
    # counter in bits 15-0, all 24 bits compared; slot_shift = the slot phase). The hash pattern of the H3 runs never locks on the Pi (open point of the
    # spike tool, 2026-11-27: 233 acquisition failures in 10 s, no xrun, while the marker path locks at once with 0 mismatches); then 3 linked starts
    "${D[@]}" --rate "$RATE" --pattern marker --checker-core 1 --seconds 60 --report-s 20 || rc=1
    "${D[@]}" --rate "$RATE" --pattern marker --starts 3 --start-seconds 1 || rc=1 ;;
starts)
    # (2) 500 starts and stops in one process, the first process after boot without warm-up, then 500 with the W2 warm-up (threading-model section 6)
    info uptime_s "$(cut -d' ' -f1 /proc/uptime)"
    "${D[@]}" --rate "$RATE" --pattern marker --starts 500 --start-seconds 0.2 || rc=1
    "${D[@]}" --rate "$RATE" --pattern marker --warmup W2 --starts 500 --start-seconds 0.2 || rc=1 ;;
ratechange)
    # (3) rate change while stopped (close, reopen at the other rate), 20 rounds 192000 / 96000 / 192000, 5 starts each; also a new process each time
    for k in $(seq 1 20); do
        for r in 192000 96000 192000; do
            echo "#round $k rate $r"
            "${D[@]}" --rate "$r" --pattern marker --starts 5 --start-seconds 0.2 | grep -E '"start_summary"|warning|error' || rc=1
        done
    done ;;
long)
    # (4) 1 h, period 128, real-time I/O thread on core 2 FIFO 80 with the product's neighbours (see the header); D1 lateness <= 5 ms, D2 0 xruns / h
    SECS=${SECS:-3600}
    irqs
    # diagnosis knobs (defaults = the full product load): LOADS = any of "mem core3 decode"; DECODE = exec (a new demod_bench process every 5 s,
    # as the first 1 h run) or persistent (one demod_bench process decoding back to back, like the product's resident worker thread)
    LOADS=${LOADS:-mem core3 decode}; DECODE=${DECODE:-exec}
    p0= p1= p2= p3=
    case " $LOADS " in *" mem "*)
        taskset -c 0 chrt -o 0 "$CPP/jitter" --memload "$SECS" > /dev/null 2>&1 & p0=$!
        taskset -c 1 chrt -o 0 "$CPP/jitter" --memload "$SECS" > /dev/null 2>&1 & p1=$! ;; esac
    case " $LOADS " in *" core3 "*)
        ( end=$((SECONDS + SECS)); while [ $SECONDS -lt $end ]; do taskset -c 3 chrt -f 70 "$CPP/idle_bench" idle --seconds 30 > /dev/null 2>&1; done ) & p3=$! ;; esac
    case " $LOADS " in *" decode "*)
        if [ "$DECODE" = persistent ]; then
            taskset -c 2 chrt -o 0 "$CPP/demod_bench" --bytes 7936 --rate 0 --mode 0 --reps 100000 > /dev/null 2>&1 & p2=$!
        else
            ( end=$((SECONDS + SECS)); while [ $SECONDS -lt $end ]; do taskset -c 2 chrt -o 0 "$CPP/demod_bench" --bytes 7936 --rate 0 --mode 0 --reps 1 > /dev/null 2>&1; sleep 5; done ) & p2=$!
        fi ;; esac
    info loads "LOADS='$LOADS' DECODE=$DECODE: memload cores 0/1 pids $p0 $p1; idle_bench loop core 3 FIFO 70 pid $p3; demod_bench core 2 SCHED_OTHER pid $p2"
    "${D[@]}" --rate "$RATE" --pattern marker --seconds "$SECS" --report-s 300 --checker-core 1 || rc=1
    kill $p0 $p1 $p2 $p3 2>/dev/null; pkill -P $$ 2>/dev/null; wait 2>/dev/null
    irqs ;;
irq)
    # (5) which core serves the PCM DMA interrupt: /proc/interrupts before and after a 20 s stream, smp_affinity_list of every DMA line
    irqs
    "${D[@]}" --rate "$RATE" --pattern marker --checker-core 1 --seconds 20 --report-s 20 > /dev/null || rc=1
    irqs
    for n in $(grep -i dma /proc/interrupts | cut -d: -f1 | tr -d ' '); do echo "#irq_affinity $n $(cat /proc/irq/$n/smp_affinity_list 2>/dev/null) effective $(cat /proc/irq/$n/effective_affinity_list 2>/dev/null)"; done ;;
*) echo "unknown step $STEP"; exit 2 ;;
esac
place_vcgencmd_info end
info temp_end_mC "$(temp)"
info load_end "$(cut -d' ' -f1-3 /proc/loadavg)"
info date_end "$(date -Is)"
echo "#exit $rc"
exit $rc

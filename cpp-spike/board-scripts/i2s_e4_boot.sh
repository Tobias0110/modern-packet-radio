#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0064 item 2(b) E4: the FIRST I2S stream start after a reboot against a later start (wired loopback,
# H3 master). Run as klaus right after the reboot, before anything opens the card. Two starts of 600 s each
# (period 128, ring 20 ms, I/O thread SCHED_FIFO 80 on core 3, idle board); during each the OWNER runs the
# read-only register dump: start 1 -> "sudo i2s0-regs.sh boot1", start 2 -> "sudo i2s0-regs.sh later2".
# Run from work/cpp-spike/build/cross/bin.
S=${S:-600}
info(){ echo "#$1 uptime_s $(cut -d' ' -f1 /proc/uptime) temp $(cat /sys/class/thermal/thermal_zone0/temp) freq $(cat /sys/devices/system/cpu/cpu3/cpufreq/scaling_cur_freq)"
        grep -E 'dma-controller' /proc/interrupts | sed 's/^/#irq /'; for s in /proc/asound/card*/pcm*/sub*/status; do echo "#$s $(head -1 "$s")"; done; }
dm(){ dmesg 2>/dev/null | grep -i -E 'i2s|dma|asoc|snd|loopback' | tail -n 5 | sed 's/^/#dmesg /'; }
info before; dm
for n in 1 2; do
    echo "#start $n ($S s): the owner runs: sudo i2s0-regs.sh $([ $n = 1 ] && echo boot1 || echo later2)"
    ./i2s_duplex --period 128 --buffer-ms 20 --seconds "$S" --core 3 --fifo 80 --report-s 60 | grep -E '"start"|"acquired"|"final"|"xrun"'
    echo "#rc ${PIPESTATUS[0]}"
    info "after$n"; dm
    sleep 5
done

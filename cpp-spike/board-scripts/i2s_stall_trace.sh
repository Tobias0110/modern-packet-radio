#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0064 follow-up (owner decision 2, 2026-11-13): root trace of the I2S stall.
# The stall: SCHED_FIFO receive proxy on isolated core 3 + both housekeeping cores saturated -> ~40 capture xruns per
# minute, gaps up to 50 ms, whether the DMA interrupt is on CPU0 or core 3. ksoftirqd/3 and kworker/3:0 wait seconds
# on core 3 (schedstat, 2026-11-13). This script records which work they hold back and who waits for it.
#
# Read-only for the system: it changes no setting, sysctl, priority or affinity. It only runs perf (needs root because
# kernel.perf_event_paranoid = 2) and starts the usual probe load as user klaus.
#
# Run as root from /home/klaus/work/cpp-spike/build/cross/bin with the board otherwise idle:
#   sudo bash i2s_stall_trace.sh
# Output (owned by klaus): stall.perf, stall_probe.txt, stall_trace.txt.gz, stall_summary.txt, stall_sched_debug.txt
set -u
[ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 2; }
cd "$(dirname "$(readlink -f "$0")")" || exit 2
pgrep -x i2s_duplex >/dev/null && { echo "i2s_duplex already running: stop it first" >&2; exit 2; }
pgrep -x proxy_load >/dev/null && { echo "proxy_load already running: stop it first" >&2; exit 2; }
TR=/sys/kernel/tracing; [ -d $TR/events ] || TR=/sys/kernel/debug/tracing
WANT="sched:sched_switch sched:sched_waking sched:sched_wakeup
workqueue:workqueue_queue_work workqueue:workqueue_activate_work workqueue:workqueue_execute_start workqueue:workqueue_execute_end
irq:softirq_raise irq:softirq_entry irq:softirq_exit irq:irq_handler_entry irq:irq_handler_exit
timer:timer_expire_entry timer:hrtimer_expire_entry ipi:ipi_send_cpu ipi:ipi_send_cpumask"
EV=(); for e in $WANT; do [ -d "$TR/events/${e%%:*}/${e#*:}" ] && EV+=(-e "$e") || echo "#missing event $e"; done
{ echo "#date $(date -Is) kernel $(uname -r) perf $(perf version 2>&1)"
  echo "#temp $(cat /sys/class/thermal/thermal_zone0/temp) gov $(cat /sys/devices/system/cpu/cpu3/cpufreq/scaling_governor)"
  echo "#dma irq 30 effective $(cat /proc/irq/30/effective_affinity_list)"
  for f in /sys/kernel/debug/sched/fair_server/cpu3/*; do [ -f "$f" ] && echo "#fair_server cpu3 $(basename "$f") $(cat "$f")"; done
  echo "#sched_rt_runtime_us $(cat /proc/sys/kernel/sched_rt_runtime_us) period $(cat /proc/sys/kernel/sched_rt_period_us)"
  echo "#workqueue cpumask $(cat /sys/devices/virtual/workqueue/cpumask)"; } > stall_summary.txt
# Load: same as i2s_step4_probe.sh variant 70 (spin on 0 and 1, memcpy on 1, rx proxy FIFO 70 on core 3, tx proxy
# FIFO 70 on core 2, i2s_duplex FIFO 80 on core 3 for 60 s starting about 3 s after the probe script).
sudo -u klaus env VARIANTS=70 ./i2s_step4_probe.sh > stall_probe.txt 2>&1 &
P=$!
sleep 18   # 15 s into the I2S minute: several stalls have happened before and will happen during the record
perf record -a -g -m 16M -o stall.perf "${EV[@]}" -- sleep 20 2> stall_perf_record.txt
wait $P
cat /sys/kernel/debug/sched/debug > stall_sched_debug.txt 2>/dev/null || true
perf script -i stall.perf -F comm,tid,cpu,time,event,trace,ip,sym 2>/dev/null | gzip > stall_trace.txt.gz
{ cat stall_perf_record.txt
  echo "#work functions queued to core 3 / executed on core 3 (count):"
  perf script -i stall.perf -F cpu,event,trace -G 2>/dev/null | awk '/workqueue_(queue|execute_start)/ && /\[003\]|cpu=3/' \
    | grep -o 'function=[^ ]*' | sort | uniq -c | sort -rn | head -20
  grep -E '"final"' stall_probe.txt; } >> stall_summary.txt
rm -f stall_perf_record.txt
chown klaus:klaus stall.perf stall_probe.txt stall_trace.txt.gz stall_summary.txt stall_sched_debug.txt 2>/dev/null
ls -l stall_probe.txt stall_trace.txt.gz stall_summary.txt stall_sched_debug.txt
echo "done; tell Claude Code"

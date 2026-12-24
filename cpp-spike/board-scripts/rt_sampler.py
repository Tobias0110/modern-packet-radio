#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Per-second sampler for task 0065 item 1(b) (no root): for every second, the RT time (SCHED_FIFO / SCHED_RR threads,
from /proc/<pid>/task/<tid>/schedstat) per core, the busy time per core (/proc/stat), the DMA controller interrupts per
CPU (/proc/interrupts), temperature and cpu3 frequency. Prints one JSON summary line at the end (highest second per
core, mean, seconds above 0.90 and 0.95 RT) and writes the per-second rows to a CSV (not for git).

Usage: rt_sampler.py SECONDS [CSV=rt_sampler.csv]      (RT_COMMS=i2s_duplex,proxy_load: processes counted)

The RT time of a thread is attributed to the core it last ran on (field 39 of its stat line); every thread in this
test is pinned, so that is exact for them.
"""
import json
import os
import sys
import time

HZ = os.sysconf('SC_CLK_TCK')
# processes whose RT threads are counted (the test's own; kernel threads are seen in the busy column)
COMMS = set(os.environ.get('RT_COMMS', 'i2s_duplex,proxy_load').split(','))


def rt_threads():
    """{(pid, tid): (comm, core, run_ns)} for every SCHED_FIFO / SCHED_RR thread."""
    out = {}
    for pid in os.listdir('/proc'):
        if not pid.isdigit():
            continue
        try:
            with open(f'/proc/{pid}/comm') as f:
                if f.read().strip() not in COMMS:
                    continue
            tids = os.listdir(f'/proc/{pid}/task')
        except OSError:
            continue
        for tid in tids:
            base = f'/proc/{pid}/task/{tid}'
            try:
                with open(base + '/stat') as f:
                    st = f.read()
                with open(base + '/schedstat') as f:
                    run_ns = int(f.read().split()[0])
            except (OSError, ValueError, IndexError):
                continue
            comm = st[st.index('(') + 1:st.rindex(')')]
            fields = st[st.rindex(')') + 2:].split()       # fields[0] = state = field 3 of stat
            policy, core = int(fields[38]), int(fields[36])  # field 41 = policy, field 39 = processor
            if policy in (1, 2):
                out[(pid, tid)] = (comm, core, run_ns)
    return out


def cpu_busy():
    """{core: busy ticks} from /proc/stat (user + nice + system + irq + softirq + steal)."""
    res = {}
    with open('/proc/stat') as f:
        for line in f:
            if line.startswith('cpu') and line[3].isdigit():
                p = line.split()
                v = [int(x) for x in p[1:9]]
                res[int(p[0][3:])] = v[0] + v[1] + v[2] + v[5] + v[6] + v[7]
    return res


def dma_irqs():
    with open('/proc/interrupts') as f:
        for line in f:
            if '1c02000.dma-controller' in line:
                return [int(x) for x in line.split()[1:5]]
    return [0, 0, 0, 0]


def read(path):
    try:
        with open(path) as f:
            return int(f.read().split()[0])
    except (OSError, ValueError):
        return -1


def main():
    secs = int(sys.argv[1])
    csv = sys.argv[2] if len(sys.argv) > 2 else 'rt_sampler.csv'
    rows = []
    t0 = time.monotonic()
    prev_rt, prev_busy, prev_irq, prev_t = rt_threads(), cpu_busy(), dma_irqs(), t0
    for k in range(1, secs + 1):
        time.sleep(max(0.0, t0 + k - time.monotonic()))
        now = time.monotonic()
        rt, busy, irq = rt_threads(), cpu_busy(), dma_irqs()
        dt = now - prev_t
        rt_core = [0.0] * 4
        for key, (comm, core, run_ns) in rt.items():
            if key in prev_rt:
                rt_core[core] += (run_ns - prev_rt[key][2]) / 1e9
        row = {'t': round(now - t0, 3),
               'rt': [round(x / dt, 4) for x in rt_core],
               'busy': [round((busy[c] - prev_busy[c]) / HZ / dt, 3) for c in range(4)],
               'dma_irq': [irq[c] - prev_irq[c] for c in range(4)],
               'temp_mc': read('/sys/class/thermal/thermal_zone0/temp'),
               'cpu3_khz': read('/sys/devices/system/cpu/cpu3/cpufreq/scaling_cur_freq')}
        rows.append(row)
        prev_rt, prev_busy, prev_irq, prev_t = rt, busy, irq, now
    with open(csv, 'w') as f:
        f.write('t,rt0,rt1,rt2,rt3,busy0,busy1,busy2,busy3,irq0,irq1,irq2,irq3,temp_mc,cpu3_khz\n')
        for r in rows:
            f.write(','.join(str(x) for x in [r['t'], *r['rt'], *r['busy'], *r['dma_irq'], r['temp_mc'], r['cpu3_khz']]) + '\n')
    summ = {'bench': 'rt_sampler', 'seconds': len(rows)}
    for c in (2, 3):
        v = [r['rt'][c] for r in rows]
        summ[f'rt{c}_max_1s'] = max(v)
        summ[f'rt{c}_mean'] = round(sum(v) / len(v), 4)
        summ[f'rt{c}_s_over_090'] = sum(x > 0.90 for x in v)
        summ[f'rt{c}_s_over_095'] = sum(x > 0.949 for x in v)
    summ['busy_max_1s'] = [max(r['busy'][c] for r in rows) for c in range(4)]
    summ['dma_irq_per_s_mean'] = [round(sum(r['dma_irq'][c] for r in rows) / len(rows)) for c in range(4)]
    summ['temp_c_max'] = max(r['temp_mc'] for r in rows) / 1000
    summ['cpu3_khz_min'] = min(r['cpu3_khz'] for r in rows)
    print(json.dumps(summ), flush=True)


if __name__ == '__main__':
    main()

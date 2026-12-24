#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Analyse the perf script output of i2s_stall_trace.sh (stall_trace.txt.gz): gaps of the I2S I/O thread on core 3,
what core 3 did during them, CPU share per task and core, RT time on core 3 per 1 s window.

Usage: stall_trace_analyse.py stall_trace.txt.gz [GAP_MS=3] [DETAIL_GAPS=3]
"""
import bisect
import collections
import gzip
import re
import sys

HDR = re.compile(r'^(\S.*?)\s+(\d+)\s+\[(\d+)\]\s+([\d.]+):\s+(\S+):\s?(.*)$')
SW = re.compile(r'prev_comm=(.*?) prev_pid=(\d+) .*next_comm=(.*?) next_pid=(\d+)')
RT_COMMS = ('i2s_duplex', 'proxy_load')


def load(path):
    ev = []
    with gzip.open(path, 'rt', errors='replace') as f:
        for line in f:
            if line[0] in ' \t\n':
                continue                                   # call-chain lines
            m = HDR.match(line.rstrip('\n'))
            if m:
                ev.append((float(m[4]), int(m[3]), m[1].strip(), int(m[2]), m[5], m[6]))
    ev.sort()
    return ev


def main():
    path = sys.argv[1]
    gap_ms = float(sys.argv[2]) if len(sys.argv) > 2 else 3.0
    n_detail = int(sys.argv[3]) if len(sys.argv) > 3 else 3
    ev = load(path)
    print(f'{len(ev)} events, {ev[0][0]:.3f} .. {ev[-1][0]:.3f} s')
    sw = [e for e in ev if e[4] == 'sched:sched_switch']
    # CPU share per core and task
    for cpu in sorted({e[1] for e in sw}):
        run, t_last = collections.Counter(), None
        for e in (x for x in sw if x[1] == cpu):
            if t_last is not None:
                run[SW.search(e[5])[1]] += e[0] - t_last
            t_last = e[0]
        tot = sum(run.values())
        print(f'cpu{cpu}: ' + ', '.join(f'{k} {v / tot * 100:.1f} %' for k, v in run.most_common(6)))
    # I/O thread gaps on core 3
    nxt = collections.Counter((m[3], m[4]) for m in (SW.search(e[5]) for e in sw if e[1] == 3))
    io_pid = max((k for k in nxt if k[0] == 'i2s_duplex'), key=lambda k: nxt[k])[1]
    ins = [e[0] for e in sw if e[1] == 3 and SW.search(e[5])[4] == io_pid]
    gaps = [(a, b) for a, b in zip(ins, ins[1:]) if b - a > gap_ms / 1e3]
    print(f'I/O thread pid {io_pid}: {len(ins)} switch-ins, {len(gaps)} gaps > {gap_ms} ms: '
          + ', '.join(f'{(b - a) * 1e3:.1f}' for a, b in gaps))
    # RT time on core 3 per 1 s window, windows aligned to the end of the first long gap (throttle release)
    longs = [g for g in gaps if g[1] - g[0] > 0.03]
    if longs:
        off = longs[0][1] % 1.0
        per, t_last = collections.defaultdict(float), None
        for e in (x for x in sw if x[1] == 3):
            if t_last is not None and SW.search(e[5])[1] in RT_COMMS:
                per[int(e[0] - off)] += e[0] - t_last
            t_last = e[0]
        print('RT time on core 3 per 1 s window (ms; first and last window partial): '
              + ', '.join(f'{v * 1e3:.0f}' for _, v in sorted(per.items())))
    ts = [e[0] for e in ev]
    for a, b in longs[:n_detail]:
        print(f'=== gap {a:.6f} .. {b:.6f} ({(b - a) * 1e3:.1f} ms), core 3:')
        i, j = bisect.bisect_left(ts, a - 0.0005), bisect.bisect_right(ts, b + 0.0002)
        for e in ev[i:j]:
            if e[1] == 3 and e[4] not in ('irq:irq_handler_exit', 'irq:softirq_exit'):
                print(f'{(e[0] - a) * 1e3:8.3f} ms {e[2]:14s} {e[4]:28s} {e[5][:120]}')


if __name__ == '__main__':
    main()

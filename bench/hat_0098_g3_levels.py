#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0098 G.3: the mean level of each burst at the RX (dBFS) and at the TX stream (dBFS, offset removed), from the taps and the TXCHECK lines of bench/hat_0098_g3.sh.
    python3 bench/hat_0098_g3_levels.py LOG TAPDIR      (LOG: the board log, TAPDIR: the tap_g3_m<mode>_{rx,tx}.cf32 files copied back)"""
import json
import re
import sys

import numpy as np


def main(log, tapdir):
    rows = []
    mode = None
    for line in open(log):
        m = re.match(r"#mode (\d+)", line)
        if m:
            mode = int(m.group(1))
        if line.startswith("TXCHECK "):
            j = json.loads(line[len("TXCHECK "):])
            rows.append((mode, j))
    print("| mode | decoded | payload SINR dB | TX mean dBFS (offset removed; window = tx.start..tx.end, see note) | RX mean dBFS in the burst | RX floor dBFS before | clipped |")
    print("|---|---|---|---|---|---|---|")
    for mode, j in rows:
        tx = np.fromfile(f"{tapdir}/tap_g3_m{mode}_tx.cf32", dtype=np.complex64)
        rx = np.fromfile(f"{tapdir}/tap_g3_m{mode}_rx.cf32", dtype=np.complex64)
        s, e = int(j["tx"]["start"]), int(j["tx"]["end"])
        c = np.median(tx[:max(1, min(s - 100, 20000))])           # the offset: the idle samples before the burst
        seg = tx[s:e] - c
        txp = 10 * np.log10(np.mean(np.abs(seg) ** 2))
        rseg = rx[s + 300:e - 300]
        rseg = rseg - np.mean(rx[max(0, s - 20000):s - 2000])      # RX DC from the quiet part before
        rxp = 10 * np.log10(np.mean(np.abs(rseg) ** 2))
        fl = rx[max(0, s - 20000):s - 2000]
        flp = 10 * np.log10(np.mean(np.abs(fl - np.mean(fl)) ** 2))
        d = j.get("rx", {})
        print(f"| {mode} | {d.get('status', '?')} | {d.get('sinr_payload_db', d.get('sinr_pay_db', '?'))} | {txp:.2f} | {rxp:.2f} | {flp:.2f} | {j['counters'].get('tx_clipped', '?')} |")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])

# Note: the RX column is the measurement of the task (the mean level at J1 per mode). The TX column uses the burst window of the TXCHECK line on the TX tap, whose index is the
# stream position of the sample at the device (counter + the playback lead may shift the window): it is shown for orientation only.

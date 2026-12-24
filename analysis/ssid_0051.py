# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Goodput cost of SSIDs (task 0051 item 2): native messages of 256 B and 2048 B without and with an SSID (destination `OE3BBB-1`: kind-3 item,
2 bytes more per message), through the whole path of `analysis.native_goodput_0048.cell` (client -> native server -> aggregator -> radio_pair,
one exchange per message, virtual clock, 64-QAM 5/6 and 16-QAM 3/4 at 28.3 ksym/s; lossless, design threshold + 1 dB and the SNR of 10 % codeword PER with several seeds),
plus the aggregated case (many small messages in bursts of up to 7936 B, where the 2 bytes also cost air time).

Historic (task 0093 A, owner 2026-12-15): kind 3 is retired and the SSID is part of the address, so `OE3BBB-1` is now another station that
radio_pair does not have (no ACK); the committed results stay the record of task 0051, the script is not to be re-run for new figures.

    python3 -m analysis.ssid_0051 [--seeds N] [--messages N] [--jobs N] [--out DIR]       -> analysis/results/ssid_0051/results.json
"""
import argparse
import json
import statistics as st
from pathlib import Path

from modem import olla
from modem.parallel import add_jobs_argument, pmap

from analysis.native_goodput_0048 import MODES, cell, snr_for_per

SIZES = (256, 2048)
OUT = Path(__file__).parent / "results" / "ssid_0051"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=OUT)
    p.add_argument("--messages", type=int, default=40)
    p.add_argument("--seeds", type=int, default=8)
    add_jobs_argument(p)
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    chans = {name: {"lossless": None, "design+1dB": olla.DESIGN_DB[name] + 1.0, "10%cwPER": snr_for_per(mode, 0.10)} for name, mode in MODES}
    jobs, keys = [], []
    for name, mode in MODES:
        for size in SIZES:
            for ch, snr in chans[name].items():
                for dest in ("OE3BBB", "OE3BBB-1"):
                    for seed in ([1] if snr is None else range(1, a.seeds + 1)):
                        jobs.append((mode, size, snr, a.messages, seed, False, dest))
                        keys.append((name, size, ch, dest))
    for dest in ("OE3BBB", "OE3BBB-1"):                                       # aggregated by the TNC, 64-QAM 5/6, lossless
        for size in (64, 256):
            jobs.append((10, size, None, 28000 // size, 1, True, dest))
            keys.append(("64-QAM 5/6", size, "lossless, aggregated", dest))
    out = pmap(cell, jobs, a.jobs)
    cells = {}
    for k, r in zip(keys, out):
        cells.setdefault(k, []).append(r["kbps"])
    rows = []
    for (name, size, ch, dest), v in cells.items():
        if dest != "OE3BBB":
            continue
        base, ssid = st.mean(v), st.mean(cells[(name, size, ch, "OE3BBB-1")])
        rows.append({"mode": name, "size_B": size, "channel": ch, "runs": len(v), "kbps_no_ssid": round(base, 3), "kbps_ssid": round(ssid, 3),
                     "diff_kbps": round(ssid - base, 3), "diff_pct": round((ssid / base - 1) * 100, 3), "bytes_pct": round(-200 / (size + 4), 3)})
    doc = {"what": "goodput of native messages with and without an SSID (kind 3, 2 bytes more), task 0051 item 2; bytes_pct = 2 bytes over the item "
                   "(payload + 2 item header) in percent, the air-time cost is a little smaller (header and ramp are fixed)",
           "messages_per_run": a.messages, "seeds": a.seeds, "rows": rows}
    (a.out / "results.json").write_text(json.dumps(doc, indent=1) + "\n")
    for r in rows:
        print(f"{r['mode']:11s} {r['size_B']:5d} B {r['channel']:22s} {r['kbps_no_ssid']:8.3f} -> {r['kbps_ssid']:8.3f} kbit/s  {r['diff_pct']:+.3f} %")


if __name__ == "__main__":
    main()

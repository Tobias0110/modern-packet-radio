# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0046 item 3: static-channel goodput of the rate controller with the design thresholds lowered by d dB (lower_db candidate) at a
fixed margin 1.0 dB, truth = real-threshold PER curve + the field shift (default +0.1 dB, pooled new+old, SNR-corrected). Goodput =
8 * 254 B * (1 - PER) / (exact burst airtime + TA + ACK exchange, task 0088: no longer burst + 90 ms). The OLLA outer loop moves the margin to 10 % codeword error in a long run, so this
is the steady state of a fixed margin (start of a run / no adaptation), not of the adapted controller.
    python3 -m analysis.items123_goodput OUT.json [field_shift_db [hw-profile NAME|FILE]]"""
import json, sys
import numpy as np
from modem import olla, fec
from tnc import hwprofile, links
from . import threshold_check as T

NB = 254
RATE_LAB = {28300.0: "28.3k", 14150.0: "14.15k", 7075.0: "7.08k"}


def goodput(snr34, d, shift, margin=1.0, hw=hwprofile.PROTOCOL):
    best, pick = (0.0, None, 0.0), None
    opts = olla.design_options(lower_db=d)
    usable = [o for o in opts if snr34 + 10 * np.log10(34e3 / o.symbol_rate) >= o.threshold_db + margin]
    if not usable:
        o = min(opts, key=lambda o: o.threshold_db)           # base mode (the controller falls back to it)
    else:
        o = max(usable, key=lambda o: o.info_rate)
    name = fec.MODES[o.mode]["name"]
    per = float(T.pred(name, RATE_LAB[o.symbol_rate], snr34, T.shift_real(name, RATE_LAB[o.symbol_rate]) + shift))
    idx = olla.RATES.index(o.symbol_rate)
    t = links.burst_airtime_s(NB, name, idx) + hw.exchange_overhead_s
    return 8 * NB * (1 - per) / t / 1e3, f"{name} @{RATE_LAB[o.symbol_rate]}", per


def main(argv):
    shift = float(argv[1]) if len(argv) > 1 else 0.1
    hw = hwprofile.load(argv[2] if len(argv) > 2 else None)
    snrs = np.arange(-2, 27, 1.0)
    rows = []
    for s in snrs:
        r = {"snr34": float(s)}
        for d in (0.0, 1.0, 1.3, 1.5):
            g, m, p = goodput(s, d, shift, hw=hw)
            r[f"d{d}"] = {"kbps": g, "mode": m, "per": p}
        rows.append(r)
    mean = {f"d{d}": float(np.mean([r[f"d{d}"]["kbps"] for r in rows])) for d in (0.0, 1.0, 1.3, 1.5)}
    json.dump({"field_shift_db": shift, "rows": rows, "mean_kbps_snr_-2_to_26": mean}, open(argv[0], "w"), indent=1)
    print("field shift", shift)
    print("snr  | d=0 kbit/s (mode, PER) | d=1.0 | d=1.3 | d=1.5")
    for r in rows:
        print(f"{r['snr34']:4.0f} | " + " | ".join(f"{r[f'd{d}']['kbps']:5.2f} {r[f'd{d}']['mode']:16} {100*r[f'd{d}']['per']:4.1f}%" for d in (0.0, 1.0, 1.3, 1.5)))
    print("mean", mean)


if __name__ == "__main__":
    main(sys.argv[1:])

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Frequency error and drift of a receiver against the Lime CW (task 0016 part 1). Receive only: the CW comes from a separate
`sounder.tx --mode cw --transmit --conducted --path fsu` run started by the operator.

    python3 -m analysis.rtl_drift --minutes 30 [--device rtlsdr] [--tuner 28] [--cw-freq 144.935e6] [--offset 75e3]

The receiver stays open and tuned to cw_freq - 10 kHz + offset (the recorder convention: signal 75 kHz below the centre,
here the carrier 10 kHz above the sounder centre); every --interval s it records --seconds at 250 kS/s and takes the
carrier frequency from the FFT peak (Hann window, parabolic interpolation, resolution well below 1 Hz with 2 s).
Error in ppm of the receiver relative to the Lime = -(measured - expected) / f_cw (a fast receiver clock sees the
carrier low). The Lime itself is -1.14 ppm against the FSU (task 0009); add that to get the error against the FSU.
Output analysis/results/rtl_drift_<UTC>/ (drift.json, drift.csv, drift.png).
"""
import argparse
import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .rx_calibration import SoapyReceiver, setting_key

REPO = Path(__file__).resolve().parent.parent
LIME_PPM_VS_FSU = -1.14


def carrier_hz(x, fs):
    x = x - x.mean()
    w = np.hanning(len(x))
    n = 1 << int(np.ceil(np.log2(len(x))))
    p = np.abs(np.fft.fft(x * w, n)) ** 2
    k = int(np.argmax(p))
    a, b, c = np.log(p[k - 1] + 1e-30), np.log(p[k] + 1e-30), np.log(p[(k + 1) % n] + 1e-30)
    d = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
    f = np.fft.fftfreq(n, 1 / fs)[k] + d * fs / n
    snr = 10 * np.log10(p[k] / np.median(p))
    return float(f), float(snr)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--device", default="rtlsdr")
    p.add_argument("--tuner", type=float, default=28.0, help="TUNER gain (RTL-SDR), dB")
    p.add_argument("--cw-freq", type=float, default=144.935e6, help="Lime CW frequency (centre 144.925 MHz + 10 kHz)")
    p.add_argument("--offset", type=float, default=75e3)
    p.add_argument("--minutes", type=float, default=30.0)
    p.add_argument("--interval", type=float, default=60.0)
    p.add_argument("--seconds", type=float, default=2.0)
    p.add_argument("--out", type=Path)
    a = p.parse_args(argv)
    centre = a.cw_freq - 10e3 + a.offset
    expected = a.cw_freq - centre
    rx = SoapyReceiver(a.device, centre)
    rx.set_gains({"TUNER": a.tuner} if a.device == "rtlsdr" else {})
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = a.out or REPO / "analysis" / "results" / f"rtl_drift_{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    rows, t0 = [], time.time()
    try:
        n = int(a.minutes * 60 / a.interval) + 1
        for i in range(n):
            while time.time() < t0 + i * a.interval:
                time.sleep(0.2)
            x, clip = rx.record(a.seconds)
            f, snr = carrier_hz(x, rx.rate)
            ppm = -(f - expected) / a.cw_freq * 1e6
            rows.append({"t_s": time.time() - t0, "utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         "carrier_hz": f, "error_hz": f - expected, "ppm_vs_lime": ppm, "ppm_vs_fsu": ppm + LIME_PPM_VS_FSU,
                         "peak_snr_db": snr, "clip": clip})
            print(f"{rows[-1]['t_s']:7.0f} s: carrier {f:10.1f} Hz (error {f - expected:8.1f} Hz), {ppm:7.3f} ppm vs Lime, "
                  f"peak {snr:4.1f} dB, clip {clip:.1e}", flush=True)
    finally:
        info = rx.info()
        rx.close()
    ppm = np.array([r["ppm_vs_lime"] for r in rows])
    t = np.array([r["t_s"] for r in rows])
    rate = np.diff(np.array([r["error_hz"] for r in rows])) / np.diff(t) if len(rows) > 1 else np.array([])
    res = {"device": a.device, "setting": setting_key(info["gain_elements"]), "cw_freq_hz": a.cw_freq, "centre_hz": centre,
           "expected_offset_hz": expected, "lime_ppm_vs_fsu": LIME_PPM_VS_FSU, "start_utc": rows[0]["utc"] if rows else None,
           "ppm_first": float(ppm[0]) if len(ppm) else None, "ppm_last": float(ppm[-1]) if len(ppm) else None,
           "ppm_last10min_mean": float(ppm[t >= t[-1] - 600].mean()) if len(ppm) else None,
           "ppm_span": float(ppm.max() - ppm.min()) if len(ppm) else None,
           "max_drift_hz_per_s": float(np.abs(rate).max()) if len(rate) else None, "receiver": info, "rows": rows}
    (out / "drift.json").write_text(json.dumps(res, indent=1))
    with open(out / "drift.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.plot(t / 60, ppm, "o-", lw=1.5, ms=4)
    ax.set_xlabel("Time since start (min)")
    ax.set_ylabel("Receiver error against the Lime (ppm)")
    ax.set_title(f"{a.device} frequency error, {res['setting']}")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(out / "drift.png", dpi=130)
    print(f"first {res['ppm_first']:.3f} ppm, last {res['ppm_last']:.3f} ppm, span {res['ppm_span']:.3f} ppm, "
          f"max drift {res['max_drift_hz_per_s']} Hz/s; results in {out}")
    return res


if __name__ == "__main__":
    main()

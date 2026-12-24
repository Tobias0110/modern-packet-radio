# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Filter response with the Lime as stepped CW source and the FSU as receiver (task 0005 part 1).

    python3 -m bench.filter_sweep --label through                   reference: switch RF2 -> cable -> FSU
    python3 -m bench.filter_sweep --label Homemade1 --reference bench/results/filters/<through run>/sweep.csv

The Lime streams a CW tone at f_LO + OFFSET (stored DC correction, gain --gain, port BAND2 fixed so the output path
never changes) and its LO is retuned to every test frequency; the FSU measures the tone peak (span 20 kHz, RBW 1 kHz,
positive peak) and the median of the trace outside +-3 kHz of the tone as its floor at that point. Frequencies: 100 MHz
to 1.2 GHz in 5 MHz steps, 135-155 MHz in 0.5 MHz steps, 144.85-145.05 MHz in 5 kHz steps, and +-10 MHz around 3, 5
and 7 f_LO in 1 MHz steps. The filter response is the difference to the reference run (same cable, same settings;
no switch-loss correction is applied because it cancels). Passband amplitude flatness over the 34 kHz channel is
the available proxy for group-delay flatness (scalar measurement only).
Output in bench/results/filters/<label>_<UTC>/: sweep.csv, results.json, response.png (with --reference).
"""
import argparse
import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from sounder import common as C
from sounder.lime import LimeTx
from sounder.pulse import cw_blocks
from sounder.sigmf import software_versions, utc_now

from .fsu import FSU
from .rs_measure import Streaming
from .switch import Switch

FC = C.CENTER_FREQ
FS = C.SYMBOL_RATE * C.SPS
OFFSET = 50e3
RMS_DBFS = -12.0
HARMONICS = (3, 5, 7)
RESULTS = Path(__file__).resolve().parent / "results" / "filters"
# legal minimum for low-power tests (docs/regulation/etsi-en-301-783.md), test-phase target, final system
REQUIREMENT_DB = {"legal_low_power": {3: 8.3, 5: 3.9}, "target": 30.0, "final_system": 60.0}


def frequencies():
    f = np.r_[np.arange(100e6, 1200e6 + 1, 5e6), np.arange(135e6, 155e6 + 1, 0.5e6), np.arange(144.85e6, 145.05e6 + 1, 5e3)]
    for n in HARMONICS:
        f = np.r_[f, n * FC + np.arange(-10e6, 10e6 + 1, 1e6)]
    return np.unique(np.round(f))


def measure(radio, fsu, freqs, log=print):
    rows = []
    d, tx, ch = radio.dev, radio.TX, radio.ch
    for f in freqs:
        d.setFrequency(tx, ch, float(f))
        lo = d.getFrequency(tx, ch)
        fsu.send(f"FREQ:CENT {lo + OFFSET:.0f}")
        time.sleep(0.05)
        fsu.single()
        fr, y = fsu.trace()
        tone = np.abs(fr - (lo + OFFSET)) <= 1.5e3
        rows.append({"freq_hz": float(f), "lo_hz": lo, "tone_dbm": float(y[tone].max()),
                     "floor_dbm": float(np.median(y[np.abs(fr - (lo + OFFSET)) > 3e3])),
                     "overload": fsu.overload()["raw"]})
        if len(rows) % 25 == 0:
            log(f"{f / 1e6:9.3f} MHz: {rows[-1]['tone_dbm']:7.1f} dBm (floor {rows[-1]['floor_dbm']:.1f})")
    return rows


def response(rows, ref_rows):
    """Filter response (dB, negative = loss) on the frequencies both runs have, and the derived figures."""
    ref = {r["freq_hz"]: r for r in ref_rows}
    out = []
    for r in rows:
        if r["freq_hz"] in ref:
            q = ref[r["freq_hz"]]
            out.append({"freq_hz": r["freq_hz"], "s21_db": r["tone_dbm"] - q["tone_dbm"],
                        # deepest rejection this point could show: reference tone above this run's floor
                        "floor_limit_db": r["floor_dbm"] - q["tone_dbm"],
                        "at_floor": r["tone_dbm"] - r["floor_dbm"] < 6.0})
    f = np.array([o["freq_hz"] for o in out])
    s = np.array([o["s21_db"] for o in out])

    def at(freq):
        i = int(np.argmin(np.abs(f - freq)))
        return out[i]

    il = -at(FC)["s21_db"]
    band = (f >= 144.9e6) & (f <= 144.95e6)
    chan = (f >= FC - 17e3) & (f <= FC + 17e3)
    res = {"insertion_loss_db_at_fc": il, "ripple_db_144_9_to_144_95": float(s[band].max() - s[band].min()),
           "flatness_db_over_34k_channel": float(s[chan].max() - s[chan].min()), "rejection": {}}
    for n in HARMONICS:
        win = np.abs(f - n * FC) <= 10e6
        o = at(n * FC)
        rej = -o["s21_db"]
        res["rejection"][f"{n}f_lo"] = {
            "freq_hz": o["freq_hz"], "attenuation_db": rej, "rejection_vs_passband_db": rej - il,
            "min_attenuation_db_within_10mhz": float(-s[win].max()),
            "measurement_limit_db": -o["floor_limit_db"], "at_floor": o["at_floor"],
            "meets_legal_low_power": None if n not in REQUIREMENT_DB["legal_low_power"]
            else bool(rej >= REQUIREMENT_DB["legal_low_power"][n]),
            "meets_target_30db": bool(rej >= REQUIREMENT_DB["target"]),
            "meets_final_60db": bool(rej >= REQUIREMENT_DB["final_system"])}
    return out, res


def plot(resp, res, label, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from bench.plot_results import SERIES, style
    f = np.array([o["freq_hz"] for o in resp]) / 1e6
    s = np.array([o["s21_db"] for o in resp])
    lim = np.array([o["floor_limit_db"] for o in resp])
    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(12, 4.5), gridspec_kw={"width_ratios": [2, 1]})
    ax.plot(f, s, color=SERIES[0], lw=1.5, label=f"{label} response")
    ax.plot(f, lim, color="#9a9a9a", lw=1, ls=":", label="measurement limit (floor - reference)")
    for n in HARMONICS:
        ax.axvline(n * FC / 1e6, color="#bdbdbd", lw=0.8)
        ax.annotate(f"{n} f_LO", (n * FC / 1e6, 2), fontsize=8, ha="center", color="#6b6b6b")
    for v, txt in ((-30, "target 30 dB"), (-60, "final 60 dB")):
        ax.axhline(v, color=SERIES[1], lw=0.8, ls="--")
        ax.annotate(txt, (1150, v + 1.5), fontsize=8, ha="right", color="#6b6b6b")
    ax.legend(frameon=False, fontsize=8, loc="lower left")
    style(ax, f"{label}: transmission versus frequency", "Frequency (MHz)", "Relative to through cable (dB)")
    sel = (f >= 144.85) & (f <= 145.05)
    ax2.plot(f[sel], s[sel], color=SERIES[0], lw=1.5, marker="o", ms=3)
    ax2.axvspan((FC - 17e3) / 1e6, (FC + 17e3) / 1e6, color="#e4e3de", alpha=0.7)
    style(ax2, f"Passband, IL {res['insertion_loss_db_at_fc']:.2f} dB", "Frequency (MHz)", "dB")
    fig.tight_layout()
    fig.savefig(out / "response.png", dpi=130)
    plt.close(fig)


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m bench.filter_sweep", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--label", required=True, help="'through' for the reference, else the filter name")
    p.add_argument("--reference", type=Path, help="sweep.csv of the through run")
    p.add_argument("--gain", type=float, default=52.0, help="Lime TX gain (52: PAD maximum, no IAMP)")
    p.add_argument("--att", type=float, default=20.0, help="FSU RF attenuation, dB")
    p.add_argument("--ip", default="192.168.10.10")
    a = p.parse_args(argv)
    out = RESULTS / f"{a.label}_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    out.mkdir(parents=True)
    res = {"start": utc_now(), "label": a.label, "gain": a.gain, "offset_hz": OFFSET, "rms_dbfs": RMS_DBFS,
           "software": software_versions(), "reference": str(a.reference) if a.reference else None}
    fsu = FSU(a.ip)
    res["fsu"] = fsu.idn
    sw = Switch()
    rows = []
    try:
        res["path"] = sw.select("fsu", mute=lambda: None)  # no Lime configured yet in this process
        fsu.setup(FC + OFFSET, 20e3, 1e3, points=401, detector="POS", att=a.att, level_offset=0.0)
        radio = LimeTx()
        try:
            radio.configure(FS, FC, a.gain, antenna="BAND2")
            res["radio"] = radio.info()
            with Streaming(radio, cw_blocks(FS, OFFSET, RMS_DBFS)):
                rows = measure(radio, fsu, frequencies())
        finally:
            radio.close()
        res["fsu_settings"] = fsu.settings()
    finally:
        sw.close()
        fsu.continuous()
        fsu.close()
        res["stop"] = utc_now()
        if rows:
            with open(out / "sweep.csv", "w", newline="") as fh:
                w = csv.DictWriter(fh, list(rows[0]))
                w.writeheader()
                w.writerows(rows)
        if rows and a.reference:
            with open(a.reference) as fh:
                ref = [{k: float(v) for k, v in r.items()} for r in csv.DictReader(fh)]
            resp, res["response"] = response(rows, ref)
            with open(out / "response.csv", "w", newline="") as fh:
                w = csv.DictWriter(fh, list(resp[0]))
                w.writeheader()
                w.writerows(resp)
            plot(resp, res["response"], a.label, out)
            print(json.dumps(res["response"], indent=1))
        (out / "results.json").write_text(json.dumps(res, indent=1, default=str))
    print("results in", out)
    return out


if __name__ == "__main__":
    main()

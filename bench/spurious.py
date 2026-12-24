# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Conducted spurious emissions in the style of ETSI EN 301 783 clause 5.2.2.1 (task 0005 part 2).

    python3 -m bench.spurious --filter Homemade1 [--gain 64] [--modes transmit,standby,standby_none]

Lime (stored correction) -> bench switch RF2 -> filter -> FSU. Mean power (RMS detector, 3 averaged sweeps) from 150 kHz
to 4 GHz with the reference bandwidths of clause 4.12: 10 kHz up to 30 MHz, 100 kHz up to 1 GHz, 1 MHz above.
Modes: `transmit` = 64-QAM sounder waveform (highest rate, -12 dBFS) at --gain; `standby` = TX configured at --gain,
no stream (the LO keeps running); `standby_none` = TX muted (lowest gain, port NONE).
Each segment's reading is raised by the largest switch insertion loss inside it (bench/switch.py; outside the measured
145-725 MHz points the nearest value is used, so above 725 MHz the correction is a lower bound).
Spurs: local maxima more than 10 dB above the segment floor, outside the exclusion band (fc +- 42.5 kHz, 250 % of the
34 kHz necessary bandwidth, clause 4.13); a spur within 2 RBW of the band edge is flagged as carrier skirt seen through
the RBW filter. Limits: transmit -13 dBm above 30 MHz (Table 6; also shown below 30 MHz for reference), stand-by -57 dBm
up to 1 GHz and -47 dBm above (Table 7); the margin is limit minus level, and the conducted measurement uncertainty is
4 dB (Table 5). Targeted readings at n f_LO (n = 2..7; span 2 MHz, RBW 100 kHz) and at the DAC images fc +- k fs (k = 1, 2;
RBW 3 kHz, power integrated over +-20 kHz, because a 100 kHz RBW there shows the carrier's filter skirt).
Output in bench/results/spurious/<filter>_<UTC>/: results.json, spurs.csv, spurious_<mode>.png, decimated traces
(trace_<mode>.csv, maximum per 1 MHz bin up to 1 GHz and per 5 MHz above); full traces under traces/ (git-ignored).
"""
import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from sounder import common as C
from sounder.lime import LimeTx
from sounder.pulse import sounder_blocks
from sounder.sigmf import software_versions, utc_now

from .fsu import FSU, band_power_dbm
from .rs_measure import Streaming
from .switch import INSERTION_LOSS_DB, Switch

FC = C.CENTER_FREQ
FS = C.SYMBOL_RATE * C.SPS
EXCLUSION_HZ = 42.5e3
UNCERTAINTY_DB = 4.0
# (start, stop, RBW): clause 4.12 reference bandwidths; 30 MHz - 1 GHz in two parts for enough points per RBW
SEGMENTS = [(150e3, 30e6, 10e3), (30e6, 515e6, 100e3), (515e6, 1e9, 100e3), (1e9, 4e9, 1e6)]
POINTS = 9001
DWELL_S = 1e-3  # sweep time per trace point (RMS detector integration)
RESULTS = Path(__file__).resolve().parent / "results" / "spurious"


def limit_dbm(mode, f):
    if mode == "transmit":
        return -13.0
    return -57.0 if f <= 1e9 else -47.0


def segment_offset(lo, hi):
    """Largest measured switch loss within [lo, hi], else the nearest measured point."""
    pts = sorted(INSERTION_LOSS_DB["fsu"].items())
    inside = [l for f, l in pts if lo <= f <= hi]
    if inside:
        return max(inside)
    return min(pts, key=lambda p: min(abs(p[0] - lo), abs(p[0] - hi)))[1]


def find_spurs(f, y, rbw, mode, min_excess=10.0):
    floor = float(np.median(y))
    out = []
    peaks = np.flatnonzero((y[1:-1] >= y[:-2]) & (y[1:-1] > y[2:]) & (y[1:-1] > floor + min_excess)) + 1
    for i in peaks:
        if mode == "transmit" and abs(f[i] - FC) <= EXCLUSION_HZ:  # no exclusion band in stand-by: the LO counts
            continue
        lim = limit_dbm(mode, f[i])
        out.append({"mode": mode, "freq_hz": float(f[i]), "dbm": float(y[i]), "rbw_hz": rbw, "floor_dbm": floor,
                    "limit_dbm": lim, "margin_db": lim - float(y[i]),
                    "pass_with_uncertainty": bool(y[i] + UNCERTAINTY_DB <= lim),
                    "carrier_skirt": bool(mode == "transmit" and abs(f[i] - FC) <= EXCLUSION_HZ + 2 * rbw)})
    # keep the strongest peak per RBW-wide neighbourhood
    out.sort(key=lambda s: -s["dbm"])
    kept = []
    for s in out:
        if all(abs(s["freq_hz"] - k["freq_hz"]) > 2 * rbw for k in kept):
            kept.append(s)
    return sorted(kept, key=lambda s: s["freq_hz"]), floor


def sweep(fsu, mode, att, trace_dir):
    """All segments; returns the spur list, per-segment floors and the decimated trace."""
    spurs, segs, dec = [], [], []
    for lo, hi, rbw in SEGMENTS:
        # 1 ms per trace point: with the automatic sweep time (50 ms for 9001 points) each RMS point integrated only
        # about 5 us of the modulated signal and the peak readings scattered by 2-4 dB between runs (task 0009 part 1)
        fsu.setup((lo + hi) / 2, hi - lo, rbw, points=POINTS, detector="RMS", att=att, mode="AVER", count=3,
                  level_offset=segment_offset(lo, hi), sweep_time=POINTS * DWELL_S)
        fsu.send(f"FREQ:STAR {lo:.0f}")
        fsu.send(f"FREQ:STOP {hi:.0f}")
        fsu.single()
        f, y = fsu.trace()
        ovl = fsu.overload()["raw"]
        s, floor = find_spurs(f, y, rbw, mode)
        spurs += s
        segs.append({"start_hz": lo, "stop_hz": hi, "rbw_hz": rbw, "floor_dbm": floor, "max_dbm": float(y.max()),
                     "level_offset_db": segment_offset(lo, hi), "overload": ovl,
                     "fsu": fsu.settings() | {"preamp": fsu.query("INP:GAIN:STAT?")}})
        with open(trace_dir / f"{mode}_{lo / 1e6:g}_{hi / 1e6:g}MHz.csv", "w", newline="") as fh:
            csv.writer(fh).writerows([("freq_hz", "dbm"), *zip(f, y)])
        step = 1e6 if hi <= 1e9 else 5e6
        b = np.floor((f - lo) / step).astype(int)
        for k in np.unique(b):
            m = b == k
            dec.append((float(lo + k * step), float(y[m].max())))
        print(f"{mode:13s} {lo / 1e6:8.2f}-{hi / 1e6:7.1f} MHz RBW {rbw / 1e3:g} kHz: floor {floor:.1f} dBm, "
              f"max {y.max():.1f} dBm, {len(s)} spurs, overload {ovl}", flush=True)
    return spurs, segs, dec


def targeted(fsu, mode, att):
    """Strongest line within +-50 kHz of each expected product (span 2 MHz, RBW 100 kHz, RMS)."""
    marks = {f"{n}f_lo": n * FC for n in range(2, 8)}
    marks |= {f"fc{s}{k}fs": FC + (1 if s == "+" else -1) * k * FS for k in (1, 2) for s in "+-"}
    out = {}
    for name, fm in marks.items():
        if name.startswith("fc"):
            # DAC images 226 / 453 kHz from the carrier: with a 100 kHz RBW the carrier's filter skirt would dominate, so
            # the image's power is integrated over +-20 kHz from a 3 kHz RBW trace (same quantity, mean power)
            fsu.setup(fm, 150e3, 3e3, points=1001, detector="RMS", att=att, mode="AVER", count=5,
                      level_offset=segment_offset(fm, fm))
            fsu.single()
            f, y = fsu.trace()
            lvl = band_power_dbm(f, y, 3e3, fm - 20e3, fm + 20e3, 1.065)
            flo = band_power_dbm(f, y, 3e3, fm + 35e3, fm + 75e3, 1.065)  # same width, away from the carrier side
        else:
            fsu.setup(fm, 2e6, 100e3, points=401, detector="RMS", att=att, mode="AVER", count=3,
                      level_offset=segment_offset(fm, fm), sweep_time=401 * DWELL_S)
            fsu.single()
            f, y = fsu.trace()
            lvl = float(y[np.abs(f - fm) <= 50e3].max())
            flo = float(np.median(y[np.abs(f - fm) > 300e3]))
        out[name] = {"freq_hz": fm, "dbm": lvl, "floor_dbm": flo, "limit_dbm": limit_dbm(mode, fm),
                     "margin_db": limit_dbm(mode, fm) - lvl}
    return out


def reprocess(out):
    """Spur lists and margins again from the full traces of an earlier run (after a change of the rules)."""
    res = json.loads((out / "results.json").read_text())
    spurs = []
    for mode, m in res["modes"].items():
        s = []
        for seg in m["segments"]:
            lo, hi = seg["start_hz"], seg["stop_hz"]
            with open(out / "traces" / f"{mode}_{lo / 1e6:g}_{hi / 1e6:g}MHz.csv") as fh:
                f, y = np.array([(float(a), float(b)) for a, b in list(csv.reader(fh))[1:]]).T
            s += find_spurs(f, y, seg["rbw_hz"], mode)[0]
        m["spurs"] = s
        m["worst_margin_db"] = min([x["margin_db"] for x in s if not x["carrier_skirt"]]
                                   + [t["margin_db"] for t in m["targeted"].values()])
        spurs += s
        with open(out / f"trace_{mode}.csv") as fh:
            dec = [(float(a), float(b)) for a, b in list(csv.reader(fh))[1:]]
        plot(mode, dec, spurs, out, f"{res['filter']}, {mode}, TX gain {res['gain']:g}")
    res["reprocessed"] = utc_now()
    (out / "results.json").write_text(json.dumps(res, indent=1, default=str))
    with open(out / "spurs.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(spurs[0]))
        w.writeheader()
        w.writerows(spurs)
    return res


def levels(fsu, att):
    """Channel power (RBW 1 kHz, RMS, 10 averages, integrated over +-25 kHz) of the carrier and of the signal copies at
    3 and 5 f_LO: the quantities that must scale dB for dB with the output level (task 0009 part 1)."""
    out = {}
    for name, fm in (("carrier", FC), ("3f_lo", 3 * FC), ("5f_lo", 5 * FC)):
        fsu.setup(fm, 120e3, 1e3, points=1201, detector="RMS", att=att, mode="AVER", count=10,
                  level_offset=segment_offset(fm, fm))
        fsu.single()
        f, y = fsu.trace()
        out[name] = {"freq_hz": fm, "dbm": band_power_dbm(f, y, 1e3, fm - 25e3, fm + 25e3, 1.065),
                     "floor_dbm_50k": band_power_dbm(f, y, 1e3, fm + 35e3, fm + 60e3, 1.065) + 10 * np.log10(50 / 25),
                     "overload": fsu.overload()["raw"]}
    out["5f_lo_dbc"] = out["5f_lo"]["dbm"] - out["carrier"]["dbm"]
    out["3f_lo_dbc"] = out["3f_lo"]["dbm"] - out["carrier"]["dbm"]
    return out


def plot(mode, dec, spurs, out, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from bench.plot_results import SERIES, style
    f = np.array([d[0] for d in dec]) / 1e6
    y = np.array([d[1] for d in dec])
    fig, ax = plt.subplots(figsize=(10, 4.5))
    ax.semilogx(f, y, color=SERIES[0], lw=1, label="mean power (max per bin)")
    fl = np.array([limit_dbm(mode, v * 1e6) for v in f])
    ax.semilogx(f, fl, color=SERIES[1], lw=1.5, ls="--", label="limit (EN 301 783)")
    s = [p for p in spurs if p["mode"] == mode and not p["carrier_skirt"]]
    if s:
        ax.semilogx([p["freq_hz"] / 1e6 for p in s], [p["dbm"] for p in s], ls="none", marker="o", ms=5,
                    color=SERIES[2], label="spurs (> floor + 10 dB)")
    ax.legend(frameon=False, fontsize=8)
    style(ax, title, "Frequency (MHz)", "Power (dBm, RBW per clause 4.12)")
    fig.tight_layout()
    fig.savefig(out / f"spurious_{mode}.png", dpi=130)
    plt.close(fig)


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m bench.spurious", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--filter", help="filter name in the path (or 'none')")
    p.add_argument("--reprocess", type=Path, help="recompute spurs and margins of an earlier result folder")
    p.add_argument("--gain", type=float, default=64.0, help="TX gain (64 = maximum, +6 dBm, worst case)")
    p.add_argument("--modes", default="transmit,standby,standby_none")
    p.add_argument("--att", type=float, default=20.0, help="FSU RF attenuation, dB")
    p.add_argument("--ip", default="192.168.10.10")
    a = p.parse_args(argv)
    if a.reprocess:
        return reprocess(a.reprocess)
    if not a.filter:
        p.error("--filter is required")
    out = RESULTS / f"{a.filter}_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    (out / "traces").mkdir(parents=True)
    res = {"start": utc_now(), "filter": a.filter, "gain": a.gain, "software": software_versions(),
           "exclusion_hz": EXCLUSION_HZ, "uncertainty_db": UNCERTAINTY_DB, "segments": SEGMENTS, "modes": {}}
    fsu = FSU(a.ip)
    res["fsu"] = fsu.idn
    sw = Switch()
    spurs = []
    try:
        res["path"] = sw.select("fsu", mute=lambda: None)  # no Lime configured yet in this process
        radio = LimeTx()
        try:
            radio.configure(FS, FC, a.gain)
            res["radio"] = radio.info()
            for mode in a.modes.split(","):
                if mode == "transmit":
                    cfg = C.FrameConfig(modulation="64qam")
                    with Streaming(radio, sounder_blocks(cfg, -12.0)):
                        s, segs, dec = sweep(fsu, mode, a.att, out / "traces")
                        tg = targeted(fsu, mode, a.att)
                        lv = levels(fsu, a.att)
                        res["levels"] = lv
                        res["radio_after"] = {k: v for k, v in radio.info().items() if k in
                                              ("gain", "gain_elements", "dc_offset", "iq_balance", "calibration")}
                        print("  levels: carrier %.2f dBm, 3f_lo %.1f dBc, 5f_lo %.1f dBc" % (
                            lv["carrier"]["dbm"], lv["3f_lo_dbc"], lv["5f_lo_dbc"]), flush=True)
                elif mode in ("standby", "standby_none"):
                    if mode == "standby_none":
                        radio.mute()
                    s, segs, dec = sweep(fsu, mode, a.att, out / "traces")
                    tg = targeted(fsu, mode, a.att)
                else:
                    raise SystemExit(f"unknown mode {mode}")
                spurs += s
                res["modes"][mode] = {"segments": segs, "targeted": tg, "spurs": s,
                                      "worst_margin_db": min([x["margin_db"] for x in s if not x["carrier_skirt"]]
                                                             + [t["margin_db"] for t in tg.values()]),
                                      "antenna": radio.dev.getAntenna(radio.TX, radio.ch),
                                      "gain": radio.dev.getGain(radio.TX, radio.ch)}
                with open(out / f"trace_{mode}.csv", "w", newline="") as fh:
                    csv.writer(fh).writerows([("bin_start_hz", "max_dbm"), *dec])
                plot(mode, dec, spurs, out, f"{a.filter}, {mode}, TX gain {a.gain:g}")
                for name, t in tg.items():
                    print(f"  {name:8s} {t['freq_hz'] / 1e6:9.3f} MHz: {t['dbm']:6.1f} dBm (floor {t['floor_dbm']:.1f}), "
                          f"margin {t['margin_db']:.1f} dB", flush=True)
        finally:
            radio.close()
        res["fsu_settings_last"] = fsu.settings()
    finally:
        sw.close()
        fsu.continuous()
        fsu.close()
        res["stop"] = utc_now()
        if spurs:
            with open(out / "spurs.csv", "w", newline="") as fh:
                w = csv.DictWriter(fh, list(spurs[0]))
                w.writeheader()
                w.writerows(spurs)
        (out / "results.json").write_text(json.dumps(res, indent=1, default=str))
    print("results in", out)
    return out


if __name__ == "__main__":
    main()

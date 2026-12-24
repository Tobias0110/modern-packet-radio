# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Test channel choice from a listen-only run (task 0009 part 5).

    python3 -m analysis.channel_choice analysis/results/listen_20261015T190715Z

Slides a 40 kHz window (34 kHz occupied signal band in its centre) in 1 kHz steps over the 2 m data segment, keeping the window fully inside
the segment, and for every centre reports occupancy, power over the floor and the distance to activity.

Frequency axis: the RTL-SDR read about -29 ppm low, so true = displayed + SHIFT_HZ (4.2 kHz near 145 MHz, uncertainty about +-1 kHz;
`--shift-hz` changes it, 0 switches the correction off). All frequencies in the outputs are corrected (true) frequencies.

Rules (documented in summary.json as well):
- Impulse seconds: seconds in which at least IMPULSE_FRAC of all 1 kHz bins of the usable span exceed the threshold by the peak rule at the
  same time (broadband impulses, not users). Reported raw (all seconds) and excluding them; ranking uses the impulse-excluded figures.
- Occupancy: fraction of seconds with channel power > threshold over the local floor (power rule) or any 1 kHz bin of the 32 ms
  max-hold > threshold over the floor (peak rule); threshold 10 dB (`analysis.listen.channel_stats`).
- Active bin: a 1 kHz bin that exceeds the threshold over the local floor in more than ACTIVE_FRAC (1 %) of the non-impulse seconds, by the
  power rule (per-second mean PSD) or the peak rule (max-hold). Persistent lines and bursty sources both qualify. The activity list groups
  adjacent active bins (gap <= 2 bins).
- Guard: edge-to-edge = distance from the window edge to the nearest active bin (bin edge; 0 if an active bin is inside the window);
  centre distance = from the window centre to the nearest active bin centre. The same is given for the 34 kHz signal band (edge guard + 3 kHz).
- Free: both occupancies (40 kHz window, impulse-excluded) <= 1 %. Ranking: free windows with edge guard >= MIN_GUARD first, then by
  edge guard (largest first), ties by lower floor. The top list keeps only candidates at least TOP_SEP apart.
"""
import argparse
import csv
import json
from pathlib import Path

import numpy as np

from analysis import listen

SEGMENT = (144.491e6, 144.975e6)   # 2 m data segment, true Hz
WINDOW = 40e3
SIGNAL = 34e3
SHIFT_HZ = 4200.0
THR_DB = 10.0
ACTIVE_FRAC = 0.01
IMPULSE_FRAC = 0.20
MIN_GUARD = 40e3
TOP_N = 5
TOP_SEP = 10e3
SPECIFIC = [144.925e6, 144.880e6] + [f * 1e6 for f in (144.860, 144.865, 144.870, 144.875, 144.885, 144.890, 144.895, 144.900)]


def impulse_seconds(freqs, max_db, floor, thr=THR_DB, frac=IMPULSE_FRAC, edge=listen.EDGE_HZ - 20e3):
    """Boolean per second: at least `frac` of the usable bins fire (peak rule) in the same second."""
    use = np.abs(freqs - freqs[len(freqs) // 2]) <= edge
    fired = (max_db[:, use] - floor[use] > thr).mean(1)
    return fired >= frac, fired


def active_bins(psd_db, max_db, floor, keep, thr=THR_DB, frac=ACTIVE_FRAC):
    """Per-bin occupancy (max of both rules) over the kept seconds, and the mask of active bins."""
    fr_p = (psd_db[keep] - floor > thr).mean(0)
    fr_m = (max_db[keep] - floor > thr).mean(0)
    fr = np.maximum(fr_p, fr_m)
    return fr, fr > frac


def activity_list(freqs, fr, act, gap=2):
    """Groups of adjacent active bins: centre frequency, extent, bandwidth and peak occupancy."""
    idx = np.flatnonzero(act)
    groups, cur = [], []
    for i in idx:
        if cur and i - cur[-1] > gap:
            groups.append(cur)
            cur = []
        cur.append(i)
    if cur:
        groups.append(cur)
    df = freqs[1] - freqs[0]
    out = []
    for g in groups:
        w = fr[g]
        out.append({"freq_hz": float(np.sum(freqs[g] * w) / np.sum(w)), "lo_hz": float(freqs[g[0]] - df / 2),
                    "hi_hz": float(freqs[g[-1]] + df / 2), "bw_khz": float(len(g) * df / 1e3),
                    "max_occupancy": float(fr[g].max()), "persistent": bool(fr[g].max() >= 0.5)})
    return out


def guard(freqs, act, lo, hi, centre):
    """(edge-to-edge guard, centre distance) in Hz to the nearest active bin; inf if none."""
    if not act.any():
        return float("inf"), float("inf")
    df = freqs[1] - freqs[0]
    fa = freqs[act]
    d_edge = np.where(fa < lo, lo - (fa + df / 2), np.where(fa > hi, (fa - df / 2) - hi, 0.0))
    return float(max(d_edge.min(), 0.0)), float(np.abs(fa - centre).min())


def evaluate(freqs, psd_db, max_db, shift_hz=SHIFT_HZ, thr=THR_DB, segment=SEGMENT, centres=None):
    """All candidate windows plus the run-level facts. `freqs` are the displayed frequencies."""
    ft = freqs + shift_hz
    floor = listen.local_floor(psd_db)
    imp, fired = impulse_seconds(ft, max_db, floor, thr)
    keep = ~imp
    fr, act = active_bins(psd_db, max_db, floor, keep, thr)
    if centres is None:
        c0 = np.ceil((segment[0] + WINDOW / 2) / 1e3) * 1e3
        c1 = np.floor((segment[1] - WINDOW / 2) / 1e3) * 1e3
        centres = np.arange(c0, c1 + 1, 1e3)
    rows = []
    for c in centres:
        row = {"centre_hz": float(c)}
        wlo, whi = c - WINDOW / 2, c + WINDOW / 2
        if wlo < ft[0] or whi > ft[-1]:
            continue
        raw = listen.channel_stats(ft, psd_db, max_db, floor, wlo, whi, thr)
        cln = listen.channel_stats(ft, psd_db[keep], max_db[keep], floor, wlo, whi, thr)
        sig = listen.channel_stats(ft, psd_db[keep], max_db[keep], floor, c - SIGNAL / 2, c + SIGNAL / 2, thr)
        ge, gc = guard(ft, act, wlo, whi, c)
        row.update({
            "occ_power_raw": raw["occupancy_power"], "occ_peak_raw": raw["occupancy_peak"],
            "occ_power": cln["occupancy_power"], "occ_peak": cln["occupancy_peak"],
            "sig_occ_power": sig["occupancy_power"], "sig_occ_peak": sig["occupancy_peak"],
            "mean_over_floor_db": cln["mean_power_over_floor_db"], "max_over_floor_db": cln["max_power_over_floor_db"],
            "max_peak_over_floor_db": cln["max_peak_over_floor_db"], "floor_dbfs": cln["floor_dbfs"],
            "guard_edge_hz": ge, "guard_centre_hz": gc, "guard_signal_edge_hz": ge + (WINDOW - SIGNAL) / 2,
            "free": bool(cln["occupancy_power"] <= listen.FREE_MAX_FRAC and cln["occupancy_peak"] <= listen.FREE_MAX_FRAC)})
        rows.append(row)
    return rows, {"freqs_true": ft, "floor": floor, "occupancy": fr, "active": act, "impulse": imp, "fired": fired,
                  "activity": activity_list(ft, fr, act)}


def rank(rows, min_guard=MIN_GUARD, top_n=TOP_N, sep=TOP_SEP):
    """Annotate rows with 'qualified' and return (sorted rows, top candidates at least `sep` apart)."""
    for r in rows:
        r["qualified"] = bool(r["free"] and r["guard_edge_hz"] >= min_guard)
    order = sorted(rows, key=lambda r: (not r["qualified"], not r["free"], -min(r["guard_edge_hz"], 1e9), r["floor_dbfs"]))
    top = []
    for r in order:
        if all(abs(r["centre_hz"] - t["centre_hz"]) >= sep for t in top):
            top.append(r)
        if len(top) == top_n:
            break
    return order, top


def write_csv(path, rows):
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        for r in rows:
            w.writerow({k: (f"{v:.6g}" if isinstance(v, float) else v) for k, v in r.items()})


def plot(path, rows, info, top, specific):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from bench.plot_results import GRID, INK, MUTED, SERIES, style

    c = np.array([r["centre_hz"] for r in rows]) / 1e6
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(10, 6.5), sharex=True)
    a1.plot(c, [100 * r["occ_power"] for r in rows], color=SERIES[0], lw=1.8, label="power rule")
    a1.plot(c, [100 * r["occ_peak"] for r in rows], color=SERIES[1], lw=1.8, label="peak rule")
    a1.plot(c, [100 * r["occ_peak_raw"] for r in rows], color=SERIES[1], lw=1, ls="--", label="peak rule incl. impulses")
    a1.axhline(100 * listen.FREE_MAX_FRAC, color=MUTED, lw=1, ls=":")
    a1.set_yscale("symlog", linthresh=1)
    a1.set_ylim(0, 110)
    a1.legend(frameon=False, labelcolor=INK, fontsize=8, loc="upper right")
    style(a1, "Occupancy of the 40 kHz window (impulse seconds excluded unless noted)", "", "Occupancy (%)")
    a2.plot(c, [r["guard_edge_hz"] / 1e3 for r in rows], color=SERIES[2], lw=1.8, label="edge-to-edge guard")
    a2.plot(c, [r["guard_centre_hz"] / 1e3 for r in rows], color=SERIES[3], lw=1.2, label="centre distance")
    a2.axhline(MIN_GUARD / 1e3, color=MUTED, lw=1, ls=":")
    a2.legend(frameon=False, labelcolor=INK, fontsize=8, loc="upper right")
    style(a2, "Distance to the nearest active frequency", "Centre frequency, corrected (MHz)", "Guard (kHz)")
    for a in (a1, a2):
        for g in info["activity"]:
            a.axvspan(g["lo_hz"] / 1e6, g["hi_hz"] / 1e6, color=GRID, alpha=0.9, zorder=0)
        for t in top:
            a.axvline(t["centre_hz"] / 1e6, color=SERIES[2], lw=0.8, alpha=0.6)
        for s in specific[:2]:
            a.axvline(s["centre_hz"] / 1e6, color=INK, lw=0.8, ls="--")
    for s in specific[:2]:
        a2.text(s["centre_hz"] / 1e6, a2.get_ylim()[1] * 0.92, f" {s['centre_hz'] / 1e6:.3f}", color=INK, fontsize=8, va="top")
    for i, t in enumerate(top):
        a2.plot([t["centre_hz"] / 1e6], [t["guard_edge_hz"] / 1e3], "o", color=SERIES[2], ms=6)
        a2.text(t["centre_hz"] / 1e6, t["guard_edge_hz"] / 1e3 + 1.5, str(i + 1), color=INK, fontsize=8, ha="center")
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def run(folder, out=None, shift_hz=SHIFT_HZ, thr=THR_DB, min_guard=MIN_GUARD):
    folder = Path(folder)
    d = np.load(folder / "psd_timeseries.npz")
    freqs, psd, mx = d["freqs_hz"], d["psd_db"].astype(np.float32), d["max_db"].astype(np.float32)
    rows, info = evaluate(freqs, psd, mx, shift_hz, thr)
    order, top = rank(rows, min_guard)
    by = {round(r["centre_hz"]): r for r in rows}
    specific = [by[round(f)] for f in SPECIFIC if round(f) in by]
    out = Path(out) if out else folder.parent / f"channel_choice_{folder.name}"
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "candidates.csv", rows)
    n_imp = int(info["impulse"].sum())
    summary = {
        "data": str(folder), "seconds": int(psd.shape[0]), "threshold_db": thr,
        "frequency_correction": {"shift_hz": shift_hz, "note": "true = displayed + shift (RTL-SDR about -29 ppm); uncertainty about +-1 kHz"},
        "window_khz": WINDOW / 1e3, "signal_band_khz": SIGNAL / 1e3, "segment_hz": list(SEGMENT),
        "centres_hz": [rows[0]["centre_hz"], rows[-1]["centre_hz"]], "n_candidates": len(rows),
        "n_free": sum(r["free"] for r in rows), "n_qualified": sum(r["qualified"] for r in rows),
        "rules": {"free": f"occupancy <= {listen.FREE_MAX_FRAC:.0%} for power and peak rule (impulse seconds excluded)",
                  "qualified": f"free and edge guard >= {min_guard / 1e3:.0f} kHz",
                  "active_bin": f"> {ACTIVE_FRAC:.0%} of non-impulse seconds above threshold (power or peak rule)",
                  "impulse_second": f">= {IMPULSE_FRAC:.0%} of the usable 1 kHz bins above threshold (peak rule) in the same second",
                  "ranking": "qualified first, then largest edge guard, ties lower floor; top list keeps picks >= "
                             f"{TOP_SEP / 1e3:.0f} kHz apart"},
        "impulse_seconds": {"count": n_imp, "fraction": n_imp / psd.shape[0],
                            "indices": [int(i) for i in np.flatnonzero(info["impulse"])],
                            "fired_fraction": [round(float(info["fired"][i]), 3) for i in np.flatnonzero(info["impulse"])]},
        "activity": info["activity"], "top": top, "specific": specific}
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    plot(out / "channel_choice.png", rows, info, top, specific)
    return summary, out


def fmt(r):
    return (f"{r['centre_hz'] / 1e6:.3f} MHz  occ power {100 * r['occ_power']:.2f} % peak {100 * r['occ_peak']:.2f} % "
            f"(raw peak {100 * r['occ_peak_raw']:.2f} %)  mean {r['mean_over_floor_db']:.1f} dB max {r['max_over_floor_db']:.1f} dB  "
            f"guard {r['guard_edge_hz'] / 1e3:.1f} kHz (centre {r['guard_centre_hz'] / 1e3:.1f})  free={r['free']}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("folder")
    ap.add_argument("--out")
    ap.add_argument("--shift-hz", type=float, default=SHIFT_HZ, help="true = displayed + shift (default 4200; 0 = no correction)")
    ap.add_argument("--threshold", type=float, default=THR_DB)
    ap.add_argument("--min-guard-khz", type=float, default=MIN_GUARD / 1e3)
    a = ap.parse_args(argv)
    s, out = run(a.folder, a.out, a.shift_hz, a.threshold, a.min_guard_khz * 1e3)
    print(f"{s['n_candidates']} candidates, {s['n_free']} free, {s['n_qualified']} qualified; "
          f"{s['impulse_seconds']['count']} impulse seconds; frequency shift {a.shift_hz:.0f} Hz")
    print("activity:")
    for g in s["activity"]:
        print(f"  {g['freq_hz'] / 1e6:.3f} MHz  {g['lo_hz'] / 1e6:.3f}-{g['hi_hz'] / 1e6:.3f}  occ {100 * g['max_occupancy']:.1f} %")
    print("top:")
    for i, r in enumerate(s["top"], 1):
        print(f" {i}. {fmt(r)}")
    print("specific:")
    for r in s["specific"]:
        print("  " + fmt(r))
    print(f"written to {out}")


if __name__ == "__main__":
    main()

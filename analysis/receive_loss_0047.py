# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0047 item 4: check of the receive-loss argument (analysis only, nothing transmits).

For every run at the sites visited on more than one day (Site A, Site B, in front of home) this computes from the raw
recordings: noise (quiet 2 ms blocks, the rule of field_check.noise_power) in dBFS / dBm and its excess over the receiver floor of the
tuner setting (rx_calibration_rtlsdr.json, TUNER=49.6: -116.48 dBm = -53.16 dBFS in 34 kHz), the per-burst power of the header-OK bursts
of bursts.csv (mean power in +-17 kHz over the burst, as field_check; bursts with clip_frac > 0 are left out), and the stability of the
burst power (standard deviation, steps > 3 dB between consecutive 10 s medians). Writes runs.csv and runs.json under
analysis/results/receive_loss_0047/. The loss bound is computed in report generation by hand (see report.md); `max_loss` below gives it.

Usage: python3 -m analysis.receive_loss_0047 [--jobs N]
"""
import argparse
import csv
import json
import types
from pathlib import Path

import numpy as np

from modem import fec
from modem.parallel import add_jobs_argument, default_jobs, pmap
from sounder import frame_v1 as F

from . import field_check as FC
from . import overload as OV
from . import rx_v1, sync
from scipy import signal

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "analysis" / "results" / "receive_loss_0047"
FLOOR_DBFS = -53.16289973404835      # rx_calibration_rtlsdr.json TUNER=49.6 noise_dbfs_34k
FLOOR_DBM = -116.47711062313314
CHUNK_S = 20.0
BIN_S = 10.0

# (recording, site, day, engine) - engine state from the site card notes; "?" = not noted
RUNS = [
    ("20261025T133127Z", "front of home", "10-25", "?"),
    ("20261101T125642Z", "front of home", "11-01", "off"),
    ("20261101T130703Z", "front of home", "11-01", "on"),
    ("20261025T134800Z", "Site A", "10-25", "?"),
    ("20261026T085433Z", "Site A", "10-26", "idle"),
    ("20261026T085842Z", "Site A", "10-26", "idle"),
    ("20261026T090352Z", "Site A", "10-26", "idle"),
    ("20261026T090921Z", "Site A", "10-26", "2300 rpm"),
    ("20261026T091702Z", "Site A", "10-26", "off"),
    ("20261026T092111Z", "Site A", "10-26", "off"),
    ("20261026T092516Z", "Site A", "10-26", "off"),
    ("20261101T132657Z", "Site A", "11-01", "on"),
    ("20261101T133839Z", "Site A", "11-01", "off"),
    ("20261101T134449Z", "Site A", "11-01", "off"),
    ("20261101T135037Z", "Site A", "11-01", "off"),
    ("20261101T135535Z", "Site A", "11-01", "off"),
    ("20261101T135851Z", "Site A", "11-01", "off"),
    ("20261101T140236Z", "Site A", "11-01", "off"),
    ("20261025T144135Z", "Site B", "10-25", "?"),
    ("20261025T145252Z", "Site B", "10-25", "? (slow movement)"),
    ("20261101T145345Z", "Site B", "11-01", "off"),
    ("20261101T145906Z", "Site B", "11-01", "off"),
    ("20261101T150330Z", "Site B", "11-01", "off"),
    ("20261101T150740Z", "Site B", "11-01", "off"),
]


def burst_s(mode_name, rate):
    mid = next(m["id"] for m in fec.MODES if m["name"] == mode_name)
    ri = F.RATE_LABELS.index(rate)
    return rx_v1.burst_samples(types.SimpleNamespace(has_payload=True, length=0, mode=mid, rate=ri)), mid, ri


def burst_len(row):
    mid = next(m["id"] for m in fec.MODES if m["name"] == row["mode_name"])
    ri = F.RATE_LABELS.index(row["rate"])
    return rx_v1.burst_samples(types.SimpleNamespace(has_payload=True, length=int(row["length"]), mode=mid, rate=ri))


def one_run(task):
    stem, site, day, engine = task
    rec = REPO / "recordings" / f"rec_rtlsdr_{stem}.cf32"
    rdir = REPO / "analysis" / "results" / f"field_rec_rtlsdr_{stem}"
    g = FC.meta_global(rec)["global"]
    offset = g.get("sounder:signal_offset_hz", g.get("sounder:nominal_offset_hz", -75000.0))
    info = FC.file_info(rec, g, offset)
    rows = [r for r in csv.DictReader(open(rdir / "bursts.csv")) if r["hdr_ok"] == "True" and r["mode_name"]]
    starts = np.array([int(float(r["start"])) for r in rows])
    lens = np.array([burst_len(r) for r in rows])
    clip = np.array([float(r.get("clip_frac") or 0) for r in rows])
    nout = int(np.ceil(info["n"] * info["p"] / info["q"]))
    w = int(CHUNK_S * FC.F.FS)
    blocks, pw_burst = [], np.full(len(rows), np.nan)
    hlp = signal.firwin(257, FC.BAND_HZ, fs=FC.F.FS)
    for k in range(0, nout, w):
        sel = np.where((starts >= k) & (starts < k + w))[0]
        lo, hi, base0 = FC.window_bounds(info, k, w)
        x = FC.read_window(info, lo, hi)
        y, _ = sync.to_baseband(x, info["fs"], info["offset"], FC.F.PAYLOAD_RATES[0], 8)
        pw = np.abs(signal.oaconvolve(y, hlp, mode="same")) ** 2
        cum = np.r_[0, np.cumsum(pw, dtype=np.float64)]
        own = pw[max(k - base0, 0):max(k + w - base0, 0)]
        n = int(FC.BLOCK_S * FC.F.FS)
        blocks.append(own[:len(own) // n * n].reshape(-1, n).mean(axis=1))
        for i in sel:
            a = starts[i] - base0
            e = min(a + lens[i], len(cum) - 1)
            if a >= 0 and e > a:
                pw_burst[i] = (cum[e] - cum[a]) / (e - a)
    parts = [(j, None, b) for j, b in enumerate(blocks)]
    noise = FC.noise_power(parts) if False else None
    allb = np.concatenate(blocks)
    p1 = np.percentile(allb, 1)
    quiet = allb[allb <= p1 * 10 ** (FC.NOISE_CLUSTER_DB / 10)]
    pn = float(np.percentile(allb, FC.NOISE_PCT)) if len(quiet) >= FC.NOISE_PCT / 100 * len(allb) else float(np.median(quiet))
    db = lambda v: 10 * np.log10(np.maximum(v, 1e-30))
    ok = np.isfinite(pw_burst) & (clip <= 0)
    pdb = db(pw_burst[ok])
    t = starts[ok] / FC.F.FS
    modes = np.array([r["mode_name"] + " " + r["rate"] for r, o in zip(rows, ok) if o])
    # mode-normalised power (the ladder modes differ a little in peak/mean and TX shaping)
    resid = pdb.copy()
    for m in set(modes):
        resid[modes == m] -= np.median(pdb[modes == m])
    nb = int(t.max() // BIN_S) + 1
    def steps(v):
        med = np.array([np.median(v[(t >= i * BIN_S) & (t < (i + 1) * BIN_S)]) for i in range(nb)
                        if np.any((t >= i * BIN_S) & (t < (i + 1) * BIN_S))])
        d = np.abs(np.diff(med))
        return med, int(np.sum(d > 3.0)), float(d.max()) if len(d) else 0.0
    med_raw, st_raw, dmax_raw = steps(pdb)
    med_res, st_res, dmax_res = steps(resid)
    cal = g["sounder:calibration"]["dbm_per_dbfs"]
    mean_lin = db(np.mean(pw_burst[ok]))
    noise_db = float(db(pn))
    return {"recording": stem, "site": site, "day": day, "engine": engine, "utc_hhmm": f"{stem[9:11]}:{stem[11:13]}",
            "tuner": g["sounder:gain_db"], "dbm_per_dbfs": cal, "bursts_used": int(ok.sum()), "bursts_clipped_skipped": int((clip > 0).sum()),
            "burst_db_mean_lin": float(mean_lin), "burst_db_median": float(np.median(pdb)), "burst_db_p5": float(np.percentile(pdb, 5)),
            "burst_db_p95": float(np.percentile(pdb, 95)), "burst_dbm_mean_lin": float(mean_lin + cal), "burst_db_std_raw": float(np.std(pdb)),
            "burst_db_std_mode_normalised": float(np.std(resid)), "noise_dbfs": noise_db, "noise_dbm": noise_db + cal,
            "noise_excess_db": noise_db - FLOOR_DBFS, "snr_db": float(mean_lin - noise_db),
            "bins_10s": len(med_raw), "steps_gt3db_raw": st_raw, "max_step_raw_db": dmax_raw,
            "steps_gt3db_mode_normalised": st_res, "max_step_mode_normalised_db": dmax_res,
            "p2p_10s_median_db": float(np.ptp(med_raw)) if len(med_raw) else 0.0,
            "median_per_10s_db": [round(float(v), 2) for v in med_raw]}


def max_loss(e_weak_db, e_good_db):
    """Largest receive loss (dB) of the weak day relative to the good day if the external noise x (re the floor) is the same:
    excess = 10 log10(1 + x / l) -> l = x_weak_day / x_good_day ... with x/l = 10^(E/10) - 1."""
    a, b = 10 ** (e_weak_db / 10) - 1, 10 ** (e_good_db / 10) - 1
    return 10 * np.log10(b / a) if a > 0 and b > 0 else float("inf")


NC = {   # dedicated noise-only recordings (analysis.noise_check, bias-corrected gap noise; excess over the floor) of the same sites
    ("front of home", "10-25"): ["noise_rec_rtlsdr_20261025T132918Z"],
    ("front of home", "11-01"): ["noise_rec_rtlsdr_20261101T130444Z", "noise_rec_rtlsdr_20261101T130601Z"],
    ("Site A", "10-25"): ["noise_rec_rtlsdr_20261025T134613Z"],
    ("Site A", "10-26"): ["noise_rec_rtlsdr_20261026T093020Z", "noise_rec_rtlsdr_20261026T093104Z"],
    ("Site A", "11-01"): ["noise_rec_rtlsdr_20261101T133524Z", "noise_rec_rtlsdr_20261101T133646Z"],
    ("Site B", "10-25"): ["noise_rec_rtlsdr_20261025T143932Z"],
    ("Site B", "11-01"): ["noise_rec_rtlsdr_20261101T144913Z"],
}
FLOOR_UNC_DB = 0.38      # rx_calibration_rtlsdr.json TUNER=49.6 uncertainty_db (common to all runs: moves both days together)


def x_of(e_db):
    """External noise before the loss, relative to the receiver floor (linear), from excess E: 1 + x/l = 10^(E/10)."""
    return 10 ** (e_db / 10) - 1


def loss_bound(e_weak, e_good, sd_weak=0.0, sd_good=0.0):
    """Loss of the weak day relative to the good day (dB) if the external noise is the same: x/l_weak = x_of(e_weak) and
    x/l_good = x_of(e_good), so L = 10 log10(x_of(e_good) / x_of(e_weak)). Returns (central, upper) with the upper value at the weak
    day's excess lowered and the good day's raised by one spread each, and the floor uncertainty applied to both (common mode,
    in the direction that widens the bound: a lower floor raises both excesses)."""
    c = 10 * np.log10(x_of(e_good) / x_of(e_weak))
    best = max(10 * np.log10(x_of(e_good + sd_good + d) / x_of(max(e_weak - sd_weak + d, 0.05))) for d in (-FLOOR_UNC_DB, FLOOR_UNC_DB))
    return float(c), float(best)


def summarise(res):
    """Noise excess per site and day (dedicated noise checks and the field runs), loss bounds, stability."""
    out = {"sites": {}, "stability": {}}
    for (site, day), names in NC.items():
        ex = [json.loads((REPO / "analysis" / "results" / n / "noise_check.json").read_text())["excess_db"] for n in names]
        fc = [r["noise_excess_db"] for r in res if r["site"] == site and r["day"] == day and "movement" not in r["engine"]]
        out["sites"][f"{site}|{day}"] = {"nc_excess_db": ex, "fc_excess_db": fc, "nc_mean": float(np.mean(ex)),
                                         "nc_sd_runs": float(np.std(ex, ddof=1)) if len(ex) > 1 else None,
                                         "fc_mean": float(np.mean(fc)) if fc else None, "fc_sd": float(np.std(fc, ddof=1)) if len(fc) > 1 else None}
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    add_jobs_argument(ap)
    ap.add_argument("--summary-only", action="store_true", help="reuse runs.json")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if a.summary_only:
        res = json.loads((OUT / "runs.json").read_text())
        (OUT / "summary.json").write_text(json.dumps(summarise(res), indent=1))
        return
    res = pmap(one_run, RUNS, jobs=a.jobs or default_jobs())
    (OUT / "runs.json").write_text(json.dumps(res, indent=1))
    (OUT / "summary.json").write_text(json.dumps(summarise(res), indent=1))
    keys = [k for k in res[0] if k != "median_per_10s_db"]
    with open(OUT / "runs.csv", "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(keys)
        for r in res:
            wr.writerow([round(r[k], 2) if isinstance(r[k], float) else r[k] for k in keys])
    for r in res:
        print(f"{r['recording']} {r['site'][:6]:6} {r['day']} {r['engine'][:6]:6} n={r['bursts_used']:5d} P={r['burst_db_mean_lin']:6.1f} dBFS "
              f"({r['burst_dbm_mean_lin']:6.1f} dBm) noise={r['noise_dbfs']:6.1f} dBFS exc={r['noise_excess_db']:4.1f} snr={r['snr_db']:5.1f} "
              f"std={r['burst_db_std_raw']:.2f}/{r['burst_db_std_mode_normalised']:.2f} steps={r['steps_gt3db_raw']}/{r['steps_gt3db_mode_normalised']} "
              f"p2p10s={r['p2p_10s_median_db']:.1f}")


if __name__ == "__main__":
    main()

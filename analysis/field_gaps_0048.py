# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0048 item 3: how much do SNR reports of one link differ after a time gap of 1 s .. 10 min? (field data, header SINR of every burst)

    python3 -m analysis.field_gaps_0048 [--results-root DIR] [--out DIR] [--extra NAME=DIR[,DIR...] ...]

Data: `bursts.csv` of the field recordings of 2026-10-25, 10-26 and 11-01 (header SINR of every decoded header, `sinr_hdr_db`, Es/N0 at the
base rate; snr34 = that - 6.8 dB; the header is always sent at the base rate and the same power, so it is the SNR of the link whatever the payload
mode; the raw files are not in git, the summary is). A report is one burst (what a ping or a heard burst would give: a single sample including
the header estimator's noise). Link groups: one recording (180 s) each, or the six consecutive recordings of the 2026-11-01 Site A TX run (one
TX run 13:37:49-14:06:02, 3.3 min apart: gaps up to 10 min). Classes: fixed (stationary receiver / transmitter) and mobile (driving, walking:
10-25 140231, 145252, 150221). For every gap bin (centre, +-25 %) all pairs of bursts at that distance (nearest burst to t + gap, at most 0.5 s off for
gaps below 10 s, 5 s off above) are compared: |SNR(t + gap) - SNR(t)|: median, 90th percentile, fraction above 3 dB (about one mode step) and
the signed mean. Also: the header-to-payload snr34 mapping (payload minus header, per payload rate) and a replay of the variability detector
(`tnc.ratestart.VariabilityDetector`) on every group.
"""
import argparse
import csv
import json
import math
import re
from pathlib import Path

import numpy as np

from tnc.ratestart import VariabilityDetector

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "analysis" / "results" / "rate_start_0048"
OUT_EXTRA = REPO / "analysis" / "results" / "rate_start_0048_extra"      # with --extra the default output is not overwritten
HDR_OFF = 10 * math.log10(34e3 / 7075.0)
RATES = {"28.3k": 28300.0, "14.15k": 14150.0, "7.08k": 7075.0}
THRS = (1.0, 1.25, 1.5, 2.0, 3.0)      # thresholds of the variability detector (median |difference| of consecutive reports, dB)
GAPS = (0.25, 1.0, 3.0, 10.0, 30.0, 100.0, 300.0, 600.0)
P = "field_rec_rtlsdr_"
GROUPS = {   # name: (class, [recording ids]); recordings of one group are one continuous TX run (same power, same position)
    "1025 Site A": ("fixed", ["20261025T134800Z"]),
    "1025 Site B (stationary)": ("fixed", ["20261025T144135Z"]),
    "1026 Site A engine off 1": ("fixed", ["20261026T091702Z"]),
    "1026 Site A engine off 2": ("fixed", ["20261026T092111Z"]),
    "1026 Site A engine off 3": ("fixed", ["20261026T092516Z"]),
    "1026 Site C 1": ("fixed", ["20261026T100025Z"]),
    "1026 Site C 2": ("fixed", ["20261026T100524Z"]),
    "1101 Site A run 13:06-13:35": ("fixed", ["20261101T132657Z"]),
    "1101 Site A run 13:37-14:06": ("fixed", ["20261101T133839Z", "20261101T134449Z", "20261101T135037Z", "20261101T135535Z",
                                              "20261101T135851Z", "20261101T140236Z"]),
    "1101 Site B 14:51": ("fixed", ["20261101T145345Z"]),
    "1101 Site B 14:58": ("fixed", ["20261101T145906Z"]),
    "1101 Site B 15:03": ("fixed", ["20261101T150330Z"]),
    "1101 Site B 15:07": ("fixed", ["20261101T150740Z"]),
    "1025 driving down the hill": ("mobile", ["20261025T140231Z"]),
    "1025 Site B walking, fading": ("mobile", ["20261025T145252Z"]),
    "1025 high speed route": ("mobile", ["20261025T150221Z"]),
}


def utc_s(rid):
    return int(rid[9:11]) * 3600 + int(rid[11:13]) * 60 + int(rid[13:15])


def load(root, rid, folder=None):
    f = (Path(folder) if folder else Path(root) / (P + rid)) / "bursts.csv"
    t, h, pay = [], [], []
    for r in csv.DictReader(open(f)):
        if r["hdr_ok"] != "True" or not r["sinr_hdr_db"]:
            continue
        t.append(utc_s(rid) + float(r["t_s"]))
        h.append(float(r["sinr_hdr_db"]) - HDR_OFF)
        ok = r["pay_ok"] == "True" and r["sinr_pay_db"] not in ("", "nan")
        pay.append(float(r["sinr_pay_db"]) - 10 * math.log10(34e3 / RATES[r["rate"]]) if ok else float("nan"))
    return np.array(t), np.array(h), np.array(pay), [r for r in csv.DictReader(open(f)) if r["hdr_ok"] == "True" and r["sinr_hdr_db"]]


def pair_diffs(t, s, gap):
    tol = 0.25 * gap if gap < 10 else 0.25 * gap
    tgt = t + gap
    j = np.clip(np.searchsorted(t, tgt), 1, len(t) - 1)
    j = np.where(np.abs(t[j - 1] - tgt) < np.abs(t[j] - tgt), j - 1, j)
    ok = np.abs(t[j] - tgt) <= min(tol, 0.5 if gap < 10 else 5.0) * (1.0 if gap >= 1 else 0.4)
    return s[j][ok] - s[ok]


def parse_extra(spec):
    """`NAME=DIR[,DIR...]` or `NAME:mobile=DIR[,...]` -> (name, class, [(recording id, folder)]). Every DIR is a `field_check` result folder with
    `bursts.csv`, named like `field_rec_rtlsdr_<YYYYMMDDTHHMMSSZ>` (the time stamp gives the absolute time of the burst times)."""
    head, _, dirs = spec.partition("=")
    name, _, cls = head.partition(":")
    out = []
    for d in filter(None, dirs.split(",")):
        m = re.search(r"(\d{8}T\d{6}Z)", Path(d).name)
        if not m or not (Path(d) / "bursts.csv").exists():
            raise SystemExit(f"--extra {spec!r}: {d} needs a folder name with a UTC time stamp (YYYYMMDDTHHMMSSZ) and a bursts.csv")
        out.append((m.group(1), d))
    if not name or not out or cls not in ("", "fixed", "mobile"):
        raise SystemExit(f"--extra {spec!r}: expected NAME[:fixed|:mobile]=DIR[,DIR...]")
    return name, cls or "fixed", out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results-root", default=str(REPO / "analysis" / "results"))
    ap.add_argument("--out", help=f"output folder (default {OUT}; with --extra: {OUT_EXTRA})")
    ap.add_argument("--extra", action="append", default=[], metavar="NAME[:fixed|:mobile]=DIR[,DIR...]",
                    help="additional runs (task 0051, one-way fixed-link recordings): `field_check` result folders of one group; repeatable. "
                         "The default groups stay; the pooled gap statistics and the detector replay include the new groups and "
                         "field_gaps.json gets a `site_hours` entry")
    a = ap.parse_args(argv)
    out = Path(a.out or (OUT_EXTRA if a.extra else OUT))
    out.mkdir(parents=True, exist_ok=True)
    series, det, mapping = {}, {}, {}
    groups = {k: (c, [(rid, None) for rid in ids]) for k, (c, ids) in GROUPS.items()}
    for spec in a.extra:
        name, cls, recs = parse_extra(spec)
        if name in groups:
            raise SystemExit(f"--extra: group name {name!r} exists")
        groups[name] = (cls, recs)
    for name, (cls, ids) in groups.items():
        ts, hs = [], []
        for rid, folder in ids:
            t, h, pay, rows = load(a.results_root, rid, folder)
            ts.append(t)
            hs.append(h)
            if cls == "fixed" or True:
                for r, h_, p_ in zip(rows, h, pay):
                    if np.isfinite(p_):
                        mapping.setdefault(r["rate"], []).append((p_ - h_, h_))
        t, s = np.concatenate(ts), np.concatenate(hs)
        o = np.argsort(t)
        series[name] = (cls, t[o], s[o])
        fr = {}
        for thr in THRS:
            d, mob = VariabilityDetector(thr_db=thr), []
            for ti, si in zip(t[o], s[o]):
                d.add(ti, si)
                mob.append(d.mobile)
            fr[f"{thr:g}"] = float(np.mean(mob))
        det[name] = dict(cls=cls, mobile_fraction=fr, n=len(t), span_s=float(t[o][-1] - t[o][0]), snr34_median=float(np.median(s)),
                         snr34_std=float(np.std(s)))
    res = {"gaps": {}, "detector": det, "mapping": {}}
    if a.extra:
        res["site_hours"] = {"fixed_default": sum(v["span_s"] for k, v in det.items() if v["cls"] == "fixed" and k in GROUPS) / 3600,
                             "fixed_all": sum(v["span_s"] for v in det.values() if v["cls"] == "fixed") / 3600,
                             "extra": {name: det[name]["span_s"] / 3600 for name in det if name not in GROUPS}}
        print("site hours (first to last header per group):", res["site_hours"])
    rows = []
    for cls in ("fixed", "mobile"):
        for gap in GAPS:
            ds = [pair_diffs(t, s, gap) for c, t, s in series.values() if c == cls and len(t) > 10]
            d = np.concatenate([x for x in ds if len(x)] or [np.array([])])
            if len(d) < 30:
                continue
            ad = np.abs(d)
            # groups differ in length: weight every group equally by resampling to the same count would hide data, so report pooled numbers
            r = dict(cls=cls, gap_s=gap, n_pairs=int(len(d)), median_abs_db=float(np.median(ad)), p90_abs_db=float(np.percentile(ad, 90)),
                     frac_gt3db=float(np.mean(ad > 3.0)), frac_gt6db=float(np.mean(ad > 6.0)), frac_gt10db=float(np.mean(ad > 10.0)), mean_signed_db=float(d.mean()),
                     rms_db=float(np.sqrt(np.mean(d ** 2))))
            res["gaps"][f"{cls}|{gap:g}"] = r
            rows.append(r)
    for rate, v in mapping.items():
        v = np.array(v)
        res["mapping"][rate] = dict(n=len(v), pay_minus_hdr_mean_db=float(v[:, 0].mean()), std_db=float(v[:, 0].std()),
                                    by_snr={f"{lo}-{lo + 5}": [float(v[(v[:, 1] >= lo) & (v[:, 1] < lo + 5), 0].mean()), int(((v[:, 1] >= lo) & (v[:, 1] < lo + 5)).sum())]
                                            for lo in range(0, 30, 5) if ((v[:, 1] >= lo) & (v[:, 1] < lo + 5)).sum() > 20})
    (out / "field_gaps.json").write_text(json.dumps(res, indent=1))
    with open(out / "field_gaps.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(f"{r['cls']:6s} gap {r['gap_s']:6g} s  n={r['n_pairs']:6d}  median {r['median_abs_db']:.2f}  p90 {r['p90_abs_db']:.2f}  >3 dB {r['frac_gt3db']:.2f}  >6 dB {r['frac_gt6db']:.2f}  signed {r['mean_signed_db']:+.2f}")
    for k, v in det.items():
        print(f"detector {k:36s} {v['cls']:6s} mobile fraction by threshold {', '.join(f"{k}: {x:.2f}" for k, x in v['mobile_fraction'].items())}  median {v['snr34_median']:.1f} dB std {v['snr34_std']:.1f} dB n {v['n']}")
    for k, v in res["mapping"].items():
        print("mapping", k, v)


if __name__ == "__main__":
    main()

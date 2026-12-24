# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Field check of the AWGN thresholds (task 0032, items 3 and 4): measured payload PER against SNR per mode and rate, with the
prediction of the abstraction and of the real thresholds (sim/real_thresholds.json), and the threshold shift in dB.
    python3 -m analysis.threshold_check RUN [RUN ...] [--out DIR] [--keep-impulse] [--min-bursts N]
    python3 -m analysis.threshold_check --preset 0032          # the stationary runs of 2026-10-23, -25 and -26
    python3 -m analysis.threshold_check RUN [RUN ...] --split-by-shaping logs/onair.jsonl [--out DIR]   # task 0033 item 3c
RUN is [LABEL=]PATH: a drive_test burst list (<rec>_bursts.csv, per-burst snr_db) or a field_check burst list (bursts.csv in a
field_<rec> folder; since task 0047 with per-burst snr_db; older lists without it use the run median of field_check.json
for every burst).
Bursts used: found, header OK, payload decided, not truncated, not overloaded, and (default) not flagged "impulse" by the
drive_test detector (engine-on runs: impulse failures are not AWGN failures, see the task 0024 results; --keep-impulse keeps them).
SNR: the per-burst power SNR in 34 kHz (snr_db) of the tool; the prediction is evaluated per burst and averaged, which is the PER
expected for that run's SNR distribution (better than one run mean when the SNR varies by +-1 dB or more).
Shift (the number to read): delta = field threshold - reference threshold, in dB of SNR34 at 10 % PER. Method: the PER curve of
the abstraction is shifted by delta (PER(snr - delta)); delta is the maximum-likelihood value (binomial, all bursts of the group,
predictions clipped to [1e-3, 1 - 1e-3]), the interval is the 95 % profile-likelihood interval (log-likelihood drop 1.92). delta_abs
is relative to the abstraction, delta_real = delta_abs - (real - abstraction) relative to the real threshold. A one-sided interval
(all bursts pass far above the threshold, or all fail far below) is a bound only: "<= x" means the data are consistent with every
threshold below x + reference. delta > 0: the field needs more SNR than the reference predicts.
--split-by-shaping ONAIR_JSONL (transmitter option --alternate-rrc-window): each burst is assigned to "default" (the plain RRC; logged "plain" since task 0047) or the Kaiser shaping
by its sequence number (16 bit, wrap-aware) inside [first_counter, last_counter] of a ladder_cycle line of the on-air log, whose time
window must contain the burst's UTC (recording start + t_s); only runs that used the option count. Output: PER per mode and rate
for both shapings with 95 % Wilson intervals, the difference (Newcombe) and, per-burst SNR permitting, the difference of the ML
threshold shifts; groups under 100 bursts are marked "too small"; bursts without a matching cycle are counted, not dropped silently."""
import argparse
import csv
import json
import datetime as dt
import math
import re
from pathlib import Path

import numpy as np

from . import onair_report as O

REPO = O.REPO
RES = REPO / "analysis" / "results"
GRID = np.arange(-15.0, 50.0001, 0.25)        # SNR34 grid of the abstraction curves
DELTAS = np.arange(-12.0, 12.0001, 0.05)
CLIP = 1e-3
CHI95 = 1.92
BIN_DB = 2.0

PRESET = {
    "Site A 10-26 off1": RES / "field_20261026/rec_rtlsdr_20261026T091702Z_bursts.csv",
    "Site A 10-26 off2": RES / "field_20261026/rec_rtlsdr_20261026T092111Z_bursts.csv",
    "Site A 10-26 off3": RES / "field_20261026/rec_rtlsdr_20261026T092516Z_bursts.csv",
    "Site C 10-26 off1": RES / "field_20261026/rec_rtlsdr_20261026T100025Z_bursts.csv",
    "Site C 10-26 off2": RES / "field_20261026/rec_rtlsdr_20261026T100524Z_bursts.csv",
    "Site C 10-26 off3": RES / "field_20261026/rec_rtlsdr_20261026T101104Z_bursts.csv",
    "Site A 10-25 (engine on)": RES / "field_20261025/rec_rtlsdr_20261025T134800Z_bursts.csv",
    "Site B 10-25 (engine on)": RES / "field_20261025/rec_rtlsdr_20261025T144135Z_bursts.csv",
    "D1 3 m": RES / "field_d1_20261023/field_rec_rtlsdr_20261023T195747Z_3m/bursts.csv",
    "D1 30 m": RES / "field_d1_20261023/field_rec_rtlsdr_20261023T201035Z_30m/bursts.csv",
}


def _f(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return float("nan")


def load_run(path):
    """Burst list of one run as dicts (mode, rate, snr, ok, n_skipped); selection as in the module doc."""
    path = Path(path)
    if path.is_dir():
        path = path / "bursts.csv"
    with open(path) as fh:
        rows = list(csv.DictReader(fh))
    fc_snr = float("nan")
    if "snr_db" not in (rows[0] if rows else {}):                       # field_check format
        fj = path.parent / "field_check.json"
        if fj.exists():
            fc_snr = float(json.loads(fj.read_text()).get("snr_db_34k_median", "nan"))
    out, skip = [], {"not_found": 0, "undecided": 0, "overload": 0, "impulse": 0, "no_snr": 0}
    for r in rows:
        mode = r.get("mode") or r.get("mode_name")
        if not mode or r.get("status") not in ("found", "ok") or str(r.get("hdr_ok")) != "True":
            skip["not_found"] += 1
            continue
        if str(r.get("pay_ok")) not in ("True", "False") or str(r.get("truncated", "False")) == "True":
            skip["undecided"] += 1
            continue
        if str(r.get("overload", "False")) == "True":
            skip["overload"] += 1
            continue
        r["_imp"] = str(r.get("impulse", "False")) == "True"
        snr = _f(r["snr_db"]) if "snr_db" in r else fc_snr
        if not np.isfinite(snr):
            skip["no_snr"] += 1
            continue
        out.append({"mode": mode, "rate": r["rate"], "snr": snr, "ok": str(r["pay_ok"]) == "True", "imp": r["_imp"],
                    "seq": int(_f(r.get("seq"))) if np.isfinite(_f(r.get("seq"))) else None, "t_s": _f(r.get("t_s"))})
    return out, skip


_CURVES = {}


def curve(mode, rate):
    """Abstraction PER at SNR34 on GRID (flat channel, 254 byte; the conversion of drive_test.predict_awgn)."""
    key = (O._norm_mode(mode), rate)
    if key not in _CURVES:
        _, rc = O._sim_modules()
        mod = next(m["mod"] for m in rc.LAD if O._norm_mode(m["name"]) == key[0])
        off = -10 * np.log10(34e3 / 28300) + rc.PAPR[mod]
        _CURVES[key] = np.array([O.predicted_per(mode, rate, 254, None, float(s + off), 7075.0) for s in GRID])
    return _CURVES[key]


def pred(mode, rate, snr, delta=0.0):
    """Predicted PER at SNR34 snr with the abstraction curve shifted by delta (dB)."""
    return np.interp(np.asarray(snr, float) - delta, GRID, curve(mode, rate))


def shift_real(mode, rate):
    return O.real_shift_db(mode, rate)       # real - abstraction (dB, negative)


def pred_real(mode, rate, snr):
    return pred(mode, rate, snr, shift_real(mode, rate))


def fit_shift(mode, rate, snr, ok):
    """Maximum-likelihood delta_abs and its 95 % interval; status point / upper / lower / none."""
    snr, ok = np.asarray(snr, float), np.asarray(ok, bool)
    n = len(snr)
    if n == 0:
        return {"n": 0, "status": "none"}
    ll = np.empty(len(DELTAS))
    for i, d in enumerate(DELTAS):
        p = np.clip(pred(mode, rate, snr, d), CLIP, 1 - CLIP)
        ll[i] = np.sum(np.where(ok, np.log(1 - p), np.log(p)))
    best = ll.max()
    inside = np.nonzero(ll >= best - CHI95)[0]
    lo, hi = DELTAS[inside[0]], DELTAS[inside[-1]]
    lo_open, hi_open = inside[0] == 0, inside[-1] == len(DELTAS) - 1
    # plateau of the maximum: take the centre of the maximal set (a flat likelihood has no point estimate)
    top = np.nonzero(ll >= best - 1e-9)[0]
    mle = float(DELTAS[top].mean())
    status = "point" if not (lo_open or hi_open) else ("upper" if lo_open and not hi_open else "lower" if hi_open and not lo_open else "none")
    return {"n": n, "fail": int((~ok).sum()), "delta_abs": mle if status == "point" else None, "lo": None if lo_open else float(lo),
            "hi": None if hi_open else float(hi), "status": status}


def with_real(fit, mode, rate):
    """delta_real = delta_abs - (real - abstraction): every number of the fit moves by the same constant."""
    s = shift_real(mode, rate)
    g = dict(fit)
    for k in ("delta_abs", "lo", "hi"):
        g["real_" + k.replace("delta_abs", "delta")] = None if fit.get(k) is None else float(fit[k] - s)
    return g


def fmt_fit(f, key="abs"):
    d, lo, hi = (f["delta_abs"], f["lo"], f["hi"]) if key == "abs" else (f.get("real_delta"), f.get("real_lo"), f.get("real_hi"))
    if f["status"] == "point":
        return f"{d:+.1f} [{lo:+.1f}, {hi:+.1f}]"
    if f["status"] == "upper":
        return f"<= {hi:+.1f}"
    if f["status"] == "lower":
        return f">= {lo:+.1f}"
    return "n/a"


def group_rows(bursts):
    g = {}
    for b in bursts:
        g.setdefault((b["mode"], b["rate"]), []).append(b)
    return g


def stats(mode, rate, bs):
    snr = np.array([b["snr"] for b in bs])
    ok = np.array([b["ok"] for b in bs])
    fit = with_real(fit_shift(mode, rate, snr, ok), mode, rate)
    return {"mode": mode, "rate": rate, "n": len(bs), "snr_mean": float(snr.mean()), "per": float(1 - ok.mean()),
            "pred_real": float(pred_real(mode, rate, snr).mean()), "pred_abs": float(pred(mode, rate, snr).mean()), **fit}


def order(keys):
    modes = [m["name"] for m in O._sim_modules()[1].LAD]
    return sorted(keys, key=lambda k: (-O.RATE_RS[k[1]], modes.index(k[0]) if k[0] in modes else 99))


def per_vs_snr(pooled):
    """Bins of BIN_DB of the per-burst SNR per mode and rate: n, measured PER, predicted PER both ways."""
    out = []
    for (m, r) in order(pooled):
        bs = pooled[(m, r)]
        snr = np.array([b["snr"] for b in bs])
        ok = np.array([b["ok"] for b in bs])
        pr, pa = pred_real(m, r, snr), pred(m, r, snr)
        for lo in np.unique(np.floor(snr / BIN_DB) * BIN_DB):
            k = (snr >= lo) & (snr < lo + BIN_DB)
            out.append({"mode": m, "rate": r, "snr_lo": float(lo), "n": int(k.sum()), "per": float(1 - ok[k].mean()),
                        "pred_real": float(pr[k].mean()), "pred_abs": float(pa[k].mean())})
    return out


def analyse(runs, keep_impulse=False, min_bursts=20):
    """runs: {label: path}. Returns the results dict (small: no per-burst data)."""
    per_run, pooled, info = {}, {}, {}
    for label, path in runs.items():
        bursts, skip = load_run(path)
        n_imp = sum(b["imp"] for b in bursts)
        if not keep_impulse:
            bursts = [b for b in bursts if not b["imp"]]
        info[label] = {"path": str(Path(path).relative_to(REPO)) if str(path).startswith(str(REPO)) else str(path), "bursts_used": len(bursts),
                       "impulse_bursts_excluded": 0 if keep_impulse else n_imp, "skipped": skip,
                       "snr_median_db": float(np.median([b["snr"] for b in bursts])) if bursts else None}
        rows = []
        for k, bs in group_rows(bursts).items():
            if len(bs) >= min_bursts:
                rows.append(stats(k[0], k[1], bs))
            pooled.setdefault(k, []).extend(bs)
        per_run[label] = sorted(rows, key=lambda r: (-O.RATE_RS[r["rate"]], r["mode"]))
    summary = [stats(k[0], k[1], pooled[k]) | {"runs": sum(1 for lab in per_run if any((r["mode"], r["rate"]) == k for r in per_run[lab]))}
               for k in order(pooled) if len(pooled[k]) >= min_bursts]
    inf = [s for s in summary if s["status"] == "point"]
    well = [s for s in inf if s["real_hi"] - s["real_lo"] <= 2.5]      # interval narrower than 2.5 dB: well determined
    overall = {"groups_well_determined": len(well),
               "well_mean_delta_real_db": float(np.mean([s["real_delta"] for s in well])) if well else None,
               "well_mean_delta_abs_db": float(np.mean([s["delta_abs"] for s in well])) if well else None,
               "well_max_abs_delta_real_db": float(max(abs(s["real_delta"]) for s in well)) if well else None,
               "groups": len(summary), "groups_with_two_sided_estimate": len(inf),
               "mean_delta_real_db": float(np.mean([s["real_delta"] for s in inf])) if inf else None,
               "mean_delta_abs_db": float(np.mean([s["delta_abs"] for s in inf])) if inf else None,
               "groups_real_within_1db": sum(1 for s in inf if abs(s["real_delta"]) <= 1.0),
               "groups_real_interval_contains_0": sum(1 for s in inf if s["real_lo"] <= 0 <= s["real_hi"])}
    return {"method": __doc__.split("\n", 1)[0], "keep_impulse": keep_impulse, "runs": info, "summary": summary, "overall": overall,
            "per_run": per_run, "per_vs_snr": per_vs_snr(pooled)}


# ---------------------------------------------------------------- --split-by-shaping (task 0033 item 3c)
MIN_SPLIT = 100          # smaller groups are marked "too small"
TIME_TOL_S = 10.0        # tolerance of the cycle time window (buffering, clock offsets)
Z95 = 1.959964


def wilson(k, n, z=Z95):
    """Wilson score interval (lo, hi) of a proportion k / n."""
    if n == 0:
        return float("nan"), float("nan")
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def newcombe_diff(k1, n1, k2, n2, z=Z95):
    """Difference p2 - p1 and its 95 % interval (Newcombe hybrid score method from the two Wilson intervals)."""
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = wilson(k1, n1, z)
    l2, u2 = wilson(k2, n2, z)
    d = p2 - p1
    return d, d - math.sqrt((p2 - l2) ** 2 + (u1 - p1) ** 2), d + math.sqrt((u2 - p2) ** 2 + (p1 - l1) ** 2)


def _utc(s):
    return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()


def recording_start_utc(path):
    """POSIX start time of the recording behind a burst list: core:datetime of its .sigmf-meta (recordings/, next to the run, or its
    parent; the stem from field_check.json "recording" or from the name rec_<dev>_<YYYYmmddTHHMMSSZ>), else the time stamp of the name
    (whole seconds). Returns (t0, source) or (None, reason)."""
    path = Path(path)
    if path.is_dir():
        path = path / "bursts.csv"
    stem = None
    fj = path.parent / "field_check.json"
    if fj.exists():
        try:
            stem = Path(json.loads(fj.read_text()).get("recording", "")).stem or None
        except ValueError:
            stem = None
    m = re.search(r"(rec_[a-z0-9]+_\d{8}T\d{6}Z)", stem or "") or re.search(r"(rec_[a-z0-9]+_\d{8}T\d{6}Z)", str(path))
    if not m:
        return None, "no recording name found"
    stem = m.group(1)
    for base in (path.parent, path.parent.parent, REPO / "recordings", Path.cwd()):
        f = base / f"{stem}.sigmf-meta"
        if f.exists():
            try:
                return _utc(json.loads(f.read_text())["captures"][0]["core:datetime"]), "sigmf"
            except (KeyError, IndexError, ValueError, TypeError):
                pass
    st = re.search(r"(\d{8}T\d{6}Z)", stem).group(1)
    return dt.datetime.strptime(st, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc).timestamp(), "file name"


PLAIN_LABELS = ("default", "plain")    # plain-RRC cycles: logged "default" before task 0047, "plain" since; group key "default"


def load_cycles(onair_jsonl):
    """Ladder cycles of the runs that used --alternate-rrc-window: dicts shaping, first, n, t0, t1 (POSIX s), run.
    t0 = tx_start_utc + t_s when the run end record is there (the event line itself is written after the block was sent), else
    event_utc; t1 = start of the next cycle of the run, for the last one t0 + the median cycle duration."""
    runs, ends = {}, {}
    for line in Path(onair_jsonl).read_text().splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("event") == "ladder_cycle" and "start_utc" in d:
            runs.setdefault(d["start_utc"], []).append(d)
        elif "status" in d and "start_utc" in d and "event" not in d and "heartbeat_utc" not in d:
            ends[d["start_utc"]] = d
    cycles = []
    for rid, evs in runs.items():
        end = ends.get(rid, {})
        if end and not end.get("alternate_rrc_window") and not any(str(e.get("shaping", "")).startswith("kaiser") for e in evs):
            continue
        base = _utc(end["tx_start_utc"]) if end.get("tx_start_utc") else None
        cs = []
        for e in evs:
            t0 = base + float(e["t_s"]) if base is not None and "t_s" in e else _utc(e["event_utc"])
            cs.append({"shaping": e["shaping"], "first": int(e["first_counter"]), "n": int(e["bursts"]), "t0": t0, "run": rid, "cycle": e.get("cycle")})
        cs.sort(key=lambda c: c["t0"])
        gaps = [b["t0"] - a["t0"] for a, b in zip(cs, cs[1:])]
        last = float(np.median(gaps)) if gaps else 600.0
        for i, c in enumerate(cs):
            c["t1"] = cs[i + 1]["t0"] if i + 1 < len(cs) else c["t0"] + last
        cycles.extend(cs)
    return cycles


def assign_shaping(seq, t_utc, cycles, tol=TIME_TOL_S):
    """Shaping label ("default", "kaiser6", ...) of the cycle that contains seq (wrap-aware) and whose window (with tol) contains t_utc;
    None if there is none. Several candidates: the one whose window start is nearest to t_utc."""
    best = None
    for c in cycles:
        if (seq - c["first"]) & 0xFFFF >= c["n"] or not (c["t0"] - tol <= t_utc <= c["t1"] + tol):
            continue
        dist = abs(t_utc - c["t0"])
        if best is None or dist < best[0]:
            best = (dist, c["shaping"])
    return None if best is None else best[1]


def _split_fit(mode, rate, a, b):
    """Difference of the ML threshold shifts (b - a) in dB with an interval (root-sum-square of the two half-intervals), or None."""
    fa, fb = (fit_shift(mode, rate, [x["snr"] for x in g], [x["ok"] for x in g]) for g in (a, b))
    if fa["status"] != "point" or fb["status"] != "point":
        return {"a": fa, "b": fb, "diff_db": None}
    d = fb["delta_abs"] - fa["delta_abs"]
    lo_h = math.hypot(fb["delta_abs"] - fb["lo"], fa["hi"] - fa["delta_abs"])
    hi_h = math.hypot(fb["hi"] - fb["delta_abs"], fa["delta_abs"] - fa["lo"])
    return {"a": fa, "b": fb, "diff_db": d, "lo": d - lo_h, "hi": d + hi_h}


def split_by_shaping(runs, onair_jsonl, keep_impulse=False, min_group=MIN_SPLIT, tol=TIME_TOL_S):
    """runs: {label: path}. Returns the results dict of the split (no per-burst data)."""
    cycles = load_cycles(onair_jsonl)
    shapings = sorted({c["shaping"] for c in cycles})
    kaiser = next((s for s in shapings if s not in PLAIN_LABELS), None)
    info, pooled = {}, {}
    for label, path in runs.items():
        bursts, skip = load_run(path)
        if not keep_impulse:
            bursts = [b for b in bursts if not b["imp"]]
        t0, src = recording_start_utc(path)
        cnt = {"assigned": 0, "unassigned_no_cycle": 0, "unassigned_no_time_or_seq": 0}
        for b in bursts:
            if t0 is None or b["seq"] is None or not np.isfinite(b["t_s"]):
                cnt["unassigned_no_time_or_seq"] += 1
                continue
            sh = assign_shaping(b["seq"], t0 + b["t_s"], cycles, tol)
            if sh is None:
                cnt["unassigned_no_cycle"] += 1
                continue
            cnt["assigned"] += 1
            pooled.setdefault((b["mode"], b["rate"]), {}).setdefault("default" if sh in PLAIN_LABELS else "kaiser", []).append(b)
        info[label] = {"bursts_used": len(bursts), "start_utc_source": src if t0 is not None else f"missing ({src})", **cnt}
    rows = []
    for k in order(pooled):
        a, b = pooled[k].get("default", []), pooled[k].get("kaiser", [])
        r = {"mode": k[0], "rate": k[1], "n_default": len(a), "n_kaiser": len(b),
             "too_small": len(a) < min_group or len(b) < min_group}
        for name, g in (("default", a), ("kaiser", b)):
            nf = sum(not x["ok"] for x in g)
            lo, hi = wilson(nf, len(g))
            r[f"per_{name}"] = nf / len(g) if g else None
            r[f"per_{name}_lo"], r[f"per_{name}_hi"] = (lo, hi) if g else (None, None)
        if a and b:
            d, lo, hi = newcombe_diff(sum(not x["ok"] for x in a), len(a), sum(not x["ok"] for x in b), len(b))
            r.update({"per_diff": d, "per_diff_lo": lo, "per_diff_hi": hi})
            sf = _split_fit(k[0], k[1], a, b)
            r["shift_default"], r["shift_kaiser"], r["shift_diff_db"] = sf["a"], sf["b"], sf["diff_db"]
            if sf["diff_db"] is not None:
                r["shift_diff_lo"], r["shift_diff_hi"] = sf["lo"], sf["hi"]
        rows.append(r)
    return {"method": "PER of default and Kaiser-window RRC bursts of the same runs (task 0033 item 3c)", "onair_log": str(onair_jsonl),
            "kaiser_label": kaiser, "cycles": len(cycles), "time_tolerance_s": tol, "min_group": min_group, "runs": info,
            "unassigned": sum(v["unassigned_no_cycle"] + v["unassigned_no_time_or_seq"] for v in info.values()), "rows": rows}


def print_split(res):
    print(f"split by shaping: {res['cycles']} ladder cycles, Kaiser label {res['kaiser_label']}, time tolerance {res['time_tolerance_s']:g} s")
    for k, v in res["runs"].items():
        print(f"  {k}: used {v['bursts_used']}, assigned {v['assigned']}, unassigned {v['unassigned_no_cycle']} (no cycle) + "
              f"{v['unassigned_no_time_or_seq']} (no time/seq); start UTC from {v['start_utc_source']}")
    print(f"{'mode':11} {'rate':7} {'n def':>6} {'n kai':>6} {'PER def % [95 %]':>22} {'PER kaiser % [95 %]':>22} {'diff pp [95 %]':>22} {'shift diff dB':>20}")

    def ci(r, n):
        return "-" if r[f"per_{n}"] is None else f"{100 * r['per_' + n]:5.1f} [{100 * r['per_' + n + '_lo']:4.1f},{100 * r['per_' + n + '_hi']:5.1f}]"
    for r in res["rows"]:
        d = "-" if "per_diff" not in r else f"{100 * r['per_diff']:+5.1f} [{100 * r['per_diff_lo']:+5.1f},{100 * r['per_diff_hi']:+5.1f}]"
        sd = "-" if r.get("shift_diff_db") is None else f"{r['shift_diff_db']:+.2f} [{r['shift_diff_lo']:+.2f},{r['shift_diff_hi']:+.2f}]"
        print(f"{r['mode']:11} {r['rate']:7} {r['n_default']:6d} {r['n_kaiser']:6d} {ci(r, 'default'):>22} {ci(r, 'kaiser'):>22} {d:>22} {sd:>20}"
              + ("  too small" if r["too_small"] else ""))
    print(f"unassigned bursts in total: {res['unassigned']}")


def _per(x):
    return f"{100 * x:5.1f}"


def report(res):
    L = ["# Threshold check against the field data (task 0032)", "",
         "delta = field threshold - reference threshold in dB (SNR34 at 10 % PER); positive: the field needs more SNR than predicted. "
         "Pooled maximum-likelihood fit over all runs given, [95 % interval]; `<= x` / `>= x` = one-sided bound (data far from the "
         "threshold). PER in %. pred = mean of the per-burst prediction at the measured SNR.", "",
         "## Runs", "| run | bursts used | median SNR dB | impulse bursts excluded | not found / undecided |", "|---|---|---|---|---|"]
    for k, v in res["runs"].items():
        s = v["skipped"]
        L.append(f"| {k} | {v['bursts_used']} | {v['snr_median_db']:.1f} | {v['impulse_bursts_excluded']} | {s['not_found']} / {s['undecided']} |"
                 if v["snr_median_db"] is not None else f"| {k} | 0 | | | |")
    L += ["", "## PER against SNR and shift per mode and rate (pooled)",
          "| mode | rate | runs | n | SNR mean | PER meas | PER real | PER abs | delta vs real | delta vs abstraction |", "|---|---|---|---|---|---|---|---|---|---|"]
    for s in res["summary"]:
        L.append(f"| {s['mode']} | {s['rate']} | {s['runs']} | {s['n']} | {s['snr_mean']:.1f} | {_per(s['per'])} | {_per(s['pred_real'])} | "
                 f"{_per(s['pred_abs'])} | {fmt_fit(s, 'real')} | {fmt_fit(s, 'abs')} |")
    o = res["overall"]
    if o["mean_delta_real_db"] is not None:
        L += ["", f"Groups with a two-sided estimate: {o['groups_with_two_sided_estimate']} of {o['groups']}; mean delta vs real "
              f"{o['mean_delta_real_db']:+.2f} dB, vs abstraction {o['mean_delta_abs_db']:+.2f} dB; {o['groups_real_within_1db']} within 1 dB of "
              f"the real threshold, real threshold inside the 95 % interval in {o['groups_real_interval_contains_0']}."]
    if o.get("well_mean_delta_real_db") is not None:
        L += [f"Well determined (95 % interval narrower than 2.5 dB): {o['groups_well_determined']} groups; mean delta vs real "
              f"{o['well_mean_delta_real_db']:+.2f} dB, vs abstraction {o['well_mean_delta_abs_db']:+.2f} dB, largest |delta vs real| "
              f"{o['well_max_abs_delta_real_db']:.1f} dB."]
    L += ["", "## PER against SNR in 2 dB bins (bins with 0 < PER or a prediction above 1 %)",
          "| mode | rate | SNR bin | n | PER meas | PER real | PER abs |", "|---|---|---|---|---|---|---|"]
    for b in res["per_vs_snr"]:
        if b["per"] > 0 or b["pred_real"] > 0.01 or b["pred_abs"] > 0.01:
            L.append(f"| {b['mode']} | {b['rate']} | {b['snr_lo']:.0f}..{b['snr_lo'] + BIN_DB:.0f} | {b['n']} | {_per(b['per'])} | {_per(b['pred_real'])} | {_per(b['pred_abs'])} |")
    return "\n".join(L) + "\n"


def print_table(res):
    print(f"{'mode':11} {'rate':7} {'runs':>4} {'n':>5} {'SNR':>5} {'PERm':>6} {'PERreal':>7} {'PERabs':>6}  {'delta vs real':>20}  {'delta vs abstraction':>20}")
    for s in res["summary"]:
        print(f"{s['mode']:11} {s['rate']:7} {s['runs']:4d} {s['n']:5d} {s['snr_mean']:5.1f} {_per(s['per']):>6} {_per(s['pred_real']):>7} "
              f"{_per(s['pred_abs']):>6}  {fmt_fit(s, 'real'):>20}  {fmt_fit(s, 'abs'):>20}")
    o = res["overall"]
    if o["mean_delta_real_db"] is not None:
        print(f"two-sided groups {o['groups_with_two_sided_estimate']}/{o['groups']}: mean delta vs real {o['mean_delta_real_db']:+.2f} dB, "
              f"vs abstraction {o['mean_delta_abs_db']:+.2f} dB")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("runs", nargs="*", help="[LABEL=]PATH of burst lists (drive_test *_bursts.csv or field_check bursts.csv / folder)")
    p.add_argument("--preset", choices=["0032"], help="the stationary runs of 2026-10-23, -25, -26")
    p.add_argument("--out", type=Path, help="write results.json and report.md here")
    p.add_argument("--keep-impulse", action="store_true", help="keep bursts flagged with an impulse (default: excluded)")
    p.add_argument("--notes", type=Path, help="text file appended to report.md (interpretation, data state)")
    p.add_argument("--min-bursts", type=int, default=20, help="smallest group (mode, rate) reported")
    p.add_argument("--split-by-shaping", type=Path, metavar="ONAIR_JSONL",
                   help="split the bursts into default / Kaiser shaping by the ladder_cycle lines of the on-air log (--alternate-rrc-window)")
    p.add_argument("--time-tol", type=float, default=TIME_TOL_S, help="tolerance of the cycle time windows in s (--split-by-shaping)")
    a = p.parse_args(argv)
    runs = dict(PRESET) if a.preset else {}
    for r in a.runs:
        lab, _, path = r.partition("=") if "=" in r else (Path(r).stem, "", r)
        runs[lab] = Path(path)
    if not runs:
        p.error("give at least one RUN or --preset 0032")
    if a.split_by_shaping:
        res = split_by_shaping(runs, a.split_by_shaping, a.keep_impulse, tol=a.time_tol)
        print_split(res)
        if a.out:
            a.out.mkdir(parents=True, exist_ok=True)
            (a.out / "split_by_shaping.json").write_text(json.dumps(res, indent=1))
            print(f"written {a.out}/split_by_shaping.json")
        return res
    res = analyse(runs, a.keep_impulse, a.min_bursts)
    print_table(res)
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "results.json").write_text(json.dumps(res, indent=1))
        (a.out / "report.md").write_text(report(res) + (f"\n{a.notes.read_text()}" if a.notes else ""))
        print(f"written {a.out}/results.json and report.md")
    return res


if __name__ == "__main__":
    main()

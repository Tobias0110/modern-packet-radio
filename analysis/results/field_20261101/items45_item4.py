# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Item 4 of task 0046 (long bursts at Site A): PER, goodput, SNR, codeword index, from the bursts.csv of each run.
python3 analysis/results/field_20261101/items45_item4.py"""
import csv, json, sys
from pathlib import Path
import numpy as np
REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
from tnc.links import burst_airtime_s
from modem import fec
OUT = Path(__file__).parent
LONG = {"141021": 2048, "141431": 4096, "141826": 7936, "142143": 4096}
LADDER = "133839 134449 135037 135535 135851 140236".split()
EXCH = 0.090

def wilson(k, n, z=1.96):
    if n == 0: return (float("nan"),) * 2
    p = k / n; d = 1 + z * z / n; c = (p + z * z / (2 * n)) / d; h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0, c - h), min(1, c + h)

def load(s):
    rows = list(csv.DictReader(open(REPO / f"analysis/results/field_rec_rtlsdr_20261101T{s}Z/bursts.csv")))
    j = json.load(open(REPO / f"analysis/results/field_rec_rtlsdr_20261101T{s}Z/field_check.json"))
    return rows, j

def split(rows):
    """valid = header decoded, not truncated; clipped = clip_frac > 0.01 (analysis.overload.OVERLOAD_FRAC)."""
    ok, clipped, trunc, hdrfail = [], [], 0, 0
    for r in rows:
        if r["status"] == "truncated": trunc += 1; continue
        if r["status"] != "ok" or not r["length"]: hdrfail += 1; continue
        (clipped if float(r["clip_frac"] or 0) > 0.01 else ok).append(r)
    return ok, clipped, trunc, hdrfail

def ncw(length):
    return int(round(int(length) / 4)) // 1  # placeholder, replaced below

res = {"long": {}, "ladder": {}}
lines = []
for s, nb in LONG.items():
    rows, j = load(s)
    ok, clipped, trunc, hdrfail = split(rows)
    n = len(ok); bad = [r for r in ok if r["pay_ok"] != "True"]
    k = len(bad); lo, hi = wilson(k, n)
    mode = ok[0]["mode_name"]; rate_idx = {"28.3k": 0}[ok[0]["rate"]]
    air = burst_airtime_s(nb, mode, rate_idx)
    bits = nb * 8
    nc = len(bin(0)) and None
    snr_med = j["snr_db_34k_median"]
    sp = np.array([float(r["sinr_pay_db"]) for r in ok]); st = np.array([float(r["sinr_pay_train_db"]) for r in ok]); spp = np.array([float(r["sinr_pay_pilot_db"]) for r in ok]); sh = np.array([float(r["sinr_hdr_db"]) for r in ok])
    # codeword failures
    cwn = max(int(r["length"]) for r in ok)
    # number of codewords from bitmap of successful bursts: highest set bit + 1
    n_cw = max(int(r["cw_bitmap"]).bit_length() for r in ok if r["pay_ok"] == "True")
    cwfail = np.zeros(n_cw, int)
    for r in bad:
        bm = int(r["cw_bitmap"] or 0)
        for i in range(n_cw):
            if not (bm >> i) & 1: cwfail[i] += 1
    res["long"][s] = dict(payload_B=nb, mode=mode, bursts_decoded=len(rows), valid=n, failed=k, per=k / n, per_ci=[lo, hi], clipped_excluded=len(clipped), truncated=trunc, header_fail=hdrfail,
        snr34k_median=snr_med, sinr_pay_median=float(np.median(sp)), sinr_pay_train_median=float(np.median(st)), sinr_pay_pilot_median=float(np.median(spp)), sinr_hdr_median=float(np.median(sh)),
        sinr_pay_p10=float(np.percentile(sp, 10)), airtime_s=air, n_cw=n_cw, cw_fail_by_index=cwfail.tolist(),
        goodput_burst_only_clean=bits / air / 1e3, goodput_burst_only=(1 - k / n) * bits / air / 1e3, goodput_e2e_clean=bits / (air + EXCH) / 1e3, goodput_e2e=(1 - k / n) * bits / (air + EXCH) / 1e3,
        goodput_e2e_lo=(1 - hi) * bits / (air + EXCH) / 1e3, goodput_e2e_hi=(1 - lo) * bits / (air + EXCH) / 1e3,
        failed_bursts=[dict(t_s=float(r["t_s"]), bitmap=int(r["cw_bitmap"] or 0), pay_sinr=float(r["sinr_pay_db"]), bit_errors=r["bit_errors"], n_bits=r["n_bits"], hdr_sinr=float(r["sinr_hdr_db"])) for r in bad])
# pooled 4096
a, b = res["long"]["141431"], res["long"]["142143"]
res["pooled_4096"] = dict(valid=a["valid"] + b["valid"], failed=a["failed"] + b["failed"])
# ladder
for s in LADDER:
    rows, j = load(s)
    ok, clipped, trunc, hdrfail = split(rows)
    modes = {}
    for r in ok:
        key = (r["mode_name"], r["rate"]); d = modes.setdefault(key, dict(n=0, bad=0, lens=set(), ncw_hist={}))
        d["n"] += 1; d["bad"] += r["pay_ok"] != "True"; d["lens"].add(int(r["length"]))
    res["ladder"][s] = dict(snr34k=j["snr_db_34k_median"], valid=len(ok), clipped=len(clipped), truncated=trunc, hdrfail=hdrfail,
        modes={f"{k[0]} @{k[1]}": dict(n=v["n"], bad=v["bad"], lens=sorted(v["lens"])) for k, v in modes.items()})
json.dump(res, open(OUT / "items45_item4.json", "w"), indent=1, default=float)
with open(OUT / "items45_item4_long.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["rec", "payload_B", "valid", "failed", "per", "per_lo", "per_hi", "clipped_excl", "snr34k_med", "sinr_pay_med", "airtime_ms", "burst_only_kbps", "e2e_clean_kbps", "e2e_kbps", "e2e_lo", "e2e_hi"])
    for s, v in res["long"].items():
        w.writerow([s, v["payload_B"], v["valid"], v["failed"], f"{v['per']:.4f}", f"{v['per_ci'][0]:.4f}", f"{v['per_ci'][1]:.4f}", v["clipped_excluded"], f"{v['snr34k_median']:.2f}", f"{v['sinr_pay_median']:.2f}", f"{v['airtime_s']*1e3:.1f}", f"{v['goodput_burst_only']:.1f}", f"{v['goodput_e2e_clean']:.1f}", f"{v['goodput_e2e']:.1f}", f"{v['goodput_e2e_lo']:.1f}", f"{v['goodput_e2e_hi']:.1f}"])
print(json.dumps(res["long"], indent=1, default=float)); print(res["pooled_4096"])
for s, v in res["ladder"].items():
    print(s, v["snr34k"], v["valid"], v["clipped"], v["truncated"], v["hdrfail"]); 
    for m, d in v["modes"].items(): print("   ", m, d)

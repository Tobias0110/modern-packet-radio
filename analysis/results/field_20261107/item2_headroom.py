# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0059 item 2: headroom at the ladder top, Site D NLOS, runs 151937Z and 152340Z (stationary).
Per mode: header/payload pass, PER, payload SINR (median, p10) against the AWGN thresholds of field_20261101/items123_thresholds.json,
margin above the 64-QAM 5/6 threshold, end-to-end goodput (two columns of analysis.two_column_0052), and a same-channel comparison of the two
runs (power, SINR, leave-one-out equalizer taps of a re-decode of NTAPS_WINDOW_S seconds of each recording).
Run from the repository root: python3 analysis/results/field_20261107/item2_headroom.py [--skip-taps]   (1 job, scratch re-decode only)."""
import csv
import json
import sys
from pathlib import Path

import numpy as np

from analysis import field_check as FC
from analysis import overload as OV
from analysis import rx_v1, sync
from sounder import frame_v1 as F
from analysis import two_column_0052 as T2
from modem import fec

R = Path("analysis/results")
RUNS = ["20261107T151937Z", "20261107T152340Z"]
THR = {(m["mode"], m["rate"]): m["s10_real"] for m in json.load(open(R / "field_20261101/items123_thresholds.json"))["modes"]}
TOP = THR[("64-QAM 5/6", "28.3k")]
NTAPS_WINDOW_S, NTAPS_START_S = 50.0, 60.0
CAPS = (35.0, 40.0)
SIZES = (250, 2048, 7936)


def fl(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return float("nan")


def load(run):
    rows = list(csv.DictReader(open(R / f"field_rec_rtlsdr_{run}/bursts.csv")))
    for r in rows:
        r["clip"] = fl(r["clip_frac"]) if r["clip_frac"] != "" else 0.0
    return rows


def mode_ids():
    return None, {l: i for i, l in enumerate(F.RATE_LABELS)}


def per_mode(rows):
    mid, rid = mode_ids()
    groups = {}
    for r in rows:
        if r["mode_name"] == "":
            continue
        groups.setdefault((r["mode_name"], r["rate"]), []).append(r)
    out = []
    for (m, rate), bs in groups.items():
        hdr = sum(r["hdr_ok"] == "True" for r in bs)       # bursts found here all have header OK (header_crc_rate 1.0): rows with a mode are header-OK
        ok = sum(r["pay_ok"] == "True" for r in bs)
        s = np.array([v for r in bs if np.isfinite(v := fl(r["sinr_pay_db"])) or np.isfinite(v := fl(r["sinr_pay_pilot_db"]))])
        d = {"mode": m, "rate": rate, "bursts": len(bs), "header_ok": hdr, "payload_ok": ok, "per": 1 - ok / len(bs),
             "sinr_med": float(np.median(s)) if len(s) else None, "sinr_p10": float(np.percentile(s, 10)) if len(s) else None,
             "thr": THR.get((m, rate))}
        d["margin_med"] = None if d["thr"] is None or d["sinr_med"] is None else d["sinr_med"] - d["thr"]
        d["margin_p10"] = None if d["thr"] is None or d["sinr_p10"] is None else d["sinr_p10"] - d["thr"]
        for n in SIZES:
            b = T2.E.links.burst_airtime_s(n, m, rid[rate])
            for c, o in T2.CONV.items():
                d[f"gp_{n}_{c}"] = T2.kbps(n, b + o) * (1 - d["per"])
        out.append(d)
    order = {l: i for i, l in enumerate(F.RATE_LABELS)}
    return sorted(out, key=lambda d: (order[d["rate"]], d["thr"] or 0))


def run_stats(rows, FCJ):
    cl = [r for r in rows if not OV.is_overloaded(r["clip"])]
    f = lambda k, s=cl: np.array([fl(r[k]) for r in s if np.isfinite(fl(r[k]))])  # noqa: E731
    top = [r for r in cl if r["mode_name"] == "64-QAM 5/6" and r["rate"] == "28.3k"]
    t = f("sinr_pay_db", top)
    pool = np.array([fl(r["sinr_pay_db"]) for r in cl if r["rate"] == "28.3k" and r["pay_ok"] == "True" and np.isfinite(fl(r["sinr_pay_db"]))])
    pw, sn = f("power_db"), f("snr_db")
    return {"header_found": FCJ["bursts_found"], "header_ok_all": FCJ["header_ok"], "bursts": len(rows), "overloaded": len(rows) - len(cl), "power_db_med": float(np.median(pw)), "power_db_p10_p90": [float(np.percentile(pw, 10)), float(np.percentile(pw, 90))],
            "power_db_sd": float(pw.std()), "snr_db_med": float(np.median(sn)), "snr_db_p10_p90": [float(np.percentile(sn, 10)), float(np.percentile(sn, 90))],
            "pool28_sinr_med": float(np.median(pool)), "pool28_sinr_p10": float(np.percentile(pool, 10)), "pool28_n": len(pool), "top_sinr_n": len(t), "top_sinr_med": float(np.median(t)), "top_sinr_p10": float(np.percentile(t, 10)), "top_sinr_mean": float(t.mean()),
            "cfo_hz_med": float(np.median(f("cfo_hz")))}


def taps_of(run):
    """Re-decode NTAPS_WINDOW_S s of the recording with rx_v1.receive (baseline path: no blanker, no channel filter); the header stage is
    wrapped (in this process only) to keep the selected header tap count and the weights per burst; payload taps come from rec["pay"]."""
    path = Path(f"recordings/rec_rtlsdr_{run}.cf32")
    g = FC.meta_global(path)["global"]
    info = FC.file_info(path, g, g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0)))
    k, w = int(NTAPS_START_S * F.FS), int(NTAPS_WINDOW_S * F.FS)
    lo, hi, base0 = FC.window_bounds(info, k, w)
    y, _ = sync.to_baseband(FC.read_window(info, lo, hi), info["fs"], info["offset"], F.PAYLOAD_RATES[0], 8)
    hs_taps = {}
    orig = rx_v1.header_stage

    def wrap(y_, start_f, cfo):
        r = orig(y_, start_f, cfo)
        if r is not None:
            hs_taps[start_f] = r["taps"]
        return r
    rx_v1.header_stage = wrap
    bs = rx_v1.receive(y)
    rx_v1.header_stage = orig
    out = []
    for b in bs:
        if not b["hdr_ok"]:
            continue
        out.append({"hdr_taps": int(hs_taps.get(b["start_f"], 0)), "pay_taps": int(b["pay"]["taps"]) if "pay" in b else None,
                    "mode": fec.MODES[b["header"].mode]["name"] if b["header"].has_payload else "", "t_s": (b["start_f"] + base0) / F.FS})
    return out


def tap_summary(t):
    h = np.array([x["hdr_taps"] for x in t])
    p = np.array([x["pay_taps"] for x in t if x["pay_taps"] is not None])
    cnt = lambda a: {int(v): int((a == v).sum()) for v in np.unique(a)}  # noqa: E731
    return {"n": len(t), "hdr_taps_hist": cnt(h), "hdr_taps_mean": float(h.mean()), "pay_taps_hist": cnt(p), "pay_taps_mean": float(p.mean())}


def table_md(tab):
    L = ["| mode | rate | n | hdr ok | pay ok | PER | SINR med | SINR p10 | thr (10 %) | margin med | margin p10 | gp 250 B cons/prot | gp 2048 B | gp 7936 B |", "|" + "---|" * 14]
    for d in tab:
        f = lambda v, s="{:.1f}": "-" if v is None else s.format(v)  # noqa: E731
        g = lambda n: f"{d[f'gp_{n}_conservative']:.1f} / {d[f'gp_{n}_protocol']:.1f}"  # noqa: E731
        L.append(f"| {d['mode']} | {d['rate']} | {d['bursts']} | {d['header_ok']} | {d['payload_ok']} | {d['per']:.3f} | {f(d['sinr_med'])} | {f(d['sinr_p10'])} | {f(d['thr'], '{:.2f}')} | "
                 f"{f(d['margin_med'], '{:+.1f}')} | {f(d['margin_p10'], '{:+.1f}')} | {g(250)} | {g(2048)} | {g(7936)} |")
    return "\n".join(L)


def main():
    res = {"threshold_64qam56_28k_db": TOP, "sinr_caps_db": CAPS, "overheads_ms": {k: v * 1e3 for k, v in T2.CONV.items()}, "runs": {}}
    md = ["# Task 0059 item 2: headroom at the ladder top, Site D NLOS (stationary, 22.8 dBm)\n",
          f"Overloaded bursts (clip_frac above the receiver limit) are excluded as in field_check. Thresholds: 10 % PER point of "
          f"`field_20261101/items123_thresholds.json`; 64-QAM 5/6 at 28.3k = {TOP:.2f} dB. Goodput = user bytes x 8 x (1 - PER) / (burst + overhead), "
          f"conservative = +90 ms, protocol = +53.25 ms (`analysis/two_column_0052.py` conventions; burst size 250 B as in the ladder, 2048 / 7936 B as examples).\n"]
    for run in RUNS:
        rows = load(run)
        clean = [r for r in rows if not OV.is_overloaded(r["clip"])]
        res["runs"][run] = {"stats": run_stats(rows, json.load(open(R / f"field_rec_rtlsdr_{run}/field_check.json"))), "modes": per_mode(clean)}
        md.append(f"## Run {run}\n\n{table_md(res['runs'][run]['modes'])}\n")
    if "--skip-taps" not in sys.argv:
        for run in RUNS:
            t = taps_of(run)
            res["runs"][run]["taps"] = tap_summary(t)
            res["runs"][run]["taps_raw"] = [(round(x["t_s"], 2), x["hdr_taps"], x["pay_taps"]) for x in t]
    md.append("## Same channel?\n")
    md.append("| run | header OK / found | bursts | overloaded | power med (dB, p10..p90) | SNR med (p10..p90) | 64-QAM 5/6 28.3k SINR med / p10 / mean (n) | CFO med |\n|---|---|---|---|---|---|---|---|")
    for run in RUNS:
        s = res["runs"][run]["stats"]
        md.append(f"| {run} | {s['header_ok_all']} / {s['header_found']} | {s['bursts']} | {s['overloaded']} | {s['power_db_med']:.2f} ({s['power_db_p10_p90'][0]:.2f}..{s['power_db_p10_p90'][1]:.2f}) | "
                  f"{s['snr_db_med']:.2f} ({s['snr_db_p10_p90'][0]:.2f}..{s['snr_db_p10_p90'][1]:.2f}) | {s['top_sinr_med']:.2f} / {s['top_sinr_p10']:.2f} / {s['top_sinr_mean']:.2f} ({s['top_sinr_n']}) | {s['cfo_hz_med']:.0f} Hz |")
    if "taps" in res["runs"][RUNS[0]]:
        md.append(f"\nLeave-one-out tap counts (re-decode of {NTAPS_WINDOW_S:.0f} s from t = {NTAPS_START_S:.0f} s, baseline path; both offer 1/3/5/9 T/2 taps; rx_v1 returns the chosen count, not the weights, so the profile is the count histogram; the 28.3k modes ride on the same channel so the pooled 28.3k-mode payload SINR is added below):\n")
        for run in RUNS:
            tp = res["runs"][run]["taps"]
            md.append(f"- {run}: {tp['n']} header-OK bursts; header taps {tp['hdr_taps_hist']} (mean {tp['hdr_taps_mean']:.2f}); payload taps {tp['pay_taps_hist']} (mean {tp['pay_taps_mean']:.2f})")
    a, b = (res["runs"][r]["stats"] for r in RUNS)
    top_a = next(d for d in res["runs"][RUNS[0]]["modes"] if (d["mode"], d["rate"]) == ("64-QAM 5/6", "28.3k"))
    res["summary"] = {"margin_med_top_db": {r: next(d for d in res["runs"][r]["modes"] if (d["mode"], d["rate"]) == ("64-QAM 5/6", "28.3k"))["margin_med"] for r in RUNS},
                      "room_to_cap_db": {str(c): {r: c - res["runs"][r]["stats"]["top_sinr_med"] for r in RUNS} for c in CAPS},
                      "power_diff_db": b["power_db_med"] - a["power_db_med"], "sinr_diff_db": b["top_sinr_med"] - a["top_sinr_med"]}
    for run in RUNS:
        s = res["runs"][run]["stats"]
        md.append(f"\n- {run}: pooled 28.3k decoded bursts (n={s['pool28_n']}) payload SINR median {s['pool28_sinr_med']:.2f}, p10 {s['pool28_sinr_p10']:.2f} dB")
    md.append("\n## Summary numbers\n\n```\n" + json.dumps(res["summary"], indent=1) + "\n```\n")
    out = Path(__file__).parent
    (out / "item2_headroom.json").write_text(json.dumps(res, indent=1, default=float))
    (out / "item2_headroom.md").write_text("\n".join(md))
    print("\n".join(md))


if __name__ == "__main__":
    main()

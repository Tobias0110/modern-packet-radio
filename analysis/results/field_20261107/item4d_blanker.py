# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0059 item 4(d): impulse blanker on real impulse noise, paired per burst (same samples, with / without blanker).

    python3 -m analysis.results.field_20261107.item4d_blanker      (or: python3 analysis/results/field_20261107/item4d_blanker.py)

Reads bursts.csv (blanker + channel filter = final path) and bursts_noblanker.csv of every field run dir written by analysis.field_check
and compares them with the method of analysis.paired_compare_0056 (match_bursts / paired_stats / exact_sign_p: nearest start within
MATCH_TOL, discordant bursts, exact two-sided sign test). A burst that is missed by one variant counts as failed there.
PER and goodput per mode: analysis.field_check.mode_table / best_mode (goodput = user bytes x 8 over the airtime of a burst x (1 - PER),
gaps excluded; best mode = highest goodput with >= 3 bursts and PER <= 10 %). "agg" = the same definition summed over all modes
(total user bits delivered / total airtime of all payload bursts). Overloaded bursts (clip_frac > 1 %) are excluded as field_check does
(excl) and also reported with them included (incl).
"""
import csv
import json
import math
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
from analysis import field_check as FC, overload as OV, rx_v1  # noqa: E402
from analysis.paired_compare_0056 import paired_stats, summary_row  # noqa: E402
from modem import fec  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402

RES = REPO / "analysis" / "results"
OUT = Path(__file__).resolve().parent
RUNS_1107 = sorted(p.name for p in RES.glob("field_rec_rtlsdr_20261107T*") if (p / "bursts_noblanker.csv").exists())
MIN_IMP_1101 = 0.05          # 2026-11-01 runs with at least this many impulses/s
MODE_ID = {m["name"]: m["id"] for m in fec.MODES}


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return math.nan


def read_bursts(path):
    """bursts.csv -> list of records (paired_compare keys src/start/hdr/pay, field_check keys, header object)."""
    out = []
    for r in csv.DictReader(open(path)):
        hdr = r["hdr_ok"] == "True"
        has_pay = hdr and r["mode_name"] != ""
        pay_ok = {"True": True, "False": False}.get(r["pay_ok"])
        h = F.Header(mode=MODE_ID[r["mode_name"]], rate=F.RATE_LABELS.index(r["rate"]), length=int(r["length"])) if has_pay else None
        out.append({"src": "rec", "start": int(r["start"]), "hdr": int(hdr), "pay": (-1 if not has_pay else int(bool(pay_ok))),
                    "hdr_ok": hdr, "pay_ok": pay_ok, "header": h, "clip_frac": _f(r["clip_frac"]) if r.get("clip_frac", "") != "" else None,
                    "sinr_pay_db": _f(r["sinr_pay_db"]), "sinr_pay_pilot_db": _f(r["sinr_pay_pilot_db"]),
                    "mode": r["mode_name"], "rate": r["rate"], "length": r["length"], "snr_db": _f(r.get("snr_db")),
                    "sinr_hdr": _f(r["sinr_hdr_db"]), "sinr_pay": _f(r["sinr_pay_db"]), "sfo_ppm": None, "bit_errors": r["bit_errors"]})
    return out


def keep(bursts, exclude_overloaded):
    return FC.clean_bursts(bursts) if exclude_overloaded else bursts


def table_stats(bursts):
    """Per-mode table (field_check.mode_table), best mode (field_check.best_mode), PER and goodput over all payload bursts."""
    pb = [b for b in bursts if b["hdr_ok"] and b["header"] is not None and b["header"].has_payload]
    tab = FC.mode_table(pb)
    bits = air = 0.0
    for b in pb:
        h = b["header"]
        air += rx_v1.burst_samples(h) / F.FS
        bits += F.user_length(h.length) * 8 * bool(b["pay_ok"])
    best = FC.best_mode(tab)
    return {"payload_bursts": len(pb), "payload_ok": sum(bool(b["pay_ok"]) for b in pb),
            "per": 1 - sum(bool(b["pay_ok"]) for b in pb) / len(pb) if pb else None,
            "agg_goodput_kbps": bits / air / 1000 if air else None,
            "best": None if best is None else {k: best[k] for k in ("mode", "rate", "bursts", "per", "goodput_kbps")},
            "modes": {f"{t['mode']} @{t['rate']}": {"n": t["bursts"], "ok": t["payload_ok"], "per": t["per"], "gp": t["goodput_kbps"]} for t in tab}}


def compare_run(name, exclude):
    d = RES / name
    with_, without = (keep(read_bursts(d / f), exclude) for f in ("bursts.csv", "bursts_noblanker.csv"))
    st = paired_stats(with_, without)       # a = with blanker, b = without
    fc = json.load(open(d / "field_check.json"))
    bl = fc.get("blanker", {})
    row = {"run": name.replace("field_rec_rtlsdr_", ""), "impulses_per_s": bl.get("impulses_per_s"), "blanked_fraction": bl.get("blanked_fraction"),
           "detected": st["detected"], "only_with": st["only_a"], "only_without": st["only_b"],
           "with": table_stats(with_), "without": table_stats(without)}
    for what in ("hdr", "pay"):
        s = st[what]
        row[what] = {"rescued": s["a_only"], "lost": s["b_only"], "both_ok": s["both_ok"], "p": s["p"]}
    row["moving"] = (fc.get("position") or {}).get("state")
    return row


def pool(rows):
    """Pooled discordant counts and sign test over runs (pairs are independent bursts)."""
    from analysis.paired_compare_0056 import exact_sign_p
    out = {}
    for what in ("hdr", "pay"):
        r, l = sum(x[what]["rescued"] for x in rows), sum(x[what]["lost"] for x in rows)
        out[what] = {"rescued": r, "lost": l, "p": exact_sign_p(r, l)}
    return out


def gp(t):
    return "-" if not t or t["best"] is None else f"{t['best']['goodput_kbps']:.1f} ({t['best']['mode']})"


def md_table(rows):
    L = ["| run | imp/s | blanked % | rescued hdr/pay | lost hdr/pay | p (pay) | PER with / without % | best-mode kbit/s with | without | agg kbit/s with / without |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        w, wo = r["with"], r["without"]
        per = lambda t: "-" if t["per"] is None else f"{100 * t['per']:.1f}"  # noqa: E731
        L.append(f"| {r['run']} | {r['impulses_per_s']:.2f} | {100 * r['blanked_fraction']:.3f} | {r['hdr']['rescued']}/{r['pay']['rescued']} | "
                 f"{r['hdr']['lost']}/{r['pay']['lost']} | {r['pay']['p']:.3g} | {per(w)} / {per(wo)} | {gp(w)} | {gp(wo)} | "
                 f"{w['agg_goodput_kbps']:.2f} / {wo['agg_goodput_kbps']:.2f} |")
    return L


def main():
    runs_1101 = []
    for p in sorted(RES.glob("field_rec_rtlsdr_20261101T*")):
        if (p / "bursts_noblanker.csv").exists():
            b = json.load(open(p / "field_check.json")).get("blanker", {})
            if (b.get("impulses_per_s") or 0) >= MIN_IMP_1101:
                runs_1101.append(p.name)
    res = {}
    for excl in (True, False):
        key = "excl_overloaded" if excl else "incl_overloaded"
        a = [compare_run(n, excl) for n in RUNS_1107]
        b = [compare_run(n, excl) for n in runs_1101]
        res[key] = {"2026-11-07": a, "2026-11-01": b, "pooled_1107": pool(a), "pooled_1101": pool(b)}
    json.dump(res, open(OUT / "item4d_blanker.json", "w"), indent=1, default=float)
    L = ["# Item 4(d): impulse blanker on real impulse noise (task 0059)", "",
         "Paired per burst on the same samples: with = bursts.csv (blanker + channel filter, final path), without = bursts_noblanker.csv "
         "(channel filter, no blanker). Method: `analysis.paired_compare_0056` (match by start within 200 samples, a burst missed by one "
         "variant counts as failed there, exact two-sided sign test on the discordant payload bursts). Rescued = payload fails without, "
         "passes with; lost = the reverse. PER = over all payload bursts. Goodput as `field_check` prints it: user bytes x 8 over the burst "
         "airtime x (1 - PER), gaps excluded; best mode = highest goodput with >= 3 bursts and PER <= 10 % (`analysis.field_check.best_mode`); "
         "agg = same definition summed over all modes (user bits delivered / airtime of all payload bursts, a mix of the ladder modes, "
         "so only comparable between the two columns). Generated by `item4d_blanker.py`.", ""]
    for key, title in (("excl_overloaded", "Overloaded bursts excluded (as field_check does)"), ("incl_overloaded", "Overloaded bursts included")):
        L += [f"## {title}", "", "### 2026-11-07 (all 7 runs)", ""] + md_table(res[key]["2026-11-07"])
        pl = res[key]["pooled_1107"]
        L += ["", f"Pooled: payload rescued {pl['pay']['rescued']}, lost {pl['pay']['lost']}, p = {pl['pay']['p']:.3g}; header rescued "
              f"{pl['hdr']['rescued']}, lost {pl['hdr']['lost']}, p = {pl['hdr']['p']:.3g}.", "",
              f"### 2026-11-01 runs with >= {MIN_IMP_1101} impulses/s", ""] + md_table(res[key]["2026-11-01"])
        pl = res[key]["pooled_1101"]
        L += ["", f"Pooled: payload rescued {pl['pay']['rescued']}, lost {pl['pay']['lost']}, p = {pl['pay']['p']:.3g}; header rescued "
              f"{pl['hdr']['rescued']}, lost {pl['hdr']['lost']}, p = {pl['hdr']['p']:.3g}.", ""]
    open(OUT / "item4d_blanker.md", "w").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0039 item 4 on real recordings: the sample-clock grid proposal against today's grid, and the measured sfo_ppm.
    python3 -m analysis.sclock_field [recordings ...] [--jobs N] [--window 10] [--out analysis/results/sclock_field_20261031]
Every rec_*.cf32 of the recordings folder (default: all, RTL-SDR and HackRF; the Lime loopback rehearsals are not air recordings) is decoded in
windows on the final field path (blanker + channel-select filter + in-channel retry, burst search v2) twice in the same worker task:
rx_v1.SFO_GRID = "full" (today: +-90 ppm step 15, skipped below 30 pilots) and "proposal" (no search below 1000 symbols, else +-60 ppm step 30).
Per burst with a payload stage: recording, device, mode, rate, symbols (training + payload), pilots, sfo_ppm of both grids, payload OK of both.
Output: summary.md, results.json (distributions and counts), bursts.json.gz (columns, small).
"""
import argparse
import gzip
import json
import time
from pathlib import Path

import numpy as np

from modem import fec
from modem.parallel import add_jobs_argument, pmap
from sounder import frame_v1 as F

from . import field_check as FC, rx_v1
from . import rx_v1_eq as EQ

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "analysis" / "results" / "sclock_field_20261031"
GRIDS = ("full", "proposal")
LONG = 1000          # symbols (training + payload): the proposal's skip threshold
_STAT = {"cpu": 0.0, "trains": 0}
_PATCHED = []


def _patch():
    """Idempotent, per worker process: receive() adds sfo_ppm / n_sym / n_pil to every burst with a payload stage; payload_stage CPU and EQ.train calls are counted."""
    if _PATCHED:
        return
    recv, ps, tr = rx_v1.receive, rx_v1.payload_stage, EQ.train

    def receive(*a, **k):
        bs = recv(*a, **k)
        for b in bs:
            p = b.get("pay")
            if p is not None:
                b["sfo_ppm"], b["n_sym"], b["n_pil"] = float(p["sfo_ppm"]), len(p["mask"]) + F.TRAIN_LEN, int(np.sum(p["mask"]))
        return bs

    def stage(*a, **k):
        t = time.process_time()
        try:
            return ps(*a, **k)
        finally:
            _STAT["cpu"] += time.process_time() - t

    def train(*a, **k):
        _STAT["trains"] += 1
        return tr(*a, **k)
    rx_v1.receive, rx_v1.payload_stage, EQ.train = receive, stage, train
    _PATCHED.append(1)


def work(task):
    """Worker: (info, i, k, w) -> {grid: (window index, bursts with a payload stage, window CPU s, payload-stage CPU s, trainings)}."""
    _patch()
    info, i, k, w = task
    out = {}
    try:
        for g in GRIDS:
            rx_v1.SFO_GRID = g
            _STAT.update(cpu=0.0, trains=0)
            t = time.process_time()
            r = FC.decode_window_m(("v2", (info, i, k, w, True, True, False)))
            cpu = time.process_time() - t
            bs = [{key: b[key] for key in ("start", "hdr_ok", "pay_ok", "sfo_ppm", "n_sym", "n_pil")} | {"mode": fec.MODES[b["header"].mode]["name"], "rate": F.RATE_LABELS[b["header"].rate]}
                  for b in r[4] if "sfo_ppm" in b]
            allb = [{"start": b["start"], "hdr_ok": b["hdr_ok"]} for b in r[4]]
            out[g] = (r[0], bs, allb, cpu, _STAT["cpu"], _STAT["trains"])
    finally:
        rx_v1.SFO_GRID = "full"
    return out


def stats(v):
    v = np.asarray(v, float)
    if not len(v):
        return {"n": 0}
    return {"n": int(len(v)), "median": float(np.median(v)), "p1": float(np.percentile(v, 1)), "p99": float(np.percentile(v, 99)),
            "min": float(v.min()), "max": float(v.max())}


def pair(a, b):
    """Index of the burst of b with the same start (within DEDUP_SAMPLES) for every burst of a (None if missing)."""
    sb = np.array([x["start"] for x in b])
    res = []
    for x in a:
        j = int(np.argmin(np.abs(sb - x["start"]))) if len(sb) else -1
        res.append(j if j >= 0 and abs(sb[j] - x["start"]) < FC.DEDUP_SAMPLES else None)
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("recordings", nargs="*", type=Path)
    ap.add_argument("--window", type=float, default=10.0)
    ap.add_argument("--out", type=Path, default=OUT)
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    recs = a.recordings or sorted((REPO / "recordings").glob("rec_*.cf32"))
    t0 = time.time()
    w = int(a.window * F.FS)
    tasks, owner, infos = [], [], {}
    for r in recs:
        g = FC.meta_global(r)["global"]
        info = FC.file_info(r, g, g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0)))
        infos[r.stem] = {"device": info["device"], "ppm_setting": g.get("sounder:ppm"), "duration_s": g.get("sounder:duration_s")}
        nout = int(np.ceil(info["n"] * info["p"] / info["q"]))
        for i, k in enumerate(range(0, nout, w)):
            tasks.append((info, i, k, w))
            owner.append(r.stem)
    parts = pmap(work, tasks, jobs=a.jobs)
    cols = {k: [] for k in ("rec", "mode", "rate", "n_sym", "n_pil", "sfo_full", "sfo_prop", "ok_full", "ok_prop")}
    names, per_rec, cpu = [], {}, {g: {"window_s": 0.0, "payload_s": 0.0, "trains": 0} for g in GRIDS}
    for r in recs:
        ps = [p for p, o in zip(parts, owner) if o == r.stem]
        bs = {}
        for g in GRIDS:
            bs[g] = FC.merge_bursts([(p[g][0], p[g][1], None) for p in ps])
            for p in ps:
                cpu[g]["window_s"] += p[g][3]
                cpu[g]["payload_s"] += p[g][4]
                cpu[g]["trains"] += p[g][5]
        nb = {g: len(FC.merge_bursts([(p[g][0], p[g][2], None) for p in ps])) for g in GRIDS}
        j = pair(bs["full"], bs["proposal"])
        names.append(r.stem)
        n_unp = 0
        for x, jj in zip(bs["full"], j):
            if jj is None:
                n_unp += 1
                continue
            y = bs["proposal"][jj]
            for key, val in (("rec", len(names) - 1), ("mode", x["mode"]), ("rate", x["rate"]), ("n_sym", x["n_sym"]), ("n_pil", x["n_pil"]),
                             ("sfo_full", round(x["sfo_ppm"], 2)), ("sfo_prop", round(y["sfo_ppm"], 2)), ("ok_full", int(bool(x["pay_ok"]))),
                             ("ok_prop", int(bool(y["pay_ok"])))):
                cols[key].append(val)
        per_rec[r.stem] = {"bursts_all": nb, "payload_stage": {g: len(bs[g]) for g in GRIDS}, "unpaired_full": n_unp}
        print(r.stem, infos[r.stem]["device"], per_rec[r.stem], flush=True)
    res = analyse(cols, names, infos, per_rec, cpu)
    res |= {"recordings": len(recs), "windows": len(tasks), "window_s": a.window, "jobs": a.jobs, "wall_s": time.time() - t0}
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "results.json").write_text(json.dumps(res, indent=1, default=float))
    with gzip.open(a.out / "bursts.json.gz", "wt") as f:
        json.dump({"recordings": names, "columns": cols, "note": "one row per burst with a payload stage (paired by start); sfo in ppm; ok = payload OK"}, f, separators=(",", ":"))
    (a.out / "summary.md").write_text(render(res))
    print("wrote", a.out, f"wall {time.time() - t0:.0f} s")


def analyse(cols, names, infos, per_rec, cpu):
    c = {k: np.array(v) for k, v in cols.items()}
    dev = np.array([infos[names[i]]["device"] for i in c["rec"]]) if len(c["rec"]) else np.array([])
    est = c["n_pil"] >= rx_v1.SFO_MIN_PILOTS            # full grid estimated the offset
    long_ = est & (c["n_sym"] >= LONG)
    short = est & (c["n_sym"] < LONG)
    okl = long_ & (c["ok_full"] == 1)

    def beyond(m):
        s = np.abs(c["sfo_full"][m])
        return {"n": int(m.sum()), "gt45": int(np.sum(s > 45)), "gt60": int(np.sum(s > 60)), "at_edge_ge85": int(np.sum(s >= 85))}

    def block(m):
        return {"sfo_long": stats(c["sfo_full"][m & long_]), "sfo_long_payload_ok": stats(c["sfo_full"][m & okl]),
                "sfo_short": stats(c["sfo_full"][m & short]), "sfo_short_payload_ok": stats(c["sfo_full"][m & short & (c["ok_full"] == 1)]), "beyond_long": beyond(m & long_), "beyond_short": beyond(m & short),
                "beyond_long_ok": beyond(m & okl), "beyond_short_ok": beyond(m & short & (c["ok_full"] == 1))}

    def okcounts(m):
        return {"payload_bursts": int(m.sum()), "ok_full": int(c["ok_full"][m].sum()), "ok_prop": int(c["ok_prop"][m].sum()),
                "only_full": int(np.sum(m & (c["ok_full"] == 1) & (c["ok_prop"] == 0))), "only_prop": int(np.sum(m & (c["ok_full"] == 0) & (c["ok_prop"] == 1)))}
    allm = np.ones(len(c["rec"]), bool)
    res = {"per_device": {}, "per_recording": {}, "totals": {}, "cpu": cpu, "recordings_info": infos, "bursts_per_recording": per_rec}
    for d in sorted(set(dev)):
        res["per_device"][d] = block(dev == d) | okcounts(dev == d)
    for i, n in enumerate(names):
        m = c["rec"] == i
        res["per_recording"][n] = {"device": infos[n]["device"], "ppm_setting": infos[n]["ppm_setting"]} | block(m) | okcounts(m)
    res["totals"] = block(allm) | okcounts(allm) | {"not_estimated_below_30_pilots": int(np.sum(~est)), "estimated_short": int(short.sum()), "estimated_long": int(long_.sum())}
    # sfo of the proposal on long bursts against the full grid (difference), and the skipped ones
    both = long_ & (c["n_sym"] >= LONG)
    d = c["sfo_prop"][both] - c["sfo_full"][both]
    res["proposal_vs_full_long"] = {"diff_ppm": stats(np.abs(d)) | {"mean_abs": float(np.mean(np.abs(d))) if len(d) else None},
                                    "n_prop_zero_skip_short": int(np.sum(short & (c["sfo_prop"] == 0)))}
    only = []
    for i in np.flatnonzero((c["ok_full"] != c["ok_prop"])):
        only.append({"recording": names[c["rec"][i]], "only_in": "full" if c["ok_full"][i] else "proposal", "mode": c["mode"][i].item() if hasattr(c["mode"][i], "item") else c["mode"][i],
                     "rate": str(c["rate"][i]), "n_sym": int(c["n_sym"][i]), "sfo_full": float(c["sfo_full"][i]), "sfo_prop": float(c["sfo_prop"][i])})
    res["only_one"] = only
    res["by_mode"] = {}
    for mode in sorted(set(c["mode"].tolist())):
        res["by_mode"][str(mode)] = okcounts(c["mode"] == mode) | {"n_sym_median": float(np.median(c["n_sym"][c["mode"] == mode]))}
    return res


def f(x, k="median"):
    return f"{x[k]:+.1f}" if x.get("n") else "-"


def render(r):
    L = ["# Sample-clock grid proposal on real recordings (task 0039 item 4)", "",
         f"{r['recordings']} recordings, {r['windows']} windows of {r['window_s']:g} s, final field path, burst search v2, `--jobs {r['jobs']}`, wall {r['wall_s']:.0f} s. "
         "Full = today (+-90 ppm step 15, search skipped below 30 pilots); proposal = no search below 1000 symbols, else +-60 ppm step 30. "
         "sfo = `sfo_ppm` of the full grid (positive: receiver clock fast). long = >= 1000 symbols, short = < 1000 symbols (both with >= 30 pilots, i.e. estimated). "
         "**OK** = payload decoded (the estimate is trustworthy); attempted-but-failed bursts give edge values (+-90) because the grid has no minimum to find, so they are listed separately.", "",
         "## Per device, payload-OK bursts", "",
         "| device | long n | median | p1 | p99 | min | max | >45 | >60 | short n | short median | short min / max | short >45 / >60 | all attempted long n | attempted long >45 / >60 / at edge (>=85) |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for d, x in r["per_device"].items():
        s, sh, b = x["sfo_long_payload_ok"], x["sfo_short_payload_ok"], x["beyond_long"]
        L.append(f"| {d} | {s['n']} | {f(s)} | {f(s, 'p1')} | {f(s, 'p99')} | {f(s, 'min')} | {f(s, 'max')} | {x['beyond_long_ok']['gt45']} | {x['beyond_long_ok']['gt60']} | "
                 f"{sh['n']} | {f(sh)} | {f(sh, 'min')} / {f(sh, 'max')} | {x['beyond_short_ok']['gt45']} / {x['beyond_short_ok']['gt60']} | {b['n']} | {b['gt45']} / {b['gt60']} / {b['at_edge_ge85']} |")
    t = r["totals"]
    L += ["", f"Payload bursts (paired): {t['payload_bursts']}, of which not estimated by the full grid (< 30 pilots): {t['not_estimated_below_30_pilots']}, estimated short {t['estimated_short']}, long {t['estimated_long']}. "
          f"Payload OK full {t['ok_full']}, proposal {t['ok_prop']}; only in full {t['only_full']}, only in proposal {t['only_prop']}.", "",
          "## Per recording, payload-OK bursts", "",
          "| recording | device | RTL ppm setting | long n | median | p1 | p99 | min | max | >45 | >60 | short n | short min / max | attempted long n / >45 / at edge | payload OK full / proposal | only full / only prop |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for n, x in r["per_recording"].items():
        s, sh, b = x["sfo_long_payload_ok"], x["sfo_short_payload_ok"], x["beyond_long"]
        L.append(f"| {n} | {x['device']} | {x['ppm_setting']} | {s['n']} | {f(s)} | {f(s, 'p1')} | {f(s, 'p99')} | {f(s, 'min')} | {f(s, 'max')} | {x['beyond_long_ok']['gt45']} | {x['beyond_long_ok']['gt60']} | "
                 f"{sh['n']} | {f(sh, 'min')} / {f(sh, 'max')} | {b['n']} / {b['gt45']} / {b['at_edge_ge85']} | {x['ok_full']} / {x['ok_prop']} | {x['only_full']} / {x['only_prop']} |")
    L += ["", "## By mode", "", "| mode | payload bursts | median symbols | OK full | OK proposal | only full | only proposal |", "|---|---|---|---|---|---|---|"]
    for m, x in r["by_mode"].items():
        L.append(f"| {m} | {x['payload_bursts']} | {x['n_sym_median']:.0f} | {x['ok_full']} | {x['ok_prop']} | {x['only_full']} | {x['only_prop']} |")
    cf, cp = r["cpu"]["full"], r["cpu"]["proposal"]
    L += ["", "## CPU (sum over all windows and workers; one box core is about half a PC core)", "",
          "| grid | window decode s | payload stage s | EQ.train calls (all) |", "|---|---|---|---|",
          f"| full | {cf['window_s']:.0f} | {cf['payload_s']:.1f} | {cf['trains']} |",
          f"| proposal | {cp['window_s']:.0f} | {cp['payload_s']:.1f} | {cp['trains']} |",
          f"| ratio | {cp['window_s'] / cf['window_s']:.3f} | {cp['payload_s'] / max(cf['payload_s'], 1e-9):.3f} | {cp['trains'] / max(cf['trains'], 1):.3f} |", "",
          "## Bursts decoded in one grid only", ""]
    L += [f"* {o['recording']}: only in {o['only_in']}, {o['mode']} {o['rate']}, {o['n_sym']} symbols, sfo full {o['sfo_full']:+.1f} / proposal {o['sfo_prop']:+.1f}" for o in r["only_one"]] or ["none"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    main()

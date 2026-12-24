# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0056 items 1-3: paired comparison of receiver variants on the same samples, per burst.

    python3 -m analysis.paired_compare_0056 --part field     [--recordings recordings] [--only STEM,..] [--variants ..] [--out DIR] [--jobs N]
    python3 -m analysis.paired_compare_0056 --part excerpts  [--variants ..]
    python3 -m analysis.paired_compare_0056 --part scan      [--pair rec,full] [--ppm 10]   clock-offset scan on the discordant bursts (item 2b)
    python3 -m analysis.paired_compare_0056 --part interf    [--seconds 20 --chunks 10 --bursts 60]   interference set (item 3)
    python3 -m analysis.paired_compare_0056 --part stats     [--pairs rec:full,control:full,..]   tables from the per-burst files

Variants (VARIANTS; "full" is the receiver default and the reference, nothing in rx_v1 / rx_v1_search is changed, the variants are patched in
per task inside the worker and reset for the next one):
  full      rx_v1.SFO_GRID = "full" (13 points, +-90 ppm step 15, parabolic refinement)
  rec       "rec" (5 points + 2-point refinement below 20 000 symbols)
  control   the full grid shifted by +7.5 ppm (every estimate is an equally good, different one): the noise floor of any estimator change
  fused     search stream = every 4th sample of the channel-filtered signal (idle-load study: the 125-tap channel filter as the decimator)
  gateB / gateD / fused+gateB / fused+gateD   the coherent pre-gate of analysis.idle_load_0054 (GATES) in front of the search of every power edge
  fullcf    (excerpts only) the plain excerpt receiver with the channel filter in front: the reference of the fused / gated variants there
  scan:+d   the full grid with d ppm added to every estimate (item 2b)
Field path: analysis.field_check.decode_window with blanker=True, cfilter=True, compare=False (as analysis.clock_grid_field_0054). Excerpt path:
tools.make_excerpts (to_baseband, then rx_v1.receive; the channel filter only for the cf variants).

Per-burst records (bursts_<part>.csv.gz, one row per variant and burst): variant, src (recording or excerpt), start (sample at 226.4 kS/s), hdr
(0/1), pay (1 = payload CRC ok, 0 = failed, -1 = no payload), mode, rate, length, snr_db (burst power over the run's noise power, 34 kHz), sinr_hdr
(dB), sinr_pay (dB, pilot-based when the payload SINR is missing), sfo_ppm (estimate of the payload stage), bit_errors (channel bit errors of the
payload after decoding, the decoder margin the receiver exposes). Matching of two variants: same src, nearest start within MATCH_TOL samples.
"""
import argparse
import csv
import gzip
import json
import sys
import time
from pathlib import Path

import numpy as np
from scipy.stats import binomtest

from modem import fec
from modem.parallel import add_jobs_argument, default_jobs, pmap, pmap_iter
from sounder import frame_v1 as F

from . import channel_filter as CF, field_check as FC, rx_v1, rx_v1_search as RS

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "analysis" / "results" / "paired_compare_0056"
EXCERPTS = REPO / "tests" / "data" / "excerpts"
MATCH_TOL = 200            # samples (0.9 ms) between the starts of one burst seen by two variants; bursts are at least 10 000 samples long
CONTROL_SHIFT = 7.5        # ppm
FIELDS = ["variant", "src", "start", "hdr", "pay", "mode", "rate", "length", "snr_db", "sinr_hdr", "sinr_pay", "sfo_ppm", "bit_errors"]

# variant name -> settings. grid: rx_v1 grid name (or "control"); front: "base" | "fused"; gate: None | "B" | "D"; cf: excerpt path with the channel filter
VARIANTS = {
    "full": {"grid": "full"}, "rec": {"grid": "rec"}, "control": {"grid": "control"},
    "fullcf": {"grid": "full", "cf": True},
    "fused": {"grid": "full", "front": "fused", "cf": True},
    "gateB": {"grid": "full", "gate": "B", "cf": True}, "gateD": {"grid": "full", "gate": "D", "cf": True},
    "fused+gateB": {"grid": "full", "front": "fused", "gate": "B", "cf": True},
    "fused+gateD": {"grid": "full", "front": "fused", "gate": "D", "cf": True},
}
FIELD_VARIANTS = ("full", "rec", "control", "fused", "fused+gateB", "fused+gateD")
EXCERPT_VARIANTS = ("full", "rec", "control", "fullcf", "fused", "fused+gateB", "fused+gateD")


# ---------------------------------------------------------------- the pairing statistic (pure functions)
def exact_sign_p(b, c):
    """Two-sided exact sign test (McNemar's exact form): b, c = the two kinds of discordant pairs."""
    n = b + c
    return 1.0 if n == 0 else float(min(1.0, binomtest(min(b, c), n, 0.5, alternative="two-sided").pvalue))


def match_bursts(a, b, tol=MATCH_TOL):
    """Pairs two burst lists (dicts with "src" and "start"): per src, each A burst takes the nearest unused B burst within tol samples.
    Returns (pairs [(a, b)], only_a, only_b). Bursts of the two lists are sorted by start inside the function."""
    by = {}
    for x in b:
        by.setdefault(x["src"], []).append(x)
    for v in by.values():
        v.sort(key=lambda r: r["start"])
    used, pairs, only_a = set(), [], []
    for x in sorted(a, key=lambda r: (r["src"], r["start"])):
        best, bd = None, tol + 1
        for y in by.get(x["src"], ()):
            d = abs(y["start"] - x["start"])
            if d < bd and id(y) not in used:
                best, bd = y, d
            elif y["start"] - x["start"] > tol:
                break
        if best is None:
            only_a.append(x)
        else:
            used.add(id(best))
            pairs.append((x, best))
    only_b = [y for y in b if id(y) not in used]
    return pairs, only_a, only_b


def _ok(r, what):
    if r is None:
        return False
    return bool(r["hdr"]) if what == "hdr" else r["pay"] == 1


def paired_stats(a, b, tol=MATCH_TOL):
    """Paired comparison of variant A and variant B on the same samples. a, b: lists of burst records (src, start, hdr, pay, ...).
    A burst seen by one variant only counts as failed in the other. Returns a dict: detected (bursts of either variant), matched, only_a,
    only_b, per what in ("hdr", "pay"): both_ok, a_only (A ok, B fail), b_only, totals ok_a / ok_b, discordant, p (exact two-sided sign test),
    share_detected = discordant / detected bursts, share_pass = discordant / bursts that pass in either variant; and the discordant lists."""
    pairs, oa, ob = match_bursts(a, b, tol)
    allp = pairs + [(x, None) for x in oa] + [(None, y) for y in ob]
    out = {"n_a": len(a), "n_b": len(b), "matched": len(pairs), "only_a": len(oa), "only_b": len(ob), "detected": len(allp)}
    for what in ("hdr", "pay"):
        both = ao = bo = 0
        disc_a, disc_b = [], []
        for x, y in allp:
            ka, kb = _ok(x, what), _ok(y, what)
            if ka and kb:
                both += 1
            elif ka:
                ao += 1
                disc_a.append((x, y))
            elif kb:
                bo += 1
                disc_b.append((x, y))
        d = ao + bo
        passes = both + d
        out[what] = {"both_ok": both, "a_only": ao, "b_only": bo, "ok_a": both + ao, "ok_b": both + bo, "discordant": d, "p": exact_sign_p(ao, bo),
                     "share_detected": d / len(allp) if allp else 0.0, "share_pass": d / passes if passes else 0.0,
                     "discordant_a_only": disc_a, "discordant_b_only": disc_b}
    return out


def summary_row(stats):
    """Plain numbers of paired_stats (no burst lists) for results.json."""
    return {k: ({kk: vv for kk, vv in v.items() if not kk.startswith("discordant_")} if isinstance(v, dict) else v) for k, v in stats.items()}


def discordant_table(stats, name_a, name_b):
    """Rows for the table of discordant payload bursts: src, start, which variant passed, and the two records' measurements."""
    rows = []
    for tag, lst in ((f"{name_a} ok / {name_b} fail", stats["pay"]["discordant_a_only"]), (f"{name_b} ok / {name_a} fail", stats["pay"]["discordant_b_only"])):
        for x, y in lst:
            r = x or y
            rows.append({"which": tag, "src": r["src"], "start": r["start"], "mode": r["mode"], "rate": r["rate"], "length": r["length"],
                         "snr_db": r["snr_db"], "sinr_hdr": r["sinr_hdr"],
                         f"sinr_pay_{name_a}": x["sinr_pay"] if x else None, f"sinr_pay_{name_b}": y["sinr_pay"] if y else None,
                         f"sfo_{name_a}": x["sfo_ppm"] if x else None, f"sfo_{name_b}": y["sfo_ppm"] if y else None,
                         f"biterr_{name_a}": x["bit_errors"] if x else None, f"biterr_{name_b}": y["bit_errors"] if y else None})
    return rows


# ---------------------------------------------------------------- variants: patches inside the worker
_ORIG = {"cgs": rx_v1.clock_grid_search, "decimate": RS.decimate, "search_edge": RS.search_edge, "payload_stage": rx_v1.payload_stage}
_IL = None


def _il():
    global _IL
    if _IL is None:
        from . import idle_load_0054 as IL
        _IL = IL
    return _IL


def _cgs(grid, cost, n_sym):
    """rx_v1.clock_grid_search plus "control" (full grid shifted by CONTROL_SHIFT) and "scan:+d" (full grid estimate plus d ppm)."""
    if grid == "control":
        g = np.arange(-rx_v1.SFO_RANGE, rx_v1.SFO_RANGE + 1, rx_v1.SFO_STEP, dtype=float) + CONTROL_SHIFT
        c = np.array([cost(e) for e in g])
        i = int(np.argmin(c))
        return (rx_v1._parab(c[i - 1], c[i], c[i + 1], g[i], rx_v1.SFO_STEP) if 0 < i < len(g) - 1 else float(g[i])), len(g)
    if isinstance(grid, str) and grid.startswith("scan:"):
        eps, n = _ORIG["cgs"]("full", cost, n_sym)
        return eps + float(grid[5:]), n
    return _ORIG["cgs"](grid, cost, n_sym)


def _payload_stage(y, rec, h, md):
    ps = _ORIG["payload_stage"](y, rec, h, md)
    if ps is not None:
        rec["sfo_ppm"] = float(ps["sfo_ppm"])
    return ps


def _gated(gate_key):
    IL = _il()
    gate = IL.GATES[gate_key]

    def search_edge(z, z0, edge, *a, **k):
        """Gate of analysis.idle_load_0054.search_edge (ranking, then the coherent pre-gate on every ranked hypothesis); the search of
        rx_v1_search runs only if the gate's peak reaches the threshold (or the gate cannot be evaluated near the stream ends)."""
        if z0 == 0:
            c = int(round((edge + RS.RRC_DELAY) / RS.D))
            rk = RS.rank_hypotheses(z, 0, int(round(edge / RS.D)))
            if rk is not None:
                hyps = list(dict.fromkeys(rk[0][:RS.TOP_K] + [rk[2]]))
                stats = [IL.gate_stat(z, c, RS.HYPOTHESES[h], gate, IL.Counters()) for h in hyps]
                if all(s is not None for s in stats) and max(stats) < gate["thr"]:
                    return None
        return _ORIG["search_edge"](z, z0, edge, *a, **k)
    return search_edge


def apply_variant(name):
    """Sets every patch for variant `name` (and removes those of the previous one) in this process."""
    v = VARIANTS[name] if name in VARIANTS else {"grid": name}
    rx_v1.SFO_GRID = v["grid"]
    rx_v1.clock_grid_search = _cgs
    rx_v1.payload_stage = _payload_stage
    RS.decimate = (lambda y: np.asarray(y)[::RS.D]) if v.get("front") == "fused" else _ORIG["decimate"]
    RS.search_edge = _gated(v["gate"]) if v.get("gate") else _ORIG["search_edge"]


def record(b, src, pn):
    """Compact per-burst record from a burst dict of rx_v1.receive / field_check (power: mean power over the burst, noise power pn)."""
    h = b["header"] if b["hdr_ok"] else None
    pw = b.get("power")
    sinr = b.get("sinr_pay_db")
    if sinr is None or not np.isfinite(sinr):
        sinr = b.get("sinr_pay_pilot_db")
    fin = lambda v: None if v is None or not np.isfinite(v) else round(float(v), 2)   # noqa: E731
    pay = -1 if h is None or not h.has_payload else int(bool(b.get("pay_ok")))
    return {"src": src, "start": int(b["start"]), "hdr": int(bool(b["hdr_ok"])), "pay": pay,
            "mode": fec.MODES[h.mode]["name"] if h is not None and h.has_payload else "", "rate": F.RATE_LABELS[h.rate] if h is not None and h.has_payload else "",
            "length": h.length if h is not None else None,
            "snr_db": fin(rx_v1.db((pw - pn) / pn)) if (h is not None and pw is not None and pn > 0 and pw > pn) else None,
            "sinr_hdr": fin(b.get("sinr_hdr_db")), "sinr_pay": fin(sinr), "sfo_ppm": fin(b.get("sfo_ppm")),
            "bit_errors": b.get("bit_errors")}


# ---------------------------------------------------------------- field recordings and excerpts
def field_task(task):
    """Pool worker: one window of one recording for one variant (field path)."""
    vname, rec_i, info, i, k, w = task
    apply_variant(vname)
    r = FC.decode_window((info, i, k, w, True, True, False))
    return vname, rec_i, r


def recordings(root, only=None):
    out = []
    for p in sorted(Path(root).glob("rec_*")):
        if p.suffix in (".cf32", ".cu8") and p.with_suffix(".sigmf-meta").exists() and (not only or p.stem in only):
            out.append(p)
    return out


def run_field(paths, variants, jobs, window_s=10.0, only_windows=None, log=print, max_windows=None):
    """Decodes every window of every recording with every variant. Returns {variant: [records]}. only_windows: {rec_index: {window index}}."""
    w = int(window_s * F.FS)
    infos, tasks = [], []
    for ri, path in enumerate(paths):
        g = FC.meta_global(path)["global"]
        info = FC.file_info(path, g, g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0)))
        infos.append(info)
        nout = int(np.ceil(info["n"] * info["p"] / info["q"]))
        for i, k in enumerate(range(0, nout, w)):
            if (only_windows is None or i in only_windows.get(ri, ())) and (max_windows is None or i < max_windows):
                tasks += [(v, ri, info, i, k, w) for v in variants]
    parts = {}
    t0 = time.time()
    for n, (_, (vname, ri, r)) in enumerate(pmap_iter(field_task, tasks, jobs)):
        parts.setdefault((vname, ri), []).append(r)
        if n % 200 == 0:
            log(f"  {n + 1}/{len(tasks)} windows, {time.time() - t0:.0f} s", flush=True)
    res = {v: [] for v in variants}
    for (vname, ri), ps in parts.items():
        fin = FC.merge_bursts([(p[0], p[4], p[2]) for p in ps])
        pn = FC.noise_power(ps)
        res[vname] += [record(b, paths[ri].name, pn) for b in fin]
    return res


def excerpt_task(task):
    """Pool worker: one excerpt for one variant (the plain receiver of the excerpt test, channel filter in front for the cf variants)."""
    vname, meta_path = task
    sys.path.insert(0, str(REPO / "tools"))
    import make_excerpts as M
    g = json.loads(Path(meta_path).read_text())["global"]
    data = Path(meta_path).parent / g["core:dataset"]
    if not data.exists():
        return vname, None, []
    apply_variant(vname)
    x = M.read_samples(data, g)
    y = M.to_baseband(x, g["core:sample_rate"], g["excerpt:signal_offset_hz"])
    pn = g.get("excerpt:noise_power_run")
    h = M.signal.firwin(257, M.CHANNEL_HZ, fs=F.FS)
    cum = np.r_[0, np.cumsum(np.abs(M.signal.oaconvolve(y, h, mode="same")) ** 2, dtype=np.float64)]
    yy = CF.apply(y) if VARIANTS.get(vname, {}).get("cf") else y
    out = []
    for b in rx_v1.receive(yy):
        if b["hdr_ok"]:
            e = min(b["start"] + rx_v1.burst_samples(b["header"]), len(cum) - 1)
            b["power"] = float((cum[e] - cum[b["start"]]) / (e - b["start"])) if 0 <= b["start"] < e else None
        out.append(record(b, data.name, pn or 0.0))
    return vname, data.name, out


def run_excerpts(variants, jobs):
    metas = sorted(EXCERPTS.glob("*.sigmf-meta"))
    res = {v: [] for v in variants}
    for vname, _, recs in pmap(excerpt_task, [(v, str(m)) for m in metas for v in variants], jobs):
        res[vname] += recs
    return res


# ---------------------------------------------------------------- per-burst files
def write_bursts(res, path):
    with gzip.open(path, "wt", newline="") as fh:
        w = csv.DictWriter(fh, FIELDS)
        w.writeheader()
        for v, recs in res.items():
            for r in recs:
                w.writerow({"variant": v} | {k: ("" if r[k] is None else r[k]) for k in FIELDS[1:]})


def read_bursts(path):
    res = {}
    num = {"start": int, "hdr": int, "pay": int, "length": int, "snr_db": float, "sinr_hdr": float, "sinr_pay": float, "sfo_ppm": float, "bit_errors": int}
    with gzip.open(path, "rt", newline="") as fh:
        for row in csv.DictReader(fh):
            r = {k: (None if row[k] == "" else num[k](row[k])) if k in num else row[k] for k in FIELDS[1:]}
            res.setdefault(row["variant"], []).append(r)
    return res


# ---------------------------------------------------------------- tables
def stats_md(title, pairs_stats):
    """pairs_stats: {(A, B): paired_stats}. Markdown table of the payload and header discordance."""
    L = [f"### {title}", "", "| A vs B | detected | only A / only B | payload ok A / B | A ok, B fail | B ok, A fail | discordant | % of detected | % of payload passes | p (sign) | header discordant | header p |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for (a, b), s in pairs_stats.items():
        p, h = s["pay"], s["hdr"]
        L.append(f"| {a} vs {b} | {s['detected']} | {s['only_a']} / {s['only_b']} | {p['ok_a']} / {p['ok_b']} | {p['a_only']} | {p['b_only']} | {p['discordant']} | "
                 f"{100 * p['share_detected']:.3f} | {100 * p['share_pass']:.3f} | {p['p']:.3g} | {h['discordant']} | {h['p']:.3g} |")
    return L + [""]


def table_md(rows, title="Discordant payload bursts"):
    if not rows:
        return [f"### {title}", "", "none", ""]
    cols = list(rows[0])
    return [f"### {title}", "", "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)] + \
        ["| " + " | ".join("" if r[c] is None else str(r[c]) for c in cols) + " |" for r in rows] + [""]


def parse_pairs(text, have):
    return [tuple(p.split(":")) for p in text.split(",") if p.split(":")[0] in have and p.split(":")[1] in have]


DEFAULT_PAIRS = "rec:full,control:full,rec:control,fused:full,fused+gateB:full,fused+gateD:full,fused+gateB:fused,fused+gateD:fused"
EXCERPT_PAIRS = "rec:full,control:full,fused:fullcf,fused+gateB:fullcf,fused+gateD:fullcf,fused+gateB:fused,fused+gateD:fused,fullcf:full"


def compute_pairs(res, pairs):
    return {(a, b): paired_stats(res[a], res[b]) for a, b in pairs}


# ---------------------------------------------------------------- scan of the clock offset on the discordant bursts (item 2b)
def scan(res, paths, out, jobs, a="rec", b="full", ppm=10, kind="field"):
    """For every discordant payload burst of a vs b: decode its window again with the full-grid estimate shifted by -ppm..+ppm (1 ppm steps)
    and record whether the payload CRC passes. Returns rows [{src, start, offsets: {d: pay}}] (pay 1 / 0 / -1 = burst not found)."""
    st = paired_stats(res[a], res[b])
    disc = [(r["src"], r["start"], tag) for tag, lst in (("a", st["pay"]["discordant_a_only"]), ("b", st["pay"]["discordant_b_only"])) for x, y in lst for r in [x or y]]
    deltas = list(range(-ppm, ppm + 1))
    names = [f"scan:{d:+d}" for d in deltas]
    w = int(10.0 * F.FS)
    if kind == "field":
        idx = {p.name: i for i, p in enumerate(paths)}
        only = {}
        for src, start, _ in disc:
            only.setdefault(idx[src], set()).add(int(start) // w)
        scans = run_field(paths, names, jobs, only_windows=only)
    else:
        scans = {n: [] for n in names}
        metas = {m: json.loads(m.read_text())["global"]["core:dataset"] for m in EXCERPTS.glob("*.sigmf-meta")}
        want = {src for src, _, _ in disc}
        todo = [(n, str(m)) for m, d in metas.items() if d in want for n in names]
        for vname, _, recs in pmap(excerpt_task, todo, jobs):
            scans[vname] += recs
    rows = []
    for src, start, tag in disc:
        row = {"src": src, "start": start, "passed_in": a if tag == "a" else b, "offsets": {}}
        for d, n in zip(deltas, names):
            m = [r for r in scans[n] if r["src"] == src and abs(r["start"] - start) <= MATCH_TOL]
            row["offsets"][d] = m[0]["pay"] if m else -1
        rows.append(row)
    return rows


def scan_md(rows, deltas):
    L = ["| burst | passed in | " + " | ".join(f"{d:+d}" for d in deltas) + " | pass region |", "|---|---|" + "---|" * len(deltas) + "---|"]
    for r in rows:
        ok = [d for d in deltas if r["offsets"].get(d) == 1]
        reg = f"{min(ok):+d} .. {max(ok):+d} ({len(ok)} of {len(deltas)})" if ok else "none"
        L.append(f"| {r['src']} @ {r['start']} | {r['passed_in']} | " + " | ".join({1: "+", 0: ".", -1: "?"}[r["offsets"].get(d, -1)] for d in deltas) + f" | {reg} |")
    return L + [""]


# ---------------------------------------------------------------- interference set (item 3): false candidates and detection next to interferers
def interf_task(task):
    """One case x one chunk: noise + interferer (and impulses) without a burst (false candidates) and with one wanted burst at SNR ref (detected?)."""
    spec, seed, names, seconds, snr = task
    sys.path.insert(0, str(REPO / "sim"))
    import impulse_sim as IS
    from analysis import impulse_blanker as B, rx_v1_sync as S
    rng = np.random.default_rng(seed)
    n = int(seconds * F.FS)
    x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    p_ref = 10 ** (spec["ref_snr_db"] / 10) * IS.NOISE34
    x += IS.interferer(spec.get("interf", ()), n, rng, p_ref)
    if spec.get("imp_rate", 0) > 0:
        lib = IS.library()
        t = rng.uniform(0, F.FS / spec["imp_rate"])
        while t < n:
            c, snip = int(t), lib[int(rng.integers(len(lib)))]
            h = len(snip) // 2
            if h <= c < n - h:
                x[c - h:c + h] += snip
            t += F.FS / spec["imp_rate"] * (1 + rng.uniform(-0.05, 0.05))
    w = IS.wanted("QPSK 1/2", "7.08k", int(rng.integers(1, 60000)))
    pos = int(rng.uniform(0.2, 0.6) * n)
    cfo = float(rng.uniform(-5e3, 5e3))
    xs = x.copy()
    seg = np.sqrt(10 ** (snr / 10) * IS.NOISE34) * w * np.exp(2j * np.pi * cfo * np.arange(len(w)) / F.FS)
    xs[pos:pos + len(w)] += seg
    xs_in = [x, xs]
    if spec.get("blanker"):
        xs_in = [B.apply(v, B.detect(v, F.FS, 0.0)[0], "blank")[0] for v in xs_in]
    xs_in = [CF.apply(v, CF.taps()) for v in xs_in]
    res = {}
    for v in names:
        apply_variant(v)
        noise_c = S.detect(xs_in[0], method="v2")
        sig_c = S.detect(xs_in[1], method="v2")
        near = [c for c in sig_c if abs(c["cells"][0]["n0"] - (pos + S.RRC_DELAY)) < 2000]
        res[v] = {"false": len(noise_c), "detected": int(bool(near)), "extra": len(sig_c) - len(near)}
    return spec["name"], res


def run_interf(names, seconds, chunks, snr, jobs):
    sys.path.insert(0, str(REPO / "sim"))
    import search_study as SS
    from modem.parallel import spawn_seeds
    specs = [s | {"ref_snr_db": 5.0} for s in SS.FALSE_SET]
    tasks = [(s, sd, names, seconds, snr) for k, s in enumerate(specs) for sd in spawn_seeds(3800 + k, chunks)]
    out = pmap(interf_task, tasks, jobs=jobs, chunksize=1)
    cases = {}
    for name, r in out:
        c = cases.setdefault(name, {v: {"false": 0, "detected": 0, "extra": 0, "chunks": 0} for v in names})
        for v in names:
            for k in ("false", "detected", "extra"):
                c[v][k] += r[v][k]
            c[v]["chunks"] += 1
    return {"seconds_per_chunk": seconds, "chunks": chunks, "burst_snr_db": snr, "ref_snr_db": 5.0, "cases": cases}


def interf_md(res, names):
    L = [f"Cases of sim/search_study.py FALSE_SET (interferer levels relative to a wanted signal at 5 dB SNR34), {res['chunks']} chunks of {res['seconds_per_chunk']} s each; "
         f"one QPSK 1/2 7.08k burst at {res['burst_snr_db']} dB SNR34 per chunk. Cells: false candidates without burst / bursts detected of {res['chunks']} / extra candidates with burst.", "",
         "| case | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    tot = {v: [0, 0, 0] for v in names}
    for case, c in res["cases"].items():
        L.append(f"| {case} | " + " | ".join(f"{c[v]['false']} / {c[v]['detected']} / {c[v]['extra']}" for v in names) + " |")
        for v in names:
            for j, k in enumerate(("false", "detected", "extra")):
                tot[v][j] += c[v][k]
    L.append("| **total** | " + " | ".join(f"**{tot[v][0]} / {tot[v][1]} / {tot[v][2]}**" for v in names) + " |")
    return L + [""]


# ---------------------------------------------------------------- main
def _write_stats(res, pairs, out, tag, extra=None):
    ps = compute_pairs(res, pairs)
    js = {f"{a}:{b}": summary_row(s) for (a, b), s in ps.items()}
    L = stats_md(f"Paired comparison, {tag}", ps)
    for (a, b), s in ps.items():
        L += table_md(discordant_table(s, a, b), f"Discordant payload bursts {a} vs {b} ({tag})")
    (out / f"tables_{tag}.md").write_text("\n".join(L) + "\n")
    (out / f"results_{tag}.json").write_text(json.dumps({"pairs": js, "counts": {v: {"bursts": len(r), "hdr": sum(x["hdr"] for x in r), "pay_ok": sum(x["pay"] == 1 for x in r)}
                                                                              for v, r in res.items()}} | (extra or {}), indent=1, default=float))
    return ps


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--part", choices=["field", "excerpts", "scan", "interf", "stats"], required=True)
    p.add_argument("--recordings", type=Path, default=REPO / "recordings")
    p.add_argument("--only", default=None, help="comma list of recording stems")
    p.add_argument("--variants", default=None)
    p.add_argument("--pairs", default=None)
    p.add_argument("--pair", default="rec,full")
    p.add_argument("--ppm", type=int, default=10)
    p.add_argument("--windows", type=int, default=None, help="field part: only the first N windows of every recording (sanity runs)")
    p.add_argument("--seconds", type=float, default=20.0)
    p.add_argument("--chunks", type=int, default=10)
    p.add_argument("--snr", type=float, default=0.0, help="interf part: SNR34 of the wanted QPSK 1/2 7.08k burst (threshold -3.4 dB)")
    p.add_argument("--out", type=Path, default=OUT)
    add_jobs_argument(p)
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    jobs = a.jobs or default_jobs()
    if a.part in ("field", "excerpts"):
        vs = tuple(a.variants.split(",")) if a.variants else (FIELD_VARIANTS if a.part == "field" else EXCERPT_VARIANTS)
        t0 = time.time()
        if a.part == "field":
            paths = recordings(a.recordings, set(a.only.split(",")) if a.only else None)
            print(f"field: {len(paths)} recordings, variants {vs}, jobs {jobs}", flush=True)
            res = run_field(paths, vs, jobs, max_windows=a.windows)
        else:
            res = run_excerpts(vs, jobs)
        write_bursts(res, a.out / f"bursts_{a.part}.csv.gz")
        _write_stats(res, parse_pairs(a.pairs or (DEFAULT_PAIRS if a.part == "field" else EXCERPT_PAIRS), res), a.out, a.part,
                     {"wall_s": time.time() - t0, "jobs": jobs})
    elif a.part == "stats":
        for part in ("field", "excerpts"):
            f = a.out / f"bursts_{part}.csv.gz"
            if f.exists():
                res = read_bursts(f)
                _write_stats(res, parse_pairs(a.pairs or (DEFAULT_PAIRS if part == "field" else EXCERPT_PAIRS), res), a.out, part)
    elif a.part == "scan":
        A, B = a.pair.split(",")
        deltas = list(range(-a.ppm, a.ppm + 1))
        out = {}
        for kind in ("field", "excerpts"):
            f = a.out / f"bursts_{kind}.csv.gz"
            if not f.exists():
                continue
            res = read_bursts(f)
            paths = recordings(a.recordings) if kind == "field" else []
            out[kind] = scan(res, paths, a.out, jobs, A, B, a.ppm, kind)
        (a.out / "scan.json").write_text(json.dumps(out, indent=1))
        L = [f"# Clock-offset scan on the discordant {A} / {B} bursts (full-grid estimate + d ppm; + passes, . fails, ? burst not found)", ""]
        for kind, rows in out.items():
            L += [f"## {kind}", ""] + scan_md(rows, deltas)
        (a.out / "scan.md").write_text("\n".join(L) + "\n")
    elif a.part == "interf":
        names = tuple(a.variants.split(",")) if a.variants else ("full", "fused", "gateB", "gateD", "fused+gateB", "fused+gateD")
        res = run_interf(names, a.seconds, a.chunks, a.snr, jobs)
        (a.out / "interference.json").write_text(json.dumps(res, indent=1))
        (a.out / "interference.md").write_text("\n".join(interf_md(res, names)) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

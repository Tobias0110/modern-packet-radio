# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Impulse blanker with erasure weighting, offline prototype (task 0024; background: docs/test-plan.md, task 0023 part 4).
    python3 -m analysis.impulse_blanker STEM [STEM ...] [--actions none,blank,erase] [--thr 12] [--guard-us 40] [--jobs N]
        [--out analysis/results/blanker_<date>]
The detector works on the complex samples at the recording rate, before decimation and matched filtering. Two side bands
outside the channel (default 25-100 kHz below and above the channel, clipped to the usable recording band |f| < 0.45 fs and
kept on the channel's side of the receiver's DC) are band-pass filtered; their power in short blocks (BLOCK_US) is compared
with a robust local reference. A block is an impulse when
  (i)   both side bands exceed their own local median (MED_MS window) by `thr` dB in the same block,
  (ii)  it has the shape of a pulse: in each side band the block also exceeds the medians of the PRE_POST_US before and after
        by `thr` (a step that stays, the start or end of a neighbour's burst, or symbol fluctuations of a neighbour do not count),
  (iii) it is broadband: the two excesses agree within `agree_db`,
  (iv)  a side band whose local median is more than `occ_db` above its floor (10th percentile of the local medians in the
        processing window) is occupied (a neighbour sits there): the other band is used alone with `thr + strict_db` and the
        pulse-shape condition; with both bands occupied the detector is off;
  (v)   duty-cycle limiter: a LIMIT_WIN_S window in which more than `max_duty` of the samples would be blanked is not blanked.
Events closer than `merge_us` are merged; each window is widened by `guard_us` on both sides. Actions: none (today's receiver),
blank (input samples in the windows set to zero), erase (blank + the header / payload symbols near a window get no weight in the
Viterbi decoder: analysis.rx_v1.receive(erase=mask)).
Evaluation (main): every recording is decoded per action like analysis.field_check (10 s windows in parallel, modem.parallel),
the bursts are matched by TX counter and compared: PER per mode and rate, bursts recovered / newly failed, blanking duty cycle
(per run and per 10 s window), detected impulse rate. Results: results.json and a short CSV per run in --out.
"""
import argparse
import csv
import json
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np
from scipy import ndimage, signal

from modem import fec
from modem.parallel import add_jobs_argument, pmap
from sounder import frame_v1 as F

from . import field_check as FC, rx_v1, sync

REPO = Path(__file__).resolve().parent.parent
REC = REPO / "recordings"
BLOCK_US, MED_MS, PRE_POST_US, LIMIT_WIN_S = 40.0, 5.0, 300.0, 0.1
DC_EXCL_HZ, EDGE, MIN_BAND_HZ, NTAPS = 4e3, 0.45, 8e3, 65
ACTIONS = ("none", "blank", "erase")
INCHANNEL = {"ic_retry": "retry", "ic_always": "always", "erase_ic": "retry"}   # task 0025: rx_v1 in-channel outlier erasures


@dataclass(frozen=True)
class Params:
    thr: float = 12.0         # dB over the local median (and over the pre / post medians)
    guard_us: float = 40.0    # added before and after each event
    merge_us: float = 100.0   # events closer than this are one event
    agree_db: float = 10.0    # broadband: the two side-band excesses agree within this
    occ_db: float = 6.0       # side band occupied when its local median is this far above its floor
    strict_db: float = 6.0    # extra threshold when only one side band is usable
    max_duty: float = 0.10    # limiter: at most this fraction of a LIMIT_WIN_S window blanked
    band_lo: tuple = (-100e3, -25e3)   # side bands relative to the channel, Hz
    band_hi: tuple = (25e3, 100e3)
    block_us: float = BLOCK_US


# Task 0025: layouts at the device rate (226.4 kS/s, channel at `offset` from the receiver centre; the recordings are shifted and
# resampled with an anti-alias filter) and narrower detector bands. "full250" is the recording itself (task 0024).
LAYOUTS = {
    "full250": {},
    "full250_n12": {"bands": ((-37.5e3, -25e3), (25e3, 37.5e3))},
    "full250_n25": {"bands": ((-50e3, -25e3), (25e3, 50e3))},
    "r226_o0": {"offset": 0.0},
    "r226_o-50": {"offset": -50e3},
    "r226_o-75": {"offset": -75e3},
    "r226_o-50_n12": {"offset": -50e3, "bands": ((-37.5e3, -25e3), (25e3, 37.5e3))},
    "r226_o-75_n12": {"offset": -75e3, "bands": ((-37.5e3, -25e3), (25e3, 37.5e3))},
    "r226_o-75_n12_b80": {"offset": -75e3, "bands": ((-37.5e3, -25e3), (25e3, 37.5e3)), "block_us": 80.0},
}


def side_bands(fs, chan_hz, p):
    """Usable (lo, hi) absolute frequency ranges of the two side bands (None when narrower than MIN_BAND_HZ)."""
    out = []
    for a, b in (p.band_lo, p.band_hi):
        lo, hi = max(chan_hz + a, -EDGE * fs), min(chan_hz + b, EDGE * fs)
        if lo < 0 < hi:   # keep the part on the channel's side of the receiver DC
            lo, hi = (lo, -DC_EXCL_HZ) if chan_hz < 0 else (DC_EXCL_HZ, hi)
        out.append((lo, hi) if hi - lo >= MIN_BAND_HZ else None)
    return out


def band_power(x, fs, band, nblk):
    """Block power (mean |.|^2 over nblk samples) of x in the band (lo, hi) Hz (complex band-pass: low-pass shifted to the centre)."""
    lo, hi = band
    h = signal.firwin(NTAPS, (hi - lo) / 2, fs=fs) * np.exp(2j * np.pi * (lo + hi) / 2 * np.arange(NTAPS) / fs)
    v = np.abs(signal.oaconvolve(x, h, mode="same")) ** 2
    return v[:len(v) // nblk * nblk].reshape(-1, nblk).mean(axis=1)


def _prepost(p, n):
    """Medians of the n blocks (n made odd) before and the n blocks after each block (edges: nearest)."""
    h = n // 2
    med = ndimage.median_filter(p, size=2 * h + 1, mode="nearest")
    pre = np.r_[np.full(h + 1, med[0]), med[:-(h + 1)]]
    post = np.r_[med[h + 1:], np.full(h + 1, med[-1])]
    return pre, post


def detect(x, fs, chan_hz, p=Params()):
    """Impulse windows in x (complex, rate fs, channel at chan_hz). Returns (events [(start, stop) samples, stop exclusive],
    info dict). The limiter (v) is applied here."""
    nblk = max(1, int(round(p.block_us * 1e-6 * fs)))
    bands = side_bands(fs, chan_hz, p)
    nmed = max(3, int(MED_MS * 1e-3 * fs / nblk)) | 1
    npp = max(2, int(PRE_POST_US * 1e-6 * fs / nblk))
    th = 10 ** (p.thr / 10)
    ex, shape, occ = [], [], []
    for b in bands:
        if b is None:
            ex.append(None), shape.append(None), occ.append(None)
            continue
        pw = band_power(x, fs, b, nblk)
        med = ndimage.median_filter(pw, size=nmed, mode="nearest")
        pre, post = _prepost(pw, npp)
        floor = np.percentile(med, 10)
        ex.append(pw / np.maximum(med, 1e-30))
        shape.append((pw > th * pre) & (pw > th * post))
        occ.append(med > floor * 10 ** (p.occ_db / 10))
    nb = min(len(e) for e in ex if e is not None) if any(e is not None for e in ex) else 0
    hit = np.zeros(nb, bool)
    used = [i for i in range(2) if ex[i] is not None]
    if len(used) == 2:
        e0, e1 = ex[0][:nb], ex[1][:nb]
        o0, o1 = occ[0][:nb], occ[1][:nb]
        s0, s1 = shape[0][:nb], shape[1][:nb]
        both = (e0 > th) & (e1 > th) & s0 & s1 & (np.abs(10 * np.log10(np.maximum(e0, 1e-30) / np.maximum(e1, 1e-30))) < p.agree_db)
        strict = 10 ** ((p.thr + p.strict_db) / 10)
        hit = (both & ~o0 & ~o1) | (o1 & ~o0 & (e0 > strict) & s0) | (o0 & ~o1 & (e1 > strict) & s1)
    elif len(used) == 1:
        i = used[0]
        hit = ~occ[i][:nb] & (ex[i][:nb] > 10 ** ((p.thr + p.strict_db) / 10)) & shape[i][:nb]
    idx = np.flatnonzero(hit)
    gap = max(1, int(p.merge_us * 1e-6 * fs / nblk))
    guard = int(round(p.guard_us * 1e-6 * fs))
    ev = []
    if len(idx):
        cut = np.flatnonzero(np.diff(idx) > gap) + 1
        for a, b in zip(np.r_[0, cut], np.r_[cut, len(idx)]):
            ev.append((max(0, idx[a] * nblk - guard), min(len(x), (idx[b - 1] + 1) * nblk + guard)))
    ev, dropped = limit(ev, len(x), fs, p.max_duty)
    info = {"bands_hz": [list(map(float, b)) if b else None for b in bands], "events": len(ev), "events_dropped_by_limiter": dropped,
            "occupied_fraction": [float(o.mean()) if o is not None else None for o in occ]}
    return ev, info


def limit(ev, n, fs, max_duty):
    """Duty-cycle limiter: drop all events of a LIMIT_WIN_S window whose windows cover more than max_duty of it."""
    w = int(LIMIT_WIN_S * fs)
    cover = np.zeros(n // w + 1)
    for a, b in ev:
        for k in range(a // w, (b - 1) // w + 1):
            cover[k] += min(b, (k + 1) * w) - max(a, k * w)
    bad = cover > max_duty * w
    keep = [(a, b) for a, b in ev if not bad[a // w] and not bad[(b - 1) // w]]
    return keep, len(ev) - len(keep)


def mask_of(ev, n):
    m = np.zeros(n, bool)
    for a, b in ev:
        m[a:b] = True
    return m


def apply(x, ev, action):
    """Input samples after the action and the erase mask at the input rate (None for none / blank)."""
    if action == "none" or not ev:
        return x, None
    m = mask_of(ev, len(x))
    x = x.copy()
    x[m] = 0
    return x, (m if action == "erase" else None)


def to_bb_mask(m, info, n_bb):
    """Input-rate mask -> mask over the baseband samples (226.4 kS/s, index * p / q)."""
    if m is None:
        return None
    idx = np.flatnonzero(m)
    out = np.zeros(n_bb, bool)
    if len(idx):
        j = (idx * info["p"]) // info["q"]
        out[np.clip(j, 0, n_bb - 1)] = True
        out = ndimage.binary_dilation(out, iterations=max(1, info["p"] // info["q"]))
    return out


def layout_params(p, layout):
    lay = LAYOUTS[layout]
    if "bands" in lay:
        p = replace(p, band_lo=lay["bands"][0], band_hi=lay["bands"][1])
    return replace(p, block_us=lay.get("block_us", p.block_us))


def decode_window(task):
    """Worker: one 10 s window (as analysis.field_check.decode_window) with detection and the action applied first. With a
    226.4 kS/s layout the input is first moved to the layout's channel offset and resampled (the baseband index is unchanged)."""
    info, i, k, w, action, p, layout = task
    lay = LAYOUTS[layout]
    lo_in, hi_in, base0 = FC.window_bounds(info, k, w)
    x = FC.read_window(info, lo_in, hi_in)
    fs, off = info["fs"], info["offset"]
    if "offset" in lay:
        n = lo_in + np.arange(len(x))
        x = signal.resample_poly(x * np.exp(-2j * np.pi * (off - lay["offset"]) * n / fs), info["p"], info["q"])
        fs, off = F.FS, lay["offset"]
        own_lo, own_hi = k - base0, k + w - base0
    else:
        own_lo = int(np.ceil(k * info["q"] / info["p"])) - lo_in
        own_hi = int(np.ceil((k + w) * info["q"] / info["p"])) - lo_in
    det = action in ("blank", "erase", "erase_ic")
    ev, dinfo = detect(x, fs, off, layout_params(p, layout)) if det else ([], {})
    blanked = int(mask_of(ev, len(x))[max(own_lo, 0):max(own_hi, 0)].sum())
    xa, m = apply(x, ev, "erase" if action == "erase_ic" else action if det else "none")
    y, _ = sync.to_baseband(xa, fs, off, F.PAYLOAD_RATES[0], 8)
    em = None if m is None else (m if "offset" in lay else to_bb_mask(m, info, len(y)))
    out = []
    for b in rx_v1.receive(y, erase=em, inchannel=INCHANNEL.get(action)):
        s = b["start"] + base0
        if not k <= s < k + w:
            continue
        h = b["header"]
        out.append({"start": s, "t_s": (b["start_f"] + base0) / F.FS, "hdr_ok": bool(b["hdr_ok"]),
                    "seq": h.seq if h is not None else None, "mode": fec.MODES[h.mode]["name"] if h is not None and h.has_payload else None,
                    "rate": F.RATE_LABELS[h.rate] if h is not None and h.has_payload else None,
                    "pay_ok": bool(b["pay_ok"]) if b["pay_ok"] is not None else None, "erased": b.get("erased_symbols", 0),
                    "ic_flagged": b.get("ic_flagged", 0)})
    ev_own = [(a, bb) for a, bb in ev if own_lo <= a < own_hi]
    return i, out, blanked, max(own_hi, 0) - max(own_lo, 0), ev_own, dinfo | {"fs": fs}


def decode(stem, action, p, jobs, window_s=10.0, layout="full250"):
    path = REC / f"{stem}.cf32"
    g = FC.meta_global(path)["global"]
    info = FC.file_info(path, g, g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0)))
    w = int(window_s * F.FS)
    nout = int(np.ceil(info["n"] * info["p"] / info["q"]))
    parts = sorted(pmap(decode_window, [(info, i, k, w, action, p, layout) for i, k in enumerate(range(0, nout, w))], jobs=jobs),
                   key=lambda r: r[0])
    bursts = FC.merge_bursts([(i, out, None) for i, out, *_ in parts])
    blanked = np.array([r[2] for r in parts], float)
    total = np.array([r[3] for r in parts], float)
    events = [e for r in parts for e in r[4]]
    return {"bursts": bursts, "duty": float(blanked.sum() / total.sum()), "duty_per_window": (blanked / np.maximum(total, 1)).tolist(),
            "events": len(events), "event_rate_per_s": len(events) / (info["n"] / info["fs"]), "duration_s": info["n"] / info["fs"],
            "ic_flagged": int(sum(b.get("ic_flagged", 0) for b in bursts)),
            "dropped_by_limiter": int(sum(r[5].get("events_dropped_by_limiter", 0) for r in parts)),
            "bands_hz": next((r[5]["bands_hz"] for r in parts if "bands_hz" in r[5]), None)}


def compare(results):
    """Per TX counter: payload OK per action; PER per mode and rate; recovered / newly failed against none."""
    by = {a: {b["seq"]: b for b in r["bursts"] if b["hdr_ok"]} for a, r in results.items()}
    seqs = sorted(set().union(*[set(v) for v in by.values()]))
    rows, table = [], {}
    for s in seqs:
        ref = next(by[a][s] for a in by if s in by[a])
        row = {"seq": s, "mode": ref["mode"], "rate": ref["rate"]}
        for a in by:
            b = by[a].get(s)
            row[a] = None if b is None else ("ok" if b["pay_ok"] else ("fail" if b["pay_ok"] is False else "trunc"))
        rows.append(row)
        if ref["mode"] is None:
            continue
        t = table.setdefault((ref["mode"], ref["rate"]), {a: [0, 0] for a in by})
        for a in by:
            t[a][0] += 1
            t[a][1] += row[a] != "ok"
    out = {"modes": [{"mode": m, "rate": r, **{f"per_{a}": v[a][1] / v[a][0] for a in v}, "bursts": v["none"][0] if "none" in v else None}
                     for (m, r), v in sorted(table.items(), key=lambda kv: (-{"28.3k": 3, "14.15k": 2, "7.08k": 1}[kv[0][1]],
                                                                             [md["name"] for md in fec.MODES].index(kv[0][0])))]}
    if "none" in by:
        for a in by:
            if a == "none":
                continue
            out[f"{a}_vs_none"] = {"recovered": sum(r["none"] != "ok" and r[a] == "ok" for r in rows),
                                   "newly_failed": sum(r["none"] == "ok" and r[a] != "ok" for r in rows),
                                   "headers_gained": sum(r["none"] is None and r[a] is not None for r in rows),
                                   "headers_lost": sum(r["none"] is not None and r[a] is None for r in rows)}
    out["header_ok"] = {a: len(v) for a, v in by.items()}
    out["payload_ok"] = {a: sum(r[a] == "ok" for r in rows) for a in by}
    return out, rows


def run(stem, actions, p, jobs, out, layout="full250"):
    res = {}
    off = LAYOUTS[layout].get("offset")
    cache = out / (f"_none_{stem}.json" if off is None else f"_none_{stem}_o{off / 1e3:g}k.json") if out else None
    for a in actions:
        if a == "none" and cache is not None and cache.exists():
            res[a] = json.loads(cache.read_text())
            continue
        res[a] = decode(stem, a, None if a == "none" else p, jobs, layout=layout)
        if a == "none" and cache is not None:
            cache.write_text(json.dumps(res[a]))
    cmp_, rows = compare(res)
    summ = {"stem": stem, "layout": layout, "params": asdict(layout_params(p, layout)), "duration_s": res[actions[0]]["duration_s"], **cmp_}
    for a in actions:
        if a != "none":
            r = res[a]
            summ[f"{a}_duty"] = r["duty"]
            summ[f"{a}_duty_max_10s"] = max(r["duty_per_window"])
            summ[f"{a}_events_per_s"] = r["event_rate_per_s"]
            summ[f"{a}_dropped_by_limiter"] = r["dropped_by_limiter"]
            summ["bands_hz"] = r["bands_hz"]
            summ[f"{a}_ic_flagged"] = r["ic_flagged"]
    if out:
        with open(out / f"{stem}_{layout}_blanker.csv", "w", newline="") as fh:
            wr = csv.DictWriter(fh, ["seq", "mode", "rate", *actions])
            wr.writeheader()
            wr.writerows(rows)
    return summ


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stems", nargs="+")
    ap.add_argument("--actions", default=",".join(ACTIONS))
    ap.add_argument("--thr", type=float, default=Params.thr)
    ap.add_argument("--guard-us", type=float, default=Params.guard_us)
    ap.add_argument("--layout", default="full250", choices=list(LAYOUTS))
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "results" / "blanker_20261026")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    p = replace(Params(), thr=a.thr, guard_us=a.guard_us)
    allres = {}
    f = a.out / "results.json"
    if f.exists():
        allres = json.loads(f.read_text())
    for stem in a.stems:
        s = run(stem, a.actions.split(","), p, a.jobs, a.out, a.layout)
        key = f"{stem}|thr{p.thr:g}|guard{p.guard_us:g}" + ("" if a.layout == "full250" else f"|{a.layout}")
        if a.actions != ",".join(ACTIONS):
            key += f"|{a.actions}"
        allres[key] = s
        print(stem, json.dumps({k: s[k] for k in s if k not in ("modes", "params")}), flush=True)
        f.write_text(json.dumps(allres, indent=1))


if __name__ == "__main__":
    main()

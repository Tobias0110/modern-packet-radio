# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Test excerpts of our own transmissions (task 0053 item 7, owner decision 2026-11-04).

    python3 -m tools.make_excerpts build [--data-root DIR] [--out tests/data/excerpts] [--work DIR] [--jobs N]
    python3 -m tools.make_excerpts format-test [--work DIR]          (also done by build)
    python3 -m tools.make_excerpts --check-content [--out DIR]       (writes content_check.md; also done by build)
    python3 -m tools.make_excerpts add-ladder [--raw recordings/latency_20261104]   (adds the HackRF ladder excerpts, keeps the others)
    python3 -m tools.make_excerpts list                              (the candidate list without cutting)

Cuts short excerpts (a burst, neighbours as needed for 0.2 - 1 s, noise lead-in / tail) out of the local recordings
(recordings/rec_*.cf32 and analysis/results/field_rec_*/ of the main checkout; the inputs never enter git), decodes every excerpt
with the Python receiver (analysis.rx_v1, plain path) and writes <name>.<ext> plus <name>.sigmf-meta (SigMF-style JSON, namespace
"excerpt:"): mode, rate, true payload (SHA-256 and length; the content is sounder.frame_v1.test_payload(seq, n)), SNR in 34 kHz and
the receiver's SINR per burst, site, receiver, clock offset, source recording, scale / offset of the sample format and the
expected receiver result ("expected": per burst header / payload result / payload hash / SINR / SNR). tests/test_excerpts.py runs
the receiver on every excerpt present and compares with it.

Sample format: cf32 (float32 I/Q), cs16 (int16, q * scale + offset) or ci8 (int8, q * scale + offset). Rule: the smallest format with identical burst
counts and decoded payloads and SNR within 0.05 dB on the whole candidate set (format_test.json). The quantiser detects the lattice of
8-bit receivers (RTL-SDR: levels k / 128 + constant) and then stores the integer levels exactly (lossless); otherwise the scale is
peak / qmax of the excerpt.
Content rule: only our own transmissions and noise (content_check.md, written by --check-content).
"""
import argparse
import csv
import gzip
import hashlib
import json
import os
import sys
import time
from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy import signal

from modem import fec
from modem.parallel import add_jobs_argument, pmap
from sounder import frame_v1 as F

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "tests" / "data" / "excerpts"
FORMATS = ("cf32", "cs16", "ci8")                       # largest first
DATATYPE = {"cf32": "cf32_le", "cs16": "ci16_le", "ci8": "ci8"}
EXT = {"cf32": ".cf32", "cs16": ".cs16", "ci8": ".ci8"}
QMAX = {"cs16": 32767, "ci8": 127}
SNR_TOL_DB = 0.05                                       # the owner's criterion for the format and the test
START_TOL = 2                                           # burst start tolerance in baseband samples (226.4 kS/s)
MIN_S, MAX_S, LEAD_MAX_S = 0.2, 1.0, 0.1
HALF_GAP = int(0.0107 * F.FS)                           # the ladder's gap between bursts is 21.4 ms: cut in the middle
BEACON_HZ = 144.962e6
CHANNEL_HZ = 17e3
BUDGET_MB = 30.0
FORMAT_VERSION = 1


# ----------------------------------------------------------------------------------------------------------- formats
def quantiser(x, fmt):
    """(scale, offset) with x = q * scale + offset for the integer formats. Lattice of an 8-bit receiver: the integer levels exactly."""
    parts = np.r_[x.real, x.imag].astype(np.float64)
    qmax = QMAX[fmt]
    u = np.unique(parts.astype(np.float32)).astype(np.float64)
    if 2 <= len(u) <= 512:
        d = np.diff(u)
        s = float(d.min())
        if s > 1e-6:
            k = (u - u[0]) / s
            if np.all(np.abs(k - np.round(k)) < 2e-3):
                c = float(u[0] - s * np.round(u[0] / s))
                q = np.round((parts - c) / s)
                if np.abs(q).max() <= qmax:
                    return s, c
    peak = float(np.abs(parts).max()) or 1.0
    return peak / qmax, 0.0


def write_samples(path, x, fmt):
    """Write complex samples x in fmt; returns the metadata fields {"datatype", "scale", "offset"}."""
    x = np.asarray(x)
    if fmt == "cf32":
        x.astype(np.complex64).tofile(path)
        return {"datatype": DATATYPE[fmt], "scale": 1.0, "offset": 0.0}
    s, c = quantiser(x, fmt)
    q = np.empty(2 * len(x), np.int8 if fmt == "ci8" else "<i2")
    q[0::2] = np.clip(np.round((x.real - c) / s), -QMAX[fmt], QMAX[fmt])
    q[1::2] = np.clip(np.round((x.imag - c) / s), -QMAX[fmt], QMAX[fmt])
    q.tofile(path)
    return {"datatype": DATATYPE[fmt], "scale": s, "offset": c}


def read_samples(path, g):
    """Complex64 samples of an excerpt file; g = the "global" metadata object."""
    dt = g["core:datatype"]
    if dt == "cf32_le":
        return np.fromfile(path, np.complex64)
    q = np.fromfile(path, np.int8 if dt == "ci8" else "<i2").astype(np.float64)
    s, c = g["excerpt:scale"], g["excerpt:offset"]
    return ((q[0::2] * s + c) + 1j * (q[1::2] * s + c)).astype(np.complex64)


# ----------------------------------------------------------------------------------------------------------- decoding
def to_baseband(x, fs, offset):
    from analysis import sync
    return sync.to_baseband(x, fs, offset, F.PAYLOAD_RATES[0], 8)[0]


def _num(v):
    v = float(v)
    return round(v, 4) if np.isfinite(v) else None


def decode_samples(x, fs, offset_hz, noise_power=None):
    """Plain Python receiver (analysis.rx_v1.receive, no blanker / filter) on an excerpt: list of burst summaries.
    snr_db: burst power in +-17 kHz over the run's noise power (field_check's definition), None without header or noise power."""
    from analysis import rx_v1
    y = to_baseband(x, fs, offset_hz)
    h = signal.firwin(257, CHANNEL_HZ, fs=F.FS)
    cum = np.r_[0, np.cumsum(np.abs(signal.oaconvolve(y, h, mode="same")) ** 2, dtype=np.float64)]
    out = []
    for b in rx_v1.receive(y):
        hd = b["header"]
        d = {"start": int(b["start"]), "t_s": round(b["start"] / F.FS, 6), "hdr_ok": bool(b["hdr_ok"]), "status": b["status"]}
        if b["hdr_ok"] and hd is not None:
            d |= {"type": hd.type, "source": hd.source, "seq": hd.seq, "length": hd.length}
            if hd.has_payload:
                md = fec.MODES[hd.mode]
                d |= {"mode": md["name"], "rate": F.RATE_LABELS[hd.rate], "pay_ok": bool(b.get("pay_ok")),
                      "cw_bitmap": b.get("cw_bitmap"), "is_test": bool(b.get("is_test")), "bit_errors": b.get("bit_errors"),
                      "payload_sha256": hashlib.sha256(bytes(b["payload"])).hexdigest() if b.get("pay_ok") else None,
                      "sinr_pay_db": _num(b.get("sinr_pay_db", np.nan)), "sinr_pay_pilot_db": _num(b.get("sinr_pay_pilot_db", np.nan))}
            d["sinr_hdr_db"] = _num(b.get("sinr_hdr_db", np.nan))
            d["cfo_hz"] = _num(b.get("cfo_hz", np.nan))
            e = min(b["start"] + rx_v1.burst_samples(hd), len(cum) - 1)
            if noise_power and 0 <= b["start"] < e:
                pw = (cum[e] - cum[b["start"]]) / (e - b["start"])
                d["snr_db"] = _num(10 * np.log10((pw - noise_power) / noise_power)) if pw > noise_power else None
        out.append(d)
    return out


def snr_of(b):
    """The receiver's SINR of a burst summary (payload when decoded, else the header's) and the SNR in 34 kHz."""
    return b.get("sinr_pay_db") if b.get("sinr_pay_db") is not None else b.get("sinr_hdr_db"), b.get("snr_db")


KEYS_EXACT = ("hdr_ok", "status", "type", "source", "seq", "length", "mode", "rate", "pay_ok", "cw_bitmap", "payload_sha256")


def compare(ref, got, tol=SNR_TOL_DB, start_tol=START_TOL):
    """Differences between two decodes of the same excerpt (list of burst summaries). Returns (problems, max dB deviation)."""
    probs, dev = [], 0.0
    if len(ref) != len(got):
        return [f"burst count {len(got)} != {len(ref)}"], dev
    for i, (r, g) in enumerate(zip(ref, got)):
        for k in KEYS_EXACT:
            if r.get(k) != g.get(k):
                probs.append(f"burst {i} {k}: {g.get(k)} != {r.get(k)}")
        if abs(r["start"] - g["start"]) > start_tol:
            probs.append(f"burst {i} start {g['start']} != {r['start']}")
        for name, a, b in (("sinr", snr_of(r)[0], snr_of(g)[0]), ("snr34", r.get("snr_db"), g.get("snr_db"))):
            if (a is None) != (b is None):
                probs.append(f"burst {i} {name}: {b} vs {a}")
            elif a is not None:
                dev = max(dev, abs(a - b))
                if abs(a - b) > tol:
                    probs.append(f"burst {i} {name} {b} vs {a} (> {tol} dB)")
    return probs, dev


# ----------------------------------------------------------------------------------------------------------- catalogue
def data_root(arg=None):
    """Directory holding recordings/ and analysis/results/ (the main checkout when run from a worktree)."""
    for c in (arg, os.environ.get("MODEM_DATA_ROOT"), REPO, REPO.parents[2] if len(REPO.parents) > 2 else None):
        if c and (Path(c) / "recordings").is_dir() and any((Path(c) / "recordings").glob("rec_*.cf32")):
            return Path(c)
    raise SystemExit("no recordings found: pass --data-root (the checkout that holds recordings/*.cf32) or set MODEM_DATA_ROOT")


def mode_index(name):
    return next(i for i, m in enumerate(fec.MODES) if m["name"] == name)


def burst_length(r):
    """Samples from the first preamble peak to the last symbol peak (226.4 kS/s) of a catalogue row with a payload / header, else None."""
    from analysis import rx_v1
    if not r["hdr_ok"]:
        return None
    if not r["mode_name"]:
        return rx_v1.burst_samples(F.Header(length=0))
    return rx_v1.burst_samples(F.Header(mode=mode_index(r["mode_name"]), rate=F.RATE_LABELS.index(r["rate"]), length=int(r["length"])))


def fl(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("nan")


def threshold_table():
    d = json.loads((REPO / "sim" / "real_thresholds.json").read_text())
    return {(t["mode"], t["rate"]): t["real_db"] for t in d["thresholds"]}


def load_run(stem, root):
    """One run: metadata of the recording, field_check summary, bursts.csv rows (sorted by start) with length and estimated SNR."""
    rec = root / "recordings" / f"rec_{stem}.cf32"
    res = root / "analysis" / "results" / f"field_rec_{stem}"
    meta = json.loads(rec.with_suffix(".sigmf-meta").read_text())
    fc = json.loads((res / "field_check.json").read_text())
    rows = []
    for x in csv.DictReader(open(res / "bursts.csv")):
        x["hdr_ok"] = x["hdr_ok"] == "True"
        x["start"] = int(x["start"])
        x["pay_ok"] = x["pay_ok"] == "True" if x["hdr_ok"] and x["mode_name"] else None
        x["sinr_pay"], x["sinr_hdr"], x["rho"] = fl(x.get("sinr_pay_db")), fl(x.get("sinr_hdr_db")), fl(x.get("rho"))
        c = fl(x.get("clip_frac"))
        x["clip"] = c if np.isfinite(c) else 0.0
        x["L"] = burst_length(x)
        rows.append(x)
    rows.sort(key=lambda r: r["start"])
    pay = [r["sinr_pay"] for r in rows if r["pay_ok"] and np.isfinite(r["sinr_pay"])]
    delta = (fc["snr_db_34k_median"] - float(np.median(pay))) if pay and fc.get("snr_db_34k_median") is not None else None
    for r in rows:
        s = r["sinr_pay"] if np.isfinite(r["sinr_pay"]) else r["sinr_hdr"]
        r["est_snr"] = s + delta if delta is not None and np.isfinite(s) else float("nan")
    g = meta["global"]
    pos = fc.get("position") or {}
    return {"stem": stem, "path": rec, "meta": meta, "fc": fc, "rows": rows, "fs": g["core:sample_rate"],
            "device": g.get("sounder:device", "rtlsdr"), "offset": g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0)),
            "freq": meta["captures"][0].get("core:frequency"), "moving": pos.get("state") == "moving",
            "pn": 10 ** (fc["noise_power_db"] / 10) if fc.get("noise_power_db") is not None else None,
            "site": str(fc.get("site") or ""), "note": str(fc.get("note") or "")}


def engine_state(stems, root):
    """Run id -> engine note of the site card (docs/onair-site-card.csv): 'on' / 'off' / ''."""
    out = {}
    card = REPO / "docs" / "onair-site-card.csv"
    if not card.exists():
        return out
    for r in csv.DictReader(open(card)):
        n = (r.get("notes") or "").lower()
        stem = r["run_id"].split("rec_", 1)[-1]
        out[stem] = "off" if "engine off" in n else "on" if "engine" in n else ""
    return out


def clock_offsets(root):
    """Run -> median sample-clock offset in ppm of the burst estimates of task 0039 / sclock_field (bursts with 1000+ symbols)."""
    p = root / "analysis" / "results" / "sclock_field_20261031" / "bursts.json.gz"
    out = {}
    if not p.exists():
        return out
    d = json.load(gzip.open(p))
    c = d["columns"]
    for ri, name in enumerate(d["recordings"]):
        v = np.array([c["sfo_full"][i] for i, r in enumerate(c["rec"]) if r == ri and c["n_sym"][i] >= 1000], float)
        v = v[np.isfinite(v)]
        if len(v):
            out[name.replace("rec_", "", 1)] = round(float(np.median(v)), 1)
    return out


# ----------------------------------------------------------------------------------------------------------- windows
def plan_window(rows, i, j):
    """Cut boundaries (baseband samples) around rows[i..j]: in the middle of the gaps to the neighbours (known burst lengths) or
    HALF_GAP before the next start, at most LEAD_MAX_S of noise on each side."""
    lead_max = int(LEAD_MAX_S * F.FS)
    first, last = rows[i], rows[j]
    if i > 0 and rows[i - 1]["L"]:
        gap = first["start"] - (rows[i - 1]["start"] + rows[i - 1]["L"])
        a = first["start"] - min(lead_max, max(gap // 2, int(0.003 * F.FS)))
    elif i > 0:
        a = first["start"] - HALF_GAP
    else:
        a = first["start"] - min(lead_max, first["start"])
    if j + 1 < len(rows) and last["L"]:
        gap = rows[j + 1]["start"] - (last["start"] + last["L"])
        b = last["start"] + last["L"] + min(lead_max, max(gap // 2, int(0.003 * F.FS)))
    elif j + 1 < len(rows):
        b = rows[j + 1]["start"] - HALF_GAP
    else:
        b = last["start"] + (last["L"] or int(0.3 * F.FS)) + lead_max
    return max(a, 0), b


def grow(rows, i):
    """Smallest range of neighbours around burst i (alternately after / before) with a window of at least MIN_S, at most MAX_S."""
    lo = hi = i
    while True:
        a, b = plan_window(rows, lo, hi)
        if (b - a) / F.FS >= MIN_S:
            return lo, hi, a, b
        for nlo, nhi in ((lo, hi + 1), (lo - 1, hi)):
            if 0 <= nlo and nhi < len(rows):
                a2, b2 = plan_window(rows, nlo, nhi)
                if (b2 - a2) / F.FS <= MAX_S and (rows[nhi]["L"] or nhi == hi) and (rows[nlo]["L"] or nlo == lo or True):
                    lo, hi = nlo, nhi
                    break
        else:
            return lo, hi, a, b


def cut(run, a_b, mm=None):
    """Input samples of the recording for baseband range (a, b): start aligned to the resampler's period q (same phase as the field decode)."""
    fs = run["fs"]
    ratio = Fraction(F.FS / fs).limit_denominator(5000)
    p, q = ratio.numerator, ratio.denominator
    a, b = a_b
    lo = max(0, int(a * q / p)) // q * q
    hi = int(np.ceil(b * q / p))
    n = run["path"].stat().st_size // 8
    hi = min(hi, n)
    mm = np.memmap(run["path"], np.complex64, "r", shape=(n,))
    return np.array(mm[lo:hi]), lo


# ----------------------------------------------------------------------------------------------------------- selection
def clean(run, eng):
    return not run["moving"] and run["device"] == "rtlsdr" and eng.get(run["stem"], "") != "on"


def usable(run, i, need_neighbours=True):
    rows = run["rows"]
    r = rows[i]
    if r["clip"] > 0:
        return False
    if need_neighbours:
        for k in (i - 1, i + 1):
            if 0 <= k < len(rows) and not rows[k]["hdr_ok"] and not (rows[k]["status"] in ("header", "truncated")):
                return False
    return True


def select(root, runs_filter=None):
    """The candidate list: dicts {name, tags, run, i (target row), cat, prio}. Deterministic. prio: lower is dropped last."""
    thr = threshold_table()
    stems = sorted(p.name[len("field_rec_"):] for p in (root / "analysis" / "results").glob("field_rec_*")
                   if (root / "recordings" / f"rec_{p.name[len('field_rec_'):]}.cf32").exists())
    stems = [s for s in stems if s.startswith(("rtlsdr_", "hackrf_")) and (not runs_filter or s in runs_filter)]
    stems = [s for s in stems if (root / "analysis" / "results" / f"field_rec_{s}" / "bursts.csv").exists()]
    eng = engine_state(stems, root)
    runs = {}
    for s in stems:
        try:
            r = load_run(s, root)
        except (OSError, KeyError, json.JSONDecodeError):
            continue
        if r["rows"]:
            runs[s] = r
    cands, used = [], set()

    def add(cat, run, i, prio, tag=""):
        if (run["stem"], i) in used:
            return False
        used.add((run["stem"], i))
        for k in range(max(0, i - 2), min(len(run["rows"]), i + 3)):   # a burst appears in one excerpt only (roughly)
            used.add((run["stem"], k))
        cands.append({"cat": cat, "run": run["stem"], "i": i, "prio": prio, "tag": tag})
        return True

    clean_runs = [r for r in runs.values() if clean(r, eng)]

    def pool(runs_, pred):
        for r in runs_:
            for i, x in enumerate(r["rows"]):
                if x["hdr_ok"] and x["mode_name"] and np.isfinite(x["est_snr"]) and usable(r, i) and pred(r, x):
                    yield r, i, x

    # 1 mode / rate grid, 33 cells; the SNR margin above the measured 10 % point is varied over the cells (3 ... 22 dB)
    for n, ((mname, rate), t) in enumerate(sorted(thr.items(), key=lambda kv: (mode_index(kv[0][0]), kv[0][1]))):
        target = 3 + (n * 7) % 20
        best = min(pool(clean_runs, lambda r, x: x["mode_name"] == mname and x["rate"] == rate and x["pay_ok"]),
                   key=lambda c: (abs(c[2]["est_snr"] - t - target), c[0]["stem"], c[1]), default=None)
        if best:
            add("grid", best[0], best[1], 1, f"{mname}|{rate}")
    # 2 near the threshold: margin -1 ... +1 dB, alternately decoded and failed, different cells
    near = {}
    for r, i, x in pool(runs.values(), lambda r, x: x["pay_ok"] is not None and r["device"] == "rtlsdr" and not r["moving"]):
        m = x["est_snr"] - thr.get((x["mode_name"], x["rate"]), 99)
        if -1.0 <= m <= 1.0:
            near.setdefault((x["mode_name"], x["rate"], bool(x["pay_ok"])), []).append((abs(m), r["stem"], i, r))
    picked = 0
    for ok in (True, False, True, False, True, False, True, False):
        keys = sorted((k for k in near if k[2] == ok and not any(c["tag"] == "|".join(k[:2]) and c["cat"] == "near" for c in cands)),
                      key=lambda k: (-len(near[k]), k))
        for k in keys:
            m, s, i, r = sorted(near[k], key=lambda t: t[:3])[0]
            if add("near", r, i, 2, "|".join(k[:2])):
                picked += 1
                break
    # 3 high SNR (30 dB and more)
    for r, i, x in sorted(pool(runs.values(), lambda r, x: x["pay_ok"] and x["est_snr"] >= 30 and r["device"] == "rtlsdr"),
                          key=lambda c: (c[2]["mode_name"], c[0]["stem"], c[1])):
        if sum(c["cat"] == "high" for c in cands) < 3 and not any(c["cat"] == "high" and c["tag"] == x["mode_name"] for c in cands):
            add("high", r, i, 2, x["mode_name"])
    # 4 fading: mobile runs, decoded and failed payloads, headers that fail
    for r in sorted((r for r in runs.values() if r["moving"] and r["device"] == "rtlsdr"), key=lambda r: r["stem"]):
        for ok in (False, True):
            c = [(abs(x["est_snr"] - 12), i) for i, x in enumerate(r["rows"]) if x["hdr_ok"] and x["mode_name"] and x["pay_ok"] == ok
                 and np.isfinite(x["est_snr"]) and usable(r, i) and x["mode_name"].startswith(("16", "QPSK"))]
            if c and sum(k["cat"] == "fading" for k in cands) < 8:
                add("fading", r, sorted(c)[len(c) // 3][1], 2, "failed" if not ok else "decoded")
    # 5 ignition noise: engine idling / running, failures at a good SNR margin and decoded bursts next to them
    for s in sorted(runs):
        r = runs[s]
        if eng.get(s) == "on" and r["device"] == "rtlsdr" and not r["moving"] and sum(k["cat"] == "ignition" for k in cands) < 6:
            fails = [i for i, x in enumerate(r["rows"]) if x["hdr_ok"] and x["pay_ok"] is False and usable(r, i)
                     and x["est_snr"] - thr.get((x["mode_name"], x["rate"]), 99) > 1.5]
            oks = [i for i, x in enumerate(r["rows"]) if x["hdr_ok"] and x["pay_ok"] and usable(r, i)]
            if fails:
                add("ignition", r, fails[len(fails) // 2], 2, "failed")
            if oks and fails:
                add("ignition", r, min(oks, key=lambda i: abs(i - fails[len(fails) // 2]) if abs(i - fails[len(fails) // 2]) > 6 else 10 ** 9), 3, "decoded")
    # 6 weak bursts: lowest preamble correlation among decoded headers, one per run
    weak = []
    for r in runs.values():
        c = [(x["rho"], i) for i, x in enumerate(r["rows"]) if x["hdr_ok"] and np.isfinite(x["rho"]) and usable(r, i, False)]
        if c:
            weak.append((min(c), r["stem"]))
    for (rho, i), s in sorted(weak)[:3]:
        add("weak", runs[s], i, 2, f"rho {rho:.2f}")
    # 7 overlapping / double bursts (start inside the previous burst)
    for r in runs.values():
        for i in range(1, len(r["rows"])):
            p, x = r["rows"][i - 1], r["rows"][i]
            if p["L"] and x["start"] < p["start"] + p["L"] and sum(c["cat"] == "overlap" for c in cands) < 2:
                add("overlap", r, i - 1, 1, "double")
    # 8 headers that fail
    for r in sorted(runs.values(), key=lambda r: (-sum(not x["hdr_ok"] for x in r["rows"]), r["stem"])):
        fails = [i for i, x in enumerate(r["rows"]) if not x["hdr_ok"] and x["status"] == "header" and 0 < i < len(r["rows"]) - 1]
        if fails and sum(c["cat"] == "hdrfail" for c in cands) < 5:
            add("hdrfail", r, fails[len(fails) // 2], 2, "header CRC")
            if len(fails) > 10 and sum(c["cat"] == "hdrfail" for c in cands) < 5:
                add("hdrfail", r, fails[len(fails) // 5], 3, "header CRC")
    # 9 HackRF (TCXO, clock offset about 0; the 2026-10-24 runs sit at -1 .. -2 dB SNR: headers decode, payloads fail)
    for r in (runs[s] for s in sorted(runs) if runs[s]["device"] == "hackrf"):
        oks = [i for i, x in enumerate(r["rows"]) if x["hdr_ok"] and x["mode_name"] and usable(r, i)]
        for i in oks[:: max(1, len(oks) // 2)][:2]:
            add("hackrf", r, i, 2, "header decoded, payload fails (-2 .. 0 dB)")
    # 10 long bursts
    for r in (runs[s] for s in sorted(runs)):
        c = [i for i, x in enumerate(r["rows"]) if x["hdr_ok"] and x["length"] and int(x["length"]) >= 2000 and x["pay_ok"]]
        if c and not any(k["cat"] == "long" and k["run"] == r["stem"] for k in cands):
            add("long", r, c[len(c) // 2], 1, f"{r['rows'][c[0]]['length']} B")
    # 11 empty-channel noise: recordings with no burst found (windows without a detected burst are made in build)
    for s in ("rtlsdr_20261101T112500Z",):
        if s in runs or (root / "recordings" / f"rec_{s}.cf32").exists():
            cands.append({"cat": "noise", "run": s, "i": None, "prio": 1, "tag": "empty channel"})
    return cands, runs, eng


def noise_run(stem, root):
    """Pseudo run for a recording without bursts (noise excerpts)."""
    rec = root / "recordings" / f"rec_{stem}.cf32"
    meta = json.loads(rec.with_suffix(".sigmf-meta").read_text())
    g = meta["global"]
    fcp = root / "analysis" / "results" / f"field_rec_{stem}" / "field_check.json"
    fc = json.loads(fcp.read_text()) if fcp.exists() else {}
    return {"stem": stem, "path": rec, "meta": meta, "fc": fc, "rows": [], "fs": g["core:sample_rate"], "device": g.get("sounder:device", "rtlsdr"),
            "offset": g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0)), "freq": meta["captures"][0].get("core:frequency"),
            "moving": False, "pn": None, "site": str(fc.get("site") or ""), "note": str(fc.get("note") or "")}


def _clock_grid():
    from analysis import rx_v1
    return rx_v1.SFO_GRID


def refresh_expected(out, jobs):
    """Re-decode every excerpt in `out` with the current receiver and rewrite excerpt:expected / excerpt:bursts / excerpt:clock_grid (a
    deliberate change of the receiver, like the golden vectors: task 0054 item 1 made "rec" the default clock grid). Returns
    [(name, problems against the old expected)] for the report; the samples are not touched."""
    from modem.parallel import pmap
    metas = sorted(Path(out).glob("*.sigmf-meta"))
    items = []
    for m in metas:
        meta = json.loads(m.read_text())
        g = meta["global"]
        if (m.parent / g["core:dataset"]).exists():
            items.append((m, meta))
    got = pmap(_decode_task, [(m.parent / meta["global"]["core:dataset"], meta["global"], meta["global"].get("excerpt:noise_power_run"))
                              for m, meta in items], jobs)
    changes = []
    for (m, meta), new in zip(items, got):
        g = meta["global"]
        probs, _ = compare(g["excerpt:expected"], new, g.get("excerpt:tolerance_db", SNR_TOL_DB))
        if probs:
            changes.append((m.stem, probs))
        g["excerpt:expected"], g["excerpt:bursts"], g["excerpt:clock_grid"] = new, len(new), _clock_grid()
        m.write_text(json.dumps(meta, indent=1) + "\n")
    return changes


# ----------------------------------------------------------------------------------------------------------- build
def _decode_task(t):
    path, g, noise = t
    x = read_samples(path, g)
    return decode_samples(x, g["core:sample_rate"], g["excerpt:signal_offset_hz"], noise)


def excerpt_meta(spec, run, lo, nsamp, fmtinfo, expected, extra):
    g = run["meta"]["global"]
    first = run["meta"]["captures"][0]
    dt0 = first.get("core:datetime")
    stat = run["fc"].get("position") or {}
    return {"global": {
        "core:datatype": fmtinfo["datatype"], "core:sample_rate": run["fs"], "core:version": "1.0.0",
        "core:description": f"test excerpt ({spec['cat']}): {spec['tag']}; own transmission and noise only",
        "core:dataset": spec["name"] + EXT[fmtinfo["fmt"]], "core:recorder": "tools/make_excerpts.py",
        "excerpt:format_version": FORMAT_VERSION, "excerpt:category": spec["cat"], "excerpt:tag": spec["tag"],
        "excerpt:scale": fmtinfo["scale"], "excerpt:offset": fmtinfo["offset"], "excerpt:samples": nsamp,
        "excerpt:signal_offset_hz": run["offset"], "excerpt:centre_frequency_hz": run["freq"],
        "excerpt:source_recording": f"rec_{run['stem']}.cf32", "excerpt:source_start_sample": lo,
        "excerpt:source_datetime_utc": dt0,
        "excerpt:site": run["site"], "excerpt:site_state": stat.get("state"), "excerpt:distance_to_tx_m": stat.get("distance_to_tx_m"),
        "excerpt:engine": extra.get("engine"),
        "excerpt:receiver": {"device": run["device"], "gain": g.get("sounder:gain_elements") or g.get("sounder:gain_db"),
                             "ppm_setting": g.get("sounder:ppm"), "sample_rate": run["fs"], "hardware": g.get("core:hw")},
        "excerpt:clock_offset_ppm": extra.get("clock_ppm"),
        "excerpt:noise_power_run": run["pn"], "excerpt:tolerance_db": SNR_TOL_DB,
        "excerpt:impulses_per_s": extra.get("impulses_per_s"),
        "excerpt:target": extra.get("target"), "excerpt:expected": expected, "excerpt:bursts": len(expected),
        "excerpt:clock_grid": _clock_grid()},
        "captures": [{"core:sample_start": 0, "core:frequency": run["freq"], "core:datetime": dt0}],
        "annotations": [{"core:sample_start": int(round(b["start"] * run["fs"] / F.FS)), "core:sample_count": 0,
                         "core:label": f"{b.get('mode', '-')} {b.get('rate', '')} seq {b.get('seq', '-')}"} for b in expected]}


def impulses(x, fs, offset):
    """Impulses per second by the blanker's detector (ADR 0022 layout) on the excerpt."""
    from analysis import field_check as FC, impulse_blanker as IB
    p = IB.layout_params(IB.Params(), FC.BLANKER_LAYOUT)
    ratio = Fraction(F.FS / fs).limit_denominator(5000)
    xr = x if fs == F.FS else signal.resample_poly(x.astype(np.complex128), ratio.numerator, ratio.denominator)
    ev, _ = IB.detect(xr, F.FS, offset, p)
    return round(len(ev) / (len(xr) / F.FS), 2)


def true_payload(seq, length):
    return F.test_payload(seq, F.user_length(length))


def target_info(b):
    if b is None or not b.get("hdr_ok"):
        return None
    d = {"seq": b["seq"], "length": b["length"]}
    if "mode" in b:
        pl = true_payload(b["seq"], b["length"])
        d |= {"mode": b["mode"], "rate": b["rate"], "payload_sha256": hashlib.sha256(pl).hexdigest(), "payload_bytes": len(pl),
              "payload_source": "sounder.frame_v1.test_payload(seq, payload_bytes)", "snr_db": b.get("snr_db"),
              "sinr_db": snr_of(b)[0]}
    return d


def noise_windows(run, n, dur=0.5, seed=1):
    """n noise windows of dur s without any burst (the field_check decode of the recording found none): evenly spread positions."""
    nsamp = run["path"].stat().st_size // 8
    rng = np.random.default_rng(seed)
    total = nsamp / run["fs"]
    return [(float(t), float(t) + dur) for t in np.sort(rng.uniform(1.0, total - dur - 1.0, n))]


def build_candidates(root, work, jobs=None, runs_filter=None, log=print):
    """Cut every candidate excerpt as cf32 into work/, decode it, drop what does not fit (no payload expected for a grid cell, ...).
    Returns the list of specs with 'expected' (the cf32 decode)."""
    cands, runs, eng = select(root, runs_filter)
    clocks = clock_offsets(root)
    work.mkdir(parents=True, exist_ok=True)
    specs = []
    for n, c in enumerate(cands):
        if c["cat"] == "noise":
            run = noise_run(c["run"], root)
            for k, (t0, t1) in enumerate(noise_windows(run, 3)):
                specs.append({**c, "k": k, "run_obj": run, "window_s": (t0, t1), "name": f"noise_{run['device']}_{c['run'].split('_')[1][2:8]}_{c['run'].split('_')[1][9:13]}_{k}"})
            continue
        run = runs[c["run"]]
        lo, hi, a, b = grow(run["rows"], c["i"])
        c = {**c, "run_obj": run, "rows_range": (lo, hi), "window": (a, b)}
        d = run["stem"].split("_")[1]
        c["name"] = f"{c['cat']}_{run['device']}_{d[2:8]}_{d[9:13]}_{int(run['rows'][c['i']]['seq'] or c['i']):05d}"
        specs.append(c)
    # add extra noise excerpts from the gaps-only 'noise_rec' recordings
    for s in ("rtlsdr_20261101T112139Z", "rtlsdr_20261101T130601Z", "rtlsdr_20261101T144913Z", "rtlsdr_20261101T133524Z"):
        if (root / "recordings" / f"rec_{s}.cf32").exists():
            run = noise_run(s, root)
            specs.append({"cat": "noise", "run": s, "i": None, "prio": 1, "tag": "empty channel" + (", engine on" if s.endswith("130601Z") else ""),
                          "k": 0, "run_obj": run, "window_s": noise_windows(run, 1, seed=7)[0],
                          "name": f"noise_{run['device']}_{s.split('_')[1][2:8]}_{s.split('_')[1][9:13]}"})
    seen = set()
    for sp in specs:
        base, k = sp["name"], 1
        while sp["name"] in seen:
            sp["name"] = f"{base}_{k}"
            k += 1
        seen.add(sp["name"])
    # cut
    for sp in specs:
        run = sp["run_obj"]
        if sp["cat"] == "noise":
            t0, t1 = sp["window_s"]
            ratio = Fraction(F.FS / run["fs"]).limit_denominator(5000)
            ab = (int(t0 * F.FS), int(t1 * F.FS))
        else:
            ab = sp["window"]
        x, lo = cut(run, ab)
        sp["x"], sp["lo"] = x, lo
    sp_clock = {}
    for sp in specs:
        run = sp["run_obj"]
        sp["clock_ppm"] = ({"value": -0.25, "source": "docs/test-plan.md tasks 0008 / 0014 (HackRF TCXO clock, -0.2 .. -0.3 ppm)"}
                           if run["device"] == "hackrf" else
                           {"value": clocks.get(run["stem"]), "field_range_ppm": [16, 19], "source": "analysis/results/sclock_field_20261031 (median of the burst estimates with 1000+ symbols, grid step 15 ppm); RTL-SDR field value +16 .. +19 ppm (docs/field-results-20261101.md)"})
    return specs, eng


def decode_specs(specs, jobs=None):
    """Decode every spec's cf32 samples (parallel); sets sp['expected'] (+ noise_power of the run)."""
    tasks = []
    for sp in specs:
        g = {"core:datatype": "cf32_le", "core:sample_rate": sp["run_obj"]["fs"], "excerpt:signal_offset_hz": sp["run_obj"]["offset"]}
        tasks.append((sp["name"], sp["x"], g, sp["run_obj"]["pn"]))
    res = pmap(_decode_mem, tasks, jobs=jobs)
    for sp, r in zip(specs, res):
        sp["expected"] = r
    return specs


def _decode_mem(t):
    name, x, g, pn = t
    return decode_samples(x, g["core:sample_rate"], g["excerpt:signal_offset_hz"], pn)


def write_all(specs, out, fmt, eng):
    """Write every excerpt in fmt with its metadata; returns the total size in bytes."""
    out.mkdir(parents=True, exist_ok=True)
    total = 0
    for sp in specs:
        run = sp["run_obj"]
        path = out / (sp["name"] + EXT[fmt])
        info = write_samples(path, sp["x"], fmt)
        info["fmt"] = fmt
        tgt = None
        if sp.get("i") is not None:
            # the target burst of the cut: the expected burst whose start is nearest the catalogue start
            a = sp["window"][0]
            exp = sp["expected"]
            want = sp["run_obj"]["rows"][sp["i"]]["start"] - a
            tgt = min(exp, key=lambda b: abs(b["start"] - want), default=None)
            if tgt is not None and abs(tgt["start"] - want) > 2000:
                tgt = None
        extra = {"engine": eng.get(run["stem"]) or None, "clock_ppm": sp["clock_ppm"], "target": target_info(tgt),
                 "impulses_per_s": impulses(sp["x"], run["fs"], run["offset"])}
        meta = excerpt_meta(sp, run, sp["lo"], len(sp["x"]), info, sp["expected"], extra)
        (out / (sp["name"] + ".sigmf-meta")).write_text(json.dumps(meta, indent=1) + "\n")
        total += path.stat().st_size
    return total


def format_test(specs, work, jobs=None, out_json=None):
    """cf32 vs cs16 vs ci8 on the whole candidate set. Each format: write, read back, decode, compare with the cf32 decode.
    The winner is the smallest format without any problem."""
    res = {"criterion": f"identical burst counts, header / payload results, payload hashes and SNR (SINR and SNR in 34 kHz) within {SNR_TOL_DB} dB",
           "excerpts": len(specs), "formats": {}}
    for fmt in FORMATS:
        d = work / f"fmt_{fmt}"
        d.mkdir(parents=True, exist_ok=True)
        tasks, size = [], 0
        for sp in specs:
            p = d / (sp["name"] + EXT[fmt])
            info = write_samples(p, sp["x"], fmt)
            size += p.stat().st_size
            g = {"core:datatype": info["datatype"], "core:sample_rate": sp["run_obj"]["fs"], "excerpt:scale": info["scale"],
                 "excerpt:offset": info["offset"], "excerpt:signal_offset_hz": sp["run_obj"]["offset"]}
            tasks.append((str(p), g, sp["run_obj"]["pn"]))
        got = pmap(_decode_task, tasks, jobs=jobs)
        bad, maxdev, lossless = [], 0.0, 0
        for sp, g in zip(specs, got):
            probs, dev = compare(sp["expected"], g)
            maxdev = max(maxdev, dev)
            if probs:
                bad.append({"excerpt": sp["name"], "device": sp["run_obj"]["device"], "problems": probs[:4]})
        res["formats"][fmt] = {"bytes": size, "mb": round(size / 1e6, 2), "excerpts_with_problems": len(bad), "max_snr_deviation_db": round(maxdev, 4),
                               "ok": not bad, "problems": bad[:12]}
        if fmt != "cf32":
            res["formats"][fmt]["quantiser"] = "lattice (lossless) for %d of %d excerpts" % (
                sum(_is_lattice(sp["x"], fmt) for sp in specs), len(specs))
    ok = [f for f in FORMATS if res["formats"][f]["ok"]]
    res["winner"] = min(ok, key=lambda f: res["formats"][f]["bytes"]) if ok else "cf32"
    res["note"] = "the 8-bit format was tested last and not below (a smaller format is not tried)"
    if out_json:
        Path(out_json).write_text(json.dumps(res, indent=1) + "\n")
    return res


def _is_lattice(x, fmt):
    parts = np.r_[x.real, x.imag]
    u = np.unique(parts)
    return 2 <= len(u) <= 512


# ----------------------------------------------------------------------------------------------------------- content check
def content_check_one(path, g, expected, nbin=1024):
    """Other signals in one excerpt: in-channel power outside the decoded bursts, the beacon region 144.962 MHz, strong lines
    anywhere in the 250 kHz band (information only). Returns a dict of findings."""
    x = read_samples(path, g)
    fs, fc, off = g["core:sample_rate"], g.get("excerpt:centre_frequency_hz"), g["excerpt:signal_offset_hz"]
    f, t, Z = signal.stft(x.astype(np.complex64), fs=fs, nperseg=nbin, noverlap=0, return_onesided=False, boundary=None, padded=False)
    f = np.fft.fftshift(f)
    P = np.fft.fftshift(np.abs(Z) ** 2, axes=0)          # bins x frames
    dt = t[1] - t[0] if len(t) > 1 else nbin / fs
    res = {"frames": int(P.shape[1]), "frame_ms": round(dt * 1e3, 2), "findings": []}
    # frames occupied by our decoded bursts (start .. end + 3 ms) and by undecoded detections (listed separately)
    occ = np.zeros(P.shape[1], bool)
    from analysis import rx_v1
    for b in expected:
        a = b["start"] / F.FS
        if b.get("hdr_ok"):
            L = rx_v1.burst_samples(F.Header(mode=fec_mode_index(b), rate=F.RATE_LABELS.index(b["rate"]), length=b["length"])) if "mode" in b \
                else rx_v1.burst_samples(F.Header(length=0))
            e = a + L / F.FS + 0.004
        else:
            e = a + 0.01
        occ |= (t >= a - 0.004 - dt) & (t <= e + dt)
        # a failed header (a detected burst of unknown length): everything up to the next detection belongs to the candidate
    ch = np.abs(f - off) <= CHANNEL_HZ
    chp = P[ch].sum(0)
    free = ~occ
    floor = np.median(chp[free]) if free.sum() >= 3 else np.median(chp)
    res["channel_noise_floor_db"] = round(10 * np.log10(floor + 1e-30), 1)
    hot = free & (chp > 2.5 * floor)                       # 4 dB over the median of the free frames
    runs_ = _runs(hot)
    for a, b in runs_:
        seg = P[:, a:b + 1].sum(1)
        chs = seg[ch]
        total = chs.sum()
        pk = chs.max() / (total + 1e-30)
        wide = int(np.sum(chs > 0.1 * chs.max())) * fs / nbin
        kind = ("impulse (broadband, %d frame)" % (b - a + 1)) if b - a < 2 and wide > 5e3 else \
            ("carrier-only" if pk > 0.5 and wide < 1.5e3 else "wideband / modulated")
        res["findings"].append({"where": "channel", "t_s": round(float(t[a]), 3), "frames": b - a + 1, "over_floor_db": round(float(10 * np.log10(chp[a:b + 1].max() / floor)), 1),
                                "kind": kind, "width_hz": round(wide)})
    # beacon region
    if fc:
        fb = BEACON_HZ - fc
        if abs(fb) < fs / 2 - 8e3:
            sel = np.abs(f - fb) <= 5e3
            bp = P[sel].sum(0)
            bfloor = np.median(bp)
            bh = bp > 8 * bfloor
            for a, b in _runs(bh):
                seg = P[sel][:, a:b + 1].sum(1)
                pk = seg.max() / (seg.sum() + 1e-30)
                res["findings"].append({"where": "beacon 144.962 MHz", "t_s": round(float(t[a]), 3), "frames": b - a + 1,
                                        "over_floor_db": round(float(10 * np.log10(bp[a:b + 1].max() / bfloor)), 1),
                                        "kind": ("impulse (broadband, %d frame)" % (b - a + 1)) if b - a < 2 and pk < 0.2 else
                                        "carrier-only" if pk > 0.5 else "modulated: information possible, cut out"})
            res["beacon_in_band"] = True
        else:
            res["beacon_in_band"] = False
    # lines anywhere (information only): mean spectrum of the free frames, local excess over the median
    Pm = P[:, free].mean(1) if free.sum() >= 3 else P.mean(1)
    db = 10 * np.log10(Pm + 1e-30)
    med = signal.medfilt(db, 63)
    lines = [(float(f[k]), float(db[k] - med[k])) for k in np.flatnonzero(db - med > 12) if abs(f[k] - off) > CHANNEL_HZ]
    res["lines_outside_channel"] = [{"offset_khz": round(a / 1e3, 1), "rf_mhz": round((fc + a) / 1e6, 4) if fc else None, "over_median_db": round(d, 1)}
                                    for a, d in lines[:6]]
    return res


def fec_mode_index(b):
    return mode_index(b["mode"])


def _runs(mask):
    out, k, n = [], 0, len(mask)
    while k < n:
        if mask[k]:
            j = k
            while j + 1 < n and mask[j + 1]:
                j += 1
            out.append((k, j))
            k = j + 1
        else:
            k += 1
    return out


def check_content(out, jobs=None, log=print):
    """content_check.md for all excerpts in out (those with sample files)."""
    metas = sorted(out.glob("*.sigmf-meta"))
    items = []
    for m in metas:
        g = json.loads(m.read_text())["global"]
        p = out / g["core:dataset"]
        if p.exists():
            items.append((p, g))
    res = pmap(_content_task, items, jobs=jobs)
    lines = ["# Content check of the test excerpts", "",
             "Generated by `python3 -m tools.make_excerpts --check-content`. Rule (owner, 2026-11-04): only our own transmissions and noise. "
             "Checked per excerpt: (1) power inside the 34 kHz channel outside the decoded bursts, (2) the beacon region 144.962 MHz (+-5 kHz), "
             "(3) strong lines elsewhere in the 250 kHz recording band (information only: the receivers see them, they are not inside the "
             "channel or the beacon region). Carrier-only findings are acceptable; anything marked `modulated` must be cut out. "
             "Method: STFT with 1024 points (4.1 ms frames); free frames = frames without a decoded burst; hot = more than 4 dB over the "
             "median of the free frames (channel) or 9 dB (beacon).", ""]
    attention = []
    for (p, g), r in zip(items, res):
        for fd in r["findings"]:
            if fd["kind"].startswith(("modulated", "wideband")):
                attention.append((g["core:dataset"], fd))
    lines += [f"Excerpts checked: {len(items)}. Findings needing a look: {len(attention)}.", ""]
    if attention:
        lines += ["## Needs the owner's attention", ""] + [f"- `{n}`: {fd['where']} t={fd['t_s']} s, {fd['frames']} frames, {fd['over_floor_db']} dB over floor, {fd['kind']}, width {fd['width_hz']} Hz"
                                                           if "width_hz" in fd else f"- `{n}`: {fd['where']} t={fd['t_s']} s, {fd['kind']}, {fd['over_floor_db']} dB" for n, fd in attention] + [""]
    lines += ["## Per excerpt", "", "| excerpt | site | bursts | beacon band | channel findings | beacon findings | lines outside the channel (offset kHz, dB over median) |", "|---|---|---|---|---|---|---|"]
    for (p, g), r in zip(items, res):
        chf = [fd for fd in r["findings"] if fd["where"] == "channel"]
        bf = [fd for fd in r["findings"] if fd["where"].startswith("beacon")]
        kinds = lambda L: "; ".join(f"{fd['kind']} {fd['over_floor_db']} dB @{fd['t_s']} s" for fd in L[:3]) + (f" (+{len(L) - 3})" if len(L) > 3 else "") if L else "none"
        ln = ", ".join(f"{d['offset_khz']} ({d['over_median_db']})" for d in r["lines_outside_channel"][:3]) or "none"
        lines.append(f"| {p.stem} | {g.get('excerpt:site', '')} | {g.get('excerpt:bursts')} | {'in band' if r.get('beacon_in_band') else 'outside'} | {kinds(chf)} | {kinds(bf)} | {ln} |")
    lines += ["", "Provenance: every excerpt is cut from a run of our own transmitter (TX log, site card `docs/onair-site-card.csv`); the callsign of every "
              "decoded burst is OE3TEC. In-channel power that no decoded burst explains is listed above (undecoded bursts of our own ladder with failed "
              "headers, impulses of the car's ignition, or foreign signals; the owner decides on each line).", ""]
    (out / "content_check.md").write_text("\n".join(lines))
    return items, res, attention


def _content_task(t):
    p, g = t
    return content_check_one(p, g, g["excerpt:expected"])


# ----------------------------------------------------------------------------------------------------------- ladder (task 0054 item 10)
LADDER_CAT = "ladder_hackrf"
LADDER_DIR = REPO / "recordings" / "latency_20261104"
LADDER_RESULTS = REPO / "bench" / "results" / "latency_ladder_20261104" / "results.json"


def ladder_run(gain, raw, results):
    """Pseudo run for ladder_g<gain>_hackrf.cf32 (clean HackRF recording of the 2026-11-04 bench run) plus the known level of the step."""
    rec = Path(raw) / f"ladder_g{gain}_hackrf.cf32"
    meta = json.loads(rec.with_suffix(".sigmf-meta").read_text())
    g = meta["global"]
    row = next(r for r in results["ladder"]["rows"] if int(r["lime_gain"]) == int(gain))
    lime = json.loads((Path(raw) / f"ladder_g{gain}_lime.sigmf-meta").read_text())["global"]
    run = {"stem": f"ladder_g{gain}_hackrf", "path": rec, "meta": meta, "fc": {}, "rows": [], "fs": g["core:sample_rate"], "device": "hackrf",
           "offset": g["sounder:signal_offset_hz"], "freq": g.get("sounder:frequency") or meta["captures"][0].get("core:frequency"),
           "moving": False, "pn": None, "site": "bench, conducted (Lime TX -> attenuators -> HackRF)", "note": "",
           "known_level": {"gain_step": int(gain), "lime_tx_dbm": round(row["lime_dbm"], 2), "at_input_dbm": round(row["at_hackrf_dbm"], 2),
                           "hackrf_rx_gain": {**(g.get("sounder:gain_elements") or {}), "label": row["hackrf_rx"]},
                           "expected_snr_34k_db": round(row["expected_snr_34k_db"], 1),
                           "measured_snr_34k_db": round(row["check"]["snr_34k_db_est"], 1), "level_dbfs_median": round(row["check"]["level_dbfs_median"], 1),
                           "lime_tx_gain_db": (lime.get("sounder:tx") or {}).get("radio", {}).get("gain"), "source": "bench/results/latency_ladder_20261104/results.json"}}
    return run


def ladder_decode(run):
    """Whole recording through the plain receiver: rows (start, L, header, payload result) and the noise power from the gaps between the bursts."""
    from analysis import rx_v1
    x = np.array(np.memmap(run["path"], np.complex64, "r"))
    bursts = decode_samples(x, run["fs"], run["offset"], None)
    y = to_baseband(x, run["fs"], run["offset"])
    h = signal.firwin(257, CHANNEL_HZ, fs=F.FS)
    pw = np.abs(signal.oaconvolve(y, h, mode="same")) ** 2
    rows, gaps = [], []
    for b in bursts:
        L = rx_v1.burst_samples(F.Header(mode=mode_index(b["mode"]), rate=F.RATE_LABELS.index(b["rate"]), length=b["length"])) if b.get("mode") else None
        rows.append({**b, "L": L})
    for a, b in zip(rows[:-1], rows[1:]):
        if a["L"]:
            g0, g1 = a["start"] + a["L"] + int(0.004 * F.FS), b["start"] - int(0.002 * F.FS)
            if g1 - g0 > 200:
                gaps.append(pw[g0:g1].mean())
    run["pn"] = float(np.median(gaps)) if gaps else None
    for r in rows:
        r["start_row"] = r["start"]
    return rows


def ladder_pick(rows_by_gain):
    """[(gain, row index, tag, prio)]: gain 0 (near threshold): failing payloads in different cells, passing high modes and one low mode;
    other steps: three cells each, modes rotated over the steps, 28.3k twice and 14.15k / 7.08k alternately."""
    picks = []
    n = len(fec.MODES)
    for gain, rows in rows_by_gain.items():
        ok_rows = [i for i in range(1, len(rows) - 1) if rows[i].get("mode") and rows[i]["L"]]
        def cell(i):
            return (mode_index(rows[i]["mode"]), F.RATE_LABELS.index(rows[i]["rate"]))
        if gain == 0:
            seen = set()
            fails = []
            for i in ok_rows:
                if not rows[i]["pay_ok"] and cell(i) not in seen and (cell(i)[0], 0) not in seen:
                    seen.add(cell(i))
                    fails.append(i)
            # spread: the failing cells sorted by mode, every second one, at most 5
            for i in fails[:: max(1, len(fails) // 5)][:5]:
                picks.append((gain, i, "near threshold, payload fails", 1))
            hi = [i for i in ok_rows if rows[i]["pay_ok"] and rows[i]["mode"].startswith("64-QAM")]
            used = set()
            for i in hi:
                if cell(i)[1] not in used and len(used) < 3:
                    used.add(cell(i)[1])
                    picks.append((gain, i, "near threshold, payload decoded", 1))
            lo = [i for i in ok_rows if rows[i]["pay_ok"] and rows[i]["mode"] in ("QPSK 1/2", "16-QAM 3/4")]
            for i in lo[:: max(1, len(lo) // 2)][:2]:
                picks.append((gain, i, "low mode, decoded", 2))
        else:
            s = gain // 10
            for k in range(3):
                m = (3 * s + 4 * k) % n
                r = [0, 1, 0][k] if s % 2 == 0 else [0, 2, 0][k]
                if k == 2:
                    r = 0
                cand = [i for i in ok_rows if cell(i) == (m, r) and rows[i]["pay_ok"]]
                if cand:
                    picks.append((gain, cand[len(cand) // 2], "known level", 2 + (k == 1)))
    return picks


def add_ladder(raw=LADDER_DIR, out=OUT, work=Path("/tmp/excerpts_work_ladder"), jobs=None, fmt="auto", budget_mb=BUDGET_MB, log=print):
    """Add excerpts of the clean HackRF ladder recordings to `out` WITHOUT touching the existing ones. Cuts the picks as cf32, decodes them,
    runs the format test on them (cf32 / cs16 / ci8), writes the smallest format that leaves decoding unchanged (or `fmt`), the metadata with
    excerpt:known_level, and keeps the whole folder within budget_mb. Returns (names written, format test result, total bytes of the folder)."""
    results = json.loads(LADDER_RESULTS.read_text())
    runs, rows_by_gain = {}, {}
    for gain in (0, 10, 20, 30, 40, 50):
        run = ladder_run(gain, raw, results)
        rows_by_gain[gain] = ladder_decode(run)
        run["rows"] = rows_by_gain[gain]
        runs[gain] = run
        log(f"gain {gain}: {len(run['rows'])} bursts, noise power {run['pn']:.3e}")
    specs = []
    for gain, i, tag, prio in ladder_pick(rows_by_gain):
        run = runs[gain]
        lo, hi, a, b = grow(run["rows"], i)
        r = run["rows"][i]
        x, start = cut(run, (a, b))
        name = f"{LADDER_CAT}_g{gain:02d}_{r['mode'].replace(' ', '').replace('/', '-').lower()}_{r['rate']}_{int(r['seq']):05d}"
        specs.append({"cat": LADDER_CAT, "tag": f"{r['mode']} {r['rate']}, gain step {gain}: {tag}", "run_obj": run, "i": i, "window": (a, b),
                      "x": x, "lo": start, "prio": prio, "name": name, "clock_ppm": {"value": -0.25, "source": "docs/test-plan.md tasks 0008 / 0014 (HackRF TCXO clock, -0.2 .. -0.3 ppm)"}})
    decode_specs(specs, jobs)
    work.mkdir(parents=True, exist_ok=True)
    ft = format_test(specs, work, jobs, work / "format_test_ladder.json")
    f = ft["winner"] if fmt == "auto" else fmt
    bpS = {"cf32": 8, "cs16": 4, "ci8": 2}[f]
    existing = sum(q.stat().st_size for e in EXT.values() for q in Path(out).glob("*" + e))
    order = sorted(specs, key=lambda s: (-s["prio"], -len(s["x"])))
    dropped = []
    while existing + sum(len(s["x"]) * bpS for s in specs) > budget_mb * 1e6 and order:
        d = order.pop(0)
        specs.remove(d)
        dropped.append(d["name"])
    ft["dropped_for_budget"] = dropped
    written = []
    for sp in specs:
        run = sp["run_obj"]
        path = Path(out) / (sp["name"] + EXT[f])
        info = write_samples(path, sp["x"], f)
        info["fmt"] = f
        want = run["rows"][sp["i"]]["start"] - sp["window"][0]
        tgt = min(sp["expected"], key=lambda b: abs(b["start"] - want), default=None)
        if tgt is not None and abs(tgt["start"] - want) > 2000:
            tgt = None
        meta = excerpt_meta(sp, run, sp["lo"], len(sp["x"]), info, sp["expected"],
                            {"engine": None, "clock_ppm": sp["clock_ppm"], "target": target_info(tgt), "impulses_per_s": impulses(sp["x"], run["fs"], run["offset"])})
        g = meta["global"]
        g["excerpt:known_level"] = run["known_level"]
        g["excerpt:source_recording"] = f"latency_20261104/ladder_g{run['known_level']['gain_step']}_hackrf.cf32 (device rate, decimated after recording, no sample loss)"
        g["excerpt:receiver"] = {**g["excerpt:receiver"], "gain": run["known_level"]["hackrf_rx_gain"], "ppm_setting": 0.0,
                                 "note": "HackRF One clone with TCXO; recorded at the device rate 2.0376 MS/s and decimated afterwards (task 0054 item 9)"}
        (Path(out) / (sp["name"] + ".sigmf-meta")).write_text(json.dumps(meta, indent=1) + "\n")
        written.append(path.name)
    total = sum(q.stat().st_size for e in EXT.values() for q in Path(out).glob("*" + e))
    ft["final"] = {"format": f, "added": len(written), "bytes_added": sum((Path(out) / n).stat().st_size for n in written), "folder_bytes": total}
    (Path(out) / "format_test_ladder.json").write_text(json.dumps(ft, indent=1) + "\n")
    return written, ft, total


# ----------------------------------------------------------------------------------------------------------- README
def write_readme(out, specs_meta, fmt, ft):
    cells = {}
    for m in specs_meta:
        for b in m["global"]["excerpt:expected"]:
            if b.get("mode"):
                cells.setdefault((b["mode"], b["rate"]), []).append(m["global"].get("excerpt:category"))
    modes = [x["name"] for x in fec.MODES]
    rates = list(F.RATE_LABELS)
    L = ["# Test excerpts (task 0053 item 7)", "",
         "Short excerpts of our own transmissions (a burst, neighbours as needed for 0.2 - 1 s, noise lead-in and tail) cut from the local field and "
         "bench recordings by `tools/make_excerpts.py`; the inputs of the Python receiver test (`tests/test_excerpts.py`) and of the C++ equivalence test. "
         "Complete recordings stay out of git (owner exception, CLAUDE.md 2026-11-04). Only our own transmissions and noise: `content_check.md`.", "",
         f"Sample format: **{fmt}** ({DATATYPE[fmt]}; `excerpt:scale` and `excerpt:offset` in the metadata: x = q * scale + offset). "
         "Format test (cf32 / cs16 / ci8, identical decoding and SNR within 0.05 dB on the whole set): `format_test.json`. "
         "Each `<name>.sigmf-meta` holds the true payload (SHA-256 + length; the content is `sounder.frame_v1.test_payload(seq, n)`), the SNR in 34 kHz and the "
         "SINR per burst, site, receiver, clock offset, source recording and the expected receiver result (`excerpt:expected`: burst list of the "
         "plain Python receiver `analysis.rx_v1.receive`, no blanker, no channel filter).", ""]
    L += ["Regenerate: `python3 -m tools.make_excerpts build` (needs the local recordings). The excerpt files are listed in `pending_samples.txt` until the owner has read "
          "`content_check.md`; see `.gitignore` of this folder.", ""]
    L += ["## Coverage", "", "Mode x rate cells (header-decoded bursts of that cell over all excerpts, target and neighbours, payload decoded or not):", "",
          "| mode | " + " | ".join(rates) + " |", "|---|" + "---|" * len(rates)]
    for mname in modes:
        L.append(f"| {mname} | " + " | ".join(str(len(cells.get((mname, r), []))) if cells.get((mname, r)) else "**missing**" for r in rates) + " |")
    L += ["", "## Missing coverage cells (no recording yet)", "",
          "- **Double / overlapping burst:** none in the recordings (the receiver never found a start inside the previous burst); needs a two-station bench recording.",
          "- **HackRF ladder (all modes at known levels, task 0053 item 2d, `bench/latency_ladder.py`):** pending, the owner's bench run. The HackRF excerpts so far are the two 2026-10-24 runs at -2 .. 0 dB SNR (headers decode, payloads fail), so there is no HackRF excerpt with a decoded payload and none with a large clock offset (its TCXO offset is -0.25 ppm).",
          "- **Pure AWGN (conducted, no fading):** the static line-of-sight runs (Site A, in front of home) are used as AWGN-like; conducted bench recordings with the HackRF will fill this.",
          "- **SNR below the 10 % point -1 dB with a decoded payload** is thin: the weak / near excerpts and the HackRF ones cover it with failed payloads.", "", "## Excerpt list", "", "| name | category | target | seq | SNR 34 kHz dB | margin over 10 % point dB | bursts | s | site | clock ppm |", "|---|---|---|---|---|---|---|---|---|---|"]
    thr = threshold_table()
    for m in specs_meta:
        g = m["global"]
        t = g.get("excerpt:target") or {}
        snr = t.get("snr_db")
        mar = (snr - thr[(t["mode"], t["rate"])]) if snr is not None and "mode" in t and (t["mode"], t["rate"]) in thr else None
        c = g.get("excerpt:clock_offset_ppm") or {}
        L.append(f"| {g['core:dataset'].rsplit('.', 1)[0]} | {g['excerpt:category']} | {t.get('mode', '-')} {t.get('rate', '')} | {t.get('seq', '-')} | "
                 f"{'-' if snr is None else f'{snr:.1f}'} | {'-' if mar is None else f'{mar:+.1f}'} | {g['excerpt:bursts']} | {g['excerpt:samples'] / g['core:sample_rate']:.2f} | "
                 f"{g['excerpt:site']} | {c.get('value')} |")
    (out / "README.md").write_text("\n".join(L) + "\n")


# ----------------------------------------------------------------------------------------------------------- main
def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", nargs="?", choices=["build", "format-test", "list", "refresh-expected", "add-ladder"], default=None,
                   help="refresh-expected: re-decode the excerpts in --out with the current receiver and rewrite their expected results")
    p.add_argument("--data-root", type=Path)
    p.add_argument("--out", type=Path, default=OUT)
    p.add_argument("--work", type=Path, default=Path("/tmp/excerpts_work"), help="scratch folder for the cf32 cuts and the format test")
    p.add_argument("--format", choices=FORMATS + ("auto",), default="auto")
    p.add_argument("--raw", type=Path, default=LADDER_DIR, help="add-ladder: folder with ladder_g*_hackrf.cf32")
    p.add_argument("--check-content", action="store_true", help="write content_check.md for the excerpts in --out")
    p.add_argument("--budget-mb", type=float, default=BUDGET_MB)
    add_jobs_argument(p)
    a = p.parse_args(argv)
    if a.check_content and not a.command:
        items, res, att = check_content(a.out, a.jobs)
        print(f"content_check.md: {len(items)} excerpts, {len(att)} findings needing a look")
        return 0
    if a.command == "refresh-expected":
        ch = refresh_expected(a.out, a.jobs)
        print(f"expected results rewritten (clock grid {_clock_grid()}); changed against the old values: {len(ch)}")
        for n, pr in ch:
            print("  ", n, pr)
        return 0
    if a.command == "add-ladder":
        names, ft, total = add_ladder(a.raw, a.out, a.work, a.jobs, a.format, a.budget_mb)
        print("format test:", {k: (v["mb"], v["ok"], v["max_snr_deviation_db"]) for k, v in ft["formats"].items()}, "winner", ft["winner"])
        print(f"added {len(names)} excerpts ({ft['final']['bytes_added'] / 1e6:.2f} MB in {ft['final']['format']}), folder {total / 1e6:.2f} MB; dropped: {ft['dropped_for_budget'] or 'none'}")
        return 0
    root = data_root(a.data_root)
    if a.command == "list":
        cands, runs, eng = select(root)
        for c in cands:
            r = runs.get(c["run"])
            x = r["rows"][c["i"]] if r and c["i"] is not None else {}
            print(f"{c['cat']:9s} {c['run']:28s} i={c['i']} {x.get('mode_name', '')} {x.get('rate', '')} est {x.get('est_snr', float('nan')):.1f} {c['tag']}")
        print(len(cands), "candidates")
        return 0
    t0 = time.time()
    specs, eng = build_candidates(root, a.work, a.jobs)
    decode_specs(specs, a.jobs)
    print(f"{len(specs)} candidate excerpts decoded ({time.time() - t0:.0f} s)")
    ft = format_test(specs, a.work, a.jobs, a.work / "format_test.json")
    fmt = ft["winner"] if a.format == "auto" else a.format
    print("format test:", {f: (v["mb"], v["ok"], v["max_snr_deviation_db"]) for f, v in ft["formats"].items()}, "winner", ft["winner"])
    size = sum(1 for _ in specs)
    # budget: drop the redundant excerpts first (highest prio number, then the grid cells with the largest SNR margin)
    est = {s["name"]: len(s["x"]) * (8 if fmt == "cf32" else 4 if fmt == "cs16" else 2) for s in specs}
    dropped = []
    order = sorted(specs, key=lambda s: (-s["prio"], s["cat"] != "grid", -len(s["x"])))
    while sum(est[s["name"]] for s in specs) > a.budget_mb * 1e6 and order:
        d = order.pop(0)
        specs.remove(d)
        dropped.append(d["name"])
    ft["dropped_for_budget"] = dropped
    a.out.mkdir(parents=True, exist_ok=True)
    for f in list(a.out.glob("*.sigmf-meta")) + [q for e in EXT.values() for q in a.out.glob("*" + e)]:
        f.unlink()
    total = write_all(specs, a.out, fmt, eng)
    ft["final"] = {"format": fmt, "excerpts": len(specs), "bytes": total, "mb": round(total / 1e6, 2)}
    (a.out / "format_test.json").write_text(json.dumps(ft, indent=1) + "\n")
    items, res, att = check_content(a.out, a.jobs)
    metas = [json.loads(m.read_text()) for m in sorted(a.out.glob("*.sigmf-meta"))]
    write_readme(a.out, metas, fmt, ft)
    (a.out / "pending_samples.txt").write_text("\n".join(sorted(g["global"]["core:dataset"] for g in metas)) + "\n")
    print(f"{len(specs)} excerpts, {total / 1e6:.2f} MB in {fmt}; dropped for the budget: {dropped or 'none'}; content findings: {len(att)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

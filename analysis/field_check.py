# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Field check (task 0017 part 4): record (or read) a frame v1 transmission and print what the link supports, within seconds.

    python3 -m analysis.field_check --device rtlsdr --freq 144.88e6 --duration 120 --gain-elements TUNER=49.6 --site "Hill"
    python3 -m analysis.field_check --noise-only [recording.cf32 | --device rtlsdr ...] [--duration 20] [--site NAME]   (site noise check, analysis/noise_check.py)
    python3 -m analysis.field_check recording.cf32 [--window 10] [--out DIR] [--site NAME --note TEXT] [--site-card PATH]

Decodes in windows of --window seconds in parallel (--jobs, default all cores; each worker reads only its window from the file,
1 s overlap, duplicates removed; the result does not depend on --jobs) and prints a PRELIMINARY table once the first --jobs windows
(or 25 s) are done, then the final result: header summary (kind v1 / v0 sounder / none, bursts, header CRC rate,
SNR in 34 kHz, CFO, callsigns), per-mode table (PER, SINR, goodput over the airtime of the bursts, gaps excluded) and the best
sustainable mode (>= 3 bursts, PER <= 10 %). SNR: burst power in +-17 kHz against the 10th percentile of 2 ms blocks; dBm when the
recording metadata has sounder:calibration dbm_per_dbfs.
Impulse blanker (ADR 0022, task 0026), on by default: every window is decoded twice in the same worker, once as before (the
baseline) and once at the processing rate 226.4 kS/s with the side-band impulse detector (one 12.5 kHz band at 25-37.5 kHz from the
channel on the side towards the receiver centre, 12 dB / 40 us), blank + erase and the in-channel retry for failed bursts. The table
and the best mode are the blanker's; the line "blanker:" gives impulses per second, the blanked fraction and the best mode
without it; field_check.json has "blanker" (also the mode table without it), bursts_noblanker.csv the baseline bursts.
Channel-select filter (ADR 0023, task 0029), on by default: the 125-tap filter (analysis.channel_filter) follows the blanker's
detector, in front of the receiver; the final table is blanker + filter, the line "channel filter:" gives payload / header OK and
the best mode without the filter (= the blanker path), field_check.json has "channel_filter", bursts_nofilter.csv those bursts.
Checked on all field recordings of 2026-10-23 to 26 (analysis/filter_regression.py): no run lost more than 1 burst.
--no-blanker / --no-channel-filter switch them off; with both on every window is decoded three times (baseline, blanker,
blanker + filter); --no-compare decodes only the final path (about three times faster, no "without" numbers).
ADC overload (task 0030, analysis.overload): bursts with more than 1 % of their samples at the ADC limit are reported separately
("overload:" line, field_check.json "overload") and kept out of the mode table and the best mode.
The PRELIMINARY table is the final path of the windows done so far.
Writes field_check.json and bursts.csv (with per-burst power_db and snr_db, the SNR as above; task 0047) to the output directory
(default analysis/results/field_<stem>) and, with --site, one row to the site card (docs/onair-site-card.csv).

Position (task 0022): with --device the GPS tracker datagrams are logged by default (UDP port 5005; --gps-udp PORT another port,
--no-gps off; the start waits up to 5 s for the tracker, a missing tracker is only a warning). The position of the run (median of
the fixes during the recording, spread, stationary / moving; distance and bearing to the transmitter from the untracked
bench/station.local.json) goes into field_check.json ("position") and the site card row (latitude, longitude, distance_to_tx_m,
bearing_to_tx_deg, notes "gps: stationary"). Without --site, a live run gets the site name "auto <UTC> <lat>,<lon>" and a card row.
A recording given as file uses its <stem>.gps.jsonl when it exists.
"""
import argparse
import csv
import json
import re
import time
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy import signal

from modem import fec
from modem.parallel import add_jobs_argument, pmap_iter
from sounder import common as C
from sounder import frame_v1 as F

from . import analyze, channel_filter as CF, gps, impulse_blanker as IB, overload as OV, rx_v1, rx_v1_sync as sync_v1, sync

REPO = Path(__file__).resolve().parent.parent
CARD = REPO / "docs" / "onair-site-card.csv"
OVERLAP_S, LEAD_S, PRELIM_S, BLOCK_S, BAND_HZ = 1.0, 0.1, 25.0, 0.002, 17e3
MIN_BURSTS, MAX_PER = 3, 0.10
RESAMPLE_MARGIN_S, DEDUP_SAMPLES = 0.05, 64   # extra signal on both sides of a window (resampler edge); same burst if starts differ less
BLANKER_LAYOUT = "r226_o-75_n12"   # ADR 0022: one 12.5 kHz side band at 25-37.5 kHz from the channel, 12 dB / 40 us, blank + erase


def meta_global(path):
    m = Path(path).with_suffix(".sigmf-meta")
    return json.loads(m.read_text()) if m.exists() else {"global": {}, "captures": [{}]}


def file_info(path, g, offset):
    """What a worker needs to read a window: datatype, input rate, sample count, resampling ratio p/q (input -> 226.4 kS/s)."""
    cf32 = g.get("core:datatype", "cf32_le") == "cf32_le"
    fs = g.get("core:sample_rate", F.FS)
    n = Path(path).stat().st_size // (8 if cf32 else 2)
    ratio = Fraction(F.FS / fs).limit_denominator(5000)   # the same ratio as sync.to_baseband
    return {"path": str(path), "cf32": cf32, "fs": fs, "offset": offset, "n": n, "p": ratio.numerator, "q": ratio.denominator,
            "device": g.get("sounder:device") or (None if cf32 else "rtlsdr")}


def read_window(info, lo, hi):
    """Input samples lo:hi of the recording as complex, read through np.memmap (the whole file is never loaded)."""
    if info["cf32"]:
        return np.array(np.memmap(info["path"], np.complex64, "r", shape=(info["n"],))[lo:hi])
    raw = np.array(np.memmap(info["path"], np.uint8, "r", shape=(2 * info["n"],))[2 * lo:2 * hi]).astype(np.float32) - 127.5
    return (raw[0::2] + 1j * raw[1::2]) / 127.5


def window_bounds(info, k, w):
    """Own range [k, k+w) in baseband samples -> input slice (lo, hi) with margins and the baseband index of its first sample.
    lo is a multiple of q so that baseband index = input index * p / q is an integer (absolute sample positions stay exact)."""
    p, q = info["p"], info["q"]
    margin = int(RESAMPLE_MARGIN_S * F.FS) + 10 * max(p, q) // p
    lo_in = max(0, int((k - int(LEAD_S * F.FS) - margin) * q / p)) // q * q
    hi_in = min(info["n"], int(np.ceil((k + w + int(OVERLAP_S * F.FS) + margin) * q / p)))
    return lo_in, hi_in, lo_in // q * p


def _bursts_of(y, base0, k, w, cum=None, erase=None, inchannel=None):
    out = []
    for b in rx_v1.receive(y, erase=erase, inchannel=inchannel):
        s = b["start"] + base0
        if not k <= s < k + w:
            continue
        b = {key: v for key, v in b.items() if key not in ("pay", "_ic")}
        b |= {"start": s, "start_f": b["start_f"] + base0, "t_s": (b["start_f"] + base0) / F.FS, "power": None}
        if b["hdr_ok"] and cum is not None:
            ls = s - base0
            e = min(ls + rx_v1.burst_samples(b["header"]), len(cum) - 1)
            if ls >= 0 and e > ls:
                b["power"] = float((cum[e] - cum[ls]) / (e - ls))
        out.append(b)
    return out


def blanked_window(x_in, info, lo_in, k, w, base0, cfilter=False):
    """Task 0026: the blanker path of a window (ADR 0022). The input is moved to the processing rate 226.4 kS/s (the channel
    stays at the recording's offset), the side-band detector runs on it, the samples in the impulse windows are blanked, the
    symbols there erased, and failed bursts get the in-channel retry. With cfilter the channel-select filter (ADR 0023) follows
    the detector, on the baseband signal in front of the receiver. Returns (bursts, events in the own range, blanked samples,
    own samples)."""
    fs, off = info["fs"], info["offset"]
    x = x_in if fs == F.FS else signal.resample_poly(x_in, info["p"], info["q"])
    p = IB.layout_params(IB.Params(), BLANKER_LAYOUT)
    ev, _ = IB.detect(x, F.FS, off, p)
    xb, m = IB.apply(x, ev, "erase")
    own_lo, own_hi = k - base0, k + w - base0
    blanked = int(IB.mask_of(ev, len(x))[max(own_lo, 0):max(own_hi, 0)].sum())
    y, _ = sync.to_baseband(xb, F.FS, off, F.PAYLOAD_RATES[0], 8)
    if cfilter:
        y = CF.apply(y)
    n_ev = sum(own_lo <= a < own_hi for a, _ in ev)
    return _bursts_of(y, base0, k, w, erase=m, inchannel="retry"), n_ev, blanked, max(own_hi, 0) - max(own_lo, 0)


def _power_from(bb, out, cum, base0):
    """Burst power of the bursts bb from the unfiltered, unblanked signal (cum): the value of the same burst in out (same start),
    else computed from cum."""
    pw_by_start = {b["start"]: b["power"] for b in out}
    for b in bb:
        b["power"] = pw_by_start.get(b["start"], b["power"]) if b["hdr_ok"] else None
        if b["hdr_ok"] and b["power"] is None:
            ls = b["start"] - base0
            e = min(ls + rx_v1.burst_samples(b["header"]), len(cum) - 1)
            b["power"] = float((cum[e] - cum[ls]) / (e - ls)) if ls >= 0 and e > ls else None
    return bb


def decode_window_m(task):
    """Pool worker with the burst search method: task = (method, decode_window task[, sfo_grid]). Sets analysis.rx_v1_sync.METHOD
    (task 0036) and analysis.rx_v1.SFO_GRID (task 0047) in the worker process (so it does not depend on the pool's start method)
    and decodes the window."""
    method, inner = task[:2]
    if method is not None:
        sync_v1.METHOD = method
    if len(task) > 2 and task[2] is not None:
        rx_v1.SFO_GRID = task[2]
    return decode_window(inner)


def decode_window(task):
    """Worker: one window. task = (info, i, k, w[, blanker[, cfilter[, compare]]]). Returns (window index, baseline bursts, block
    powers, blanker part, final bursts). Bursts are plain records without the big arrays (rec["pay"]), start shifted to the whole
    recording, "power" = mean power in +-17 kHz over the burst, from the unfiltered signal (header-OK bursts).
    Paths: the baseline (neither blanker nor channel filter), the blanker path (ADR 0022) and the final path with the
    channel-select filter (ADR 0023) after the blanker's detector (or alone without the blanker). With compare=False only the final
    path is decoded (the baseline list is then empty, the blanker part has no bursts when the filter is on).
    The blanker part is None without the blanker, else (blanker bursts without the filter, impulse events, blanked samples, own
    samples); the final bursts are None when the final path is the baseline or the blanker path. Sixth element: the clipped
    intervals (analysis.overload, [t_start, t_end] in absolute seconds) inside the window's own range; every burst record has
    "clip_frac" (see annotate_clip)."""
    info, i, k, w = task[:4]
    blanker, cfilter, compare = (tuple(task[4:]) + (False, False, True)[len(task) - 4:])[:3]
    lo_in, hi_in, base0 = window_bounds(info, k, w)
    x_in = read_window(info, lo_in, hi_in)
    cmask = OV.clip_mask(x_in, info.get("device"))
    cumclip = np.r_[0, np.cumsum(cmask, dtype=np.int64)]
    own_a = min(max(int(round((k - base0) * info["q"] / info["p"])), 0), len(cmask))
    own_b = min(max(int(round((k + w - base0) * info["q"] / info["p"])), 0), len(cmask))
    clip_iv = OV.clip_intervals(cmask[own_a:own_b], info["fs"], (lo_in + own_a) / info["fs"])
    y, _ = sync.to_baseband(x_in, info["fs"], info["offset"], F.PAYLOAD_RATES[0], 8)
    h = signal.firwin(257, BAND_HZ, fs=F.FS)
    pw = np.abs(signal.oaconvolve(y, h, mode="same")) ** 2
    cum = np.r_[0, np.cumsum(pw, dtype=np.float64)]
    own = pw[max(k - base0, 0):max(k + w - base0, 0)]
    n = int(BLOCK_S * F.FS)
    blocks = own[:len(own) // n * n].reshape(-1, n).mean(axis=1)
    final_only = not compare and (blanker or cfilter)
    out = [] if final_only else _bursts_of(y, base0, k, w, cum)
    bl = fin = None
    if blanker:
        bb, n_ev, nbl, nown = blanked_window(x_in, info, lo_in, k, w, base0) if compare or not cfilter else ([], None, None, None)
        if cfilter:
            fin, n_ev, nbl, nown = blanked_window(x_in, info, lo_in, k, w, base0, cfilter=True)
            fin = _power_from(fin, out or [], cum, base0)
        bl = (_power_from(bb, out, cum, base0), n_ev, nbl, nown)
    elif cfilter:
        fin = _power_from(_bursts_of(CF.apply(y), base0, k, w), out, cum, base0)
    for bs in (out, bl[0] if bl else [], fin or []):
        annotate_clip(bs, cumclip, base0, info)
    return i, out, blocks, bl, fin, clip_iv


def annotate_clip(bursts, cumclip, base0, info):
    """Adds "clip_frac" to every burst record: fraction of the burst's input samples (recording rate) with I or Q at the ADC limit
    (analysis.overload). Burst length: rx_v1.burst_samples for a header-OK burst, else the nominal header part
    (HEADER_TOTAL * BASE_SPS) because the length of a header-failed burst is unknown."""
    p, q = info["p"], info["q"]
    hdr = rx_v1.S.HEADER_TOTAL * F.BASE_SPS
    for b in bursts:
        n = rx_v1.burst_samples(b["header"]) if b["hdr_ok"] else hdr
        a = (b["start"] - base0) * q / p
        b["clip_frac"] = OV.clip_frac(cumclip, int(round(a)), int(round(a + n * q / p)))
    return bursts


def merge_bursts(parts):
    """Bursts of all windows sorted by start; two records closer than DEDUP_SAMPLES are one burst (the one with a valid header wins)."""
    allb = sorted((b for _, bs, *_ in sorted(parts, key=lambda t: t[0]) for b in bs), key=lambda b: b["start"])
    out = []
    for b in allb:
        if out and b["start"] - out[-1]["start"] < DEDUP_SAMPLES:
            if b["hdr_ok"] and not out[-1]["hdr_ok"]:
                out[-1] = b
        else:
            out.append(b)
    return out


NOISE_PCT = 10            # percentile of the 2 ms blocks taken as the noise power while the channel is quiet often enough
NOISE_CLUSTER_DB = 3.0    # quiet blocks: within this of the 1st percentile


def noise_power(parts):
    """Noise power per sample from the 2 ms blocks of all windows (own ranges, in window order): the 10th percentile, as always,
    when at least 10 % of the blocks are quiet (within 3 dB of the 1st percentile; the field ladder recordings have 13-15 %, so
    their results are unchanged); otherwise (transmitter on air more than 90 % of the time, e.g. 4096- and 7936-byte bursts,
    task 0044 item 4) the median of the quiet blocks, because the 10th percentile then lies inside the bursts (SNR read -8 dB
    instead of 25 dB)."""
    blocks = np.concatenate([p[2] for p in sorted(parts, key=lambda t: t[0])]) if parts else np.array([])
    if not len(blocks):
        return float("nan")
    p1 = np.percentile(blocks, 1)
    quiet = blocks[blocks <= p1 * 10 ** (NOISE_CLUSTER_DB / 10)]
    if p1 <= 0 or len(quiet) >= NOISE_PCT / 100 * len(blocks):   # p1 = 0: zero-padded / synthetic input, keep the old rule
        return float(np.percentile(blocks, NOISE_PCT))
    return float(np.median(quiet))


def decode_file(info, window_s, jobs, t0, on_progress=None, blanker=False, cfilter=False, compare=True, overload_out=None, search=None,
                sfo_grid=None):
    """All windows in parallel (modem.parallel); returns (baseline bursts, noise power, blanker result or None, final bursts or
    None). The result does not depend on jobs. on_progress(parts_so_far, last, elapsed) after every finished window (completion
    order). With blanker=True every window is also decoded with the impulse blanker and the in-channel retry (ADR 0022); the
    blanker result is {"bursts", "events", "impulses_per_s", "blanked_fraction"}. With cfilter=True the final path has the
    channel-select filter (ADR 0023) and its bursts are returned as the fourth value. compare=False: see decode_window.
    search: burst search method "v2" (alias "fast") / "v1" (None = the module default rx_v1_sync.METHOD), set in every worker;
    sfo_grid: sample-clock grid "rec" / "full" / "proposal" (None = the module default rx_v1.SFO_GRID, "full" unless MODEM_CLOCK_GRID says otherwise).
    overload_out (a dict) receives "intervals": the clipped intervals of all windows merged (analysis.overload.merge_intervals)."""
    w = int(window_s * F.FS)
    nout = int(np.ceil(info["n"] * info["p"] / info["q"]))
    tasks = [(search, (info, i, k, w, blanker, cfilter, compare), sfo_grid) for i, k in enumerate(range(0, nout, w))]
    parts = []
    for _, r in pmap_iter(decode_window_m, tasks, jobs):
        parts.append(r)
        if on_progress:
            on_progress(parts, len(parts) == len(tasks), time.time() - t0)
    bl = None
    if blanker:
        bparts = [(p[0], p[3][0], p[2]) for p in parts]
        ev = sum(p[3][1] for p in parts)
        nbl, nown = sum(p[3][2] for p in parts), sum(p[3][3] for p in parts)
        bl = {"bursts": merge_bursts(bparts), "events": int(ev), "impulses_per_s": ev / (info["n"] / info["fs"]),
              "blanked_fraction": nbl / max(nown, 1), "layout": BLANKER_LAYOUT}
    fin = merge_bursts([(p[0], p[4], p[2]) for p in parts]) if cfilter else None
    if overload_out is not None:
        overload_out["intervals"] = OV.merge_intervals([iv for p in parts for iv in p[5]])
    return merge_bursts(parts), noise_power(parts), bl, fin


CSV_COLUMNS = rx_v1.COLUMNS + ["power_db", "snr_db"]   # per-burst power (dB, the scale of burst_power_db) and SNR in 34 kHz (task 0047)


def burst_columns(b, pn):
    """bursts.csv row of a burst: rx_v1.row plus power_db and snr_db (empty without a header or a power value)."""
    d = rx_v1.row(b)
    pw = b.get("power") if b["hdr_ok"] else None
    d["power_db"] = "" if pw is None or pw <= 0 else round(10 * np.log10(pw), 2)
    d["snr_db"] = "" if pw is None or not pn > 0 else round(rx_v1.db((pw - pn) / pn), 2)
    return d


def burst_snr(bursts, pn):
    """Per header-OK burst: (power, SNR dB) with SNR = (P - noise) / noise."""
    return [(b["power"], rx_v1.db((b["power"] - pn) / pn)) for b in bursts if b["hdr_ok"] and b.get("power") is not None]


def clean_bursts(bursts):
    """Bursts that are not overloaded (clip_frac <= OVERLOAD_FRAC; records without clip_frac count as clean)."""
    return [b for b in bursts if not OV.is_overloaded(b.get("clip_frac"))]


def overload_report(bursts, intervals):
    """rep["overload"]: overloaded bursts (count, failed = payload not OK, or header not OK for header failures), their times,
    and the recording's events (merged clipped intervals, total duration)."""
    ov = [b for b in bursts if OV.is_overloaded(b.get("clip_frac"))]
    ev, tot = OV.events_summary(intervals)
    failed = sum(not (b["hdr_ok"] and (b["pay_ok"] is None or b["pay_ok"])) for b in ov)
    return {"bursts": len(ov), "failed": failed, "times_s": [float(b["t_s"]) for b in ov], "events": ev, "event_s": tot}


def overload_line(r):
    o = r.get("overload")
    if not o or (not o["bursts"] and not o["events"]):
        return "overload: none"
    return (f"overload: {len(o['events'])} events, {o['event_s']:.1f} s; {o['bursts']} bursts overloaded ({o['failed']} failed), "
            "excluded from the PER table")


def mode_table(bursts):
    rows = {}
    for b in bursts:
        h = b["header"]
        if b["hdr_ok"] and h.has_payload:
            rows.setdefault((h.mode, h.rate), []).append(b)
    table = []
    for (m, r), bs in sorted(rows.items()):
        ok = sum(bool(b["pay_ok"]) for b in bs)
        per = 1 - ok / len(bs)
        sinr = [v for b in bs if np.isfinite(v := b["sinr_pay_db"] if np.isfinite(b["sinr_pay_db"]) else b["sinr_pay_pilot_db"])]
        h = bs[0]["header"]
        gp = F.user_length(h.length) * 8 / (rx_v1.burst_samples(h) / F.FS) * (1 - per) / 1000
        table.append({"mode": fec.MODES[m]["name"], "rate": F.RATE_LABELS[r], "bursts": len(bs), "payload_ok": ok, "per": per,
                      "sinr_db": float(np.median(sinr)) if sinr else None, "goodput_kbps": gp})
    return table


def best_mode(table):
    c = [t for t in table if t["bursts"] >= MIN_BURSTS and t["per"] <= MAX_PER]
    return max(c, key=lambda t: t["goodput_kbps"]) if c else None


def load_raw(path, g, n):
    """First n samples of the recording at its own rate."""
    if g.get("core:datatype", "cf32_le") == "cf32_le":
        return np.fromfile(path, np.complex64, count=n)
    raw = np.fromfile(path, np.uint8, count=2 * n).astype(np.float32) - 127.5
    return (raw[0::2] + 1j * raw[1::2]) / 127.5


def v0_check(path, g, seconds=30.0):
    """Sounder v0 analysis of the start of the recording: frames found, CRC ok, SNR / SINR percentiles (None if no frames)."""
    try:
        fr = g.get("sounder:frame") or g.get("sounder:tx", {}).get("frame", {})
        cfg = C.FrameConfig(modulation=fr.get("modulation", "qpsk"), pilot_spacing=fr.get("pilot_spacing", C.PILOT_SPACING),
                            payload_symbols=fr.get("payload_symbols", C.PAYLOAD_SYMBOLS), symbol_rate=fr.get("symbol_rate", C.SYMBOL_RATE),
                            crc32=fr.get("crc32", False), callsign=fr.get("callsign", C.CALLSIGN))
        fs = g.get("core:sample_rate", C.SYMBOL_RATE * C.SPS)
        offset = g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0))
        x = load_raw(path, g, int(seconds * fs))
        frames, est, fs8 = analyze.analyze(x, fs, offset, cfg, max_frames=200)
        if not frames:
            return None
        s = analyze.summarize(frames, est, fs8, cfg)
        return {"frames": s["frames"], "crc_ok": s["crc_ok"], "snr_db_median": s["snr_db"][50], "sinr_eq15_db_median": s["sinr_eq15_db"][50],
                "callsigns": s["callsigns"]}
    except Exception as e:  # noqa: BLE001  detection on noise or a foreign signal must not stop the report
        print("sounder v0 check failed:", e)
        return None


def gps_file_of(base, g):
    """GPS log of a recording: sounder:gps.file from the metadata, else <base>.gps.jsonl (next to the recording)."""
    n = (g.get("sounder:gps") or {}).get("file")
    if n and (Path(base).parent / n).exists():
        return Path(base).parent / n
    f = Path(base).with_suffix(".gps.jsonl")
    return f if f.exists() else None


def run_interval(g, cap):
    """(start, end) of the recording in POSIX s from the metadata (core:datetime, sounder:duration_s), or (None, None)."""
    try:
        t0 = datetime.fromisoformat(cap["core:datetime"].replace("Z", "+00:00")).timestamp()
        return t0, t0 + float(g["sounder:duration_s"])
    except (KeyError, ValueError, TypeError, AttributeError):
        return None, None


def position(base, g=None, cap=None):
    """Position section of a run (analysis.gps.site_position): GPS log of the recording, station file for distance / bearing.
    Always a dict ("available": False with a reason when there is no position); never raises."""
    if g is None:
        meta = meta_global(base)
        g, cap = meta["global"], (meta.get("captures") or [{}])[0]
    station, note = gps.load_station()
    f = gps_file_of(base, g)
    info = g.get("sounder:gps") or {}
    reason = None
    if "sounder:gps" in g and (info.get("file") is None or "no datagrams" in (info.get("warning") or "")):
        reason = info.get("warning") or "GPS logger was not running"
    elif f is None:
        reason = "no GPS log for this recording (recorded with --no-gps or without a tracker)"
    t0, t1 = run_interval(g, cap or {})
    try:
        return gps.site_position(f, t0, t1, station, note, reason)
    except Exception as exc:  # noqa: BLE001  a damaged log must not stop the report
        return {"available": False, "reason": f"GPS log unreadable ({exc})", **({"station_note": note} if note else {})}


def utc_stamp(path, cap):
    """Recording start as 20261021T100000Z (metadata, else the stamp in the file name, else "")."""
    t = cap.get("core:datetime")
    m = re.search(r"\d{8}T\d{6}Z", Path(path).stem)
    return re.sub(r"[-:]|\.\d+", "", t) if t else (m.group(0) if m else "")


def resolve_site(a, path, cap, pos):
    """Without --site a live run (--device) gets "auto <UTC> <lat>,<lon>" (4 decimals; no coordinates without a position)
    and so a card row. A given recording without --site stays without a row."""
    if a.site or not getattr(a, "live", False):
        return
    a.site = " ".join(["auto", utc_stamp(path, cap) or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")]
                      + ([f"{pos['lat']:.4f},{pos['lon']:.4f}"] if pos.get("available") else []))


def report(kind, bursts, table, snr, pn, cal, decode_s):
    ok = [b for b in bursts if b["hdr_ok"]]
    cfo = [b["cfo_hz"] for b in ok]
    best = best_mode(table)
    snrs = [s for _, s in snr if np.isfinite(s)]
    r = {"kind": kind, "bursts_found": len(bursts), "header_ok": len(ok), "header_crc_rate": len(ok) / len(bursts) if bursts else None,
         "snr_db_34k_median": float(np.median(snrs)) if snrs else None, "cfo_hz_median": float(np.median(cfo)) if cfo else None,
         "callsigns": sorted({b["header"].source for b in ok}), "modes": table, "best": best, "decode_s": decode_s}
    if snr:
        pb = 10 * np.log10(np.median([p for p, _ in snr]))
        r |= {"burst_power_db": float(pb), "noise_power_db": rx_v1.db(pn)}
        if cal is not None:
            r |= {"burst_power_dbm": float(pb + cal), "noise_power_dbm": rx_v1.db(pn) + cal}
        else:
            r["power_note"] = "receiver setting not calibrated: levels in dB re full scale"
    return r


def fmt(v, f="{:.1f}"):
    return "-" if v is None or not np.isfinite(v) else f.format(v)


def print_report(r, title):
    print(f"\n=== {title} ===")
    if r["kind"] == "v0":
        v = r["v0"]
        print(f"sounder v0: frames {v['frames']}, CRC ok {v['crc_ok']} ({v['crc_ok'] / v['frames']:.0%}), SNR median {fmt(v['snr_db_median'])} dB, "
              f"SINR eq15 median {fmt(v['sinr_eq15_db_median'])} dB")
        return
    print(f"kind {r['kind']}, bursts {r['bursts_found']}, header CRC ok {fmt(r['header_crc_rate'] and 100 * r['header_crc_rate'], '{:.0f}')} %, "
          f"SNR {fmt(r['snr_db_34k_median'])} dB (34 kHz), CFO {fmt(r['cfo_hz_median'], '{:.0f}')} Hz, callsigns {', '.join(r['callsigns']) or '-'}")
    if "burst_power_db" in r:
        if "burst_power_dbm" in r:
            print(f"burst power {r['burst_power_dbm']:.1f} dBm, noise {r['noise_power_dbm']:.1f} dBm (34 kHz band)")
        else:
            print(f"burst power {r['burst_power_db']:.1f} dBFS, noise {r['noise_power_db']:.1f} dBFS; {r['power_note']}")
    if r["modes"]:
        print(f"{'mode':<12}{'rate':<8}{'bursts':>7}{'ok':>5}{'PER %':>7}{'SINR dB':>9}{'goodput kbps':>14}")
        for t in r["modes"]:
            print(f"{t['mode']:<12}{t['rate']:<8}{t['bursts']:>7}{t['payload_ok']:>5}{100 * t['per']:>7.0f}{fmt(t['sinr_db']):>9}{t['goodput_kbps']:>14.1f}")
        print("(goodput = user bytes over the airtime of a burst x (1 - PER), gaps between bursts excluded)")
    b = r["best"]
    print(f"best sustainable mode: {b['mode']} @{b['rate']}, PER {100 * b['per']:.0f} %, goodput {b['goodput_kbps']:.1f} kbps" if b
          else "best sustainable mode: none (no mode with PER <= 10 %)" if r["modes"] else "best sustainable mode: none (no payload bursts)")
    print(f"decode time {r['decode_s']:.1f} s")


def blanker_line(r):
    """One line on the blanker (ADR 0022): impulses per second, blanked fraction, best mode with and without it."""
    b = r.get("blanker") or {}
    if not b.get("enabled"):
        return "blanker: off (--no-blanker)"
    bm = lambda m: f"{m['mode']} @{m['rate']} {m['goodput_kbps']:.1f} kbps" if m else "none"   # noqa: E731
    if not b.get("compared", True):
        return f"blanker: {b['impulses_per_s']:.1f} impulses/s, {100 * b['blanked_fraction']:.2f} % blanked (--no-compare)"
    return (f"blanker: {b['impulses_per_s']:.1f} impulses/s, {100 * b['blanked_fraction']:.2f} % blanked, payload OK "
            f"{b['payload_ok_with']} (without {b['payload_ok_without']}); best with {bm(r['best'])}, without {bm(b['best_without'])}")


def filter_line(r):
    """One line on the channel-select filter (ADR 0023): payload / header OK and best mode with and without it."""
    c = r.get("channel_filter") or {}
    if not c.get("enabled"):
        return "channel filter: off (--no-channel-filter)"
    if not c.get("compared", True):
        return f"channel filter: on ({c['taps']} taps, --no-compare)"
    bm = lambda m: f"{m['mode']} @{m['rate']} {m['goodput_kbps']:.1f} kbps" if m else "none"   # noqa: E731
    return (f"channel filter: on ({c['taps']} taps), payload OK {c['payload_ok_with']} (without {c['payload_ok_without']}), header OK "
            f"{c['header_ok_with']} (without {c['header_ok_without']}); best without {bm(c['best_without'])}")


def card_position(pos):
    """latitude, longitude (5 decimals), distance_to_tx_m (1 m), bearing_to_tx_deg (1 deg) of a position dict; empty when missing."""
    ok = bool(pos and pos.get("available"))
    f = lambda key, fmt: fmt.format(pos[key]) if ok and key in pos else ""  # noqa: E731
    return {"latitude": f("lat", "{:.5f}"), "longitude": f("lon", "{:.5f}"), "distance_to_tx_m": f("distance_to_tx_m", "{:.0f}"),
            "bearing_to_tx_deg": f("bearing_to_tx_deg", "{:.0f}")}


def site_row(a, path, g, cap, kind, rep, pos, out):
    stem = Path(path).stem
    utc = utc_stamp(path, cap)
    ge = g.get("sounder:gain_elements") or {}
    try:
        run_dir = str(out.resolve().relative_to(REPO))
    except ValueError:
        run_dir = str(out)
    best = rep["best"]
    hdr = f"hdr {fmt(rep['header_crc_rate'] and 100 * rep['header_crc_rate'], '{:.0f}')} %"
    bk = rep.get("blanker") or {}
    bnote = (f"blanker {bk['impulses_per_s']:.1f} imp/s {100 * bk['blanked_fraction']:.2f} % blanked, best without "
             f"{bk['best_without']['mode'] + ' @' + bk['best_without']['rate'] if bk.get('best_without') else 'none'}") if bk.get("compared", True) and bk.get("enabled") else ""
    cf = rep.get("channel_filter") or {}
    cnote = (f"channel filter on, payload OK {cf['payload_ok_with']} (without {cf['payload_ok_without']}), best without "
             f"{cf['best_without']['mode'] + ' @' + cf['best_without']['rate'] if cf.get('best_without') else 'none'}") if cf.get("compared", True) and cf.get("enabled") else ""
    ov = rep.get("overload") or {}
    onote = (f"ADC overload {len(ov['events'])} events {ov['event_s']:.1f} s, {ov['bursts']} bursts excluded from PER") if ov.get("events") or ov.get("bursts") else ""
    notes = "; ".join(s for s in (a.note, f"field_check: {kind}, {hdr}, best {best['mode'] + ' @' + best['rate'] if best else 'none'}",
                                  bnote, cnote, onote, gps.gps_note(pos)) if s)
    return {"run_id": f"FC_{stem}", "utc_start": utc, "site_name": a.site, **card_position(pos), "recorder_device": g.get("sounder:device", ""),
            "recorder_gain": ",".join(f"{k}={v}" for k, v in ge.items()), "recorder_rate": g.get("core:sample_rate", ""),
            "run_dir": run_dir, "notes": notes}


def append_card(card, row):
    """Append `row` (dict) to the site card. The card has CRLF line endings: the row gets the ending of the file's last line
    (CRLF for a new file), a missing final line break is added in the same style."""
    card = Path(card)
    data = card.read_bytes() if card.exists() else b""
    if data.strip():
        head = next(csv.reader([data.decode().splitlines()[0]]))
        tail = data[len(data.rstrip(b"\r\n")):]
        eol = ("\r\n" if tail.startswith(b"\r\n") else "\n") if tail else ("\r\n" if b"\r\n" in data else "\n")
    else:
        head, eol = list(row), "\r\n"
        card.parent.mkdir(parents=True, exist_ok=True)
        data = b""
    with open(card, "a", newline="") as fh:
        w = csv.writer(fh, lineterminator=eol)
        if not data:
            w.writerow(head)
        elif not data.endswith(b"\n"):
            fh.write(eol)
        w.writerow([row.get(k, "") for k in head])


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path, nargs="?", help="recording (.cf32/.cu8 with .sigmf-meta); omit with --device")
    p.add_argument("--device", choices=["hackrf", "rtlsdr"])
    p.add_argument("--freq", type=float, default=144.88e6)
    p.add_argument("--duration", type=float, help="seconds to record (default 120; 20 with --noise-only)")
    p.add_argument("--noise-only", action="store_true", help="site noise check: noise in 34 kHz vs the receiver floor, whiteness, spurs (no decoding)")
    p.add_argument("--gain-elements")
    p.add_argument("--ppm", type=float)
    p.add_argument("--gps-udp", type=int, metavar="PORT", help=f"UDP port of the GPS tracker (default {gps.DEFAULT_PORT}, used with --device)")
    p.add_argument("--no-gps", action="store_true", help="no GPS logging (no position in the result)")
    p.add_argument("--site")
    p.add_argument("--note", default="")
    p.add_argument("--site-card", type=Path, default=CARD)
    p.add_argument("--out", type=Path)
    p.add_argument("--window", type=float, default=10.0, help="decoding window, s (the windows, not --jobs, define the result)")
    add_jobs_argument(p)
    p.add_argument("--offset", type=float, help="signal offset from the recording centre, Hz (default: metadata)")
    p.add_argument("--no-blanker", action="store_true", help="switch off the impulse blanker and the in-channel retry (ADR 0022)")
    p.add_argument("--no-channel-filter", action="store_true", help="switch off the channel-select filter (ADR 0023)")
    p.add_argument("--search", choices=["v2", "fast", "v1"], default="v2", help="burst search: v2 (default, alias fast; ADR 0025) or v1 (the earlier search)")
    p.add_argument("--clock-grid", "--sfo-grid", dest="sfo_grid", choices=list(rx_v1.CLOCK_GRIDS), default=rx_v1.SFO_GRID,
                   help="sample-clock grid: full (default, +-90 ppm, 13 points), rec (5 points + 2-point refinement, the full grid from 20000 symbols; "
                        "task 0054) or proposal (not recommended); environment MODEM_CLOCK_GRID")
    p.add_argument("--no-compare", action="store_true", help="decode only the final path (no numbers without blanker / filter; faster)")
    a = p.parse_args(argv)
    if a.no_gps and a.gps_udp is not None:
        p.error("--no-gps and --gps-udp exclude each other")
    a.live = bool(a.device)
    if a.duration is None:
        a.duration = 20.0 if a.noise_only else 120.0
    if a.device:
        from . import record
        rec = ["--device", a.device, "--freq", str(a.freq), "--duration", str(a.duration)]
        for flag, v in (("--ppm", a.ppm), ("--gain-elements", a.gain_elements), ("--gps-udp", a.gps_udp)):
            if v is not None:
                rec += [flag, str(v)]
        if a.no_gps:
            rec.append("--no-gps")
        a.file = Path(record.main(rec)).with_suffix(".cf32")
    elif a.file is None:
        p.error("give a recording or --device")
    if a.noise_only:
        from . import noise_check
        return noise_check.run(a, a.file, a.offset)
    meta = meta_global(a.file)
    g, cap = meta["global"], (meta.get("captures") or [{}])[0]
    cal = (g.get("sounder:calibration") or {}).get("dbm_per_dbfs")
    t0 = time.time()
    info = file_info(a.file, g, a.offset if a.offset is not None else g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0)))
    state = {"prelim": False}

    def progress(parts, last, el):
        if not last and not state["prelim"] and (len(parts) >= a.jobs or el > PRELIM_S):
            state["prelim"] = True
            pick = 4 if not a.no_channel_filter else 3 if not a.no_blanker else 1
            bs = clean_bursts(merge_bursts([(q[0], q[pick][0] if pick == 3 else q[pick], q[2]) for q in parts]))
            pn = noise_power(parts)
            print_report(report("v1", bs, mode_table(bs), burst_snr(bs, pn), pn, cal, el), f"PRELIMINARY ({len(parts)} windows done, decoding continues)")

    cmp_ = not a.no_compare
    ovl = {}
    base, pn, bl, fin = decode_file(info, a.window, a.jobs, t0, progress, blanker=not a.no_blanker,
                                    cfilter=not a.no_channel_filter, compare=cmp_, overload_out=ovl, search=a.search,
                                    sfo_grid=a.sfo_grid)
    nof = bl["bursts"] if bl else base   # final path without the channel filter
    bursts = fin if fin is not None else nof
    kind, v0 = "v1", None
    if not any(b["hdr_ok"] for b in bursts):
        v0 = v0_check(a.file, g)
        kind = "v0" if v0 else "none"
    table = mode_table(clean_bursts(bursts))   # PER statistics without overloaded bursts (task 0030)
    rep = report(kind, bursts, table, burst_snr(bursts, pn), pn, cal, time.time() - t0)
    rep["modes_incl_overloaded"] = mode_table(bursts)
    rep["overload"] = overload_report(bursts, ovl.get("intervals", []))
    if v0:
        rep["v0"] = v0
    npay = lambda bs: sum(bool(b["pay_ok"]) for b in clean_bursts(bs))   # noqa: E731
    rep["payload_ok"] = {"excl_overloaded": npay(bursts), "incl_overloaded": sum(bool(b["pay_ok"]) for b in bursts)}
    if bl:
        rep["blanker"] = {"enabled": True, "layout": bl["layout"], "events": bl["events"], "impulses_per_s": bl["impulses_per_s"],
                          "blanked_fraction": bl["blanked_fraction"], "compared": cmp_}
        if cmp_:
            tb = mode_table(clean_bursts(base))
            rep["blanker"] |= {"best_without": best_mode(tb), "modes_without": tb, "header_ok_without": sum(b["hdr_ok"] for b in base),
                               "payload_ok_with": npay(nof), "payload_ok_without": npay(base)}
    else:
        rep["blanker"] = {"enabled": False}
    if fin is not None:
        rep["channel_filter"] = {"enabled": True, "taps": len(CF.taps()), "compared": cmp_}
        if cmp_:
            tn = mode_table(clean_bursts(nof))
            rep["channel_filter"] |= {"best_without": best_mode(tn), "modes_without": tn, "header_ok_with": sum(b["hdr_ok"] for b in fin),
                                      "header_ok_without": sum(b["hdr_ok"] for b in nof), "payload_ok_with": npay(fin),
                                      "payload_ok_without": npay(nof)}
    else:
        rep["channel_filter"] = {"enabled": False}
    print_report(rep, "FINAL")
    print(overload_line(rep))
    print(blanker_line(rep))
    print(filter_line(rep))
    pos = position(a.file, g, cap)
    print(gps.position_line(pos))
    resolve_site(a, a.file, cap, pos)
    out = a.out or REPO / "analysis" / "results" / f"field_{a.file.stem}"
    out.mkdir(parents=True, exist_ok=True)
    extra = ((("bursts_noblanker.csv", base),) if bl and cmp_ else ()) + ((("bursts_nofilter.csv", nof),) if fin is not None and cmp_ else ())
    for name, bs in (("bursts.csv", bursts),) + extra:
        with open(out / name, "w", newline="") as fh:
            w = csv.DictWriter(fh, CSV_COLUMNS)
            w.writeheader()
            w.writerows(burst_columns(b, pn) for b in bs)
    res = rep | {"recording": a.file.name, "site": a.site, "note": a.note, "position": pos, "window_s": a.window, "jobs": a.jobs, "search": a.search, "sfo_grid": a.sfo_grid,
                 "receiver": {"device": g.get("sounder:device"), "gain_elements": g.get("sounder:gain_elements"),
                              "ppm": g.get("sounder:ppm"), "rate": g.get("core:sample_rate")}}
    (out / "field_check.json").write_text(json.dumps(res, indent=1, default=float))
    if a.site:
        append_card(a.site_card, site_row(a, a.file, g, cap, kind, rep, pos, out))
    print("results in", out)
    return res


if __name__ == "__main__":
    main()

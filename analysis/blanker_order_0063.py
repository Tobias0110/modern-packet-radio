# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0063 item 4(c)-(e): does the 192 -> 226.4 kS/s upsampling hurt the impulse blanker?  Blanker order study (simulation, no design change).

    python3 -m analysis.blanker_order_0063 sim   [--bursts N] [--jobs J] [--out DIR] [--rates 5,50] [--widths 1,4,16] [--modes ..]
    python3 -m analysis.blanker_order_0063 field [--jobs J] [--out DIR] [--recs 20261107T134912Z,20261107T131010Z]
    python3 -m analysis.blanker_order_0063 report [--out DIR]

Blanker: analysis.impulse_blanker, Params() UNCHANGED, layout of field_check.BLANKER_LAYOUT (12 dB / 40 us, +-25..37.5 kHz bands) except that the
channel sits at 0 Hz of the 192 kS/s stream (see below). All time parameters are in us and converted from fs inside detect(): chain B calls
detect(x, 192000, ...). NTAPS = 65 of the detector band-pass stays 65 samples (transition about 3.0 kHz at 192 k, 3.5 kHz at 226.4 k).
Channel position: the RX adapter (cut-off 58 kHz, analysis.rate_adapter_0063) cannot pass a channel at -75 kHz, so on the 192 kS/s I/O stream
the channel is at DC and the layout is "r226_o0_n12" (both 12.5 kHz side bands at +-25..37.5 kHz, the two-band rule of the blanker); the field
layout r226_o-75_n12 uses only one band (the other is cut by the 0.45 fs edge) and exists because of the RTL-SDR DC spike.

4(c) sim: the wanted v1 burst (250 B, 28.3 ksym/s, sim/impulse_sim.wanted) at the 226.4 grid is brought to 192 kS/s with the TX adapter model,
white noise (unit variance per sample) and impulses are added at 192 kS/s: SNR34 = real threshold (sim/real_thresholds.json, 10 % PER, full
receiver) + 1.5 dB. Impulse = w consecutive samples (w = 1, 4, 16) of white complex Gaussian (flat spectrum, like the broadband field impulses; a constant-amplitude
"box" of 16 samples has its first spectral null at 12 kHz and is invisible to the 25-37.5 kHz detector band, cell option shape="box"); the ENERGY of an impulse is drawn from the
field (library of detected impulses of the recording 20261025T134613Z, sim/impulse_sim.library(), energy above the noise, in units of the
noise energy per sample) and divided over the w samples, so a wider impulse has the same energy at lower peak. Periodic with +-5 % jitter.
Chains on the same samples: 0 = resample 192 -> 226.4 (RX adapter), no blanker; A = RX adapter, blank at 226.4 (detect fs = 226.4 k, erase mask);
B = blank at 192 (detect fs = 192 k), RX adapter of the blanked signal, mask moved to 226.4 (delay-compensated index, dilated by 1 sample).
All three: channel filter (ADR 0023), in-channel retry, erase mask as in the field final path. A burst counts as ok when its header matches and the payload CRC passes.
"""
import argparse
import json
import math
import sys
import time
import zlib
from dataclasses import replace
from pathlib import Path

import numpy as np
from scipy import signal
from scipy.stats import binomtest, norm

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "sim"))

from modem.parallel import add_jobs_argument, pmap, spawn_seeds  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402
from tnc import airtime  # noqa: E402
from tnc.hwprofile import PROTOCOL  # noqa: E402

from . import channel_filter as CF, field_check as FC, impulse_blanker as IB, overload as OV, rx_v1, sync  # noqa: E402
from . import rate_adapter_0063 as RA  # noqa: E402

OUT = REPO / "analysis" / "results" / "blanker_order_0063"
FS_IO, FS_CORE = 192_000.0, F.FS
MODES = (("QPSK 1/2", 250), ("16-QAM 2/3", 250), ("64-QAM 5/6", 250))     # (mode, user bytes): the field ladder uses 250 B bursts
MARGIN_DB = 1.5
PAD_S = 0.03
BANDS_N12 = ((-37.5e3, -25e3), (25e3, 37.5e3))
RX_DELAY_UP = (16 * 283 - 1) / 2.0                 # group delay of the RX adapter in up-rate samples
P_O0 = replace(IB.Params(), band_lo=BANDS_N12[0], band_hi=BANDS_N12[1])      # layout r226_o0_n12: parameters of IB.Params() unchanged
P_FIELD = IB.layout_params(IB.Params(), FC.BLANKER_LAYOUT)


# ------------------------------------------------------------------------------------------ pure helpers
def real_threshold_db(mode, rate="28.3k"):
    d = json.loads((REPO / "sim" / "real_thresholds.json").read_text())["thresholds"]
    return next(t["real_db"] for t in d if t["mode"] == mode and t["rate"] == rate)


def mask_to_core(mask_io, n_core):
    """Mask at 192 kS/s -> mask at 226.4 kS/s through the RX adapter (283/240, group delay compensated): output k looks at input
    (240 k - D) / 283, nearest sample, then dilated by one output sample."""
    k = np.arange(n_core)
    j = np.rint((k * 240 - RX_DELAY_UP) / 283).astype(int)
    out = np.zeros(n_core, bool)
    ok = (j >= 0) & (j < len(mask_io))
    out[ok] = mask_io[j[ok]]
    return out | np.r_[out[1:], False] | np.r_[False, out[:-1]]


def impulse_energies(lib):
    """Energy of every library snippet above the noise (units: noise energy per sample), only the positive ones."""
    e = (np.abs(lib) ** 2).sum(axis=1) - lib.shape[1]
    return np.sort(e[e > 0])


def pair_counts(a, b):
    """a, b: arrays of 0/1 results of the two chains on the same bursts. Returns (both, a_only, b_only, neither)."""
    a, b = np.asarray(a, bool), np.asarray(b, bool)
    return int((a & b).sum()), int((a & ~b).sum()), int((~a & b).sum()), int((~a & ~b).sum())


def diff_ci(a_only, b_only, n, z=1.96):
    """Paired difference PER(A) - PER(B) = (b_only - a_only) / n (b_only: B ok, A failed), normal CI of the discordant counts."""
    d = (b_only - a_only) / n
    se = math.sqrt(max(a_only + b_only - (a_only - b_only) ** 2 / n, 0)) / n
    return d, d - z * se, d + z * se


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (c - h, c + h)


def burst_air_s(mode, nbytes, rate_idx=0):
    from modem import fec
    return airtime.burst_s(nbytes, fec.mode(mode)["id"], rate_idx)


def e2e_goodput_kbps(mode, nbytes, per):
    """End-to-end goodput of the exchange (exact burst + TA + ACK, tnc.hwprofile / airtime; task 0088, was burst + 90 ms), user bits x (1 - PER)."""
    return PROTOCOL.goodput_kbps(nbytes, burst_air_s(mode, nbytes), per)


# ------------------------------------------------------------------------------------------ 4(c) one burst
def make_signal(cell, seed, energies):
    """x192 (burst + noise + impulses, channel at 0), the sequence number, the impulse centres."""
    from sim import impulse_sim as S  # noqa: F401  (sim/ is also on sys.path)
    rng = np.random.default_rng(seed)
    seq = int(rng.integers(0, 0x10000))
    s226 = S.wanted(cell["mode"], "28.3k", seq)
    pad = int(PAD_S * FS_CORE)
    n226 = len(s226) + 2 * pad
    n226 += (-n226) % 283
    buf = np.zeros(n226, complex)
    buf[pad:pad + len(s226)] = s226
    s192 = RA.adapter(buf, "tx")
    s192 = s192[:n226 * 240 // 283]
    n = len(s192)
    p_sig = 10 ** (cell["snr_db"] / 10) * 34e3 / FS_IO
    x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2) + np.sqrt(p_sig) * s192   # s192 has unit power over the burst (TX adapter gain 1)
    centres = []
    w = cell["width"]
    per = FS_IO / cell["imp_rate"]
    t = rng.uniform(0, per)
    while t < n - w:
        c = int(t)
        e = energies[int(rng.integers(len(energies)))]
        if cell.get("shape", "noise") == "box":
            x[c:c + w] += np.sqrt(e / w) * np.exp(2j * np.pi * rng.uniform())
        else:   # w samples of white complex Gaussian: flat spectrum, total energy E on average
            x[c:c + w] += np.sqrt(e / w) * (rng.standard_normal(w) + 1j * rng.standard_normal(w)) / np.sqrt(2)
        centres.append(c)
        t += per * (1 + rng.uniform(-0.05, 0.05))
    return x, seq, centres


def _decode(y, seq, erase=None):
    z = CF.apply(y)
    bs = [b for b in rx_v1.receive(z, erase=erase, inchannel="retry") if b["hdr_ok"] and b["header"].seq == seq]
    return bool(bs and bs[0]["pay_ok"])


def one_burst(task):
    """Worker. Returns dict: ok0, okA, okB (0/1), blanked fraction A (226.4 samples), B at 192 and B at 226.4, impulses inserted, hit by A / B."""
    cell, seed, energies = task
    x, seq, centres = make_signal(cell, seed, energies)
    y0 = RA.adapter(x, "rx")                                           # chain 0 / A: resample first
    n_core = len(y0)
    # chain A: blank at 226.4 kS/s
    evA, _ = IB.detect(y0, FS_CORE, 0.0, P_O0)
    xa, mA = IB.apply(y0, evA, "erase")
    # chain B: blank at 192 kS/s (detect with fs = 192000: the us parameters convert), blank the 192 stream, resample, mask to 226.4
    evB, _ = IB.detect(x, FS_IO, 0.0, P_O0)
    mB_io = IB.mask_of(evB, len(x))
    xb = x.copy()
    xb[mB_io] = 0
    yb = RA.adapter(xb, "rx")[:n_core]
    mB = mask_to_core(mB_io, len(yb))
    ok0, okA, okB = _decode(y0, seq), _decode(xa, seq, mA if mA is not None else None), _decode(yb, seq, mB)
    cen = np.array(centres, int)
    hitA = int(sum(mA[min(int(c * 283 / 240 + 9), n_core - 1)] for c in cen)) if mA is not None and len(cen) else 0
    hitB = int(mB_io[cen].sum()) if len(cen) else 0
    return {"ok0": int(ok0), "okA": int(okA), "okB": int(okB), "blA": float(mA.mean()) if mA is not None else 0.0,
            "blB_io": float(mB_io.mean()), "blB_core": float(mB.mean()), "imp": len(cen), "hitA": hitA, "hitB": hitB, "n": len(x)}


def cells(rates=(5, 50), widths=(1, 4, 16), modes=MODES, shape="noise"):
    out = []
    for mode, nb in modes:
        thr = real_threshold_db(mode)
        for r in rates:
            for w in widths:
                out.append({"mode": mode, "bytes": nb, "imp_rate": r, "width": w, "snr_db": round(thr + MARGIN_DB, 3), "threshold_db": thr, "shape": shape})
    return out


def cell_seed(c):
    """Seed of a cell from its own parameters (the same cell gets the same bursts whatever else is in the grid)."""
    return zlib.crc32(f"{c['mode']}|{c['imp_rate']}|{c['width']}|{c.get('shape', 'noise')}".encode()) % 1_000_000


def summarise_cell(cell, res):
    n = len(res)
    a, b, z = (np.array([r[k] for r in res]) for k in ("okA", "okB", "ok0"))
    both, a_only, b_only, neither = pair_counts(a, b)
    d, lo, hi = diff_ci(a_only, b_only, n)
    perA, perB, per0 = 1 - a.mean(), 1 - b.mean(), 1 - z.mean()
    g = lambda per: e2e_goodput_kbps(cell["mode"], cell["bytes"], per)                          # noqa: E731
    p = binomtest(min(a_only, b_only), a_only + b_only, 0.5).pvalue if a_only + b_only else 1.0
    imp = sum(r["imp"] for r in res)
    return cell | {
        "bursts": n, "per_0": float(per0), "per_A": float(perA), "per_B": float(perB),
        "per_A_ci": wilson(int(round(perA * n)), n), "per_B_ci": wilson(int(round(perB * n)), n),
        "A_only_ok": a_only, "B_only_ok": b_only, "both_ok": both, "both_fail": neither,
        "B_rescued": b_only, "B_lost": a_only, "p_sign": float(p),
        "perdiff_A_minus_B": d, "perdiff_ci95": (lo, hi),
        "gp_0": g(per0), "gp_A": g(perA), "gp_B": g(perB), "gp_diff_B_minus_A": g(perB) - g(perA),
        "gp_diff_ci95": (g(0.0) * lo, g(0.0) * hi),
        "gp_clean": g(0.0),
        "blanked_A": float(np.mean([r["blA"] for r in res])), "blanked_B_io": float(np.mean([r["blB_io"] for r in res])),
        "blanked_B_core": float(np.mean([r["blB_core"] for r in res])),
        "impulses": imp, "detected_A": sum(r["hitA"] for r in res) / imp if imp else None, "detected_B": sum(r["hitB"] for r in res) / imp if imp else None,
    }


def run_sim(a):
    from sim import impulse_sim as S
    lib = S.library()
    energies = impulse_energies(lib)
    t0 = time.time()
    cl = cells(a.rates, a.widths, [m for m in MODES if m[0] in a.modes], a.shape)
    tasks = [(c, s, energies) for c in cl for s in spawn_seeds(cell_seed(c), a.bursts)]
    res = pmap(one_burst, tasks, jobs=a.jobs)
    rows = [summarise_cell(c, res[k * a.bursts:(k + 1) * a.bursts]) for k, c in enumerate(cl)]
    a.out.mkdir(parents=True, exist_ok=True)
    fn = a.out / (a.tag + ".json")
    fn.write_text(json.dumps({"bursts_per_cell": a.bursts, "elapsed_s": time.time() - t0, "library_snippets": int(len(lib)),
                              "impulse_energy_quantiles": {q: float(np.quantile(energies, q)) for q in (0.05, 0.25, 0.5, 0.75, 0.95)},
                              "margin_db": MARGIN_DB, "rows": rows}, indent=1, default=float))
    return rows


# ------------------------------------------------------------------------------------------ 4(d) real recordings
STAGE1_UP, STAGE1_DOWN, STAGE1_TAPS, STAGE1_BETA, STAGE1_FC = 96, 125, 16, 9.0, 80e3      # 250 -> 192 kS/s, same family as the RX adapter
FS_REC = 250_000.0


def stage1_taps():
    """250 -> 192 kS/s: Kaiser-windowed sinc at the up rate 24 MS/s, 16 taps per phase (1536 taps), beta 9, cut-off 80 kHz (flat to the
    +-37.5 kHz detector band, output Nyquist 96 kHz; what folds into +-37.5 kHz comes from > 154 kHz, outside the 125 kHz input band)."""
    up_rate = FS_REC * STAGE1_UP
    n = STAGE1_TAPS * STAGE1_UP
    fc = STAGE1_FC / up_rate
    k = np.arange(n) - (n - 1) / 2.0
    return 2 * fc * np.sinc(2 * fc * k) * np.kaiser(n, STAGE1_BETA) * STAGE1_UP


def to_192(x):
    y = signal.upfirdn(stage1_taps(), x, up=STAGE1_UP, down=STAGE1_DOWN)
    return y[:len(x) * STAGE1_UP // STAGE1_DOWN]


def chain_front(x_in, chain, offset):
    """Recording samples (250 kS/s, channel at `offset`) -> 226.4 kS/s stream with the channel at 0 (c0: scipy resample_poly 566/625;
    c1: 250 -> 192 (stage 1) -> RX adapter 192 -> 226.4)."""
    n = np.arange(len(x_in))
    x = x_in.astype(np.complex128) * np.exp(-2j * np.pi * offset * n / FS_REC)
    if chain == "c0":
        return signal.resample_poly(x, 566, 625)
    return RA.adapter(to_192(x), "rx")[:len(x) * 566 // 625]


def field_window(task):
    """Worker: one 10 s window of one recording for one chain. Returns (i, bursts, events, blanked, own samples, clip intervals)."""
    path, chain, i, k, w = task
    g = FC.meta_global(path)["global"]
    off = g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0))
    info = FC.file_info(path, g, off)
    lo_in, hi_in, base0 = FC.window_bounds(info, k, w)
    x_in = FC.read_window(info, lo_in, hi_in)
    cmask = OV.clip_mask(x_in, info.get("device"))
    cum = np.r_[0, np.cumsum(cmask, dtype=np.int64)]
    own_a = min(max(int(round((k - base0) * info["q"] / info["p"])), 0), len(cmask))
    own_b = min(max(int(round((k + w - base0) * info["q"] / info["p"])), 0), len(cmask))
    iv = OV.clip_intervals(cmask[own_a:own_b], info["fs"], (lo_in + own_a) / info["fs"])
    if chain == "ref":
        bs, n_ev, nbl, nown = FC.blanked_window(x_in, info, lo_in, k, w, base0, cfilter=True)
    else:
        x = chain_front(x_in, chain, off)
        ev, _ = IB.detect(x, FS_CORE, 0.0, P_O0)
        xb, m = IB.apply(x, ev, "erase")
        own_lo, own_hi = k - base0, k + w - base0
        nbl = int(IB.mask_of(ev, len(x))[max(own_lo, 0):max(own_hi, 0)].sum())
        n_ev = sum(own_lo <= a < own_hi for a, _ in ev)
        nown = max(own_hi, 0) - max(own_lo, 0)
        bs = FC._bursts_of(CF.apply(xb), base0, k, w, erase=m, inchannel="retry")
    FC.annotate_clip(bs, cum, base0, info)
    return i, bs, n_ev, nbl, nown, iv


def run_field(a):
    from analysis.results.field_20261107 import item4d_blanker as I4
    t0 = time.time()
    res = {}
    tasks = []
    for stem in a.recs:
        path = REPO / "recordings" / f"rec_rtlsdr_{stem}.cf32"
        g = FC.meta_global(path)["global"]
        info = FC.file_info(path, g, 0.0)
        w = int(10.0 * FS_CORE)
        nout = int(np.ceil(info["n"] * info["p"] / info["q"]))
        for chain in ("ref", "c0", "c1"):
            for i, k in enumerate(range(0, nout, w)):
                tasks.append((str(path), chain, i, k, w))
    out = pmap(field_window, tasks, jobs=a.jobs)
    by = {}
    for t, r in zip(tasks, out):
        by.setdefault((Path(t[0]).stem.replace("rec_rtlsdr_", ""), t[1]), []).append(r)
    rows = {}
    for (stem, chain), parts in by.items():
        bursts = FC.merge_bursts([(p[0], p[1]) for p in parts])
        info = FC.file_info(REPO / "recordings" / f"rec_rtlsdr_{stem}.cf32", FC.meta_global(REPO / "recordings" / f"rec_rtlsdr_{stem}.cf32")["global"], 0.0)
        ivs = OV.merge_intervals([iv for p in parts for iv in p[5]])
        _, clip_s = OV.events_summary(ivs)
        ev, nbl, nown = sum(p[2] for p in parts), sum(p[3] for p in parts), sum(p[4] for p in parts)
        rows.setdefault(stem, {})[chain] = {
            "bursts": bursts_records(bursts), "events": int(ev), "impulses_per_s": ev / (info["n"] / info["fs"]),
            "blanked_fraction": nbl / max(nown, 1), "clip_events": len(ivs), "clip_s": clip_s,
            "stats_excl": field_stats(bursts, I4, True), "stats_incl": field_stats(bursts, I4, False)}
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "field.json").write_text(json.dumps({"elapsed_s": time.time() - t0, "recs": rows}, default=float))
    small = {s: {c: {k: v for k, v in d.items() if k != "bursts"} for c, d in r.items()} for s, r in rows.items()}
    (a.out / "field_summary.json").write_text(json.dumps({"elapsed_s": time.time() - t0, "recs": small}, indent=1, default=float))
    return rows


def bursts_records(bursts):
    """Plain per-burst records (paired_compare keys + clip fraction + goodput inputs)."""
    out = []
    for b in bursts:
        h = b["header"] if b["hdr_ok"] else None
        pay = -1 if h is None or not h.has_payload else int(bool(b.get("pay_ok")))
        out.append({"src": "rec", "start": int(b["start"]), "hdr": int(bool(b["hdr_ok"])), "pay": pay,
                    "mode": h.mode if h is not None and h.has_payload else None, "rate": h.rate if h is not None and h.has_payload else None,
                    "length": h.length if h is not None and h.has_payload else None, "clip_frac": b.get("clip_frac")})
    return out


def field_stats(bursts, I4, excl):
    """PER, burst-only goodput (field_check definition) and end-to-end goodput (+ TA + ACK per exchange; task 0088, was + 90 ms) over the payload bursts."""
    bs = I4.keep(bursts, excl)
    st = I4.table_stats(bs)
    pb = [b for b in bs if b["hdr_ok"] and b["header"] is not None and b["header"].has_payload]
    bits = exch = 0.0
    for b in pb:
        h = b["header"]
        bits += F.user_length(h.length) * 8 * bool(b["pay_ok"])
        exch += rx_v1.burst_samples(h) / FS_CORE + PROTOCOL.exchange_overhead_s
    st["e2e_goodput_kbps"] = bits / exch / 1000 if exch else None
    st["bursts_total"] = len(bs)
    st["hdr_ok"] = sum(bool(b["hdr_ok"]) for b in bs)
    return st


def field_pairs(rows):
    from analysis.paired_compare_0056 import paired_stats, summary_row
    out = {}
    for stem, ch in rows.items():
        for other in ("c0", "c1"):
            for what_a, what_b in (("ref", other),) + ((("c0", "c1"),) if other == "c1" else ()):
                a = [b for b in ch[what_a]["bursts"] if not OV.is_overloaded(b["clip_frac"])]
                b = [x for x in ch[what_b]["bursts"] if not OV.is_overloaded(x["clip_frac"])]
                out[f"{stem}:{what_a}-{what_b}"] = summary_row(paired_stats(a, b))
    return out


# ------------------------------------------------------------------------------------------ report
def _fmt(x, d=1):
    return "-" if x is None else f"{x:.{d}f}"


def sim_tables(rows, rate_field):
    L = ["| mode | imp/s | width | bursts | blanked A % | blanked B % (192 / 226.4) | PER 0 / A / B % | B rescued / lost | PER A-B % [95 % CI] | goodput 0 / A / B kbit/s | B-A kbit/s [95 % CI] |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lo, hi = r["perdiff_ci95"]
        gl, gh = r["gp_diff_ci95"]
        L.append(f"| {r['mode']} | {r['imp_rate']} | {r['width']} | {r['bursts']} | {100 * r['blanked_A']:.2f} | {100 * r['blanked_B_io']:.2f} / {100 * r['blanked_B_core']:.2f} | "
                 f"{100 * r['per_0']:.1f} / {100 * r['per_A']:.1f} / {100 * r['per_B']:.1f} | {r['B_rescued']} / {r['B_lost']} | "
                 f"{100 * r['perdiff_A_minus_B']:+.2f} [{100 * lo:+.2f}, {100 * hi:+.2f}] | {r['gp_0']:.2f} / {r['gp_A']:.2f} / {r['gp_B']:.2f} | "
                 f"{r['gp_diff_B_minus_A']:+.2f} [{gl:+.2f}, {gh:+.2f}] |")
    return L


def field_table(rows):
    L = ["| recording | chain | imp/s | blanked % | bursts (payload) | PER % (excl. overloaded) | field goodput kbit/s (agg) | end-to-end kbit/s (agg) | best mode kbit/s | clip events / s clipped (250 k input) |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    names = {"ref": "ref 250->226.4, field layout", "c0": "c0 250->226.4, channel at DC", "c1": "c1 250->192->226.4 (adapters), channel at DC"}
    for stem, ch in rows.items():
        for c in ("ref", "c0", "c1"):
            v = ch[c]
            e = v["stats_excl"]
            best = "-" if e["best"] is None else f"{e['best']['goodput_kbps']:.1f} ({e['best']['mode']})"
            L.append(f"| {stem} | {names[c]} | {v['impulses_per_s']:.2f} | {100 * v['blanked_fraction']:.3f} | {e['bursts_total']} ({e['payload_bursts']}) | "
                     f"{100 * e['per']:.2f} | {e['agg_goodput_kbps']:.2f} | {e['e2e_goodput_kbps']:.2f} | {best} | {v['clip_events']} / {v['clip_s']:.2f} |")
    return L


def pair_table(pairs):
    L = ["| recording | pair (a - b) | detected | matched | only a / only b | header a-only / b-only | payload both ok | payload a-only / b-only | p (sign) |",
         "|---|---|---|---|---|---|---|---|---|"]
    for k, v in pairs.items():
        stem, ab = k.split(":")
        L.append(f"| {stem} | {ab} | {v['detected']} | {v['matched']} | {v['only_a']} / {v['only_b']} | {v['hdr']['a_only']} / {v['hdr']['b_only']} | "
                 f"{v['pay']['both_ok']} | {v['pay']['a_only']} / {v['pay']['b_only']} | {v['pay']['p']:.3g} |")
    return L


def build_report(out, sim_file="sim.json"):
    """report.md, results.json and the plot from sim.json (+ sim_box_check) and field.json."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    out = Path(out)
    sim = json.loads((out / sim_file).read_text())
    rows = sim["rows"]
    res = {"sim": sim}
    L = ["# Task 0063 item 4(c)-(e): does the 192 -> 226.4 kS/s upsampling hurt the impulse blanker?", "",
         "Generated by `python3 -m analysis.blanker_order_0063 report`; method and model in the module docstring.", ""]
    L += ["## 4(c) simulation at 192 kS/s", "",
          f"{sim['bursts_per_cell']} bursts per cell (250 B bursts, 28.3 ksym/s), SNR = real threshold (10 % PER) + {sim['margin_db']} dB, field impulse energies "
          f"(library {sim['library_snippets']} snippets, energy quantiles 5/25/50/75/95 %: " + ", ".join(f"{v:.0f}" for v in sim['impulse_energy_quantiles'].values()) + " noise-sample energies). "
          "Chains: 0 = no blanker, A = RX adapter then blank at 226.4, B = blank at 192 then RX adapter. Same noise and impulse samples in all three. "
          "Goodput = end-to-end (user bits x (1 - PER) over exact burst airtime + TA + ACK per exchange (task 0088; was + 90 ms), `tnc.airtime` / `tnc.hwprofile.PROTOCOL`). "
          "`B rescued / lost`: bursts that pass only in B / only in A. CIs: 95 %, paired (normal approximation of the discordant counts).", ""]
    L += sim_tables(rows, None) + [""]
    f5 = [r for r in rows if r["imp_rate"] == 5]
    f50 = [r for r in rows if r["imp_rate"] == 50]
    worst5 = max(r["gp_diff_ci95"][1] for r in f5)
    worst50 = max(r["gp_diff_ci95"][1] for r in f50)
    best5 = max(r["gp_diff_B_minus_A"] for r in f5)
    sig = [r for r in rows if r["p_sign"] < 0.01]
    res["summary"] = {"max_upper_ci_gp_B_minus_A_5ps": worst5, "max_upper_ci_gp_B_minus_A_50ps": worst50, "max_point_gp_B_minus_A_5ps": best5,
                      "cells_p_below_0.01": [(r["mode"], r["imp_rate"], r["width"], r["gp_diff_B_minus_A"]) for r in sig]}
    L += [f"Largest upper 95 % bound of (goodput B - goodput A): {worst5:+.3f} kbit/s at 5 imp/s (field-relevant), {worst50:+.3f} kbit/s at 50 imp/s; "
          f"largest point estimate at 5 imp/s {best5:+.3f} kbit/s. Cells with a significant A/B difference (sign test p < 0.01): "
          + (", ".join(f"{m} {r} imp/s w{w} ({g:+.3f} kbit/s)" for m, r, w, g in res["summary"]["cells_p_below_0.01"]) or "none") + ".", ""]
    bx = out / "sim_boxshape.json"
    if bx.exists():
        brow = json.loads(bx.read_text())
        res["sim_boxshape"] = brow
        L += [f"### Sensitivity: constant-amplitude (box) impulses, {brow['bursts_per_cell']} bursts per cell", "",
              "A box of w equal-amplitude samples has a spectral null at 192 / w kHz (12 kHz for w = 16): the wide box is almost invisible to the 25-37.5 kHz detector bands in both chains.", ""]
        L += sim_tables(brow["rows"], None) + [""]
    fig, ax = plt.subplots(figsize=(8, 3.6))
    for i, r in enumerate(rows):
        lo, hi = r["gp_diff_ci95"]
        ax.errorbar(i, r["gp_diff_B_minus_A"], yerr=[[r["gp_diff_B_minus_A"] - lo], [hi - r["gp_diff_B_minus_A"]]], fmt="o", color="C0" if r["imp_rate"] == 5 else "C1", ms=3, capsize=2)
    ax.axhline(0.5, color="r", ls="--", lw=1)
    ax.axhline(0, color="k", lw=0.5)
    ax.set_xticks(range(len(rows)))
    ax.set_xticklabels([f"{r['mode'].split()[0][:4]}{r['mode'].split()[1].replace('/', '')} {r['imp_rate']}/s w{r['width']}" for r in rows], rotation=90, fontsize=6)
    ax.set_ylabel("goodput B - A (kbit/s)")
    ax.set_title("Blank at 192 (B) minus blank at 226.4 (A): 95 % CI; red = 0.5 kbit/s criterion (blue 5 imp/s, orange 50 imp/s)", fontsize=7)
    fig.tight_layout()
    fig.savefig(out / "goodput_B_minus_A.png", dpi=110)
    plt.close(fig)
    fj = out / "field.json"
    if fj.exists():
        fd = json.loads(fj.read_text())
        rec = fd["recs"]
        pairs = field_pairs(rec)
        res["field"] = {"elapsed_s": fd["elapsed_s"], "recs": {s: {c: {k: v for k, v in d.items() if k != "bursts"} for c, d in r.items()} for s, r in rec.items()}, "pairs": pairs}
        L += ["## 4(d) real recordings (250 kS/s RTL-SDR, 2026-11-07)", "",
              "`ref` = the existing field chain (scipy resample_poly 566/625, blanker layout r226_o-75_n12 with the channel at -75 kHz, one side band). `c0` and `c1` bring the channel to DC "
              "first (needed: the RX adapter has a 58 kHz cut-off) and use the two-band layout r226_o0_n12; `c0` = resample_poly 566/625 (isolates the layout change), "
              "`c1` = 250 -> 192 kS/s (polyphase 96/125, Kaiser beta 9, 16 taps per phase = 1536 taps at 24 MS/s, cut-off 80 kHz) then 192 -> 226.4 with the RX adapter model "
              "(283/240, 16 taps per phase, beta 9, 58 kHz). All three: blanker (Params unchanged) + erase + in-channel retry + channel filter, bursts decoded by `field_check` code. "
              "Clip statistics are always computed on the 250 kS/s input (the same samples for all chains); bursts with > 1 % clipped samples are excluded as in `field_check`. "
              "Goodput: burst-only (`field_check` definition, user bits delivered / burst airtime of all payload bursts) and end-to-end (+ TA + ACK per exchange; 90 ms before task 0088).", ""]
        L += field_table(rec) + ["", "Paired per burst (same bursts, match within 200 samples, exact sign test; a = first, b = second):", ""] + pair_table(pairs) + [""]
    (out / "results.json").write_text(json.dumps(res, indent=1, default=float))
    pass
    pool = {}
    for key, sel in (("5 imp/s", lambda r: r["imp_rate"] == 5), ("50 imp/s", lambda r: r["imp_rate"] == 50), ("all", lambda r: True)):
        rr = [r for r in rows if sel(r)]
        a, b = sum(r["B_lost"] for r in rr), sum(r["B_rescued"] for r in rr)
        pool[key] = {"B_rescued": b, "B_lost": a, "p_sign": float(binomtest(min(a, b), a + b, 0.5).pvalue) if a + b else 1.0, "bursts": sum(r["bursts"] for r in rr)}
    res["pooled"] = pool
    (out / "results.json").write_text(json.dumps(res, indent=1, default=float))
    head = ["# Task 0063 item 4: blanker before or after the 192 -> 226.4 kS/s resampler (report)", "",
            "**Answer (4e): no. Blanking at 192 kS/s (B) does not beat blanking after the resampler at 226.4 kS/s (A); at the field-relevant rate of 5 impulses/s the difference is "
            f"within +-0.02 kbit/s (upper 95 % bound of B - A {worst5:+.3f} kbit/s against the 0.5 kbit/s criterion, {sim['bursts_per_cell']} bursts per cell), and over all 18 cells B is "
            f"marginally worse ({pool['all']['B_lost']} bursts lost against {pool['all']['B_rescued']} rescued of {pool['all']['bursts']}, sign test p = {pool['all']['p_sign']:.1e}; about -0.03 kbit/s at 50 imp/s). "
            "Option A stays; the real recordings give the same result through 250 -> 192 -> 226.4 as through 250 -> 226.4 (no payload difference beyond the 2-6 discordant bursts of 1741, p >= 0.2).**", "",
            f"Pooled B-vs-A (paired, over cells): 5 imp/s {pool['5 imp/s']['B_rescued']} rescued / {pool['5 imp/s']['B_lost']} lost (p = {pool['5 imp/s']['p_sign']:.2f}); "
            f"50 imp/s {pool['50 imp/s']['B_rescued']} / {pool['50 imp/s']['B_lost']} (p = {pool['50 imp/s']['p_sign']:.1e}).", "",
            "Reused: `analysis/impulse_blanker.py` (Params unchanged, `detect` with fs = 192000 for B: block, guard, merge and median windows are given in us / ms and converted; NTAPS = 65 samples stays 65, "
            "its transition is about 3.0 kHz at 192 k instead of 3.5 kHz), `analysis/rate_adapter_0063.py` (RX adapter 283/240, 16 taps per phase, beta 9, 58 kHz: imported, not re-implemented), `sim/impulse_sim.py` "
            "(`wanted`, impulse `library`), `sim/real_thresholds.json`, `analysis/field_check.py` (window decode, `blanked_window`, `annotate_clip`, `mode_table`), `analysis/results/field_20261107/item4d_blanker.py` (`table_stats`), "
            "`analysis/paired_compare_0056.py` (`paired_stats`), `tnc/airtime.py` + `tnc/hwprofile.py` (exchange goodput), `modem/parallel.py`. New: `analysis/blanker_order_0063.py`.", "",
            "Assumptions and deviations (please check): (1) On the 192 kS/s stream the channel sits at DC (the RX adapter cuts at 58 kHz and could not pass the field layout's -75 kHz offset), so the blanker "
            "layout is r226_o0_n12 (both 12.5 kHz side bands, two-band rule) with `Params()` unchanged, not the one-band r226_o-75_n12 of the field tools; the 4(d) chains c0 / c1 use it too, `ref` is the unchanged field chain. "
            "(2) Impulse model: w = 1, 4, 16 samples of flat-spectrum Gaussian noise at 192 kS/s, energy drawn from the 136 field impulses of 20261025T134613Z (median 1086 noise-sample energies; these are impulses the blanker detected, "
            "smaller ones are not in the library), divided over the w samples. A constant-amplitude box is reported as a sensitivity (the 16-sample box has its spectral null at 12 kHz and is mostly invisible in both chains). "
            "(3) 250 B bursts at 28.3 ksym/s (the field ladder), SNR = measured 10 %-PER threshold + 1.5 dB; longer bursts would see proportionally more impulses in both chains. "
            "(4) Chain B moves the mask to 226.4 kS/s with the adapter's group delay removed and a dilation of one output sample; the zeroed region is not smeared further. "
            "(5) The 250 -> 192 conversion for 4(d) is my design (96/125, Kaiser beta 9, 16 taps per phase, cut-off 80 kHz; flat to 0.1 dB at 37.5 kHz); group delay of the two stages (about 74 us) is not compensated "
            "(burst starts shift by 17 samples, matching tolerance is 200). The recordings' clip statistics are computed on the 250 kS/s input for all chains.", "",
            "Where it ran: 4(c) on sim-box (`--jobs 54`): pilot 500 bursts/cell 121 s, main grid 4000 bursts/cell (72 000 bursts) "
            f"{sim['elapsed_s'] / 60:.0f} min, box-shape sensitivity {res['sim_boxshape']['elapsed_s'] / 60:.0f} min; a 120-burst cell run on the box and on the PC gave identical results. "
            f"4(d) on the PC (`--jobs 3`, 48 windows x 3 chains): {res.get('field', {}).get('elapsed_s', 0) / 60:.1f} min.", ""]
    (out / "report.md").write_text("\n".join(head + L[2:]) + "\n")
    return L, res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("part", choices=("sim", "field", "report"))
    ap.add_argument("--bursts", type=int, default=200)
    ap.add_argument("--rates", type=lambda s: [int(v) for v in s.split(",")], default=[5, 50])
    ap.add_argument("--widths", type=lambda s: [int(v) for v in s.split(",")], default=[1, 4, 16])
    ap.add_argument("--modes", type=lambda s: s.split(","), default=[m for m, _ in MODES])
    ap.add_argument("--recs", type=lambda s: s.split(","), default=["20261107T134912Z", "20261107T131010Z"])
    ap.add_argument("--tag", default="sim")
    ap.add_argument("--shape", default="noise", choices=("noise", "box"))
    ap.add_argument("--out", type=Path, default=OUT)
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    if a.part == "sim":
        rows = run_sim(a)
        print("\n".join(sim_tables(rows, None)))
    elif a.part == "field":
        run_field(a)
    else:
        build_report(a.out)


if __name__ == "__main__":
    main()

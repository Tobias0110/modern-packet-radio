# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0054 item 1: acceptance test of the "rec" sample-clock grid (rx_v1.SFO_GRID default) against the full 13-point grid.

    python3 -m analysis.clock_grid_0054 --part awgn   [--frames 300] [--out analysis/results/clock_grid_0054] [--jobs N]
    python3 -m analysis.clock_grid_0054 --part fading [--frames 300]
    python3 -m analysis.clock_grid_0054 --part tables          rebuild tables and the acceptance check from the points files
    python3 -m analysis.clock_grid_0054 --part awgn --smoke     a few cells, few frames (pipeline check)

Both grids decode the same noisy samples (one synthetic recording per chunk of bursts, the shipped receiver rx_v1.receive with
rx_v1.SFO_GRID = "full" or "rec"; nothing is patched except a logging wrapper around rx_v1.clock_grid_search). Per cell the 10 % payload PER
point (Es/N0) of each grid is interpolated (analysis.v1_sweep_sim.crossing); loss = rec - full.
  awgn    (a) all 11 modes at 28.3 ksym/s, user bytes 256 / 1024 / 2048 / 4096 / 7936, clock offset -90 ... +90 ppm in 10 ppm steps plus +-50 and
          +-60 (in the 10 ppm steps already), 7 Es/N0 points of 0.5 dB around the expected 10 % point. Cells where "rec" runs the same code as
          "full" (N >= 20000 symbols: full grid; fewer than 30 pilots: no search) are not simulated: identical by construction (listed).
  fading  (b) ADR 0026 fading: flat Rayleigh 5 Hz and 13.4 Hz Doppler (quasi-static and 100 km/h, sounder.channel_emu) and Rician K = 6 dB at the
          same speeds (a fixed line-of-sight part sqrt(K/(K+1)) plus the Rayleigh part sqrt(1/(K+1)), unit mean power); QPSK 1/2, 16-QAM 3/4,
          64-QAM 5/6, 1024 and 4096 B, offsets 0, +18, +50, -50, +75 ppm, 12 Es/N0 points of 1 dB.
  (d) per offset: estimate error (mean, rms, max) of both grids; "edge" = an estimate on the outer limit of the search (rec: |eps| >= 75, full:
      |eps| >= 90), counted per cell.
CPU: process time per burst inside the grid search and of the whole receive, per grid (the machine that ran it).
Outputs in --out: points_<part>.csv, results.json, table.md, est_error.csv.
"""
import argparse
import csv
import json
import time
import zlib
from pathlib import Path

import numpy as np

from modem import fec, olla
from modem.parallel import WorkerPool, add_jobs_argument
from sounder import channel_emu
from sounder import frame_v1 as F

from . import rx_v1, synth_v1
from .v1_sweep_sim import crossing

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "analysis" / "results" / "clock_grid_0054"
RATE = 28300
SIZES = (256, 1024, 2048, 4096, 7936)
SFOS = tuple(float(v) for v in range(-90, 91, 10))
GRIDS = ("full", "rec")
CHUNK_AIR_S = 3.0
AWGN_POINTS, AWGN_STEP, AWGN_FROM = 7, 0.5, -1.0
FADE_MODES = ("QPSK 1/2", "16-QAM 3/4", "64-QAM 5/6")
FADE_SIZES = (1024, 4096)
FADE_SFOS = (0.0, 18.0, 50.0, -50.0, 75.0)
FADE_CHANNELS = {"ray5": (0.0, 5.0), "ray13": (0.0, 13.4), "rice5": (6.0, 5.0), "rice13": (6.0, 13.4)}   # K dB (0 = Rayleigh), Doppler Hz
FADE_POINTS, FADE_STEP, FADE_FROM = 12, 1.0, 0.0
EDGE = {"rec": 75.0, "full": 90.0}

_LOG = []


def geometry(mode, nbytes):
    lay = F.payload_layout(F.payload_length(nbytes), fec.mode(mode))
    m = F.pilot_mask(lay["n_data"])
    return F.TRAIN_LEN + len(m), int(m.sum())


def differs(mode, nbytes):
    """True when "rec" runs other code than "full" (5 points + refinement): at least 30 pilots and fewer than 20000 symbols."""
    n_sym, npil = geometry(mode, nbytes)
    return npil >= rx_v1.SFO_MIN_PILOTS and n_sym < rx_v1.SFO_REC_FULL_FROM


def expected_thr(mode, nbytes):
    """Expected 10 % point (Es/N0 dB) in AWGN: design value (modem.olla.DESIGN_DB) - 1.4 dB (task 0053 table at 256 B) + 0.3 dB per doubling."""
    return olla.DESIGN_DB[mode] - 1.4 + 0.3 * np.log2(nbytes / 256)


def snr_grid(part, mode, nbytes):
    t = expected_thr(mode, nbytes)
    if part == "awgn":
        return t + AWGN_FROM + AWGN_STEP * np.arange(AWGN_POINTS)
    return t + FADE_FROM + FADE_STEP * np.arange(FADE_POINTS)


class Rician:
    """Flat Rician fading: fixed line-of-sight part plus the Rayleigh emulator (unit mean power); K in dB, K = 0 dB -> plain Rayleigh is NOT
    meant: use k_db None for Rayleigh."""

    def __init__(self, fs, fd_hz, k_db, seed):
        self.emu = channel_emu.Emulator(fs, fd_hz, seed)
        k = 10 ** (k_db / 10)
        self.a, self.b = np.sqrt(k / (k + 1)), np.sqrt(1 / (k + 1))

    def process(self, x):
        return self.a * np.asarray(x, complex) + self.b * self.emu.process(x)


def channel(name, seed):
    if name == "awgn":
        return None
    k_db, fd = FADE_CHANNELS[name]
    return channel_emu.Emulator(F.FS, fd, seed) if k_db == 0.0 else Rician(F.FS, fd, k_db, seed)


def _logged(orig):
    def f(grid, cost, n_sym):
        t0 = time.process_time()
        eps, ev = orig(grid, cost, n_sym)
        _LOG.append((eps, ev, time.process_time() - t0))
        return eps, ev
    return f


def run_chunk(task):
    """One synthetic recording of n bursts, decoded by both grids. Returns (key, {grid: counters})."""
    part, chan, mode, nbytes, sfo, esn0, n, seed0 = task
    if not getattr(rx_v1.clock_grid_search, "_logged", False):
        f = _logged(rx_v1.clock_grid_search)
        f._logged = True
        rx_v1.clock_grid_search = f
    bursts = []
    for i in range(n):
        seq = (seed0 + i) & 0xFFFF
        bursts.append(F.build_burst(F.Header(source="OE3TEC", seq=seq), F.test_payload(seq, nbytes), mode, RATE))
    y, _ = synth_v1.recording(bursts, esn0, sfo_ppm=sfo, seed=seed0, emu=channel(chan, seed0 ^ 0x5A5A))
    sent = {(seed0 + i) & 0xFFFF for i in range(n)}
    out = {}
    old = rx_v1.SFO_GRID
    try:
        for g in GRIDS:
            rx_v1.SFO_GRID = g
            _LOG.clear()
            t0 = time.process_time()
            ok = [b for b in rx_v1.receive(y) if b["hdr_ok"] and b["header"].seq in sent]
            t_all = time.process_time() - t0
            err = [e - sfo for e, _, _ in _LOG]
            out[g] = {"sent": n, "header_ok": len(ok), "payload_ok": sum(bool(b["pay_ok"]) and bool(b.get("is_test")) for b in ok),
                      "calls": len(_LOG), "evals": sum(e for _, e, _ in _LOG), "t_grid": sum(t for _, _, t in _LOG), "t_all": t_all,
                      "err_sum": float(np.sum(err)), "err_sq": float(np.sum(np.square(err))),
                      "err_abs_max": float(np.max(np.abs(err))) if err else 0.0,
                      "edge": sum(abs(e) >= EDGE[g] - 1e-9 for e, _, _ in _LOG),
                      "pay_ok_seqs": sorted(b["header"].seq for b in ok if b["pay_ok"] and b.get("is_test"))}
    finally:
        rx_v1.SFO_GRID = old
    a, b = set(out["full"].pop("pay_ok_seqs")), set(out["rec"].pop("pay_ok_seqs"))
    out["rec"]["only_rec"], out["rec"]["only_full"] = len(b - a), len(a - b)       # paired: bursts decoded by one grid only
    return (part, chan, mode, nbytes, sfo, esn0), out


def burst_air_s(mode, nbytes):
    n_sym, _ = geometry(mode, nbytes)
    return n_sym / RATE + 0.05


def tasks_for(part, frames, smoke=False, sfos=None):
    out = []
    if part == "awgn":
        cells = [("awgn", m, nb, s) for m in olla.DESIGN_DB for nb in SIZES if differs(m, nb) for s in SFOS]
    else:
        cells = [(c, m, nb, s) for c in FADE_CHANNELS for m in FADE_MODES for nb in FADE_SIZES if differs(m, nb) for s in FADE_SFOS]
    if sfos is not None:   # task 0056 item 2d: reduced cells
        cells = [c for c in cells if c[3] in sfos]
    if smoke:
        cells = [c for c in cells if c[1] in ("QPSK 1/2", "64-QAM 5/6") and c[2] in (1024,) and c[3] in (0.0, 50.0, -60.0, 75.0)][:6]
    for chan, mode, nb, sfo in cells:
        m = max(1, min(20, int(CHUNK_AIR_S / burst_air_s(mode, nb))))
        for esn0 in snr_grid(part, mode, nb):
            esn0 = round(float(esn0), 3)
            for i in range(0, frames, m):
                seed = (zlib.crc32(repr((part, chan, mode, nb, sfo, esn0)).encode()) + 7919 * i) & 0xFFFF
                out.append((part, chan, mode, nb, sfo, esn0, min(m, frames - i), seed))
    return out


def aggregate(res):
    acc = {}
    for key, out in res:
        for g, d in out.items():
            a = acc.setdefault(key + (g,), {})
            for k, x in d.items():
                a[k] = max(a.get(k, 0.0), x) if k == "err_abs_max" else a.get(k, 0) + x
    return acc


def write_points(acc, path):
    rows = [{"part": k[0], "channel": k[1], "mode": k[2], "bytes": k[3], "sfo_ppm": k[4], "esn0_db": k[5], "grid": k[6], **a}
            for k, a in sorted(acc.items())]
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, sorted({c for r in rows for c in r}, key=lambda c: list(rows[0]).index(c) if c in rows[0] else 99))
        w.writeheader()
        w.writerows(rows)


def read_points(path):
    rows = []
    with open(path) as fh:
        for r in csv.DictReader(fh):
            rows.append({k: (v if k in ("part", "channel", "mode", "grid") else float(v or 0)) for k, v in r.items()})
    return rows


def cells_of(rows):
    cell = {}
    for r in rows:
        cell.setdefault((r["part"], r["channel"], r["mode"], int(r["bytes"]), r["sfo_ppm"]), {}).setdefault(r["grid"], []).append(r)
    return cell


def evaluate(rows):
    """Per cell: 10 % points, loss rec - full, paired differences, estimate statistics, CPU."""
    res = []
    for (part, chan, mode, nb, sfo), gr in sorted(cells_of(rows).items()):
        d = {"part": part, "channel": chan, "mode": mode, "bytes": nb, "sfo_ppm": sfo, "n_symbols": geometry(mode, nb)[0]}
        for g in GRIDS:
            rs = sorted(gr.get(g, []), key=lambda r: r["esn0_db"])
            if not rs:
                continue
            x = [r["esn0_db"] for r in rs]
            p = [1 - r["payload_ok"] / r["sent"] for r in rs]
            calls = sum(r["calls"] for r in rs)
            d |= {f"thr_{g}": crossing(x, p, 0.1), f"per_{g}": [round(v, 4) for v in p], f"frames_{g}": int(min(r["sent"] for r in rs)),
                  f"err_mean_{g}": sum(r["err_sum"] for r in rs) / max(calls, 1),
                  f"err_rms_{g}": float(np.sqrt(sum(r["err_sq"] for r in rs) / max(calls, 1))),
                  f"err_max_{g}": max(r["err_abs_max"] for r in rs), f"edge_{g}": int(sum(r["edge"] for r in rs)),
                  f"evals_{g}": sum(r["evals"] for r in rs) / max(calls, 1),
                  f"t_grid_ms_{g}": 1e3 * sum(r["t_grid"] for r in rs) / max(calls, 1),
                  f"t_all_ms_{g}": 1e3 * sum(r["t_all"] for r in rs) / max(sum(r["header_ok"] for r in rs), 1)}
        d["esn0_db"] = [r["esn0_db"] for r in sorted(gr["full"], key=lambda r: r["esn0_db"])]
        d["only_rec"] = int(sum(r.get("only_rec", 0) for r in gr.get("rec", [])))
        d["only_full"] = int(sum(r.get("only_full", 0) for r in gr.get("rec", [])))
        tf, tr = d.get("thr_full"), d.get("thr_rec")
        d["loss_db"] = (tr - tf) if tf is not None and tr is not None else None
        res.append(d)
    return res


def acceptance(cells, limit_db=0.1):
    """Acceptance of item 1 per part: max loss, cells without a 10 % point, edge estimates (d)."""
    out = {}
    for part in sorted({c["part"] for c in cells}):
        cs = [c for c in cells if c["part"] == part]
        loss = [c["loss_db"] for c in cs if c["loss_db"] is not None]
        miss = [(c["channel"], c["mode"], c["bytes"], c["sfo_ppm"]) for c in cs if c["loss_db"] is None]
        worst = sorted((c for c in cs if c["loss_db"] is not None), key=lambda c: -c["loss_db"])[:8]
        over = [c for c in cs if c["loss_db"] is not None and c["loss_db"] > limit_db]
        out[part] = {"cells": len(cs), "with_thresholds": len(loss), "loss_max_db": max(loss) if loss else None,
                     "loss_mean_db": float(np.mean(loss)) if loss else None, "cells_over_limit": len(over),
                     "over_limit": [{k: c[k] for k in ("channel", "mode", "bytes", "sfo_ppm", "loss_db", "thr_full", "thr_rec")} for c in over],
                     "worst": [{k: c[k] for k in ("channel", "mode", "bytes", "sfo_ppm", "loss_db", "only_rec", "only_full")} for c in worst],
                     "no_threshold": miss, "only_rec": sum(c["only_rec"] for c in cs), "only_full": sum(c["only_full"] for c in cs),
                     "edge_rec": sum(c.get("edge_rec", 0) for c in cs), "edge_full": sum(c.get("edge_full", 0) for c in cs),
                     "edge_rec_at_pm50": sum(c.get("edge_rec", 0) for c in cs if abs(c["sfo_ppm"]) == 50.0),
                     "pass": bool(loss) and max(loss) <= limit_db}
    return out


def est_table(cells):
    """(d) estimate error per offset (AWGN part): mean / rms / max of both grids over all cells."""
    by = {}
    for c in cells:
        if c["part"] != "awgn":
            continue
        by.setdefault(c["sfo_ppm"], []).append(c)
    rows = []
    for s, cs in sorted(by.items()):
        r = {"sfo_ppm": s}
        for g in GRIDS:
            r[f"err_mean_{g}"] = float(np.mean([c[f"err_mean_{g}"] for c in cs]))
            r[f"err_rms_{g}"] = float(np.sqrt(np.mean([c[f"err_rms_{g}"] ** 2 for c in cs])))
            r[f"err_max_{g}"] = max(c[f"err_max_{g}"] for c in cs)
            r[f"edge_{g}"] = sum(c[f"edge_{g}"] for c in cs)
        rows.append(r)
    return rows


def cpu_table(cells):
    by = {}
    for c in cells:
        if c["part"] == "awgn":
            by.setdefault((c["mode"], c["bytes"], c["n_symbols"]), []).append(c)
    return [{"mode": m, "bytes": nb, "n_symbols": n, **{f"{k}_{g}": float(np.mean([c[f"{k}_{g}"] for c in cs])) for g in GRIDS
                                                         for k in ("evals", "t_grid_ms", "t_all_ms")}}
            for (m, nb, n), cs in sorted(by.items(), key=lambda kv: kv[0][2])]


def identical_cells():
    return [{"mode": m, "bytes": nb, "n_symbols": geometry(m, nb)[0], "n_pilots": geometry(m, nb)[1],
             "why": "fewer than 30 pilots: no search" if geometry(m, nb)[1] < rx_v1.SFO_MIN_PILOTS else "N >= 20000: full grid"}
            for m in olla.DESIGN_DB for nb in SIZES if not differs(m, nb)]


def fmt(v, f="{:+.2f}"):
    return "-" if v is None else f.format(v)


def write_md(cells, acc, est, cpu, out, frames):
    L = ["# Clock grid \"rec\" against \"full\" (task 0054 item 1)", "",
         f"Shipped receiver (`rx_v1.receive`), both grids on the same samples, {frames} frames per point, 28.3 ksym/s. Loss = Es/N0 at 10 % payload PER "
         "of rec minus full (positive: rec worse). Acceptance: loss at most 0.1 dB in (a) and (b), no estimate stuck at the search edge at +-50 ppm.", ""]
    for part, a in acc.items():
        L += [f"## {part}: {'PASS' if a['pass'] else 'FAIL'}", "",
              f"cells {a['cells']}, with both 10 % points {a['with_thresholds']}; loss max {fmt(a['loss_max_db'], '{:+.3f}')} dB, mean "
              f"{fmt(a['loss_mean_db'], '{:+.3f}')} dB, over 0.1 dB: {a['cells_over_limit']}; bursts decoded by one grid only: rec {a['only_rec']}, "
              f"full {a['only_full']}; estimates on the search edge: rec {a['edge_rec']} (at +-50 ppm: {a['edge_rec_at_pm50']}), full {a['edge_full']}.", ""]
        if a["no_threshold"]:
            L += [f"Cells without a 10 % point in the Es/N0 range (not counted): {len(a['no_threshold'])}: " +
                  ", ".join(f"{c[0]} {c[1]} {c[2]} B {c[3]:+.0f} ppm" for c in a["no_threshold"][:30]) + ("..." if len(a["no_threshold"]) > 30 else ""), ""]
        L += ["Worst cells:", "", "| channel | mode | bytes | ppm | loss dB | only rec | only full |", "|---|---|---|---|---|---|---|"]
        L += [f"| {w['channel']} | {w['mode']} | {w['bytes']} | {w['sfo_ppm']:+.0f} | {w['loss_db']:+.3f} | {w['only_rec']} | {w['only_full']} |" for w in a["worst"]]
        L.append("")
    for part in acc:
        L += [f"## Loss per cell, {part} (dB, rec - full)", ""]
        cs = [c for c in cells if c["part"] == part]
        chans = sorted({c["channel"] for c in cs})
        sfos = sorted({c["sfo_ppm"] for c in cs})
        for ch in chans:
            if len(chans) > 1:
                L += [f"### {ch}", ""]
            L += ["| mode | bytes | " + " | ".join(f"{s:+.0f}" for s in sfos) + " |", "|---|---|" + "---|" * len(sfos)]
            for (m, nb) in sorted({(c["mode"], c["bytes"]) for c in cs if c["channel"] == ch}, key=lambda t: (list(olla.DESIGN_DB).index(t[0]), t[1])):
                cc = {c["sfo_ppm"]: c for c in cs if c["channel"] == ch and c["mode"] == m and c["bytes"] == nb}
                L.append(f"| {m} | {nb} | " + " | ".join(fmt(cc[s]["loss_db"]) if s in cc else "" for s in sfos) + " |")
            L.append("")
    if est:
        L += ["## (d) Estimate error per true offset (AWGN, all cells; ppm)", "", "| ppm | mean full | rms full | max full | edge full | mean rec | rms rec | max rec | edge rec |",
              "|---|---|---|---|---|---|---|---|---|"]
        L += [f"| {r['sfo_ppm']:+.0f} | {r['err_mean_full']:+.2f} | {r['err_rms_full']:.2f} | {r['err_max_full']:.1f} | {r['edge_full']} | {r['err_mean_rec']:+.2f} | "
              f"{r['err_rms_rec']:.2f} | {r['err_max_rec']:.1f} | {r['edge_rec']} |" for r in est]
        L.append("")
    if cpu:
        L += ["## CPU per burst (AWGN cells, mean over offsets and Es/N0; ms of process time on the machine that ran it)", "",
              "| mode | bytes | symbols | evals full | evals rec | grid ms full | grid ms rec | receive ms full | receive ms rec |", "|---|---|---|---|---|---|---|---|---|"]
        L += [f"| {r['mode']} | {r['bytes']} | {r['n_symbols']} | {r['evals_full']:.1f} | {r['evals_rec']:.1f} | {r['t_grid_ms_full']:.1f} | {r['t_grid_ms_rec']:.1f} | "
              f"{r['t_all_ms_full']:.1f} | {r['t_all_ms_rec']:.1f} |" for r in cpu]
        L.append("")
    L += ["## Identical by construction (not simulated)", "", "| mode | bytes | symbols | pilots | why |", "|---|---|---|---|---|"]
    L += [f"| {c['mode']} | {c['bytes']} | {c['n_symbols']} | {c['n_pilots']} | {c['why']} |" for c in identical_cells()]
    (out / "table.md").write_text("\n".join(L) + "\n")


def tables(out, frames):
    rows = []
    for part in ("awgn", "fading"):
        p = out / f"points_{part}.csv"
        if p.exists():
            rows += read_points(p)
    cells = evaluate(rows)
    acc = acceptance(cells)
    est, cpu = est_table(cells), cpu_table(cells)
    (out / "results.json").write_text(json.dumps({"frames": frames, "acceptance": acc, "cells": cells, "est_error": est, "cpu": cpu,
                                                  "identical_by_construction": identical_cells()}, indent=1, default=float))
    if est:
        with open(out / "est_error.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, list(est[0]))
            w.writeheader()
            w.writerows(est)
    write_md(cells, acc, est, cpu, out, frames)
    return acc


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--part", choices=["awgn", "fading", "tables"], required=True)
    p.add_argument("--frames", type=int, default=300)
    p.add_argument("--out", type=Path, default=OUT)
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--sfos", default=None, help="comma list of clock offsets (ppm) to simulate (default: all of the part)")
    add_jobs_argument(p)
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    if a.part != "tables":
        tasks = tasks_for(a.part, a.frames, a.smoke, None if a.sfos is None else {float(v) for v in a.sfos.split(',')})
        print(f"{a.part}: {len(tasks)} chunks", flush=True)
        t0 = time.time()
        with WorkerPool(a.jobs) as pool:
            res = []
            for i, (_, r) in enumerate(pool.imap_unordered(run_chunk, tasks)):
                res.append(r)
                if i % max(1, len(tasks) // 50) == 0:
                    print(f"  {i + 1}/{len(tasks)} chunks, {time.time() - t0:.0f} s", flush=True)
        write_points(aggregate(res), a.out / f"points_{a.part}.csv")
    acc = tables(a.out, a.frames)
    print(json.dumps({k: {kk: v[kk] for kk in ("cells", "with_thresholds", "loss_max_db", "cells_over_limit", "edge_rec_at_pm50", "pass")}
                      for k, v in acc.items()}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

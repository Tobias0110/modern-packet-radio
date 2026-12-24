# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0053 item 8: B study of the sample-clock grid (rx_v1.sample_clock) of the frame v1 receiver.

    python3 -m analysis.clock_grid_0053 [--frames 150] [--sizes 256,512,...] [--out analysis/results/clock_grid_0053] [--jobs N] [--smoke]

Grid variants (all through the full receiver, burst search v2, AWGN, CFO 0, one shared noisy recording per burst, every variant decodes the
same samples; a burst that is decoded by all variants uses the same seed and noise):
  full      today's default: 13 points, +-90 ppm step 15, parabolic refinement at the minimum, no search below 30 pilots.
  proposal  rx_v1.SFO_GRID = "proposal" (task 0039 item 4): no search below 1000 symbols (training + payload), else 5 points, +-60 step 30.
  refine7   no search below 1000 symbols, else the 5 points of `proposal` plus a 2-point refinement at (best -15, best +15), then the parabola
            on those three points (step 15); a minimum on the edge of the 5 points is refined too (up to +-75).
  oracle    the true offset (not a receiver; the bound of what any grid can reach).
  bylen     (derived, not decoded) `proposal` below 4000 symbols, `full` from 4000 symbols, none below 1000: bit-identical to the variant it
            takes the burst from, so its result is assembled from `full` and `proposal` by the burst size.
  rec       (derived) the recommendation of task 0053: `refine7` below 20000 symbols, `full` from 20000 symbols.
Per burst length the loss is the Es/N0 at 10 % payload PER of a variant minus that of `oracle` (and of `full`). CPU = process time inside the
grid function per burst (training + tracker evaluations; "evals" = cost evaluations, each one equalizer training on the training symbols and
all pilots) on the machine that ran it; the whole-receive time is given for scale. Mode `diag`: leave-one-out cost curve over +-100 ppm
(step 5) of single bursts, for the explanation of the +50 / +18 ppm difference.

Outputs in --out: results.json (all numbers), points.csv (per cell and variant), table.csv / table.md (loss and CPU per burst length),
est_error.csv (estimate error per true offset), diag.json, clock_grid.png. Re-run with --from-points to rebuild tables and plot from points.csv.
"""
import argparse
import csv
import json
import time
import zlib
from pathlib import Path

import numpy as np

from modem.parallel import WorkerPool, add_jobs_argument
from sounder import frame_v1 as F

from . import rx_v1, synth_v1
from . import rx_v1_eq as EQ
from .v1_sweep_sim import crossing
from modem import precision as PR

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "analysis" / "results" / "clock_grid_0053"
MODES = {  # name: mode, payload rate, Es/N0 (dB) of the 10 % point for 256 B at 0 ppm (task 0047 table)
    "qpsk12_28k": ("QPSK 1/2", 28300, 3.3),
    "qam16_34_28k": ("16-QAM 3/4", 28300, 12.3),
    "qam64_56_28k": ("64-QAM 5/6", 28300, 19.0),
}
SIZES = (256, 512, 1024, 2048, 4096, 7936)
SFO_MAIN = (0.0, 18.0, 50.0, -50.0)
SFO_SWEEP = (5.0, 10.0, 25.0, 30.0, 35.0, 40.0, 45.0)    # extra offsets for the explanation of +50 against +18 (sizes SWEEP_SIZES)
SWEEP_SIZES = (1024, 4096, 7936)
N_SNR, SNR_STEP = 9, 0.5
VARIANTS = ("full", "proposal", "refine7", "oracle")
CHUNK_AIR_S = 3.0
SKIP_SYMBOLS = 1000
BYLEN_FULL_FROM = 4000
REC_FULL_FROM = 20000   # `rec` (derived): refine7 below this many symbols, the full grid from it

_STATE = {"variant": "full", "true": 0.0, "log": [], "curves": None}


def snr_grid(name, nbytes):
    return _snr_start(name, nbytes) + SNR_STEP * np.arange(N_SNR)


def _snr_start(name, nbytes):
    return MODES[name][2] + 0.3 * np.log2(nbytes / 256) - 0.7


def _parab(a, b, d, centre, step):
    return float(centre + 0.5 * (a - d) / (a - 2 * b + d) * step) if a - 2 * b + d > 0 else float(centre)


def grid_search(variant, cost, n_sym):
    """The grid functions as specified: returns (eps ppm, evaluations). cost(eps) is the leave-one-out error."""
    if variant == "full":
        g = np.arange(-90, 91, 15, dtype=float)
        c = np.array([cost(e) for e in g])
        i = int(np.argmin(c))
        return (_parab(c[i - 1], c[i], c[i + 1], g[i], 15.0) if 0 < i < len(g) - 1 else float(g[i])), len(g)
    if n_sym < SKIP_SYMBOLS and variant != "refine7ns":
        return 0.0, 0
    g = np.arange(-60, 61, 30, dtype=float)
    c = np.array([cost(e) for e in g])
    i = int(np.argmin(c))
    if variant == "proposal":
        return (_parab(c[i - 1], c[i], c[i + 1], g[i], 30.0) if 0 < i < len(g) - 1 else float(g[i])), len(g)
    if variant in ("refine7", "refine7ns"):
        m = float(g[i])
        t = [cost(m - 15), c[i], cost(m + 15)]
        j = int(np.argmin(t))
        if t[0] - 2 * t[1] + t[2] > 0:          # parabola on the three points, the vertex limited to the refined interval
            return float(np.clip(_parab(t[0], t[1], t[2], m, 15.0), m - 15.0, m + 15.0)), len(g) + 2
        return m + 15.0 * (j - 1), len(g) + 2
    raise ValueError(variant)


def patched_sample_clock(mf, p0, sp, pil, ref, half, n_sym=None):
    """rx_v1.sample_clock with the variant of _STATE (same cost function), logging estimate, evaluations and CPU time."""
    if len(pil) < rx_v1.SFO_MIN_PILOTS:
        return 0.0
    t0 = time.process_time()
    n0 = F.TRAIN_LEN
    rows = np.r_[np.arange(n0), n0 + pil]
    zz = np.zeros(n0 + int(pil[-1]) + 1, complex)
    one = np.ones(n0) if rx_v1.OFFSET_LS else None

    def cost(eps):
        R = EQ.regressors(mf, PR.positions(p0, sp * (1 + eps * 1e-6), rows), sp // 2, rx_v1.NT_PAY)
        w, _, _ = EQ.train_select(R[:n0], F.TRAINING, (1, 3), const=one)
        zz[pil] = EQ.apply(R[n0:], w)[0]
        g = EQ.track(zz, pil, ref, half)[pil]
        return EQ.press(np.r_[R[:n0], R[n0:] / g[:, None]], np.r_[F.TRAINING, ref], 3, None if one is None else np.ones(n0 + len(pil)))

    v = _STATE["variant"]
    if _STATE["curves"] is not None:   # diag: cost curve on a fine grid, the oracle estimate
        gg = np.arange(-100, 101, 5.0)
        _STATE["curves"].append((gg.tolist(), [float(cost(e)) for e in gg]))
        return float(_STATE["true"])
    if v == "oracle":
        return float(_STATE["true"])
    eps, ev = grid_search(v, cost, _STATE["n_sym"](len(pil)))
    _STATE["log"].append((eps, ev, time.process_time() - t0))
    return eps


def install(variant, true_ppm):
    _STATE.update(variant=variant, true=true_ppm, log=[], curves=None)
    rx_v1.sample_clock = patched_sample_clock


def run_chunk(task):
    name, nbytes, sfo, esn0, n, seed0, variants = task
    mode, rate, _ = MODES[name]
    bursts, nsym = [], None
    for i in range(n):
        seq = (seed0 + i) & 0xFFFF
        bursts.append(F.build_burst(F.Header(source="OE3TEC", seq=seq), F.test_payload(seq, nbytes), mode, rate))
    md = rx_v1.fec.mode(mode)
    lay = F.payload_layout(F.payload_length(nbytes), md)
    n_sym = F.TRAIN_LEN + len(F.pilot_mask(lay["n_data"]))
    npil = int(np.sum(F.pilot_mask(lay["n_data"])))
    _STATE["n_sym"] = lambda npilots, n_sym=n_sym: n_sym
    y, _ = synth_v1.recording(bursts, esn0, sfo_ppm=sfo, seed=seed0)
    sent = {(seed0 + i) & 0xFFFF for i in range(n)}
    out = {}
    for v in variants:
        install(v, sfo)
        t0 = time.process_time()
        ok = [b for b in rx_v1.receive(y) if b["hdr_ok"] and b["header"].seq in sent]
        t_all = time.process_time() - t0
        lg = _STATE["log"]
        err = [e - sfo for e, _, _ in lg]
        out[v] = {"sent": n, "header_ok": len(ok), "payload_ok": sum(bool(b["pay_ok"]) and bool(b.get("is_test")) for b in ok),
                  "calls": len(lg), "evals": sum(e for _, e, _ in lg), "t_grid": sum(t for _, _, t in lg), "t_all": t_all,
                  "err_sum": float(np.sum(err)), "err_sq": float(np.sum(np.square(err))),
                  "err_abs_max": float(np.max(np.abs(err))) if err else 0.0, "n_symbols": n_sym, "n_pilots": npil}
    return (name, nbytes, sfo, esn0), out


def run_diag(task):
    name, nbytes, sfo, esn0, seed = task
    mode, rate, _ = MODES[name]
    b = F.build_burst(F.Header(source="OE3TEC", seq=seed & 0xFFFF), F.test_payload(seed & 0xFFFF, nbytes), mode, rate)
    y, _ = synth_v1.recording([b], esn0, sfo_ppm=sfo, seed=seed)
    install("oracle", sfo)
    _STATE["curves"] = []
    _STATE["n_sym"] = lambda p: 0
    rx_v1.receive(y)
    cv = _STATE["curves"]
    return {"config": name, "bytes": nbytes, "sfo_ppm": sfo, "esn0_db": esn0, "grid": cv[0][0] if cv else None, "cost": cv[0][1] if cv else None}


def burst_s(name, nbytes):
    mode, rate, _ = MODES[name]
    x, _ = F.build_burst(F.Header(source="OE3TEC"), F.test_payload(0, nbytes), mode, rate)
    return len(x) / F.FS


def tasks_for(frames, sizes, modes, sfos_main, sfos_sweep, variants):
    out = []
    for name in modes:
        for nb in sizes:
            sf = list(sfos_main) + (list(sfos_sweep) if nb in SWEEP_SIZES and name == "qam16_34_28k" else [])
            m = max(1, min(20, int(CHUNK_AIR_S / burst_s(name, nb))))
            for sfo in sf:
                for esn0 in snr_grid(name, nb):
                    for i in range(0, frames, m):
                        out.append((name, nb, sfo, float(esn0), min(m, frames - i), (zlib.crc32(repr((name, nb, sfo, float(esn0))).encode()) + 7919 * i) & 0xFFFF,
                                    tuple(variants)))
    return out


def aggregate(res):
    acc = {}
    for key, out in res:
        for v, d in out.items():
            a = acc.setdefault(key + (v,), {})
            for k, x in d.items():
                if k in ("n_symbols", "n_pilots"):
                    a[k] = x
                elif k == "err_abs_max":
                    a[k] = max(a.get(k, 0.0), x)
                else:
                    a[k] = a.get(k, 0) + x
    return acc


def write_points(acc, path):
    rows = []
    for (name, nb, sfo, esn0, v), a in sorted(acc.items()):
        rows.append({"config": name, "bytes": nb, "sfo_ppm": sfo, "esn0_db": esn0, "variant": v, **a})
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return rows


def read_points(path):
    rows = []
    with open(path) as fh:
        for r in csv.DictReader(fh):
            rows.append({k: (v if k in ("config", "variant") else float(v)) for k, v in r.items()})
    return rows


def thresholds(rows):
    """{(config, bytes, sfo, variant): Es/N0 at 10 % PER} with `bylen` derived from full / proposal."""
    cell = {}
    for r in rows:
        cell.setdefault((r["config"], int(r["bytes"]), r["sfo_ppm"], r["variant"]), []).append(r)
    thr, per = {}, {}
    for k, rs in cell.items():
        rs.sort(key=lambda r: r["esn0_db"])
        x = [r["esn0_db"] for r in rs]
        p = [1 - r["payload_ok"] / r["sent"] for r in rs]
        thr[k], per[k] = crossing(x, p, 0.1), (x, p)
    for k in list(cell):
        if k[3] == "full":
            n_sym = int(cell[k][0]["n_symbols"])
            src = "full" if n_sym >= BYLEN_FULL_FROM else "proposal"
            kk = k[:3] + (src,)
            if kk in thr:
                thr[k[:3] + ("bylen",)], per[k[:3] + ("bylen",)] = thr[kk], per[kk]
            kr = k[:3] + ("full" if n_sym >= REC_FULL_FROM else "refine7",)   # recommendation: refine7, the full grid for long bursts
            if kr in thr:
                thr[k[:3] + ("rec",)], per[k[:3] + ("rec",)] = thr[kr], per[kr]
    return thr, per, cell


def make_tables(rows, out):
    thr, per, cell = thresholds(rows)
    variants = sorted({k[3] for k in thr}, key=lambda v: ("full", "bylen", "proposal", "refine7", "refine7ns", "rec", "oracle").index(v))
    keys = sorted({(k[0], k[1], k[2]) for k in thr})
    tab = []
    for name, nb, sfo in keys:
        d = {v: thr.get((name, nb, sfo, v)) for v in variants}
        c = cell[(name, nb, sfo, "full")][0] if (name, nb, sfo, "full") in cell else None
        r = {"config": name, "bytes": nb, "sfo_ppm": sfo, "n_symbols": int(c["n_symbols"]) if c else None,
             "drift_symbols": (c["n_symbols"] * abs(sfo) * 1e-6) if c else None, "air_s": burst_s(name, nb),
             "user_kbps": 8 * nb / burst_s(name, nb) / 1e3}
        for v in variants:
            r["thr_" + v] = d[v]
            r["loss_" + v] = None if d[v] is None or d.get("oracle") is None else d[v] - d["oracle"]
        # cost per burst
        for v in ("full", "proposal", "refine7"):
            sel = [x for x in cell.get((name, nb, sfo, v), [])]
            sent = sum(x["sent"] for x in sel)
            r["evals_" + v] = sum(x["evals"] for x in sel) / sent if sent else None
            r["t_grid_ms_" + v] = 1e3 * sum(x["t_grid"] for x in sel) / sent if sent else None
            r["t_all_ms_" + v] = 1e3 * sum(x["t_all"] for x in sel) / sent if sent else None
        tab.append(r)
    with open(out / "table.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(tab[0]))
        w.writeheader()
        w.writerows(tab)
    # estimate error per variant and true offset (pooled over SNR points above the 10 % point only is not needed: all points)
    est = []
    for (name, nb, sfo, v), rs in sorted(cell.items()):
        if v == "oracle":
            continue
        n = sum(x["calls"] for x in rs)
        if not n:
            continue
        s1, s2 = sum(x["err_sum"] for x in rs), sum(x["err_sq"] for x in rs)
        est.append({"config": name, "bytes": nb, "sfo_ppm": sfo, "variant": v, "calls": int(n), "bias_ppm": s1 / n,
                    "rms_ppm": float(np.sqrt(s2 / n)), "std_ppm": float(np.sqrt(max(s2 / n - (s1 / n) ** 2, 0))), "max_abs_ppm": max(x["err_abs_max"] for x in rs)})
    if est:
        with open(out / "est_error.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, list(est[0]))
            w.writeheader()
            w.writerows(est)
    return tab, est, variants


def length_summary(tab, variants, sfos=(0.0, 18.0, 50.0, -50.0)):  # tab: cells table
    """Per burst size and mode: loss against oracle (mean over the given offsets; worst offset) and CPU, plus pooled over modes."""
    out = []
    for nb in SIZES:
        for name in list(MODES) + ["all"]:
            sel = [r for r in tab if r["bytes"] == nb and r["sfo_ppm"] in sfos and (name == "all" or r["config"] == name)]
            if not sel:
                continue
            row = {"bytes": nb, "config": name, "n_symbols": int(np.mean([r["n_symbols"] for r in sel]))}
            for v in variants:
                if v == "oracle":
                    continue
                ls = [r["loss_" + v] for r in sel if r["loss_" + v] is not None]
                l50 = [r["loss_" + v] for r in sel if r["loss_" + v] is not None and abs(r["sfo_ppm"]) == 50]
                l18 = [r["loss_" + v] for r in sel if r["loss_" + v] is not None and r["sfo_ppm"] == 18]
                row["loss_mean_" + v] = float(np.mean(ls)) if ls else None
                row["loss_max_" + v] = float(np.max(ls)) if ls else None
                row["loss_pm50_" + v] = float(np.mean(l50)) if l50 else None
                row["loss_18_" + v] = float(np.mean(l18)) if l18 else None
            for v in ("full", "proposal", "refine7"):
                row["evals_" + v] = float(np.mean([r["evals_" + v] for r in sel if r["evals_" + v] is not None]))
                row["t_grid_ms_" + v] = float(np.mean([r["t_grid_ms_" + v] for r in sel if r["t_grid_ms_" + v] is not None]))
                row["t_all_ms_" + v] = float(np.mean([r["t_all_ms_" + v] for r in sel if r["t_all_ms_" + v] is not None]))
            out.append(row)
    return out


def write_md(tab, est, variants, ls, out, frames):
    f = lambda v, s="{:+.2f}": "-" if v is None else s.format(v)   # noqa: E731
    vs = [v for v in variants if v != "oracle"]
    md = ["# Task 0053 item 8: clock grid study", "",
          f"{frames} bursts per cell and variant, AWGN, CFO 0, Kaiser TX pulse, search v2, sample-clock offsets 0, +18, +50, -50 ppm (loss table). "
          "Loss = Es/N0 at 10 % payload PER of the variant minus that of `oracle` (true offset known); positive = worse. "
          "`bylen` = none below 1000 symbols, 5 points below 4000, full grid from 4000 (derived).", "",
          "## Loss and CPU per burst length (pooled over the three modes)", "",
          "| user bytes | symbols | " + " | ".join(f"loss {v} mean / max dB" for v in vs) + " | " + " | ".join(f"evals {v}" for v in ("full", "proposal", "refine7")) +
          " | grid ms/burst full / proposal / refine7 |", "|" + "---|" * (3 + len(vs) + 3)]
    for r in [r for r in ls if r["config"] == "all"]:
        md.append(f"| {r['bytes']} | {r['n_symbols']} | " + " | ".join(f"{f(r['loss_mean_' + v])} / {f(r['loss_max_' + v])}" for v in vs) + " | " +
                  " | ".join(f"{r['evals_' + v]:.1f}" for v in ("full", "proposal", "refine7")) + " | " +
                  " / ".join(f"{r['t_grid_ms_' + v]:.0f}" for v in ("full", "proposal", "refine7")) + " |")
    md += ["", "## Loss at +-50 ppm and at +18 ppm (mean over modes; dB against oracle)", "",
           "| user bytes | " + " | ".join(f"{v} +-50" for v in vs) + " | " + " | ".join(f"{v} +18" for v in vs) + " |", "|" + "---|" * (1 + 2 * len(vs))]
    for r in [r for r in ls if r["config"] == "all"]:
        md.append(f"| {r['bytes']} | " + " | ".join(f(r["loss_pm50_" + v]) for v in vs) + " | " + " | ".join(f(r["loss_18_" + v]) for v in vs) + " |")
    md += ["", "## Per mode", "", "| mode | bytes | " + " | ".join(f"{v} mean / max" for v in vs) + " |", "|" + "---|" * (2 + len(vs))]
    for r in [r for r in ls if r["config"] != "all"]:
        md.append(f"| {r['config']} | {r['bytes']} | " + " | ".join(f"{f(r['loss_mean_' + v])} / {f(r['loss_max_' + v])}" for v in vs) + " |")
    md += ["", "## Per cell (loss against oracle, dB; threshold of the oracle, dB)", "",
           "| mode | bytes | symbols | sfo ppm | drift sym | thr oracle | " + " | ".join(f"loss {v}" for v in vs) + " |", "|" + "---|" * (6 + len(vs))]
    for r in tab:
        md.append(f"| {r['config']} | {r['bytes']} | {r['n_symbols']} | {r['sfo_ppm']:+g} | {f(r['drift_symbols'], '{:.2f}')} | {f(r.get('thr_oracle'), '{:.2f}')} | " +
                  " | ".join(f(r["loss_" + v]) for v in vs) + " |")
    if est:
        md += ["", "## Estimate error (estimated minus true ppm; all SNR points, all modes of a size pooled by rows below)", "",
               "| mode | bytes | sfo | variant | calls | bias | std | rms | max abs |", "|---|---|---|---|---|---|---|---|---|"]
        for e in est:
            md.append(f"| {e['config']} | {e['bytes']} | {e['sfo_ppm']:+g} | {e['variant']} | {e['calls']} | {e['bias_ppm']:+.1f} | {e['std_ppm']:.1f} | {e['rms_ppm']:.1f} | {e['max_abs_ppm']:.0f} |")
    (out / "table.md").write_text("\n".join(md) + "\n")


def plot(tab, est, ls, diag, variants, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(2, 2, figsize=(13, 9))
    vs = [v for v in ("full", "bylen", "proposal", "refine7", "rec") if v in variants]
    a = ax[0, 0]
    allr = [r for r in ls if r["config"] == "all"]
    for v in vs:
        a.plot([r["bytes"] for r in allr], [r["loss_pm50_" + v] or 0 for r in allr], "o-", label=v)
    a.set_xscale("log", base=2)
    a.set_xlabel("user bytes")
    a.set_ylabel("loss at +-50 ppm vs oracle (dB)")
    a.set_title("Loss per burst length, +-50 ppm (mean of 3 modes)")
    a.legend()
    a.grid(alpha=.3)
    a = ax[0, 1]
    for v in vs:
        a.plot([r["bytes"] for r in allr], [r["loss_18_" + v] or 0 for r in allr], "o-", label=v)
    a.set_xscale("log", base=2)
    a.set_xlabel("user bytes")
    a.set_ylabel("loss at +18 ppm vs oracle (dB)")
    a.set_title("Loss per burst length, +18 ppm")
    a.legend()
    a.grid(alpha=.3)
    a = ax[1, 0]
    for nb in (1024, 4096, 7936):
        for v in ("proposal", "refine7", "full"):
            s = sorted([r for r in tab if r["config"] == "qam16_34_28k" and r["bytes"] == nb and r["sfo_ppm"] >= 0 and r.get("loss_" + v) is not None], key=lambda r: r["sfo_ppm"])
            if s:
                a.plot([r["sfo_ppm"] for r in s], [r["loss_" + v] for r in s], "o-" if v == "proposal" else ("s--" if v == "refine7" else "^:"), label=f"{v} {nb} B")
    a.set_xlabel("true offset (ppm)")
    a.set_ylabel("loss vs oracle (dB), 16-QAM 3/4")
    a.set_title("Loss against true offset")
    a.legend(fontsize=7, ncol=3)
    a.grid(alpha=.3)
    a = ax[1, 1]
    if diag:
        for d in diag:
            if d["grid"] and d["bytes"] == 4096:
                c = np.array(d["cost"])
                a.plot(d["grid"], c / c.min(), label=f"{d['sfo_ppm']:+g} ppm")
        for g in (-60, -30, 0, 30, 60):
            a.axvline(g, color="grey", lw=.5, ls=":")
        a.set_yscale("log")
        a.set_xlabel("trial offset (ppm); dotted: the 5-point grid")
        a.set_ylabel("leave-one-out cost / minimum")
        a.set_title("Cost curve, 4096 B 16-QAM 3/4, high SNR")
        a.legend(fontsize=7)
        a.grid(alpha=.3)
    fig.tight_layout()
    fig.savefig(out / "clock_grid.png", dpi=110)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--frames", type=int, default=150, help="bursts per cell and variant")
    p.add_argument("--sizes", default=",".join(map(str, SIZES)))
    p.add_argument("--modes", default=",".join(MODES))
    p.add_argument("--variants", default=",".join(VARIANTS), help="refine7ns = refine7 without the 1000-symbol skip (extra study of short bursts)")
    p.add_argument("--no-sweep", action="store_true", help="skip the extra offsets (5..45 ppm)")
    p.add_argument("--smoke", action="store_true", help="tiny run: 2 frames, sizes 256 and 1024, one mode, +-50 ppm")
    p.add_argument("--from-points", action="store_true", help="rebuild tables and plot from points.csv and diag.json in --out")
    p.add_argument("--out", type=Path, default=OUT)
    add_jobs_argument(p)
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    sizes = tuple(int(x) for x in a.sizes.split(","))
    modes = a.modes.split(",")
    sfo_main, sfo_sweep = SFO_MAIN, (() if a.no_sweep else SFO_SWEEP)
    frames = a.frames
    if a.smoke:
        frames, sizes, modes, sfo_main, sfo_sweep = 2, (256, 1024), ["qam16_34_28k"], (0.0, 50.0), ()
    diag = None
    if a.from_points:
        rows = read_points(a.out / "points.csv")
        diag = json.loads((a.out / "diag.json").read_text()) if (a.out / "diag.json").exists() else None
    else:
        t0 = time.time()
        tasks = tasks_for(frames, sizes, modes, sfo_main, sfo_sweep, a.variants.split(","))
        diag_tasks = [("qam16_34_28k", nb, s, e, 11 + i) for i, (nb, e) in enumerate([(4096, 25.0), (1024, 25.0)]) for s in (0.0, 18.0, 30.0, 50.0, -50.0)]
        if a.smoke:
            diag_tasks = diag_tasks[:2]
        with WorkerPool(a.jobs) as pool:
            res = list(pool.map(run_chunk, tasks))
            diag = list(pool.map(run_diag, diag_tasks))
        print(f"{len(tasks)} chunks, {time.time() - t0:.0f} s wall")
        (a.out / "diag.json").write_text(json.dumps(diag))
        rows = write_points(aggregate(res), a.out / "points.csv")
    tab, est, variants = make_tables(rows, a.out)
    ls = length_summary(tab, variants)
    write_md(tab, est, variants, ls, a.out, int(frames))
    (a.out / "results.json").write_text(json.dumps({"frames": frames, "variants": list(variants), "length_summary": ls, "cells": tab, "est_error": est}, indent=1))
    try:
        plot(tab, est, ls, diag, variants, a.out)
    except ImportError:
        pass
    print((a.out / "table.md").read_text()[:3000])


if __name__ == "__main__":
    main()

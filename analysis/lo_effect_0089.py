#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0089 B.1: what a constant complex offset (the residual TX LO line) costs the receiver.

Method. One burst = one trial through the C++ receiver (cpp/tools/modem_server, the library's RX chain, via sim/iqloop/server.py): the C++ TX build
(250 user bytes, 28.3 ksym/s, mode m of the 11-mode ladder) -> the chip model's TX side (sim.iqloop.chip.add_tx_lo: x + c, |c|^2 = mean|x|^2 10^(dBc/10),
phase theta; device rate 150 kS/s) -> sim.iqloop.chip.apply_link (ALPINE / STRESS draw of sim/cmp.py per burst, AWGN = one path; two station clocks:
carrier offset uniform +-2.5 kHz per station, sample clock +-25 ppm; the RX filter delay) -> AWGN (Es/N0 of the 28.3 ksym/s payload, sim.iqloop.chip.
noise_sigma2) -> ModemServer.rx_feed. Success = the burst's PAYLOAD_DECODED event with every codeword ok and the user bytes equal to the sent ones.
All random draws of trial b (channel, clocks, noise vector) come from SeedSequence([SEED, channel, mode, b]) and do not depend on the LO level, the phase or
the SNR: paired comparisons (common random numbers). The mean-power reference of the line is the mean over all samples of the burst (preamble, header,
payload) at the device rate.

Penalty. Per (channel, mode) the baseline PER curve (no line) over the Es/N0 grid is fitted by a logistic in dB (PER = 1 / (1 + exp((snr - t) / s)),
binomial ML); a condition's penalty is the shift delta of that curve (slope kept) that fits its counts (ML, 95 % profile-likelihood interval, drop 1.92
as analysis/threshold_check.py), and the Es/N0 for 10 % PER = t + s ln 9 (+ delta). Shifts above the grid are reported as '>' bounds. The curve a condition is compared with is the fit of the no-line cell of the same run (same bursts, same grid: paired); the
1000-burst baseline fit of the `thresholds` stage places the grid and gives the quoted Es/N0 at 10 % PER.

    python3 analysis/lo_effect_0089.py run --out analysis/results/lo_effect_0089 [--jobs N] [--smoke]
    python3 analysis/lo_effect_0089.py report --out analysis/results/lo_effect_0089        # table.json -> summary.md, penalties.json / .csv
    python3 analysis/lo_effect_0089.py offset-ls --out ...                                   # the Python receiver's OFFSET_LS (item 3)
"""
import argparse
import json
import math
import os
import sys
import time

import numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from modem import fec, parallel                         # noqa: E402
from sim import cmp as CMP                              # noqa: E402
from sim.iqloop import server as S                      # noqa: E402
from sim.iqloop.chip import ChipParams, StationClock, apply_link, noise_sigma2     # noqa: E402
from sounder import frame_v1 as F                       # noqa: E402

SEED = 0x0089
CHANNELS = ("AWGN", "ALPINE", "STRESS")
LEVELS = (None, -50.0, -45.0, -40.0, -35.0, -30.0, -25.0, -20.0, -15.0)
PHASES = (0.0, 45.0, 90.0)
USER_BYTES = 250
LEAD, TAIL = 8192, 60000                                # samples of noise before / after the burst (device rate)
# Es/N0 offsets (dB) around the no-line threshold of the cell (grid of the run), dense near the threshold, wide for large penalties
DELTAS = (-1.5, -0.5, 0.5, 1.5, 3.0, 5.0, 8.0, 12.0)
THRESH_CACHE = os.path.join(REPO, "analysis", "results", "lo_effect_0089", "thresholds.json")


def threshold_es(channel, mode):
    """The Es/N0 (dB) around which the grid of the cell is laid: the baseline 10 % PER point (thresholds.json, written by `thresholds`)."""
    with open(THRESH_CACHE) as f:
        return json.load(f)[channel][str(mode)]


_SRV = {}


def _server():
    if "s" not in _SRV:
        _SRV["s"] = S.ModemServer(None, 150000, 4096, 100.0)
    return _SRV["s"]


def trial(args):
    """One burst; args = (channel, mode, b, esn0_db, lo_dbc, phase_deg). Returns (ok, sinr_pay_db or None)."""
    channel, mode, b, esn0, lo, ph = args
    ss = np.random.SeedSequence([SEED, CHANNELS.index(channel), mode, b])
    r_link, r_noise = [np.random.default_rng(s) for s in ss.spawn(2)]
    p = ChipParams(tx_lo_dbc=lo, tx_lo_phase_deg=ph)
    paths = None
    if channel != "AWGN":
        d, a = CMP.draw_channel(r_link, CMP.PROFILES[channel])
        paths = list(zip(d, a))
    tx_clk, rx_clk = StationClock.draw(r_link, p), StationClock.draw(r_link, p)
    srv = _server()
    seq = b & 0xFFFF
    user = F.test_payload(seq, USER_BYTES)
    h = dict(type=F.TYPE_DATA, source="OE3TEC", dest=0x1234, seq=seq, sinr=255, src_ssid=0, mode=mode, rate=0)
    iq, _, _ = srv.tx_burst(h, user)
    first, y = apply_link(iq, paths, tx_clk, rx_clk, 0.0, p, r_link)
    n = LEAD + first + len(y) + TAIL
    unit = (r_noise.standard_normal(n) + 1j * r_noise.standard_normal(n)) * math.sqrt(0.5)
    x = unit * math.sqrt(noise_sigma2(esn0, p.device_rate))
    x[LEAD + first:LEAD + first + len(y)] += y
    ev = srv.rx_feed(x)
    good = [e for e in ev if e.status == "PAYLOAD_DECODED" and all(e.cw_ok) and e.user == user]
    return (bool(good), good[0].sinr_pay_db if good else None)


def cell(args):
    """A block of trials of one cell: args = (channel, mode, b0, nb, esn0, lo, ph); returns the cell key and the successes."""
    channel, mode, b0, nb, esn0, lo, ph = args
    res = [trial((channel, mode, b, esn0, lo, ph)) for b in range(b0, b0 + nb)]
    return dict(channel=channel, mode=mode, esn0=esn0, lo=lo, ph=ph, b0=b0, n=nb, ok=sum(r[0] for r in res),
                sinr=float(np.mean([r[1] for r in res if r[1] is not None])) if any(r[1] is not None for r in res) else None)


def blocks(channel, mode, snrs, lo, ph, nb, chunk=50):
    return [(channel, mode, b0, min(chunk, nb - b0), snr, lo, ph) for snr in snrs for b0 in range(0, nb, chunk)]


def per_table(res):
    """cell results -> {(channel, mode, lo, ph): {esn0: [ok, n]}}."""
    t = {}
    for r in res:
        k = (r["channel"], r["mode"], r["lo"], r["ph"])
        e = t.setdefault(k, {}).setdefault(r["esn0"], [0, 0])
        e[0] += r["ok"]
        e[1] += r["n"]
    return t


def _q(snr, t, s, f):
    return f + (1 - f) / (1 + np.exp(np.clip((snr - t) / s, -50, 50)))      # PER of the model


def _nll(par, snr, k, n):
    t, s, f = par
    if s <= 0.05 or not 0 <= f < 0.9:
        return 1e18
    q = np.clip(_q(snr, t, s, f), 1e-6, 1 - 1e-6)
    return -float(np.sum((n - k) * np.log(1 - q) + k * np.log(q)))        # k = failures here


def fit_curve(tab):
    """Baseline: logistic with a floor (t, s, f) from {snr: [ok, n]} (failures are the binomial event)."""
    from scipy.optimize import minimize
    snr = np.array(sorted(tab))
    n = np.array([tab[x][1] for x in snr], float)
    k = n - np.array([tab[x][0] for x in snr], float)
    best = None
    for t0 in (snr[0], snr[len(snr) // 2], snr[-1]):
        for f0 in (0.0, 0.05):
            r = minimize(_nll, [t0, 1.0, f0], args=(snr, k, n), method="Nelder-Mead", options=dict(xatol=1e-3, fatol=1e-6, maxiter=4000))
            if best is None or r.fun < best.fun:
                best = r
    t, s, f = best.x
    return float(t), float(s), float(max(f, 0.0))


def anchor(t, s, f, q=0.1):
    """Es/N0 at which the fitted PER is f + (1 - f) q (= 10 % for f = 0)."""
    return t - s * math.log((1 - q) / q)


SHIFTS = np.arange(-3.0, 40.0001, 0.05)


def fit_shift(tab, base):
    """Penalty of a condition: ML shift delta of the baseline curve (t, s, f) to the counts {snr: [ok, n]}; (delta, lo, hi) with the 95 % profile interval;
    lo / hi = None when the interval reaches the end of the search range."""
    t, s, f = base
    snr = np.array(sorted(tab))
    n = np.array([tab[x][1] for x in snr], float)
    k = n - np.array([tab[x][0] for x in snr], float)
    ll = np.array([-_nll((t + d, s, f), snr, k, n) if False else _ll_shift(snr, k, n, t + d, s, f) for d in SHIFTS])
    i = int(np.argmax(ll))
    inside = SHIFTS[ll >= ll[i] - 1.92]
    lo = float(inside.min()) if inside.min() > SHIFTS[0] else None
    hi = float(inside.max()) if inside.max() < SHIFTS[-1] else None
    return float(SHIFTS[i]), lo, hi


def _ll_shift(snr, k, n, t, s, f):
    q = np.clip(_q(snr, t, s, f), 1e-6, 1 - 1e-6)
    return float(np.sum((n - k) * np.log(1 - q) + k * np.log(q)))


def coarse_threshold(tab, floor_margin=0.1):
    snr = sorted(tab)
    per = [1 - tab[x][0] / tab[x][1] for x in snr]
    target = max(0.1, min(per) + floor_margin)
    for i, p in enumerate(per):
        if p <= target:
            if i == 0:
                return snr[0]
            x0, x1, p0, p1 = snr[i - 1], snr[i], per[i - 1], p
            return x0 + (x1 - x0) * (p0 - target) / max(p0 - p1, 1e-9)
    return snr[-1]


FINE = (-3.0, -2.0, -1.0, 0.0, 1.0, 2.0, 3.0, 4.5, 6.0, 9.0)


def do_thresholds(a):
    cells = [(ch, m) for ch in CHANNELS for m in range(len(fec.MODES))]
    nb_c = 60 if not a.smoke else 10
    work = [c for ch, m in cells for c in blocks(ch, m, [float(x) for x in range(0, 49, 3)], None, 0.0, nb_c, chunk=nb_c)]
    t0 = time.time()
    tab = per_table(parallel.pmap(cell, work, jobs=a.jobs))
    T0 = {k[:2]: coarse_threshold(v) for k, v in tab.items()}
    nb_f = 1000 if not a.smoke else 30
    work = [c for (ch, m) in cells for c in blocks(ch, m, [round(T0[(ch, m)] + d, 2) for d in FINE], None, 0.0, nb_f)]
    res = parallel.pmap(cell, work, jobs=a.jobs)
    tab = per_table(res)
    out, detail = {}, {}
    for (ch, m, lo, ph), v in tab.items():
        t, s, f = fit_curve(v)
        out.setdefault(ch, {})[str(m)] = round(anchor(t, s, f), 3)
        detail.setdefault(ch, {})[str(m)] = dict(t=t, s=s, f=f, T0=T0[(ch, m)], anchor=anchor(t, s, f), points={str(x): v[x] for x in sorted(v)})
    with open(os.path.join(a.out, "thresholds.json"), "w") as fh:
        json.dump(out, fh, indent=1)
    with open(os.path.join(a.out, "baseline_fit.json"), "w") as fh:
        json.dump(dict(bursts_fine=nb_f, bursts_coarse=nb_c, fit="PER = f + (1-f)/(1+exp((snr-t)/s)); anchor = snr at PER f+(1-f)*0.1", cells=detail), fh, indent=1)
    print(f"thresholds: {len(work)} blocks, {time.time() - t0:.0f} s")


def do_run(a):
    global THRESH_CACHE
    THRESH_CACHE = os.path.join(a.out, "thresholds.json")
    modes = range(len(fec.MODES)) if not a.smoke else (0, 10)
    chans = CHANNELS if not a.smoke else ("AWGN", "ALPINE")
    levels = LEVELS if not a.smoke else (-35.0, -20.0)
    phases = PHASES if not a.smoke else (45.0,)
    nb = a.bursts if not a.smoke else 20
    work = []
    for ch in chans:
        for m in modes:
            snrs = [round(threshold_es(ch, m) + d, 2) for d in DELTAS]
            for lo in levels:
                for ph in ((0.0,) if lo is None else phases):
                    work += blocks(ch, m, snrs, lo, ph, nb if lo is not None else nb)
    print(f"{len(work)} blocks ({sum(w[3] for w in work)} bursts)")
    t0 = time.time()
    res = parallel.pmap(cell, work, jobs=a.jobs)
    with open(os.path.join(a.out, "table_smoke.json" if a.smoke else "table.json"), "w") as fh:
        json.dump(dict(head=dict(seed=SEED, bursts=nb, deltas=DELTAS, user_bytes=USER_BYTES, wall_s=round(time.time() - t0, 1), date=time.strftime("%Y-%m-%d %H:%M"),
                                 cfo_max_hz=2500.0, sco_max_ppm=25.0), cells=res), fh, separators=(",", ":"))
    print(f"wrote table ({time.time() - t0:.0f} s)")


# ------------------------------------------------------------------ levels (item 1) and the report
FULL_SCALE_J2 = {"lowest gain (dac 0, mixer 0)": (-0.34, 0.445, "search_d0m0_430.json", 15), "dac 3 (mixer 0)": (8.66, 0.79, "search_d3.json", 16)}
PAPR_64QAM = 7.3                                         # dB, CLAUDE.md (PRBS, alpha 0.2)


def level_table():
    """Item 1 from the 0088 JSONs: the corrected LO line against the mean 64-QAM signal at the stream's peak limit."""
    rdir = os.path.join(REPO, "analysis", "results", "hat_txcal_0088")
    out = {}
    for name, (fs_dbm, head, f, k) in FULL_SCALE_J2.items():
        with open(os.path.join(rdir, f)) as fh:
            d = json.load(fh)
        x = np.array([r["lo_dbm"] for r in d["entry"]["readings"][-k:]])
        peak = fs_dbm + 20 * math.log10(head)
        mean = peak - PAPR_64QAM
        pw = 10 * math.log10(float(np.mean(10 ** (x / 10))))
        out[name] = dict(full_scale_dbm=fs_dbm, peak_limit_fs=head, peak_dbm=round(peak, 2), mean64_dbm=round(mean, 2), n_readings=len(x), median_dbm=round(float(np.median(x)), 2),
                         power_mean_dbm=round(pw, 2), best_dbm=round(float(x.min()), 2), worst_dbm=round(float(x.max()), 2), std_db=round(float(x.std(ddof=1)), 2),
                         median_dbc=round(float(np.median(x)) - mean, 1), power_mean_dbc=round(pw - mean, 1), best_dbc=round(float(x.min()) - mean, 1),
                         worst_dbc=round(float(x.max()) - mean, 1))
    for fn, tag in (("repeat.json", "power-cycle"), ("repeat_warm.json", "warm 48.7 degC")):
        with open(os.path.join(rdir, fn)) as fh:
            v = json.load(fh)["repeat"]["corrected_dbm"]
        m = out["lowest gain (dac 0, mixer 0)"]["mean64_dbm"]
        out.setdefault("repeat_lowest_gain", {})[tag] = dict(dbm=round(v, 2), dbc=round(v - m, 1))
    return out


def run_loop(a):
    """Item 2, kbit/s: the published table's rows through the two-modem loop with the line on both stations' TX (sim.iqloop chip hook)."""
    from tools import loop_table
    rows = (("AWGN", 15.0), ("AWGN", 30.0), ("ALPINE", 20.0), ("ALPINE", 30.0), ("STRESS", 25.0), ("STRESS", 35.0))
    levels = (None, -40.0, -35.0, -30.0, -25.0, -20.0, -15.0) if not a.smoke else (None, -20.0)
    sizes = (100000, 1000000) if not a.smoke else (10000,)
    seeds = range(1, 9) if not a.smoke else (1,)
    cs = []
    for scen, es in (rows if not a.smoke else rows[:1]):
        for size in sizes:
            for lo in levels:
                for seed in seeds:
                    chip = {} if lo is None else dict(tx_lo_dbc=lo, tx_lo_phase_deg=45.0)
                    cs.append(dict(scenario=scen, esn0_db=es, policy="auto", size=size, seed=seed, chip=chip or None))
    print(f"loop: {len(cs)} transfers")
    t0 = time.time()
    rows_out = parallel.pmap(loop_one, cs, jobs=a.jobs)
    with open(os.path.join(a.out, "loop_smoke.json" if a.smoke else "loop.json"), "w") as fh:
        json.dump(dict(head=dict(commit=loop_table.git_commit(), date=time.strftime("%Y-%m-%d %H:%M"), seeds=list(seeds), wall_s=round(time.time() - t0, 1),
                                 note="chip.tx_lo_dbc on both stations (data and ACK bursts), phase 45 deg, per attempt channel, policy auto, scan 100 ms / 4096 blocks"),
                       rows=rows_out), fh, default=str)
    print("wrote loop table")


def loop_one(c):
    from tools import loop_table
    r = loop_table.one(c)
    lo = (c["chip"] or {}).get("tx_lo_dbc")
    r["lo"] = lo
    r["key"] = f"{r['key']}|lo{lo}"
    for k in ("decomp", "fade_db", "findings"):
        r.pop(k, None)
    return r


def pen_model(L, kappa):
    """Penalty (dB) of a line at L dBc: 10 log10(1 + kappa 10^(L/10)): the line power adds to the noise power seen by the decision (kappa = the line's weight
    relative to the noise power of the 10 % PER point, absorbing the receiver's gain / equaliser handling of the line)."""
    return 10 * np.log10(1 + kappa * 10 ** (np.asarray(L, float) / 10))


KAPPA_GRID = 10 ** np.arange(-2.0, 7.0001, 0.02)


def fit_kappa(tabs, base):
    """tabs {L: {snr: [ok, n]}}: ML kappa over all levels jointly and the 95 % profile interval."""
    t, s, f = base
    pre = []
    for L, tab in tabs.items():
        snr = np.array(sorted(tab))
        n = np.array([tab[x][1] for x in snr], float)
        pre.append((L, snr, n - np.array([tab[x][0] for x in snr], float), n))
    ll = np.array([sum(_ll_shift(snr, k, n, t + float(pen_model(L, ka)), s, f) for L, snr, k, n in pre) for ka in KAPPA_GRID])
    i = int(np.argmax(ll))
    ok = KAPPA_GRID[ll >= ll[i] - 1.92]
    return float(KAPPA_GRID[i]), float(ok.min()), float(ok.max()), float(ll[i])


def level_for(pen_db, kappa):
    return 10 * math.log10((10 ** (pen_db / 10) - 1) / kappa)


def analyse(a):
    with open(os.path.join(a.out, "table.json")) as fh:
        T = json.load(fh)
    with open(os.path.join(a.out, "baseline_fit.json")) as fh:
        B = json.load(fh)["cells"]
    tabs = per_table(T["cells"])
    res = {}
    for ch in sorted({k[0] for k in tabs}):
        for m in sorted({k[1] for k in tabs if k[0] == ch}):
            b = B[ch][str(m)]
            base = fit_curve(tabs[(ch, m, None, 0.0)])      # the no-line cell of the run itself (same 300 bursts, same SNR grid: paired); the 1000-burst fit gives the anchor only
            levels = sorted({k[2] for k in tabs if k[:2] == (ch, m) and k[2] is not None})
            row = dict(anchor=b["anchor"], t=b["t"], s=b["s"], f=b["f"], levels={})
            pooled = {}
            for L in levels:
                per_ph = {}
                pool = {}
                for ph in PHASES:
                    tab = tabs.get((ch, m, L, ph))
                    if tab is None:
                        continue
                    per_ph[ph] = fit_shift(tab, base)
                    for x, (k, n) in tab.items():
                        e = pool.setdefault(x, [0, 0])
                        e[0] += k
                        e[1] += n
                pooled[L] = pool
                row["levels"][str(L)] = dict(pooled=fit_shift(pool, base), phases={str(ph): v for ph, v in per_ph.items()},
                                             per_at_anchor=_per_near(pool, b["anchor"]))
            low = {L: tab for L, tab in pooled.items() if row["levels"][str(L)]["pooled"][2] is not None and row["levels"][str(L)]["pooled"][0] <= 1.5}
            if len(low) >= 2:
                # the model of a line adding to the noise holds in the low-penalty regime; beyond about 1.5 dB the receiver's handling of the line breaks down
                # (penalty grows faster than the line power), so those levels are left out of the kappa fit (they stay in the table)
                ka, kl, kh, _ = fit_kappa(low, base)
                row["kappa"] = dict(ml=ka, lo=kl, hi=kh, level_0p1_db=level_for(0.1, ka), level_0p1_lo=level_for(0.1, kh), level_0p1_hi=level_for(0.1, kl),
                                    level_0p25_db=level_for(0.25, ka), level_0p5_db=level_for(0.5, ka), level_1_db=level_for(1.0, ka))
            res.setdefault(ch, {})[str(m)] = row
    with open(os.path.join(a.out, "penalties.json"), "w") as fh:
        json.dump(dict(head=T["head"], results=res), fh, indent=1, default=float)
    with open(os.path.join(a.out, "penalties.csv"), "w") as fh:
        fh.write("channel,mode,level_dbc,phase_deg,penalty_db,lo95_db,hi95_db\n")
        for ch, ms in res.items():
            for m, r in ms.items():
                for L, v in r["levels"].items():
                    for ph, (d, lo, hi) in list(v["phases"].items()) + [("pooled", v["pooled"])]:
                        fh.write(f"{ch},{fec.MODES[int(m)]['name']},{L},{ph},{d:.2f},{'' if lo is None else f'{lo:.2f}'},{'' if hi is None else f'{hi:.2f}'}\n")
    return res


def _per_near(pool, anchor):
    x = min(pool, key=lambda v: abs(v - anchor))
    return dict(esn0=x, per=1 - pool[x][0] / pool[x][1], n=pool[x][1])


def fmt_pen(v):
    d, lo, hi = v
    if hi is None:
        return f">{(lo if lo is not None else d):.1f}"
    return f"{d:.2f}"


def tables(res, loop=None):
    out = []
    for ch in CHANNELS:
        if ch not in res:
            continue
        out.append(f"\n### {ch}: penalty in dB of Es/N0 (pooled over the three phases; '>' = beyond the grid) against the line level (dBc to the mean signal power)\n")
        lv = [x for x in LEVELS if x is not None]
        out.append("| mode | Es/N0 at 10 % PER, no line (dB) [PER floor] | " + " | ".join(f"{x:g}" for x in lv) + " | level for 0.1 dB (model, 95 % range) | for 0.5 dB | for 1 dB |")
        out.append("|" + "---|" * (len(lv) + 5))
        for m in sorted(res[ch], key=int):
            r = res[ch][m]
            cells = [fmt_pen(r["levels"][str(x)]["pooled"]) if str(x) in r["levels"] else "-" for x in lv]
            k = r.get("kappa")
            kk = f"{k['level_0p1_db']:.1f} ({k['level_0p1_lo']:.1f} .. {k['level_0p1_hi']:.1f})  |  {k['level_0p5_db']:.1f}  |  {k['level_1_db']:.1f}" if k else "- | - | -"
            out.append(f"| {fec.MODES[int(m)]['name']} | {r['anchor']:.1f} [{r['f']:.2f}] | " + " | ".join(cells) + f" | {kk} |")
    return "\n".join(out)


# ------------------------------------------------------------------ item 3: the Python receiver with and without OFFSET_LS
PY_MODES = ("QPSK 1/2", "QPSK 5/6", "16-QAM 3/4", "64-QAM 5/6")
PY_LEVELS = (-35.0, -30.0, -25.0, -20.0, -15.0)


def py_trial(args):
    """One burst through analysis.rx_v1 (the Python receiver) from analysis.synth_v1: same draws as the C++ trial (SeedSequence([SEED, 7, channel, mode, b])),
    line phase random (synth_v1: uniform from the seed), line at the TX (passes the static paths), carrier difference of two uniform +-2.5 kHz stations."""
    from analysis import rx_v1, synth_v1
    channel, mname, b, esn0, lo, term = args
    md = fec.mode(mname)
    ss = np.random.SeedSequence([SEED, 7, CHANNELS.index(channel), md["id"], b])
    rng = np.random.default_rng(ss)
    paths = None
    if channel != "AWGN":
        d, g = CMP.draw_channel(rng, CMP.PROFILES[channel])
        paths = [(float(x) * F.FS, gi) for x, gi in zip(d, g)]
    cfo = float(rng.uniform(-2500, 2500) - rng.uniform(-2500, 2500))
    sfo = float(rng.uniform(-25, 25) - rng.uniform(-25, 25))
    seed = int(rng.integers(1, 2 ** 31))
    old = rx_v1.OFFSET_LS, rx_v1.OFFSET_POST
    rx_v1.OFFSET_LS = rx_v1.OFFSET_POST = bool(term)
    try:
        burst = F.build_burst(F.Header(source="OE3TEC", seq=b & 0xFFFF), F.test_payload(b & 0xFFFF, USER_BYTES), mname, 28300)
        y, _ = synth_v1.recording([burst], esn0, seed=seed, cfo_hz=cfo, sfo_ppm=sfo, paths=paths, line_db=lo)
        got = [x for x in rx_v1.receive(y) if x["hdr_ok"]]
    finally:
        rx_v1.OFFSET_LS, rx_v1.OFFSET_POST = old
    return bool(any(x["pay_ok"] and x.get("is_test") for x in got))


def py_cell(args):
    channel, mname, b0, nb, esn0, lo, term = args
    return dict(channel=channel, mode=fec.mode(mname)["id"], esn0=esn0, lo=lo, ph=int(term), b0=b0, n=nb,
                ok=sum(py_trial((channel, mname, b, esn0, lo, term)) for b in range(b0, b0 + nb)))


def do_offset_ls(a):
    global THRESH_CACHE
    THRESH_CACHE = os.path.join(a.out, "thresholds.json")
    chans = CHANNELS if not a.smoke else ("AWGN",)
    names = PY_MODES if not a.smoke else PY_MODES[3:]
    nb_base, nb = (400, 150) if not a.smoke else (20, 10)
    work = []
    for ch in chans:
        for mn in names:
            md = fec.mode(mn)["id"]
            snrs = [round(threshold_es(ch, md) + d, 2) for d in FINE]
            for term in (0, 1):
                work += [(ch, mn, b0, min(50, nb_base - b0), x, None, term) for x in snrs for b0 in range(0, nb_base, 50)]
    t0 = time.time()
    base = per_table(parallel.pmap(py_cell, work, jobs=a.jobs))
    fits = {k: fit_curve(v) for k, v in base.items()}
    work = []
    for (ch, md, _, term), (t, s_, f) in fits.items():
        mn = fec.MODES[md]["name"]
        snrs = [round(anchor(t, s_, f) + d, 2) for d in DELTAS]
        for lo in (PY_LEVELS if not a.smoke else PY_LEVELS[2:3]):
            work += [(ch, mn, b0, min(50, nb - b0), x, lo, term) for x in snrs for b0 in range(0, nb, 50)]
    res = per_table(parallel.pmap(py_cell, work, jobs=a.jobs))
    out = {}
    for (ch, md, lo, term), tab in res.items():
        out.setdefault(ch, {}).setdefault(fec.MODES[md]["name"], {}).setdefault("on" if term else "off", {})[str(lo)] = fit_shift(tab, fits[(ch, md, None, term)])
    for (ch, md, _, term), fit in fits.items():
        out[ch][fec.MODES[md]["name"]].setdefault("on" if term else "off", {})["base"] = dict(anchor=anchor(*fit), t=fit[0], s=fit[1], f=fit[2])
    with open(os.path.join(a.out, "offset_ls_smoke.json" if a.smoke else "offset_ls.json"), "w") as fh:
        json.dump(dict(head=dict(seed=SEED, bursts_base=nb_base, bursts=nb, wall_s=round(time.time() - t0, 1), date=time.strftime("%Y-%m-%d %H:%M"),
                                 note="analysis.rx_v1.receive with OFFSET_LS = OFFSET_POST = on / off; penalties relative to each setting's own no-line curve"), results=out),
                  fh, indent=1)
    print(f"offset-ls: {time.time() - t0:.0f} s")


def loop_tables(a):
    """Goodput of the published rows with the line on both stations: median over the seeds and the paired mean difference to 'no line' (same seeds: same
    channel draws and clocks) with its 95 % t interval."""
    from scipy import stats
    with open(os.path.join(a.out, "loop.json")) as fh:
        L = json.load(fh)
    g = {}
    for r in L["rows"]:
        c = r["case"]
        g.setdefault((c["scenario"], c["esn0_db"], c["size"], r["lo"]), {})[c["seed"]] = r["goodput"]
    out = ["| scenario | Es/N0 dB | size | " + " | ".join("none" if x is None else f"{x:g} dBc" for x in LEVELS if x is None or x >= -40) + " |", "|" + "---|" * 8]
    rows = sorted({k[:3] for k in g})
    res = {}
    for sc, es, size in rows:
        base = g[(sc, es, size, None)]
        cells = []
        for lo in (x for x in LEVELS if x is None or x >= -40):
            d = g.get((sc, es, size, lo))
            if d is None:
                cells.append("-")
                continue
            seeds = sorted(set(d) & set(base))
            diff = np.array([d[x] - base[x] for x in seeds])
            med = float(np.median([d[x] for x in seeds]))
            if lo is None:
                cells.append(f"{med:.1f}")
            else:
                ci = stats.t.ppf(0.975, len(diff) - 1) * diff.std(ddof=1) / math.sqrt(len(diff)) if len(diff) > 1 else float("nan")
                cells.append(f"{med:.1f} ({diff.mean():+.1f} +- {ci:.1f})")
                res[f"{sc}|{es:g}|{size}|{lo:g}"] = dict(median=med, mean_diff=float(diff.mean()), ci95=float(ci), n=len(diff))
        out.append(f"| {sc} | {es:g} | {size} | " + " | ".join(cells) + " |")
    with open(os.path.join(a.out, "loop_summary.json"), "w") as fh:
        json.dump(res, fh, indent=1)
    return "\n".join(out)


def py_tables(a):
    with open(os.path.join(a.out, "offset_ls.json")) as fh:
        P = json.load(fh)["results"]
    out = ["| channel | mode | OFFSET_LS | Es/N0 at 10 % PER, no line | " + " | ".join(f"{x:g} dBc" for x in PY_LEVELS) + " |", "|" + "---|" * (4 + len(PY_LEVELS))]
    for ch in CHANNELS:
        for mn in PY_MODES:
            for term in ("off", "on"):
                r = P.get(ch, {}).get(mn, {}).get(term)
                if r:
                    out.append(f"| {ch} | {mn} | {term} | {r['base']['anchor']:.1f} | " + " | ".join(fmt_pen(tuple(r[str(x)])) if str(x) in r else "-" for x in PY_LEVELS) + " |")
    return "\n".join(out)


def pen_at(row, L):
    """Penalty (dB) at the line level L dBc: log-linear interpolation of the pooled direct values between the grid levels (levels with a finite estimate), the
    low-level model below -50 dBc; None = beyond the grid at that level."""
    xs, ys = [], []
    for k, v in sorted(row["levels"].items(), key=lambda kv: float(kv[0])):
        d, lo, hi = v["pooled"]
        if hi is None:
            break
        xs.append(float(k))
        ys.append(max(d, 0.02))
    if not xs or L > xs[-1] + 1e-9 and len(xs) < len([k for k in row["levels"]]):
        return None
    if L < xs[0]:
        return float(pen_model(L, row["kappa"]["ml"])) if "kappa" in row else None
    if L > xs[-1]:
        return None
    return float(np.exp(np.interp(L, xs, np.log(ys))))


READINGS = (("lowest gain: median", -22.8), ("lowest gain: power mean", -20.7), ("lowest gain: worst", -15.2),
            ("gain 3: best", -47.3), ("gain 3: median", -38.6), ("gain 3: power mean", -36.3), ("gain 3: worst", -31.7))


def answer_table(res, modes=(("QPSK 1/2", 0), ("QPSK 5/6", 3), ("16-QAM 3/4", 6), ("64-QAM 5/6", 10))):
    out = ["| reading (line to mean 64-QAM signal at the peak limit) | dBc | " + " | ".join(f"{ch} {mn}" for mn, _ in modes for ch in CHANNELS) + " |",
           "|" + "---|" * (2 + len(modes) * len(CHANNELS))]
    for name, L in READINGS:
        cells = []
        for mn, m in modes:
            for ch in CHANNELS:
                v = pen_at(res[ch][str(m)], L)
                cells.append("> grid (several dB)" if v is None else "<0.05" if v < 0.05 else f"{v:.2f}")
        out.append(f"| {name} | {L:g} | " + " | ".join(cells) + " |")
    return "\n".join(out)


def n_table(res, ns=(28, 30, 32, 35, 36, 38, 40, 45)):
    out = ["| N (dB below the mean signal) | " + " | ".join(f"{ch} {mn}" for mn in ("64-QAM 5/6", "64-QAM 3/4", "16-QAM 3/4") for ch in CHANNELS) + " |", "|" + "---|" * 10]
    for n in ns:
        cells = []
        for m in (10, 9, 6):
            for ch in CHANNELS:
                r = res[ch][str(m)]
                cells.append(f"{float(pen_model(-n, r['kappa']['ml'])):.2f}" if "kappa" in r else "-")
        out.append(f"| {n} | " + " | ".join(cells) + " |")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("thresholds", "run", "loop", "offset-ls", "report", "levels"))
    ap.add_argument("--out", default=os.path.join(REPO, "analysis", "results", "lo_effect_0089"))
    ap.add_argument("--jobs", type=int, default=None)
    ap.add_argument("--bursts", type=int, default=200)
    ap.add_argument("--smoke", action="store_true")
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    if a.cmd == "thresholds":
        do_thresholds(a)
    elif a.cmd == "run":
        do_run(a)
    elif a.cmd == "offset-ls":
        do_offset_ls(a)
    elif a.cmd == "loop":
        run_loop(a)
    elif a.cmd == "report":
        res = analyse(a)
        txt = "## Penalty at the measured readings (dB of Es/N0)\n\n" + answer_table(res) + "\n\n## Penalty of the 0.1 dB model against N (dB of Es/N0, low-level fit)\n\n" + n_table(res)
        txt += "\n\n## C++ receiver: penalties\n" + tables(res)
        if os.path.exists(os.path.join(a.out, "loop.json")):
            txt += "\n\n## Loop goodput (kbit/s: median over 8 seeds, in brackets the paired mean difference to no line with 95 % interval)\n\n" + loop_tables(a)
        if os.path.exists(os.path.join(a.out, "offset_ls.json")):
            txt += "\n\n## Python receiver, OFFSET_LS off / on (penalty in dB against its own no-line curve)\n\n" + py_tables(a)
        with open(os.path.join(a.out, "tables.md"), "w") as fh:
            fh.write(txt + "\n")
        print(txt)
    elif a.cmd == "levels":
        print(json.dumps(level_table(), indent=1))


if __name__ == "__main__":
    main()

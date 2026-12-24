#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0091 L item 3: what a constant line at DC of the RECEIVER's own baseband costs (the SX1255's RX DC offset, an uncorrected TX LO line).

Unlike `lo_effect_0089` (line on the TX side, referenced to the burst's own power, so it travels through the channel and the carrier offset) the
line here is added AFTER `apply_link` and the noise, at 0 Hz of the receiving station's stream, with the power of the burst's mean received signal power
x 10^(dBc/10) (dBc up to +60: far above the signal). The wanted signal arrives with the carrier offset of the two station clocks, so after the
receiver's derotation the line sits at minus the CFO; variant `cfo0` forces both carrier offsets to 0 (line on the signal's DC). Everything else is
the machinery of `lo_effect_0089` (trial seeds, ModemServer, penalty fit = ML shift of the own no-line curve, 95 % profile interval).

    python3 analysis/rx_dc_line_0091.py run --jobs 2 [--bursts 200] [--smoke]
    python3 analysis/rx_dc_line_0091.py report
Task 0092 A (the acceptance of the receiver DC removal, section at the end of this file):
    python3 analysis/rx_dc_line_0091.py wander                        # the L captures -> time-constant table, line trajectories (line_traj.npz)
    python3 analysis/rx_dc_line_0091.py run92 --jobs 54 [--rx cpp,py] [--smoke]
    python3 analysis/rx_dc_line_0091.py report92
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
from modem import parallel                                  # noqa: E402
from analysis import lo_effect_0089 as L                    # noqa: E402
from sim.iqloop.chip import ChipParams, StationClock, apply_link, noise_sigma2     # noqa: E402
from sounder import frame_v1 as F                           # noqa: E402

OUT = os.path.join(REPO, "analysis", "results", "lo_into_rx_0091", "rx_dc_line")
MODES = (0, 10)
MODE_NAME = {0: "QPSK 1/2", 10: "64-QAM 5/6"}
LEVELS = (None, -10.0, 0.0, 5.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0)
CFO0_LEVELS = (None, 0.0, 10.0, 26.0, 55.0)
EXTRA_STEP, EXTRA_MAX = 3.0, 30.0              # grid extension above the top point, up to threshold + 30 dB
THR = json.load(open(L.THRESH_CACHE))["AWGN"]


def inject(x, burst, dbc, phase_rad):
    """x + c, c constant: |c|^2 = mean|burst|^2 10^(dbc/10), angle phase_rad. dbc None: x unchanged (same object)."""
    if dbc is None:
        return x
    a = math.sqrt(float(np.mean(np.abs(burst) ** 2)) * 10 ** (dbc / 10))
    return x + a * np.exp(1j * phase_rad)


def trial(args):
    """One burst: args = (mode, b, esn0_db, dbc, cfo0). Seeds as lo_effect_0089.trial (channel AWGN); the line phase is a third child of the seed
    sequence (spawn(3) leaves the first two children unchanged)."""
    mode, b, esn0, dbc, cfo0 = args
    ss = np.random.SeedSequence([L.SEED, 0, mode, b])
    r_link, r_noise, r_line = [np.random.default_rng(s) for s in ss.spawn(3)]
    p = ChipParams()
    tx_clk, rx_clk = StationClock.draw(r_link, p), StationClock.draw(r_link, p)
    if cfo0:
        tx_clk, rx_clk = StationClock(0.0, tx_clk.sco_ppm), StationClock(0.0, rx_clk.sco_ppm)
    srv = L._server()
    seq = b & 0xFFFF
    user = F.test_payload(seq, L.USER_BYTES)
    h = dict(type=F.TYPE_DATA, source="OE3TEC", dest=0x1234, seq=seq, sinr=255, src_ssid=0, mode=mode, rate=0)
    iq, _, _ = srv.tx_burst(h, user)
    first, y = apply_link(iq, None, tx_clk, rx_clk, 0.0, p, r_link)
    n = L.LEAD + first + len(y) + L.TAIL
    unit = (r_noise.standard_normal(n) + 1j * r_noise.standard_normal(n)) * math.sqrt(0.5)
    x = unit * math.sqrt(noise_sigma2(esn0, p.device_rate))
    x[L.LEAD + first:L.LEAD + first + len(y)] += y
    x = inject(x, y, dbc, r_line.uniform(0, 2 * math.pi))
    ev = srv.rx_feed(x)
    return bool([e for e in ev if e.status == "PAYLOAD_DECODED" and all(e.cw_ok) and e.user == user])


def cell(args):
    mode, b0, nb, esn0, dbc, cfo0 = args
    return dict(mode=mode, esn0=esn0, dbc=dbc, cfo0=cfo0, b0=b0, n=nb, ok=sum(trial((mode, b, esn0, dbc, cfo0)) for b in range(b0, b0 + nb)))


def work_for(mode, cfo0, dbc, snrs, nb, chunk=50):
    return [(mode, b0, min(chunk, nb - b0), s, dbc, cfo0) for s in snrs for b0 in range(0, nb, chunk)]


def pool(cells):
    t = {}
    for r in cells:
        e = t.setdefault((r["cfo0"], r["mode"], r["dbc"]), {}).setdefault(r["esn0"], [0, 0])
        e[0] += r["ok"]
        e[1] += r["n"]
    return t


def do_run(a):
    nb = 20 if a.smoke else a.bursts
    levels, c0 = ((None, 30.0), (None, 55.0)) if a.smoke else (LEVELS, CFO0_LEVELS)
    if a.levels is not None:                              # extra levels (merged into table.json): --levels main,... --cfo0-levels ...
        levels = (None,) + tuple(float(x) for x in a.levels.split(",") if x)
        c0 = (None,) + tuple(float(x) for x in (a.cfo0_levels or "").split(",") if x)
    modes = (0,) if a.smoke else MODES
    conds = [(m, False, lv) for m in modes for lv in levels] + [(m, True, lv) for m in modes for lv in c0]
    grid = {m: [round(THR[str(m)] + d, 2) for d in L.DELTAS] for m in modes}
    work = [w for m, c, lv in conds for w in work_for(m, c, lv, grid[m], nb)]
    t0 = time.time()
    cells = parallel.pmap(cell, work, jobs=a.jobs)
    print(f"base grid: {sum(w[2] for w in work)} bursts, {time.time() - t0:.0f} s", flush=True)
    while True:                                           # adaptive extension: PER at the top point above 50 % -> 3 dB higher
        tab = pool(cells)
        work = []
        for (c, m, lv), v in tab.items():
            if lv is None:
                continue
            top = max(v)
            if top < THR[str(m)] + EXTRA_MAX - 1e-9 and 1 - v[top][0] / v[top][1] > 0.5:
                work += work_for(m, c, lv, [round(top + EXTRA_STEP, 2)], nb)
        if not work:
            break
        cells += parallel.pmap(cell, work, jobs=a.jobs)
        print(f"extension: {len(work)} blocks, {time.time() - t0:.0f} s", flush=True)
    os.makedirs(a.out, exist_ok=True)
    tab = pool(cells)
    out = [dict(cfo0=c, mode=m, dbc=lv, points={str(s): v for s, v in sorted(t.items())}) for (c, m, lv), t in sorted(tab.items(), key=lambda kv: (kv[0][0], kv[0][1], -1e9 if kv[0][2] is None else kv[0][2]))]
    fn = os.path.join(a.out, "table_smoke.json" if a.smoke else "table.json")
    if a.levels is not None and os.path.exists(fn):       # merge: the new conditions replace equal ones of the old table
        old = json.load(open(fn))["conditions"]
        keep = {(c["cfo0"], c["mode"], c["dbc"]): c for c in old}
        keep.update({(c["cfo0"], c["mode"], c["dbc"]): c for c in out})
        out = sorted(keep.values(), key=lambda c: (c["cfo0"], c["mode"], -1e9 if c["dbc"] is None else c["dbc"]))
    with open(fn, "w") as fh:
        json.dump(dict(head=dict(seed=L.SEED, bursts=nb, user_bytes=L.USER_BYTES, channel="AWGN", cfo_max_hz=2500.0, sco_max_ppm=25.0,
                                 wall_s=round(time.time() - t0, 1), jobs=a.jobs, date=time.strftime("%Y-%m-%d %H:%M")), conditions=out), fh, indent=0)
    print(f"done, {time.time() - t0:.0f} s")


def penalties(table):
    """table.json -> list of dicts with the penalty (ML shift of the own no-line curve), its interval and the PER at the top point."""
    conds = {(c["cfo0"], c["mode"], c["dbc"]): {float(s): v for s, v in c["points"].items()} for c in table["conditions"]}
    rows = []
    for (c, m, lv), v in sorted(conds.items(), key=lambda kv: (kv[0][0], kv[0][1], -1e9 if kv[0][2] is None else kv[0][2])):
        if lv is None:
            continue
        base_tab = conds[(c, m, None)]
        base = L.fit_curve(base_tab)
        d, lo, hi = L.fit_shift(v, base)
        top = max(v)
        rows.append(dict(cfo0=c, mode=m, dbc=lv, penalty=d, lo=lo, hi=hi, top_snr=top, top_per=1 - v[top][0] / v[top][1], nb=v[top][1],
                         threshold=L.anchor(*base), above_grid=bool(1 - v[top][0] / v[top][1] > 0.5)))
    return rows


def fmt(r):
    if r["top_per"] > 0.1:                  # no 10 % point on the grid: a PER floor (or no decoding at all)
        return f"no 10 % point: PER {100 * r['top_per']:.0f} % at +{r['top_snr'] - r['threshold']:.0f} dB above the no-line threshold"
    if r["penalty"] < 0.05 and (r["hi"] is not None and r["hi"] < 0.3):
        return f"<0.05 ({r['lo'] if r['lo'] is not None else float('nan'):.2f}..{r['hi']:.2f})"
    lo = "?" if r["lo"] is None else f"{r['lo']:.2f}"
    hi = ">" if r["hi"] is None else f"{r['hi']:.2f}"
    return f"{r['penalty']:.2f} ({lo}..{hi})"


CONCLUSION = """## Conclusion
No DC removal exists in either receiver (grep `cpp/src/rx`, `cpp/tools/rx_chain.h`, `analysis/rx_v1.py`: the filters, decimator and blanker have unit DC gain and no
high-pass; the only constant-offset handling is the equaliser's `OFFSET_LS` / `OFFSET_POST` of `rx_v1`, off by ADR 0021 and not ported to C++; the blanker's
detector looks at a side band, not at DC). A line at the receiver's DC therefore acts like an in-band tone (cfo0: a constant added to every symbol, so the
signal-to-line ratio is minus the dBc value). The receiver starts to lose where the TX-side study of 0089 said it does, now in absolute terms of the signal:
64-QAM 5/6 loses 0.1 dB at -35 dBc, 0.3 dB at -30, 1 dB at -25, 3.7 dB at -20 and has no 10 % point at -15 dBc or above; QPSK 1/2 loses 0.1 dB at -25 .. -20
dBc, 0.3 dB at -15, 0.9 dB at -10 (2.8 dB at 0 dBc with the line on the signal's DC), has a PER floor of 40 % at 0 dBc and decodes nothing from +10 dBc on
(header failures, then no detection). The carrier offset of the two stations (line at minus the CFO instead of on the signal's DC) makes no measurable
difference below 0 dBc. Consequence for the HAT: its own DC (+26 dBc at the QPSK 1/2 threshold, about +6 dBc at the 64-QAM 5/6 threshold) and the uncorrected
TX line (+55 / +35 dBc) are all far beyond the limit: with the receiver as it is, every one of them costs the whole link (PER 100 % up to Es/N0 +33 dB
above the threshold), not a fraction of a dB. A DC handling in the receiver (or in the I/O boundary; the line is constant, so a DC blocker / mean subtraction
is cheap) is needed, and it must reduce the line by roughly 26 + 25 = 51 dB for QPSK 1/2 (own DC) and 6 + 35 = 41 dB for 64-QAM 5/6 (own DC), more for the
uncorrected TX line (55 + 25 = 80 dB for QPSK, 35 + 35 = 70 dB for 64-QAM) to stay below 0.1 dB. Not studied: the real SX1255 DC varies with gain, temperature and
time, and a blocker next to the signal's own DC energy (the signal has spectral content at 0 Hz at the carrier) was not simulated: that is the next step.
"""


def do_report(a):
    table = json.load(open(os.path.join(a.out, "table.json")))
    rows = penalties(table)
    with open(os.path.join(a.out, "penalties.json"), "w") as fh:
        json.dump(rows, fh, indent=1)
    head = table["head"]
    s = [f"# Receiver DC line (task 0091 L item 3): the cost of a constant line at DC of the receiver's own stream",
         "", f"AWGN, 250 user bytes, {head['bursts']} bursts per point (paired seeds), C++ receiver (`modem_server`), `analysis/rx_dc_line_0091.py`. "
         f"Line = constant added after the link and the noise, |c|^2 = burst's mean received signal power x 10^(dBc/10), random phase per burst. "
         "Penalty in dB of Es/N0 at 10 % PER (ML shift of the own no-line curve; in brackets the 95 % profile interval; `>` = above the grid).", ""]
    for c, name in ((False, "Main: carrier offsets of both stations drawn (+-2.5 kHz each), the line is at minus the CFO after derotation"),
                    (True, "Variant cfo0: both carrier offsets 0 (line exactly on the signal's DC after derotation)")):
        rs = [r for r in rows if r["cfo0"] == c]
        if not rs:
            continue
        s += [f"## {name}", "", "| line (dBc) | " + " | ".join(f"{MODE_NAME[m]} (no-line {next(r for r in rs if r['mode'] == m)['threshold']:.1f} dB)" for m in MODES) + " |",
              "|---|" + "---|" * len(MODES)]
        for lv in sorted({r["dbc"] for r in rs}):
            s.append(f"| {lv:+.0f} | " + " | ".join(fmt(next(r for r in rs if r["mode"] == m and r["dbc"] == lv)) for m in MODES) + " |")
        s.append("")
    s.append(CONCLUSION)
    with open(os.path.join(a.out, "summary.md"), "w") as fh:
        fh.write("\n".join(s) + "\n")
    print("\n".join(s))


# ================================================================================================= task 0092 A: acceptance of the receiver DC removal
# The product's line on the product's floor, weak bursts at the sensitivity threshold, both receivers, the DC removal on and off:
#   none    no line (the DC-free reference; with the removal on and off)
#   static  a constant line at -54.6 dBFS (state A of the L data: TX off, RX (1, 15)), random phase, on the noise floor of state A
#   ct      the measured line of state Ct (tx_enable, driver off, corrected: the product's idle; -54.8 dBFS with its own low-frequency wander), 10 ms block means
#           of the captures interpolated, on the floor of A
#   c       the measured line of state C (enabled-idle, corrected; wandering +-2 dB and more), scaled to -50.7 dBFS mean, on the floor of A (worst case: the line of
#           the driver-on state with the noise of the driver-off state)
# The line enters as (line dBFS - floor dBFS/Hz) relative to the noise density of the trial, so the threshold signal sees the product's line-to-noise ratio.
# Stream per trial: LEAD92_S of idle (the estimate converges as in operation: the plain mean, then the 2 s average from 2 s on), the burst, TAIL samples.
# C++: modem_server at 150 kS/s, block RX_BLOCK_DEFAULT, scan 10 ms, MODEM_DC = 0 / 1; Python: rx_v1 (V3b off, its default) at 226.4 kS/s, DC_REMOVE = DC_FIT = on / off.
OUT92 = os.path.join(REPO, "analysis", "results", "update80_0092", "dc_line")
CAPS = os.path.join(REPO, "bench", "hat_0091_caps")
CAP_RATE = 150000
CAP_SKIP = 4096
LEAD92_S = 3.0
CONDS92 = ("none", "static", "ct", "c")
STATIC_DBFS = -54.6
C_DBFS = -50.7
TAUS_S = (0.01, 0.03, 0.1, 0.3, 1.0, 2.0, 3.0, 5.0)
BLOCK92 = None                                        # modem_server --block (None: the server's default, RX_BLOCK_DEFAULT)


def _caps(state, sessions=("board", "loop")):
    import glob
    return sorted(f for ss in sessions for f in glob.glob(os.path.join(CAPS, ss, "off0", state, "cap_*.i2sf")))


def _read_cap(fn):
    sys.path.insert(0, os.path.join(REPO, "tools"))
    import i2s_file as I2SF
    h, w = I2SF.read_file(fn)
    return I2SF.to_complex(w, h)[CAP_SKIP:]


def _floor(x, rate=CAP_RATE):
    """The L report's floor: median of the Welch PSD (two-sided, density, 10 Hz bins) over +-1..17 kHz, the mean removed (dBFS/Hz)."""
    from scipy import signal as sps
    f, pw = sps.welch(x - np.mean(x), fs=rate, nperseg=15000, return_onesided=False, scaling="density", detrend=False)
    af = np.abs(f)
    return float(10 * np.log10(np.median(pw[(af >= 1000) & (af <= 17000)])))


def _ema_residual(x, tau_s, rate=CAP_RATE, lag_chunks=26):
    """The stage's estimator (chunks of 4.52 ms = 1024 core samples, plain mean then w = 1 / K, K = tau / chunk, applied lag_chunks behind: the chain's frontier)
    on an idle capture; the residual against the 100 ms centred mean (the 'true' line; its own noise is the floor x 10 Hz). Returns the residual power (dBFS) over
    the second half of the capture."""
    n = int(round(1024 * rate / 226400.0))
    m = len(x) // n
    cm = x[:m * n].reshape(m, n).mean(1)
    k_tau = max(1.0, tau_s * rate / n)
    est = np.empty(m, complex)
    e, k = 0j, 0
    for c in range(m):
        j = c - lag_chunks
        if j >= 0:
            k += 1
            e += max(1.0 / k, 1.0 / k_tau) * (cm[j] - e)
        est[c] = e
    half = int(round(0.05 * rate / n))
    true = np.array([cm[max(0, c - half):c + half + 1].mean() for c in range(m)])
    sel = np.arange(m // 2, m - half)
    return float(10 * np.log10(np.mean(np.abs(est[sel] - true[sel]) ** 2)))


def do_wander(a):
    """L data -> the time-constant table (estimator residual vs tau), the floors and the trajectories of the line for the simulation (line_traj.npz)."""
    os.makedirs(a.out92, exist_ok=True)
    states = {"A": _caps("A"), "Ct": _caps("Ct"), "Bt": _caps("Bt"), "C": _caps("C", ("board",)), "C_loop": _caps("C", ("loop",))}
    table, traj = {}, {}
    for st, fns in states.items():
        rows = []
        for fn in fns:
            x = _read_cap(fn)
            dc = complex(np.mean(x))
            n10 = CAP_RATE // 100
            m = len(x) // n10
            b = x[:m * n10].reshape(m, n10).mean(1)
            rows.append(dict(file=os.path.relpath(fn, REPO), dc_dbfs=20 * math.log10(abs(dc)), floor_dbfs_hz=_floor(x),
                             wander_db_rms=float(np.std(20 * np.log10(np.abs(b[:len(b) // 10 * 10].reshape(-1, 10).mean(1))))),
                             residual_dbfs={str(t): _ema_residual(x, t) for t in TAUS_S}))
            if st in ("Ct", "C"):
                traj.setdefault(st, []).append(b.astype(np.complex64))
        table[st] = rows
    floor_a = float(np.median([r["floor_dbfs_hz"] for r in table["A"]]))
    np.savez_compressed(os.path.join(a.out92, "line_traj.npz"), floor_a=floor_a, rate_hz=100.0,
                        **{f"{st}_{i}": v for st, vs in traj.items() for i, v in enumerate(vs)})
    with open(os.path.join(a.out92, "wander.json"), "w") as fh:
        json.dump(dict(taus_s=TAUS_S, floor_a_dbfs_hz=floor_a, states=table), fh, indent=1)
    for st, rows in table.items():
        med = {t: float(np.median([r["residual_dbfs"][str(t)] for r in rows])) for t in TAUS_S}
        print(st, f"DC {np.median([r['dc_dbfs'] for r in rows]):.1f} dBFS, floor {np.median([r['floor_dbfs_hz'] for r in rows]):.1f} dBFS/Hz, residual (dBFS) by tau:",
              " ".join(f"{t:g}s {v:.1f}" for t, v in med.items()))


_TRAJ = {}


def _traj():
    if not _TRAJ:
        z = np.load(os.path.join(OUT92, "line_traj.npz"))
        _TRAJ["floor_a"] = float(z["floor_a"])
        for st in ("Ct", "C"):
            _TRAJ[st] = [z[k] for k in sorted(z.files) if k.startswith(st + "_")]
    return _TRAJ


def line92(cond, n, fs, sigma2, rng):
    """The line of condition `cond` for n samples at fs, for a trial with noise variance sigma2 per sample (density sigma2 / fs): the measured line-to-floor
    ratio (dB Hz) of the L data kept. None for "none"."""
    if cond == "none":
        return None
    t = _traj()
    dens = sigma2 / fs                                        # noise density of the trial (linear, per Hz) <-> the floor of state A
    scale = math.sqrt(dens / 10 ** (t["floor_a"] / 10))       # dBFS of the captures -> trial units
    ph = np.exp(1j * rng.uniform(0, 2 * math.pi))
    if cond == "static":
        return np.full(n, 10 ** (STATIC_DBFS / 20) * scale * ph, complex)
    st = {"ct": "Ct", "c": "C"}[cond]
    k = int(rng.integers(len(t[st])))
    tr = np.asarray(t[st][k], complex)
    if cond == "c":
        tr = tr * 10 ** ((C_DBFS - 10 * math.log10(np.mean(np.abs(tr) ** 2))) / 20)
    dur = n / fs
    t0 = rng.uniform(0, max(0.0, len(tr) / 100.0 - dur - 0.02))
    q = t0 * 100.0 + np.arange(n) * (100.0 / fs)              # positions in the 100 Hz series
    re = np.interp(q, np.arange(len(tr)), tr.real)
    im = np.interp(q, np.arange(len(tr)), tr.imag)
    return (re + 1j * im) * scale * ph


_SRV92 = {}


def _server92(dc_on):
    if dc_on not in _SRV92:
        from sim.iqloop import server as S
        old = os.environ.get("MODEM_DC")
        os.environ["MODEM_DC"] = "1" if dc_on else "0"
        try:
            kw = {} if BLOCK92 is None else dict(block=BLOCK92)
            _SRV92[dc_on] = S.ModemServer(None, 150000, scan_ms=10.0, **kw) if kw else S.ModemServer(None, 150000, _default_block(), 10.0)
        finally:
            if old is None:
                os.environ.pop("MODEM_DC", None)
            else:
                os.environ["MODEM_DC"] = old
    return _SRV92[dc_on]


def _default_block():
    """RX_BLOCK_DEFAULT of cpp/tools/rx_chain.h (the product's block)."""
    import re
    txt = open(os.path.join(REPO, "cpp", "tools", "rx_chain.h")).read()
    return int(re.search(r"RX_BLOCK_DEFAULT = (\d+);", txt).group(1))


def trial92(args):
    """One burst: args = (rx, mode, b, esn0, cond, dc_on). Seeds as trial() (link, noise, line children of the burst's seed sequence)."""
    rx, mode, b, esn0, cond, dc_on = args
    ss = np.random.SeedSequence([L.SEED, 92, mode, b])
    r_link, r_noise, r_line = [np.random.default_rng(q) for q in ss.spawn(3)]
    fs = 150000 if rx == "cpp" else 226400
    p = ChipParams(device_rate=fs)
    tx_clk, rx_clk = StationClock.draw(r_link, p), StationClock.draw(r_link, p)
    tx = L._server()
    seq = b & 0xFFFF
    user = F.test_payload(seq, L.USER_BYTES)
    h = dict(type=F.TYPE_DATA, source="OE3TEC", dest=0x1234, seq=seq, sinr=255, src_ssid=0, mode=mode, rate=0)
    iq, _, _ = tx.tx_burst(h, user, output="device" if rx == "cpp" else "core")
    first, y = apply_link(iq, None, tx_clk, rx_clk, 0.0, p, r_link)
    lead = int(LEAD92_S * fs)
    n = lead + first + len(y) + L.TAIL
    s2 = noise_sigma2(esn0, fs)
    x = (r_noise.standard_normal(n) + 1j * r_noise.standard_normal(n)) * math.sqrt(0.5 * s2)
    x[lead + first:lead + first + len(y)] += y
    ln = line92(cond, n, fs, s2, r_line)
    if ln is not None:
        x = x + ln
    if rx == "cpp":   # a fresh receiver per trial: the DC estimate of one trial must not carry a line of another phase into the next (a step it takes seconds to follow)
        srv = _server92(dc_on)
        try:
            ev = srv.rx_feed(x)
        finally:
            srv.close()
            _SRV92.pop(dc_on, None)
        return bool([e for e in ev if e.status == "PAYLOAD_DECODED" and all(e.cw_ok) and e.user == user])
    from analysis import rx_v1 as RX
    RX.DC_REMOVE = RX.DC_FIT = bool(dc_on)
    if os.environ.get("RUN92_DC_FIT_TOL"):   # a study of the DC column's tolerance (Python receiver only)
        RX.DC_FIT_TOL = float(os.environ["RUN92_DC_FIT_TOL"])
    got = RX.receive(x.astype(np.complex64))
    return bool([g for g in got if g.get("pay_ok") and g.get("header") is not None and g["header"].seq == seq])


def cell92(args):
    rx, mode, b0, nb, esn0, cond, dc_on = args
    return dict(rx=rx, mode=mode, esn0=esn0, cond=cond, dc=dc_on, b0=b0, n=nb, ok=sum(trial92((rx, mode, b, esn0, cond, dc_on)) for b in range(b0, b0 + nb)))


def conds92(rx, smoke=False):
    if os.environ.get("RUN92_CONDS"):   # e.g. "none:0,none:1,ct:1" (a study subset)
        return [(c.split(":")[0], c.split(":")[1] == "1") for c in os.environ["RUN92_CONDS"].split(",")]
    out = [("none", False), ("none", True), ("static", True), ("ct", True), ("c", True)]
    if rx == "cpp":
        out.append(("static", False))
    return out[:3] if smoke else out


def do_run92(a):
    nb = 20 if a.smoke else a.bursts
    modes = (0,) if a.smoke else MODES
    rxs = tuple(a.rx.split(","))
    deltas = (-0.5, 1.5) if a.smoke else L.DELTAS
    work = []
    for rx in rxs:
        for m in modes:
            for cond, dc in conds92(rx, a.smoke):
                for d in deltas:
                    for b0 in range(0, nb, 25):
                        work.append((rx, m, b0, min(25, nb - b0), round(THR[str(m)] + d, 2), cond, dc))
    t0 = time.time()
    cells = parallel.pmap(cell92, work, jobs=a.jobs)
    tab = {}
    for r in cells:
        e = tab.setdefault((r["rx"], r["mode"], r["cond"], r["dc"]), {}).setdefault(r["esn0"], [0, 0])
        e[0] += r["ok"]
        e[1] += r["n"]
    os.makedirs(a.out92, exist_ok=True)
    out = [dict(rx=k[0], mode=k[1], cond=k[2], dc=k[3], points={str(s): v for s, v in sorted(t.items())}) for k, t in sorted(tab.items())]
    fn = os.path.join(a.out92, "table_smoke.json" if a.smoke else f"table_{'_'.join(rxs)}{os.environ.get('RUN92_TAG', '')}.json")
    with open(fn, "w") as fh:
        json.dump(dict(head=dict(seed=L.SEED, bursts=nb, user_bytes=L.USER_BYTES, lead_s=LEAD92_S, block=BLOCK92 or _default_block(), scan_ms=10.0,
                                 wall_s=round(time.time() - t0, 1), jobs=a.jobs, date=time.strftime("%Y-%m-%d %H:%M")), conditions=out), fh, indent=0)
    print(f"{fn}: {sum(w[3] for w in work)} bursts, {time.time() - t0:.0f} s")


def penalties92(conditions):
    """Penalty (dB at 10 % PER, ML shift of the reference curve) of every condition against (rx, mode, none, DC removal on)."""
    conds = {(c["rx"], c["mode"], c["cond"], c["dc"]): {float(s): v for s, v in c["points"].items()} for c in conditions}
    rows = []
    for (rx, m, cond, dc), v in sorted(conds.items()):
        if (cond, dc) == ("none", True):
            continue
        base_tab = conds[(rx, m, "none", True)]
        base = L.fit_curve(base_tab)
        d, lo, hi = L.fit_shift(v, base)
        top = max(v)
        rows.append(dict(rx=rx, mode=m, cond=cond, dc=dc, penalty=d, lo=lo, hi=hi, top_per=1 - v[top][0] / v[top][1], threshold=L.anchor(*base), nb=v[top][1],
                         top_snr=top))
    return rows


def do_report92(a):
    import glob
    conditions = []
    for fn in sorted(glob.glob(os.path.join(a.out92, "table_*.json"))):
        if fn.endswith("table_smoke.json"):
            continue
        conditions += json.load(open(fn))["conditions"]
    rows = penalties92(conditions)
    with open(os.path.join(a.out92, "penalties.json"), "w") as fh:
        json.dump(rows, fh, indent=1)
    name = {"none": "no line, DC removal OFF (the old receiver) against ON", "static": "static line -54.6 dBFS", "ct": "measured line of Ct (-54.8 dBFS, its wander)",
            "c": "measured line of C, -50.7 dBFS (wander)"}
    s = ["| receiver | condition | DC removal | " + " | ".join(MODE_NAME[m] for m in MODES) + " |", "|---|---|---|" + "---|" * len(MODES)]
    for rx in ("cpp", "py"):
        for cond in CONDS92:
            for dc in (False, True):
                rs = {r["mode"]: r for r in rows if r["rx"] == rx and r["cond"] == cond and r["dc"] == dc}
                if rs:
                    s.append(f"| {'C++ (modem_server, V3b on)' if rx == 'cpp' else 'Python (rx_v1)'} | {name[cond]} | {'on' if dc else 'off'} | " +
                             " | ".join(fmt(rs[m]) if m in rs else "-" for m in MODES) + " |")
    txt = "\n".join(s) + "\n"
    with open(os.path.join(a.out92, "summary.md"), "w") as fh:
        fh.write(txt)
    print(txt)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("run", "report", "wander", "run92", "report92"))
    ap.add_argument("--out92", default=OUT92)
    ap.add_argument("--rx", default="cpp,py", help="run92: receivers (cpp, py)")
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--bursts", type=int, default=200)
    ap.add_argument("--levels", default=None, help="comma list of extra main-variant levels (dBc): run only these and merge into table.json")
    ap.add_argument("--cfo0-levels", default=None)
    ap.add_argument("--smoke", action="store_true")
    a = ap.parse_args(argv)
    {"run": do_run, "report": do_report, "wander": do_wander, "run92": do_run92, "report92": do_report92}[a.cmd](a)


if __name__ == "__main__":
    main()

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Burst-size study (task 0044 item 1): end-to-end goodput against burst size, cap policies, head-of-line delay, cost of every limit.

    python3 -m analysis.burst_size_study [--jobs N] [--quick] [--duration S] [--seeds K] [--out DIR]

Model (everything is reused from task 0040, nothing new in the physics):
  * frames: AX.25 I frames of 272 bytes (paclen 256 + 16 bytes of address/control/PID), packed by `tnc.pack` (2-byte length per frame,
    2-byte offset per codeword); a burst of N user bytes is N bytes on the air (what `tnc.links.burst_airtime_s` and the planner's table count);
    the goodput counts the delivered FRAME bytes (so it is 1-2 % below the planner's per-burst-byte figure).
  * losses: `tnc.radiolink.ChannelEnv` (measured PER tables of task 0040, correlated fading from `sounder.channel_emu`), codeword CRC,
    partial delivery (`tnc.pack.unpack`), radio ACK with bitmap and up to 3 retries (`tnc.radio_ack.TxExchange` / `RxAssembly`), fixed mode.
  * time: burst air time (`tnc.links.burst_airtime_s`, preamble + header + payload; the figure of the planner's table and of
    `analysis.link_test`, which measured 64.4 kbit/s at 2048 B) + the exchange overhead `ovh` per round (ACK burst, turn-arounds, switching).
    A round is: all pending bursts of the access, one return with one ACK header per burst (the first is part of `ovh`, each further one costs
    `airtime.ACK_S`), so m bursts per access (m > 1) save (m-1) * (ovh - ACK_S) per access. A lost ACK costs the same round time.
  * saturated sender (bulk transfer, the queue is never empty): this is the best case for long bursts; with sparse traffic bursts are shorter.
"""
import argparse
import json
import math
import random
import sys
import time
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from modem import olla
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
from tnc import airtime, links, pack, per_tables
from tnc.radio_ack import TxExchange, RxAssembly
from tnc.radiolink import Channel, ChannelEnv

REPO = Path(__file__).resolve().parent.parent
FRAME = 272                                   # AX.25 I frame, paclen 256 (14 address + 1 control + 1 PID + 256 info)
SIZES = (256, 512, 1024, 2048, 3072, 4096, 6144, 7936)
MODES = (("QPSK 1/2", 2), ("QPSK 1/2", 0), ("16-QAM 3/4", 0), ("64-QAM 5/6", 0))        # (mode, rate index): 7.08k, 28.3k, 28.3k, 28.3k
OFFSETS_DB = (0, 2, 4, 8, 14, 24)             # SNR above the measured 10 % codeword-PER point of the mode (static AWGN, real receiver)
SCENARIOS = ("awgn", "fade5", "fade13", "dropout")
OVERHEADS = (0.090, 0.400)
AIR_CAPS = (0.5, 1.0, 2.0, 3.0, 5.0)
MAX_BYTES = 7936
ACK_S = airtime.ACK_S


# ---------------------------------------------------------------- burst specs
def nu(lens):
    """User bytes of a burst with frames `lens` (tnc.pack), a huge number when it would need more than 16 codewords."""
    try:
        return pack.n_user_for(list(lens))
    except ValueError:
        return 10 ** 9


@lru_cache(maxsize=None)
def air(n_user, mode, rate):
    return links.burst_airtime_s(n_user, mode, rate)


def frames_for_bytes(n, frame=FRAME):
    """Frame lengths whose packed burst has exactly `n` user bytes if possible (full frames, one shorter last frame), else the next below."""
    lens = []
    while nu(lens + [frame]) <= n:
        lens.append(frame)
    lo, hi = 1, frame                              # longest last frame that still fits
    best = 0
    while lo <= hi:
        mid = (lo + hi) // 2
        if nu(lens + [mid]) <= n:
            best, lo = mid, mid + 1
        else:
            hi = mid - 1
    if best >= 2:
        lens.append(best)
    return tuple(lens)


def frames_for_policy(mode, rate, max_bytes, max_air_s, frame=FRAME):
    """What the aggregator does: whole frames of one next hop until max_bytes or max_air_s would be exceeded (a single frame always goes)."""
    lens = [frame]
    while True:
        n = nu(lens + [frame])
        if n > max_bytes or n > MAX_BYTES or air(n, mode, rate) > max_air_s:
            return tuple(lens)
        lens.append(frame)


# ---------------------------------------------------------------- one cell
table_offset_db = per_tables.table_offset_db   # moved to tnc.per_tables (2026-10-31), which now reads the table in this convention


def threshold_snr34(mode, rate):
    """snr34 (dB) at which a 250-byte codeword fails 10 % of the time (measured, real receiver)."""
    return per_tables._cells()[(mode, per_tables.RATE_NAMES[rate])]["real_db"] - table_offset_db(mode, rate)


StudyEnv = ChannelEnv   # tnc.radiolink.ChannelEnv reads the PER table correctly since 2026-10-31 (it converted twice before)


def make_env(scenario, snr34, seed):
    from sounder.channel_emu import Emulator
    rng = random.Random(seed)
    if scenario == "awgn":
        ch = Channel(snr34)
    elif scenario in ("fade5", "fade13"):
        ch = Channel(snr34, Emulator(226_400.0, 5.0 if scenario == "fade5" else 13.4, seed))
    elif scenario == "dropout":                       # 1 s dropouts of 40 dB every 15 s (task 0033 type, shorter than the 3 s of task 0038)
        ph = rng.uniform(0, 15)
        ch = Channel(snr34, snr_fn=lambda t: snr34 - 40.0 * (((np.asarray(t) + ph) % 15.0) < 1.0))
    else:
        raise ValueError(scenario)
    return StudyEnv(ch, rng)


def one_access(env, lens, m, opt, ovh, t0, retry_max=3, ack=True):
    """m identical bursts of frames `lens` in one channel access. Returns (end time, delivered frame bytes, gave_up bursts, cw sent, cw lost)."""
    mode, rate = opt.mode, opt.rate
    frames = [bytes([1 + i % 200]) * n for i, n in enumerate(lens)]
    cws = pack.pack([(pack.KIND_AX25, f) for f in frames])
    sizes = [len(c) for c in cws]
    bursts = [dict(ex=TxExchange(len(cws), ack, retry_max), rx=RxAssembly(sizes)) for _ in range(m)]
    t, active, cw_sent, cw_lost, gave = t0, list(bursts), 0, 0, 0
    while active:
        sent = []
        for b in active:
            idx = b["ex"].next_codewords()
            d = air(sum(sizes[c] for c in idx), mode, rate)
            hdr = env.hdr_ok(opt, t, d)
            ok = env.cw_ok(opt, len(idx), t, d)
            cw_sent += len(idx)
            cw_lost += sum(not v for v in ok)
            bm = b["rx"].on_attempt(idx, ok, [cws[c] for c in idx]) if hdr else None
            t += d
            sent.append((b, hdr, bm))
        if not ack:                                   # no radio ACK: one shot, the channel is free after half a turn-around
            t += max(0.005, ovh - airtime.HEADER_S - ACK_S) / 2
            break
        t += ovh + (len(active) - 1) * ACK_S
        active = []
        for b, hdr, bm in sent:
            if env.ack_ok(t, hdr):
                done = b["ex"].on_ack(bm)
            else:
                done = b["ex"].on_timeout()
            if done is None:
                active.append(b)
            elif done == "gave_up":
                gave += 1
    delivered = sum(sum(len(f) for _, f in b["rx"].frames()) for b in bursts)
    return t, delivered, gave, cw_sent, cw_lost


def run_cell(task):
    """task: dict(mode, rate, off_db, scenario, lens, m, ovh, duration, seed, ack). Saturated sender for `duration` seconds of protocol time."""
    mode, rate, scen = task["mode"], task["rate"], task["scenario"]
    snr34 = threshold_snr34(mode, rate) + task["off_db"]
    opt = SimpleNamespace(mode=mode, rate=rate, symbol_rate=olla.RATES[rate])
    env = make_env(scen, snr34, task["seed"])
    lens, m, ovh = task["lens"], task["m"], task["ovh"]
    t, t_end = 5.0, 5.0 + task["duration"]
    nbytes = nacc = ngave = cws = cwl = 0
    times = []
    while t < t_end:
        t1, d, g, s, lo = one_access(env, lens, m, opt, ovh, t, ack=task.get("ack", True))
        times.append(t1 - t)
        if not task.get("ack", True) and d < m * sum(lens):       # lost without radio ACK: the client's timer runs (T1)
            t1 += task.get("loss_penalty_s", 0.0)
        t = t1
        nbytes, nacc, ngave, cws, cwl = nbytes + d, nacc + 1, ngave + g, cws + s, cwl + lo
    el = t - 5.0
    times = np.asarray(times)
    return dict(goodput_bps=8 * nbytes / el, accesses=nacc, t_eff=el / nacc, deliv_per_access=nbytes / nacc, gave_up_frac=ngave / (nacc * m), cw_loss=cwl / max(cws, 1),
                t_access_mean=float(times.mean()), t_access_p95=float(np.percentile(times, 95)), t_access_max=float(times.max()),
                n_user=pack.n_user_for(list(lens)), frame_bytes=sum(lens), air_s=air(pack.n_user_for(list(lens)), mode, rate))


# ---------------------------------------------------------------- grids
def build_tasks(quick, duration, seeds):
    """Cells of the study: (A) burst-size sweep, (B) policies, (C) multi-burst accesses at 7936 B. Returns {key: [task per seed]}."""
    cells = {}
    scen = ("awgn", "fade5") if quick else SCENARIOS
    offs = (0, 4, 14) if quick else OFFSETS_DB
    sizes = (256, 2048, 7936) if quick else SIZES
    ovhs = OVERHEADS

    def add(key, **kw):
        cells[key] = kw

    for (mode, rate) in MODES:
        for off in offs:
            for sc in scen:
                for ovh in ovhs:
                    base = dict(mode=mode, rate=rate, off_db=off, scenario=sc, ovh=ovh, m=1)
                    for n in sizes:
                        add(("size", mode, rate, off, sc, ovh, n), lens=frames_for_bytes(n), **base)
                    pol = {"today": frames_for_policy(mode, rate, 2048, 0.5), "bytes7936": frames_for_policy(mode, rate, MAX_BYTES, 99.0)}
                    for c in AIR_CAPS:
                        pol[f"air{c:g}"] = frames_for_policy(mode, rate, MAX_BYTES, c)
                        pol[f"air{c:g}_2048"] = frames_for_policy(mode, rate, 2048, c)
                    pol["bytes2048"] = frames_for_policy(mode, rate, 2048, 99.0)
                    pol["air0.5_7936"] = pol["air0.5"]
                    for name, lens in pol.items():
                        add(("policy", mode, rate, off, sc, ovh, name), lens=lens, **base)
                    if not quick:
                        for mm in (2, 3, 4):
                            add(("multi", mode, rate, off, sc, ovh, mm), lens=frames_for_bytes(MAX_BYTES), **dict(base, m=mm))
    # AX.25 connected-mode cases: one window of data per exchange (see ax25_cycle)
    for (mode, rate) in MODES:
        for off in offs:
            for ovh in ovhs:
                base = dict(mode=mode, rate=rate, off_db=off, scenario="awgn", ovh=ovh, m=1)
                for name, lens, ack in (("w7_single", (FRAME,), False), ("w7_agg", (FRAME,) * 7, True)):
                    add(("ax25", mode, rate, off, ovh, name), lens=lens, ack=ack, loss_penalty_s=1.0, **base)
                add(("ax25", mode, rate, off, ovh, "w127_agg"), lens=frames_for_policy(mode, rate, MAX_BYTES, 99.0), ack=True, **base)
    for (mode, rate) in MODES:                     # one burst per next hop: q queued frames split over hops (awgn)
        for off in (4, 14, 24):
            for ovh in ovhs:
                for k in (1, 2, 3, 4, 7):
                    add(("hop", mode, rate, off, ovh, k), mode=mode, rate=rate, off_db=off, scenario="awgn", ovh=ovh, m=1, lens=(FRAME,) * k)
                add(("ax25", mode, rate, off, ovh, "w7_digi3_a"), mode=mode, rate=rate, off_db=off, scenario="awgn", ovh=ovh, m=1,
                    lens=frames_for_policy(mode, rate, 2048, 99.0, frame=FRAME + 21))
                add(("ax25", mode, rate, off, ovh, "w7_digi3_b"), mode=mode, rate=rate, off_db=off, scenario="awgn", ovh=ovh, m=1, lens=(FRAME + 21,))
    keys = list(cells)
    seeds_ = spawn_seeds(44, seeds)
    tasks, back = [], []
    for k in keys:
        for s in seeds_:
            tasks.append(dict(cells[k], duration=duration, seed=s))
            back.append(k)
    return keys, tasks, back


def aggregate(keys, back, results):
    out = {}
    for k, r in zip(back, results):
        out.setdefault(k, []).append(r)
    agg = {}
    for k in keys:
        rs = out[k]
        agg[k] = {f: float(np.mean([r[f] for r in rs])) for f in rs[0]}
        agg[k]["goodput_kbps"] = agg[k].pop("goodput_bps") / 1e3
    return agg


def ax25_cycle(win, ovh, mode, rate, t2=0.1, t1=1.5):
    """Goodput (info bytes, 256 per frame) of a connected-mode transfer: one data exchange (`win` = result of the cell), then the
    client's RR after T2 as a one-frame burst with its own exchange. Cycle = data access time + T2 + RR access; a give-up adds T1."""
    rr = air(pack.n_user_for([17]), mode, rate) + ovh
    n_frames = win["frame_bytes"] / FRAME
    cycle = win["t_access_mean"] + t2 + rr + win["gave_up_frac"] * t1
    delivered = n_frames * 256 * (1 - win["gave_up_frac"])
    return 8 * delivered / cycle / 1e3, cycle


# ---------------------------------------------------------------- analysis and report
def ax25_cycle(A, mode, rate, off, ovh, name, t2=0.1, t1=1.5):
    """Goodput (information bytes, 256 per I frame) of a connected-mode window: the data exchange(s), then the client's RR after T2 as a
    one-frame burst with its own exchange; a burst given up costs T1 (the client repeats after its timer). Returns kbit/s."""
    rr = air(nu([17]), mode, rate) + ovh
    G = lambda n: A[("ax25", mode, rate, off, ovh, n)]  # noqa: E731
    if name == "w7_single":                              # seven single-frame bursts without radio ACK, T1 penalty included in t_eff
        c = G("w7_single")
        frac = c["deliv_per_access"] / c["frame_bytes"]
        return 8 * 7 * 256 * frac / (7 * c["t_eff"] + t2 + rr) / 1e3
    if name == "w7_digi3":                               # 6 frames + 1 frame: two exchanges
        a, b = G("w7_digi3_a"), G("w7_digi3_b")
        fa, fb = a["deliv_per_access"] / a["frame_bytes"], b["deliv_per_access"] / b["frame_bytes"]
        return 8 * 256 * (fa * a["frame_bytes"] / (FRAME + 21) + fb) / (a["t_eff"] + b["t_eff"] + t2 + rr + (a["gave_up_frac"] + b["gave_up_frac"]) * t1) / 1e3
    c = G(name)
    nf = c["frame_bytes"] / FRAME
    frac = c["deliv_per_access"] / c["frame_bytes"]
    return 8 * nf * 256 * frac / (c["t_eff"] + t2 + rr + c["gave_up_frac"] * t1) / 1e3


def mname(mode, rate):
    return f"{mode} {('28.3k', '14.15k', '7.08k')[rate]}"


def tab(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]) + "\n"


def analyse(keys, A, quick):
    scen = ("awgn", "fade5") if quick else SCENARIOS
    offs = (0, 4, 14) if quick else OFFSETS_DB
    sizes = (256, 2048, 7936) if quick else SIZES
    pol_all = ["today", "bytes7936"] + [f"air{c:g}" for c in AIR_CAPS]
    g = lambda *k: A[tuple(k)]["goodput_kbps"]  # noqa: E731
    R = {"grid": dict(scenarios=scen, offsets_db=offs, sizes=sizes, overheads=OVERHEADS, modes=[mname(*m) for m in MODES])}
    # size sweep + oracle
    R["size"] = {f"{ovh}|{sc}|{mname(m, r)}|{off}": [round(g("size", m, r, off, sc, ovh, n), 2) for n in sizes]
                 for ovh in OVERHEADS for sc in scen for (m, r) in MODES for off in offs}
    # policies: per cell goodput, mean over scenarios and SNR offsets
    R["policy_cells"] = {f"{ovh}|{sc}|{mname(m, r)}|{off}": {p: [round(g("policy", m, r, off, sc, ovh, p), 2), A[("policy", m, r, off, sc, ovh, p)]["n_user"],
                                                                 round(A[("policy", m, r, off, sc, ovh, p)]["t_access_p95"], 3)] for p in pol_all}
                         for ovh in OVERHEADS for sc in scen for (m, r) in MODES for off in offs}
    mean = lambda f, **k: float(np.mean([f(m, r, off, sc, ovh) for (m, r) in k["modes"] for off in k["offs"] for sc in k["scen"]  # noqa: E731
                                         for ovh in k["ovhs"]]))
    R["policy_mean"] = {}
    for ovh in OVERHEADS:
        for (m, r) in MODES:
            for tag, sel in (("all", offs), ("poor", [o for o in offs if o <= 4]), ("good", [o for o in offs if o >= 8])):
                if not sel:
                    continue
                R["policy_mean"][f"{ovh}|{mname(m, r)}|{tag}"] = {p: round(float(np.mean([g("policy", m, r, off, sc, ovh, p) for off in sel for sc in scen])), 2)
                                                                   for p in pol_all + ["bytes2048", "air0.5_2048"]}
    # oracle: best burst size per (mode, offset, scenario, ovh)
    R["oracle"] = {}
    for ovh in OVERHEADS:
        for (m, r) in MODES:
            fixed = {p: np.mean([g("policy", m, r, off, sc, ovh, p) for off in offs for sc in scen]) for p in pol_all}
            orc = np.mean([max(g("size", m, r, off, sc, ovh, n) for n in sizes) for off in offs for sc in scen])
            R["oracle"][f"{ovh}|{mname(m, r)}"] = dict(oracle=round(float(orc), 2), best_fixed=max(fixed, key=fixed.get), best_fixed_kbps=round(float(max(fixed.values())), 2))
    # best size per condition
    R["best_size"] = {f"{ovh}|{sc}|{mname(m, r)}|{off}": sizes[int(np.argmax([g("size", m, r, off, sc, ovh, n) for n in sizes]))]
                      for ovh in OVERHEADS for sc in scen for (m, r) in MODES for off in offs}
    # costs of each limit (kbit/s), mean over scenarios and offsets
    R["limits"] = {}
    for ovh in OVERHEADS:
        for (m, r) in MODES:
            def mp(p):
                return float(np.mean([g("policy", m, r, off, sc, ovh, p) for off in offs for sc in scen]))
            today, a05, b2048, b7936 = mp("today"), mp("air0.5"), mp("bytes2048"), mp("bytes7936")
            row = dict(today=today, cost_byte2048_with_air05=a05 - today, cost_air05_with_byte2048=b2048 - today, cost_both=b7936 - today,
                       cost_air05_alone_at_7936=b7936 - a05)
            for mm in (2, 3, 4):
                if not quick:
                    row[f"gain_m{mm}"] = float(np.mean([g("multi", m, r, off, sc, ovh, mm) for off in offs for sc in scen])) - b7936
            R["limits"][f"{ovh}|{mname(m, r)}"] = {k: round(v, 2) for k, v in row.items()}
    # multi-burst gain in %, by scenario
    if not quick:
        R["multi"] = {f"{ovh}|{mname(m, r)}|{sc}|{off}": [round(g("size", m, r, off, sc, ovh, 7936), 2)] + [round(g("multi", m, r, off, sc, ovh, mm), 2) for mm in (2, 3, 4)]
                      for ovh in OVERHEADS for (m, r) in MODES for sc in scen for off in offs}
    # one burst per next hop: 7 queued frames over h hops
    R["hops"] = {}
    for ovh in OVERHEADS:
        for (m, r) in MODES:
            for off in (4, 14, 24):
                def split(parts):
                    cs = [A[("hop", m, r, off, ovh, k)] for k in parts]
                    return 8 * 256 * sum(c["deliv_per_access"] / FRAME for c in cs) / sum(c["t_eff"] for c in cs) / 1e3
                R["hops"][f"{ovh}|{mname(m, r)}|{off}"] = {"1 hop (7)": round(split([7]), 2), "2 hops (4+3)": round(split([4, 3]), 2),
                                                           "3 hops (3+2+2)": round(split([3, 2, 2]), 2), "7 hops (1 each)": round(split([1] * 7), 2)}
    # AX.25
    R["ax25"] = {}
    for ovh in OVERHEADS:
        for (m, r) in MODES:
            for off in (4, 14, 24):
                if ("ax25", m, r, off, ovh, "w7_agg") in A:
                    R["ax25"][f"{ovh}|{mname(m, r)}|{off}"] = {n: round(ax25_cycle(A, m, r, off, ovh, n), 2) for n in ("w7_single", "w7_agg", "w7_digi3", "w127_agg")}
    # fit of 7 frames
    R["ax25_fit"] = {"7x272 (paclen 256, no digi)": nu([272] * 7), "7x(272+2 digis)": nu([286] * 7), "7x(272+3 digis)": nu([293] * 7),
                     "7x(272+8 digis)": nu([328] * 7), "7x256 (information only)": nu([256] * 7), "max frames of 272 in 7936": len(frames_for_policy("QPSK 1/2", 0, MAX_BYTES, 99))}
    # head-of-line
    R["hol"] = {}
    for ovh in OVERHEADS:
        for (m, r) in MODES:
            for p in pol_all + ["bytes2048"]:
                c = A[("policy", m, r, 14, "awgn", ovh, p)]
                f = A[("policy", m, r, 4, "fade5", ovh, p)] if ("policy", m, r, 4, "fade5", ovh, p) in A else c
                R["hol"][f"{ovh}|{mname(m, r)}|{p}"] = dict(n_user=c["n_user"], air_s=round(c["air_s"], 3), exchange_s=round(c["air_s"] + ovh, 3),
                                                            mean_wait_s=round((c["air_s"] + ovh) / 2, 3), worst_clean_s=round(c["air_s"] + ovh, 3),
                                                            p95_fade5_off4_s=round(f["t_access_p95"], 3))
    return R


def report_md(R, wall, args):
    L = []
    P = L.append
    modes = R["grid"]["modes"]
    offs = R["grid"]["offsets_db"]
    sizes = R["grid"]["sizes"]
    pols = ["today", "bytes7936", "air0.5", "air1", "air2", "air3", "air5"]
    PN = {"today": "2048 B + 0.5 s (today)", "bytes7936": "7936 B only", "air0.5": "0.5 s + 7936 B", "air1": "1 s + 7936 B", "air2": "2 s + 7936 B",
          "air3": "3 s + 7936 B", "air5": "5 s + 7936 B"}
    P("# Burst-size study, task 0044 item 1 (simulation only, nothing transmits)\n")
    P(f"Made by `python3 -m analysis.burst_size_study` ({args.seeds} seeds x {args.duration:g} protocol seconds per run, run time {wall:.0f} s on this PC with {args.jobs} jobs). "
      "Method and model: docstring of the script. All goodput numbers are **end-to-end kbit/s** (delivered AX.25 frame bytes over burst air time plus exchange overhead, "
      "with codeword loss, partial delivery, radio ACK and up to 3 retries, saturated sender). SNR is given as dB above the ADR 0014 design threshold of the mode "
      "(Es/N0); scenarios: static AWGN, flat Rayleigh fading 5 Hz and 13.4 Hz Doppler (quasi-static and 100 km/h), static + 1 s dropouts of 40 dB every 15 s. "
      "Overhead per exchange: 90 ms (ADR 0016 protocol figure) and 0.4 s (measured Python turn-around, `docs/test-plan.md` task 0038 item 3).\n")
    P("Convention note: the 90 ms is added to the full burst air time (header included), as in the planner's table and in `analysis.link_test` (64.4 kbit/s measured at 2048 B); "
      "`tnc.radio_ack.run_exchange` counts the data header inside the 90 ms and is therefore about 37 ms per exchange more optimistic. The frames carry 272 bytes "
      "(paclen 256 + 16); the goodput counts frame bytes, so the lossless values are 1-2 % below the per-burst-byte figures of `docs/competition-vara-fm.md`.\n")
    for ovh in (0.09, 0.4):
        P(f"## 1. Goodput against burst size, exchange overhead {ovh * 1000:.0f} ms (kbit/s, columns = burst user bytes)\n")
        for sc, title in (("awgn", "static AWGN"), ("fade5", "Rayleigh 5 Hz"), ("fade13", "Rayleigh 13.4 Hz"), ("dropout", "AWGN + dropouts")):
            if not any(k.startswith(f"{ovh}|{sc}|") for k in R["size"]):
                continue
            P(f"**{title}**\n")
            rows = []
            for mn in modes:
                for off in offs:
                    if sc != "awgn" and off in (2, 8):
                        continue
                    if ovh == 0.4 and sc != "awgn" and off in (0, 24):
                        continue
                    v = R["size"][f"{ovh}|{sc}|{mn}|{off}"]
                    b = max(range(len(v)), key=v.__getitem__)
                    rows.append([mn, f"+{off}"] + [f"**{x:.1f}**" if i == b else f"{x:.1f}" for i, x in enumerate(v)])
            P(tab(["mode", "SNR above thr. (dB)"] + [str(n) for n in sizes], rows))
    P("## 2. Cap policies (kbit/s, mean over the SNR offsets and the four channel scenarios; 'poor' = offsets 0-4 dB, 'good' = 8-24 dB)\n")
    for ovh in (0.09, 0.4):
        P(f"**Overhead {ovh * 1000:.0f} ms**\n")
        rows = []
        for mn in modes:
            for tag in ("poor", "good", "all"):
                v = R["policy_mean"].get(f"{ovh}|{mn}|{tag}")
                if v:
                    rows.append([mn, tag] + [f"{v[p]:.1f}" for p in pols])
        P(tab(["mode", "SNR"] + [PN[p] for p in pols], rows))
        o = [(mn, R["oracle"][f"{ovh}|{mn}"]) for mn in modes]
        P("Oracle (best of the eight burst sizes chosen per mode, SNR and scenario, i.e. a perfect mode- and SNR-dependent policy) against the best fixed policy: " +
          "; ".join(f"{mn}: {x['oracle']:.1f} vs {x['best_fixed_kbps']:.1f} ({x['best_fixed']})" for mn, x in o) + ".\n")
    P("Number of user bytes and air time per burst that each policy produces (whole 272-byte frames):\n")
    rows = []
    for mn in modes:
        rows.append([mn] + [f"{R['hol'][f'0.09|{mn}|{p}']['n_user']} B / {R['hol'][f'0.09|{mn}|{p}']['air_s']:.2f} s" for p in pols])
    P(tab(["mode"] + [PN[p] for p in pols], rows))
    P("## 3. Head-of-line delay of a short frame queued behind a burst (other hop or other station; LBT unchanged)\n")
    P("Mean wait = half of (burst air time + exchange overhead) for an arrival uniformly in the exchange; worst = the whole exchange without retry; "
      "p95 = 95th percentile of the exchange duration including radio retries at +4 dB over threshold in 5 Hz fading. The short frame then needs its own exchange.\n")
    for ovh in (0.09, 0.4):
        P(f"**Overhead {ovh * 1000:.0f} ms**: mean / worst without retry / p95 with fading (s)\n")
        rows = []
        for mn in modes:
            rows.append([mn] + [f"{R['hol'][f'{ovh}|{mn}|{p}']['mean_wait_s']:.2f} / {R['hol'][f'{ovh}|{mn}|{p}']['worst_clean_s']:.2f} / "
                                f"{R['hol'][f'{ovh}|{mn}|{p}']['p95_fade5_off4_s']:.2f}" for p in pols])
        P(tab(["mode"] + [PN[p] for p in pols], rows))
    P("## 4. Cost of every limit in the design (kbit/s, mean over scenarios and SNR offsets; positive = what the limit costs)\n")
    P("The 2048-byte cap and the 0.5 s cap overlap (at QPSK 28.3k 0.5 s binds first, at 64-QAM 5/6 2048 B). Columns: removing the byte cap but keeping 0.5 s; "
      "removing the air-time cap but keeping 2048 B; removing both (7936 B only, the frame v1 maximum).\n")
    for ovh in (0.09, 0.4):
        P(f"**Overhead {ovh * 1000:.0f} ms**\n")
        rows = []
        for mn in modes:
            x = R["limits"][f"{ovh}|{mn}"]
            rows.append([mn, f"{x['today']:.1f}", f"{x['cost_byte2048_with_air05']:.1f}", f"{x['cost_air05_with_byte2048']:.1f}", f"{x['cost_both']:.1f}",
                         f"{x['gain_m2']:.1f}" if "gain_m2" in x else "-", f"{x['gain_m4']:.1f}" if "gain_m4" in x else "-"])
        P(tab(["mode", "today", "2048 B cap", "0.5 s cap", "both caps", "16-codeword limit (2 bursts / access)", "(4 bursts / access)"], rows))
    P("**One burst per next hop**: 7 frames (272 B) queued, split over h next hops (AWGN, aggregated bursts with radio ACK, kbit/s):\n")
    for ovh in (0.09, 0.4):
        rows = []
        for mn in modes:
            for off in (14,):
                v = R["hops"][f"{ovh}|{mn}|{off}"]
                rows.append([f"{ovh * 1000:.0f} ms", mn, f"+{off}"] + [f"{x:.1f}" for x in v.values()])
        P(tab(["overhead", "mode", "SNR", *R["hops"][f"{ovh}|{modes[0]}|14"].keys()], rows))
    P("The limit costs nothing for bulk traffic to one partner (every hop fills its own bursts); it costs when several hops each have only a few frames queued "
      "(digipeater, mixed destinations): the rows above are the extreme.\n")
    if "multi" in R:
        P("## 5. Several bursts per channel access (ACKs in one return) beyond 16 codewords\n")
        P("m bursts of 7936 B back to back (each with its own preamble and header), one return transmission with m ACK headers (each extra header costs 39 ms), "
          "failed codewords repeated in the next round. Goodput gain in kbit/s and percent against one burst per access, mean over scenarios and SNR offsets 8-24 dB / over all:\n")
        for ovh in (0.09, 0.4):
            rows = []
            for mn in modes:
                for tag, sel in (("good (8-24 dB)", [o for o in offs if o >= 8]), ("all", offs)):
                    vals = np.array([R["multi"][f"{ovh}|{mn}|{sc}|{off}"] for sc in R["grid"]["scenarios"] for off in sel])
                    mu = vals.mean(axis=0)
                    rows.append([f"{ovh * 1000:.0f} ms", mn, tag, f"{mu[0]:.1f}"] + [f"{mu[i]:.1f} ({100 * (mu[i] / mu[0] - 1):+.1f} %)" for i in (1, 2, 3)])
            P(tab(["overhead", "mode", "SNR", "m = 1", "m = 2", "m = 3", "m = 4"], rows))
    P("## 6. AX.25 connected mode (information bytes 256 per I frame, kbit/s, AWGN, T2 = 0.1 s, RR as a one-frame burst with its own exchange)\n")
    f = R["ax25_fit"]
    P("User bytes of 7 frames in one burst (`tnc.pack`: 2-byte length per frame, 2-byte offset per codeword): " + "; ".join(f"{k}: {v} B" for k, v in f.items()) +
      f". So **7 x 256 fits under 2048 B** (1806 + offsets = {f['7x256 (information only)']} B), and so does 7 x 272 with an AX.25 header of up to 2 digipeaters; "
      "with 3 or more digipeaters the window no longer fits and costs a second exchange.\n")
    for ovh in (0.09, 0.4):
        rows = []
        for mn in modes:
            for off in (4, 14, 24):
                v = R["ax25"].get(f"{ovh}|{mn}|{off}")
                if v:
                    rows.append([f"{ovh * 1000:.0f} ms", mn, f"+{off}", f"{v['w7_single']:.1f}", f"{v['w7_agg']:.1f}", f"{v['w7_digi3']:.1f}", f"{v['w127_agg']:.1f}"])
        P(tab(["overhead", "mode", "SNR", "window 7, one frame per burst, no radio ACK (loss = T1)", "window 7 aggregated, cap 2048 or 7936", "window 7 aggregated, 3 digipeaters (6+1)",
               "window 127 (mod 128 + SREJ), cap 7936"], rows))
    return "\n".join(L)


def write(keys, A, wall, args):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    R = analyse(keys, A, args.quick)
    (out / "results.json").write_text(json.dumps(R, indent=None, separators=(",", ":")))
    with open(out / "summary.csv", "w") as fh:
        fh.write("overhead_s,scenario,mode,snr_above_threshold_db," + ",".join(f"N{n}" for n in R["grid"]["sizes"]) + "\n")
        for k, v in R["size"].items():
            fh.write(",".join(k.split("|")) + "," + ",".join(f"{x:.1f}" for x in v) + "\n")
    (out / "tables.md").write_text(report_md(R, wall, args))
    try:
        plots(R, out)
    except ImportError:
        pass
    print(f"wrote {out} ({wall:.0f} s)")
    return R


def plots(R, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    sizes = R["grid"]["sizes"]
    fig, ax = plt.subplots(1, 2, figsize=(10, 3.8), sharey=True)
    for a, ovh in zip(ax, (0.09, 0.4)):
        for mn, c in zip(R["grid"]["modes"], ("tab:blue", "tab:orange", "tab:green", "tab:red")):
            for off, ls in ((14, "-"), (4, "--")):
                k = f"{ovh}|awgn|{mn}|{off}"
                if k in R["size"]:
                    a.plot(sizes, R["size"][k], ls, color=c, label=f"{mn} +{off} dB")
        a.set_xscale("log", base=2)
        a.set_xlabel("burst user bytes")
        a.set_title(f"AWGN, exchange overhead {ovh * 1000:.0f} ms")
        a.grid(alpha=.3)
    ax[0].set_ylabel("end-to-end goodput (kbit/s)")
    ax[1].legend(fontsize=6)
    fig.tight_layout()
    fig.savefig(out / "goodput_vs_size.png", dpi=90)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(6, 3.8))
    pols = ["today", "bytes7936", "air0.5", "air1", "air2", "air3", "air5"]
    w = 0.2
    for i, mn in enumerate(R["grid"]["modes"]):
        ax.bar(np.arange(len(pols)) + (i - 1.5) * w, [R["policy_mean"][f"0.09|{mn}|all"][p] for p in pols], w, label=mn)
    ax.set_xticks(range(len(pols)), pols, rotation=20)
    ax.set_ylabel("mean goodput (kbit/s), 90 ms")
    ax.legend(fontsize=6)
    fig.tight_layout()
    fig.savefig(out / "policies.png", dpi=90)
    plt.close(fig)


def run(args):
    t0 = time.time()
    keys, tasks, back = build_tasks(args.quick, args.duration, args.seeds)
    print(f"{len(keys)} cells, {len(tasks)} runs, jobs {args.jobs}", flush=True)
    results = pmap(run_cell, tasks, jobs=args.jobs, chunksize=8)
    return keys, aggregate(keys, back, results), time.time() - t0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    add_jobs_argument(ap)
    ap.add_argument("--quick", action="store_true", help="small grid")
    ap.add_argument("--duration", type=float, default=600.0, help="protocol seconds per run")
    ap.add_argument("--seeds", type=int, default=4)
    ap.add_argument("--out", default=str(REPO / "analysis/results/burst_size_0044"))
    args = ap.parse_args(argv)
    keys, A, wall = run(args)
    write(keys, A, wall, args)


if __name__ == "__main__":
    sys.exit(main())

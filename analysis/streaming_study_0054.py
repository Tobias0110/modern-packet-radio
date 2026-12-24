# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0054 item 4: studies of the streaming receiver model (analysis/streaming_rx_0054.py) against the batch receiver rx_v1.receive.

    python3 -m analysis.streaming_study_0054 --part validate [--jobs 2]     stage vectors, search vectors, excerpts, a small ladder: event identity
    python3 -m analysis.streaming_study_0054 --part latency                  codeword / end-of-burst latency and retained history, all 11 modes
    python3 -m analysis.streaming_study_0054 --part awgn   [--frames N]      10 % PER thresholds, batch against the causal configurations, static AWGN
    python3 -m analysis.streaming_study_0054 --part fading [--frames N]      same in ADR 0026 fading (Rayleigh 5 / 13.4 Hz, Rician K = 6 dB)
    python3 -m analysis.streaming_study_0054 --part goodput                  exchange time and goodput with and without streaming (two columns)
    python3 -m analysis.streaming_study_0054 --part tables                   rebuild the tables from the points files
    add --smoke for a few cells and few frames (pipeline check)

validate: the model in reference mode (ckpts=None, whole-burst estimates) must reproduce rx_v1.receive bit for bit (start, header, codewords, payload
bytes) for every push block size; in the causal mode the events must be the same for every block size, and the decoded codewords are compared with the batch.
awgn / fading: one synthetic recording per chunk (analysis.synth_v1, same noisy samples for all receivers, as analysis/clock_grid_0054.py: its Rician
wrapper, cell grid and Es/N0 grids are reused); loss = Es/N0 at 10 % payload PER of the causal configuration minus batch.
Long runs: sim-box, `--jobs 54` (docs/sim-box-procedure.md); the PC runs --smoke only. Outputs in --out: points_<part>.csv, results.json, table.md.
"""
import argparse
import csv
import json
import time
import zlib
from pathlib import Path

import numpy as np

from modem import fec, olla
from modem.parallel import WorkerPool, add_jobs_argument, pmap
from sounder import frame_v1 as F
from tnc import airtime, hwprofile

from . import clock_grid_0054 as CG
from . import rx_v1, synth_v1
from . import streaming_rx_0054 as ST
from .v1_sweep_sim import crossing

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "analysis" / "results" / "streaming_rx_0054"
VEC = REPO / "sim" / "vectors"
EXC = REPO / "tests" / "data" / "excerpts"
BLOCKS = (65536, 4096, 997, 1)                      # push block sizes of the validation (1 only on short inputs)
CONFIGS = {"batch": None, "causal": (256,), "early": (128, 256), "grow": (256, 512, 1024, 2048), "freeze128": (128,), "freeze32": (32,),
           "carried": (256, 512, 1024, 2048), "first": (256, 512, 1024, 2048), "carried_d05": (256, 512, 1024, 2048),
           "carried_d2": (256, 512, 1024, 2048)}
# task 0057: first = first burst of a link (carry empty and frozen, no header-derived offset: must equal grow); carried_d05 / carried_d2 = the clock drifts
# DRIFT_PPM per burst spacing (0.5 ppm/min with one burst per minute; 1 ppm/min with one per 2 minutes); the carried mean (up to 8 bursts) then lags by up to about 7 spacings
DRIFT_PPM = {"carried_d05": 0.5, "carried_d2": 2.0}
CARRY_NAMES = ("carried", "first", "carried_d05", "carried_d2")
# carried: grow schedule + sample-clock offset carried from earlier bursts of the chunk (task 0056 item 4)

RATE = 28300
SIZES = (1024, 4096, 7936)
AWGN_FROM, AWGN_STEP, AWGN_POINTS = -1.5, 0.5, 9
SFOS = (0.0, 50.0)
FADE_SFOS = (0.0, 50.0)


# ----------------------------------------------------------------------------------------------------------------------- validation
def burst_rows(bursts):
    return [(int(round(b["start"])), bool(b["hdr_ok"]), None if b["header"] is None else int(b["header"].seq), b.get("pay_ok"),
             tuple(b.get("cw_ok") or ()), bytes(b.get("payload") or b"")) for b in bursts]


def stream_rows(events):
    return [(b["start"], b["hdr_ok"], b["seq"], b["pay_ok"], tuple(b["cw_ok"] or ()), bytes(b["payload"] or b"")) for b in ST.bursts_of(events)]


def validate_one(task):
    """One input: batch against the model (reference mode and causal mode) for several push block sizes."""
    name, y = task
    ref = burst_rows(rx_v1.receive(y))
    out = {"input": name, "samples": len(y), "bursts_batch": len(ref), "codewords_batch": sum(len(r[4]) for r in ref), "ref": {}, "causal": {}, "stream64": {}}
    blocks = [b for b in BLOCKS if b > 1 or len(y) <= 40000]
    first = {}
    for mode, cfg in (("ref", ST.StreamConfig(ckpts=None)), ("causal", ST.StreamConfig()), ("stream64", ST.StreamConfig(ckpts=(64,)))):
        for blk in blocks:
            ev, rx = ST.run(y, cfg, blk)
            rows = stream_rows(ev)
            c = ST.canonical(ev)
            first.setdefault(mode, c)
            d = {"events": len(ev), "same_events_as_first_block": c == first[mode], "bursts": len(rows)}
            if mode == "ref":    # reference mode against the batch: start within 1 sample (derotation of the header window is local), all else exact
                d["identical_to_batch"] = len(rows) == len(ref) and all(
                    abs(a[0] - b[0]) <= 1 and a[1:3] == b[1:3] and (a[3] == b[3] or (a[3] is None and b[3] is None)) and a[4] == b[4] and (a[5] == b[5] or not b[1])
                    for a, b in zip(rows, ref))
            else:                # causal: same bursts, the number of codewords that differ in the CRC result
                d["bursts_match"] = len(rows) == len(ref) and all(abs(a[0] - b[0]) <= 1 and a[1:3] == b[1:3] for a, b in zip(rows, ref))
                d["cw_diff"] = sum(sum(x != y_ for x, y_ in zip(a[4], b[4])) for a, b in zip(rows, ref)) if d["bursts_match"] else None
                d["cw_ok_stream"] = sum(sum(a[4]) for a in rows)
                d["cw_ok_batch"] = sum(sum(b[4]) for b in ref)
            out[mode][blk] = d
    return out


def inputs_validation(excerpts=True):
    from analysis.block_independence_0053 import load_cf32
    items = []
    for n in ("clean", "two_bursts", "cfo_pos13k", "low_snr", "noise_only"):
        items.append(("search/" + n, load_cf32(VEC / "search" / f"{n}.cf32")))
    for p in sorted((VEC / "stages").glob("burst_rx_*.cf32")):
        if "_hdr_" not in p.name and "_pay_" not in p.name:
            items.append(("stages/" + p.stem, load_cf32(p)))
    if excerpts:
        from tools import make_excerpts as M
        for m in sorted(EXC.glob("*.sigmf-meta")):
            g = json.loads(m.read_text())["global"]
            if (EXC / g["core:dataset"]).exists():
                x = M.read_samples(EXC / g["core:dataset"], g)
                items.append(("excerpt/" + m.stem, M.to_baseband(x, g["core:sample_rate"], g["excerpt:signal_offset_hz"])))
    return items


def ladder_inputs(snr_above=6.0, nbytes=300):
    """One recording with all 11 modes at snr_above dB over the design point (a payload decodes in most, fails in a few near the edge)."""
    items = []
    for i, m in enumerate(olla.DESIGN_DB):
        bursts = [F.build_burst(F.Header(source="OE3TEC", seq=100 * i + k), F.test_payload(100 * i + k, nbytes), m, RATE) for k in range(2)]
        y, _ = synth_v1.recording(bursts, olla.DESIGN_DB[m] - 1.0 + snr_above * (i % 2), sfo_ppm=(-40, 0, 35)[i % 3], seed=11 + i)
        items.append((f"ladder/{m}", y))
    return items


def part_validate(a):
    items = ladder_inputs() + inputs_validation(not a.no_excerpts)
    if a.smoke:
        items = items[:3] + items[-2:]
    res = pmap(validate_one, items, jobs=a.jobs)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "validate.json").write_text(json.dumps(res, indent=1, default=str))
    ok_ref = all(all(d["identical_to_batch"] for d in r["ref"].values()) for r in res)
    ok_blk = all(all(d["same_events_as_first_block"] for d in r[m].values()) for r in res for m in ("ref", "causal", "stream64"))
    cw = sum(r["codewords_batch"] for r in res)
    diff = sum(d["cw_diff"] or 0 for r in res for d in [r["causal"][65536]])
    diff64 = sum(d["cw_diff"] or 0 for r in res for d in [r["stream64"][65536]])
    nb = sum(not r["causal"][65536]["bursts_match"] for r in res)
    lines = ["| input | samples | bursts | codewords | ref = batch (all blocks) | events same for all blocks (ref / causal) | causal: codewords differing from batch | stream64 (first checkpoint at 64 pilots): differing |", "|---|---|---|---|---|---|---|---|"]
    for r in res:
        lines.append(f"| {r['input']} | {r['samples']} | {r['bursts_batch']} | {r['codewords_batch']} | {all(d['identical_to_batch'] for d in r['ref'].values())} | "
                     f"{all(d['same_events_as_first_block'] for d in r['ref'].values())} / {all(d['same_events_as_first_block'] for d in r['causal'].values())} | "
                     f"{r['causal'][65536]['cw_diff']} (stream ok {r['causal'][65536]['cw_ok_stream']}, batch ok {r['causal'][65536]['cw_ok_batch']}) | "
                     f"{r['stream64'][65536]['cw_diff']} (ok {r['stream64'][65536]['cw_ok_stream']}) |")
    (a.out / "validate.md").write_text("\n".join(lines) + "\n")
    summary = {"inputs": len(res), "codewords": cw, "reference_mode_identical_to_batch": ok_ref, "block_independent_events": ok_blk,
               "causal_codeword_crc_differences": diff, "stream64_codeword_crc_differences": diff64, "causal_inputs_with_other_bursts": nb}
    print(json.dumps(summary, indent=1))
    return summary


# ----------------------------------------------------------------------------------------------------------------------- latency
def latency_one(task):
    mode, nbytes, rate, esn0 = task
    bursts = [F.build_burst(F.Header(source="OE3TEC", seq=5, rate=rate), F.test_payload(5, nbytes), mode, F.PAYLOAD_RATES[rate])]
    y, _ = synth_v1.recording(bursts, esn0, seed=2)
    rx = ST.StreamingReceiver(ST.StreamConfig())
    ev = []
    t_push = []
    for a in range(0, len(y), 2264):    # 10 ms blocks
        t0 = time.process_time()
        rx.push(y[a:a + 2264])
        t_push.append(time.process_time() - t0)
        ev += rx.pull()
    rx.flush()
    ev += rx.pull()
    cw = [e for e in ev if e["kind"] == "codeword"]
    end = [e for e in ev if e["kind"] == "burst_end"]
    sp = F.PAYLOAD_SPS[rate]
    n_pil = len(F.pilot_mask(F.payload_layout(F.payload_length(nbytes), fec.mode(mode))["n_data"]))
    return {"mode": mode, "bytes": nbytes, "rate": F.RATE_LABELS[rate], "codewords": len(cw), "crc_ok": sum(e["crc_ok"] for e in cw),
            "lat_cw_mean": float(np.mean([e["latency_samples"] for e in cw])) if cw else None,
            "lat_cw_max": float(np.max([e["latency_samples"] for e in cw])) if cw else None,
            "lat_cw_last": cw[-1]["latency_samples"] if cw else None, "lat_end": end[0]["latency_samples"] if end else None,
            "burst_samples": rx_v1.burst_samples(F.Header(mode=fec.mode(mode)["id"], rate=rate, length=F.payload_length(nbytes))),
            "peak_ring": rx.peak_ring, "peak_live_symbols": rx.peak_live, "payload_symbols": n_pil, "sp": sp,
            "t_push_max_ms": 1e3 * max(t_push), "t_push_median_ms": 1e3 * float(np.median(t_push)), "ckpt_sfo": [e["eps_ppm"] for e in cw][:1]}



def part_latency(a):
    modes = list(olla.DESIGN_DB)
    tasks = [(m, nb, r, olla.DESIGN_DB[m] + 8) for m in modes for nb, r in ((1024, 0), (7936, 0))] + [("QPSK 1/2", 7936, 2, 14.0), ("64-QAM 5/6", 7936, 1, 30.0)]
    if a.smoke:
        tasks = tasks[:2]
    res = pmap(latency_one, tasks, jobs=a.jobs)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "latency.json").write_text(json.dumps(res, indent=1))
    L = ["| mode | bytes | rate | codewords | codeword latency mean / max (ms) | last codeword (samples / ms) | end of burst to last event (samples / ms) | peak ring (samples) | peak live symbols |",
         "|---|---|---|---|---|---|---|---|---|"]
    for r in res:
        if r["lat_cw_mean"] is None:
            continue
        L.append(f"| {r['mode']} | {r['bytes']} | {r['rate']} | {r['codewords']} | {1e3 * r['lat_cw_mean'] / F.FS:.1f} / {1e3 * r['lat_cw_max'] / F.FS:.1f} | "
                 f"{r['lat_cw_last']:.0f} / {1e3 * r['lat_cw_last'] / F.FS:.2f} | {r['lat_end']:.0f} / {1e3 * r['lat_end'] / F.FS:.1f} | {r['peak_ring']} | {r['peak_live_symbols']} |")
    (a.out / "latency.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
    return res


# ----------------------------------------------------------------------------------------------------------------------- PER thresholds
def decode_receiver(y, name, sent, nbytes, carry=None):
    """Seqs of the sent bursts whose payload is the test payload, for one receiver of CONFIGS."""
    ok = set()
    ref = {s: F.test_payload(s, nbytes) for s in sent}
    if name == "batch":
        for b in rx_v1.receive(y):
            if b["hdr_ok"] and b["header"].seq in sent and b["pay_ok"] and b.get("is_test"):
                ok.add(b["header"].seq)
    else:
        ev, _ = ST.run(y, ST.StreamConfig(ckpts=CONFIGS[name], carry=carry if name in CARRY_NAMES else None), 65536)
        for b in ST.bursts_of(ev):
            if b["hdr_ok"] and b["seq"] in sent and b["pay_ok"] and b["payload"] == ref[b["seq"]]:
                ok.add(b["seq"])
    return ok


def run_chunk(task):
    part, chan, mode, nbytes, sfo, esn0, n, seed0, names = task
    bursts = []
    for i in range(n):
        seq = (seed0 + i) & 0xFFFF
        bursts.append(F.build_burst(F.Header(source="OE3TEC", seq=seq), F.test_payload(seq, nbytes), mode, RATE))
    y, _ = synth_v1.recording(bursts, esn0, sfo_ppm=sfo, seed=seed0, emu=CG.channel(chan, seed0 ^ 0x5A5A))
    sent = {(seed0 + i) & 0xFFFF for i in range(n)}
    out = {}
    carries = {n: ({"frozen": True} if n == "first" else {"drift": DRIFT_PPM[n]} if n in DRIFT_PPM else {}) for n in names if n in CARRY_NAMES}
    if any(n != "first" for n in carries):   # earlier bursts of the same link: a warm-up recording (2 bursts, same mode / size / clock offset / channel type, other noise)
        wb = [F.build_burst(F.Header(source="OE3TEC", seq=(seed0 + 5000 + i) & 0xFFFF), F.test_payload((seed0 + 5000 + i) & 0xFFFF, nbytes), mode, RATE)
              for i in range(2)]
        yw, _ = synth_v1.recording(wb, esn0, sfo_ppm=sfo, seed=seed0 ^ 0x77, emu=CG.channel(chan, seed0 ^ 0xA5A5))
        for cn, c in carries.items():
            if cn != "first":
                decode_receiver(yw, cn, {(seed0 + 5000 + i) & 0xFFFF for i in range(2)}, nbytes, c)
    for name in names:
        t0 = time.process_time()
        ok = decode_receiver(y, name, sent, nbytes, carries.get(name))
        out[name] = {"sent": n, "payload_ok": len(ok), "t_cpu": time.process_time() - t0}
    return (part, chan, mode, nbytes, sfo, esn0), out


def tasks_for(part, frames, smoke, names, only=None):
    import zlib as _z
    out = []
    if part == "awgn":
        cells = [("awgn", m, nb, s) for m in olla.DESIGN_DB for nb in SIZES for s in SFOS]
    else:
        cells = [(c, m, nb, s) for c in CG.FADE_CHANNELS for m in CG.FADE_MODES for nb in CG.FADE_SIZES for s in FADE_SFOS]
    if only:   # {"modes": [...], "sizes": [...], "channels": [...], "sfos": [...]} restricts the cell list (PC-scale runs)
        cells = [c for c in cells if (not only.get("modes") or c[1] in only["modes"]) and (not only.get("sizes") or c[2] in only["sizes"])
                 and (not only.get("channels") or c[0] in only["channels"]) and (not only.get("sfos") or c[3] in only["sfos"])]
    if smoke:
        cells = [c for c in cells if c[1] in ("QPSK 1/2", "64-QAM 5/6") and c[2] == 1024 and c[3] == 0.0][:2]
    for chan, mode, nb, sfo in cells:
        m = max(1, min(20, int(CG.CHUNK_AIR_S / CG.burst_air_s(mode, nb))))
        t = CG.expected_thr(mode, nb)
        grid = t + AWGN_FROM + AWGN_STEP * np.arange(AWGN_POINTS) if part == "awgn" else t + CG.FADE_FROM + CG.FADE_STEP * np.arange(CG.FADE_POINTS)
        if smoke:
            grid = grid[::3]
        for esn0 in grid:
            esn0 = round(float(esn0), 3)
            for i in range(0, frames, m):
                seed = (_z.crc32(repr((part, chan, mode, nb, sfo, esn0)).encode()) + 7919 * i) & 0xFFFF
                out.append((part, chan, mode, nb, sfo, esn0, min(m, frames - i), seed, names))
    return out


def write_points(res, path):
    acc = {}
    for key, out in res:
        for g, d in out.items():
            a = acc.setdefault(key + (g,), {})
            for k, x in d.items():
                a[k] = a.get(k, 0) + x
    rows = [{"part": k[0], "channel": k[1], "mode": k[2], "bytes": k[3], "sfo_ppm": k[4], "esn0_db": k[5], "receiver": k[6], **v} for k, v in sorted(acc.items())]
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def evaluate(rows):
    cells = {}
    for r in rows:
        cells.setdefault((r["part"], r["channel"], r["mode"], int(r["bytes"]), r["sfo_ppm"]), {}).setdefault(r["receiver"], []).append(r)
    res = []
    for (part, chan, mode, nb, sfo), gr in sorted(cells.items()):
        d = {"part": part, "channel": chan, "mode": mode, "bytes": nb, "sfo_ppm": sfo}
        for g, rs in gr.items():
            rs = sorted(rs, key=lambda r: r["esn0_db"])
            x = [r["esn0_db"] for r in rs]
            p = [1 - r["payload_ok"] / r["sent"] for r in rs]
            d[f"thr_{g}"] = crossing(x, p, 0.1)
            d[f"per_{g}"] = [round(v, 4) for v in p]
            d[f"frames_{g}"] = int(min(r["sent"] for r in rs))
            d[f"t_cpu_{g}"] = sum(r["t_cpu"] for r in rs) / max(sum(r["sent"] for r in rs), 1)
        for g in gr:
            if g != "batch":
                tb, tg = d.get("thr_batch"), d.get(f"thr_{g}")
                d[f"loss_{g}"] = (tg - tb) if tb is not None and tg is not None else None
        res.append(d)
    return res


def tables(out):
    rows = []
    for part in ("awgn", "fading"):
        p = out / f"points_{part}.csv"
        if p.exists():
            with open(p) as fh:
                for r in csv.DictReader(fh):
                    rows.append({k: (v if k in ("part", "channel", "mode", "receiver") else float(v or 0)) for k, v in r.items()})
    cells = evaluate(rows)
    recv = sorted({k[5:] for c in cells for k in c if k.startswith("loss_")})
    L = ["# Streaming receiver model against the batch receiver: 10 % PER thresholds (task 0054 item 4)", "",
         "Loss = Es/N0 at 10 % payload PER of the causal configuration minus batch (dB, positive = streaming worse). Same noisy samples for all receivers.", ""]
    summ = {}
    for part in ("awgn", "fading"):
        cs = [c for c in cells if c["part"] == part]
        if not cs:
            continue
        for g in recv:
            v = [c[f"loss_{g}"] for c in cs if c.get(f"loss_{g}") is not None]
            summ[f"{part}/{g}"] = {"cells": len(cs), "with_thr": len(v), "max": max(v) if v else None, "mean": float(np.mean(v)) if v else None,
                                   "over_0.1": sum(x > 0.1 for x in v)}
        L += [f"## {part}", "", "| channel | mode | bytes | ppm | batch 10 % point | " + " | ".join(f"loss {g}" for g in recv) + " |", "|---|---|---|---|---|" + "---|" * len(recv)]
        for c in cs:
            tb = c.get("thr_batch")
            L.append(f"| {c['channel']} | {c['mode']} | {c['bytes']} | {c['sfo_ppm']:+.0f} | {'-' if tb is None else f'{tb:.2f}'} | " +
                     " | ".join("-" if c.get(f"loss_{g}") is None else f"{c[f'loss_{g}']:+.2f}" for g in recv) + " |")
        L.append("")
    L += ["## Summary", "", "| part / receiver | cells | with both thresholds | max loss dB | mean loss dB | cells over 0.1 dB |", "|---|---|---|---|---|---|"]
    L += [f"| {k} | {v['cells']} | {v['with_thr']} | {v['max']} | {v['mean']} | {v['over_0.1']} |" for k, v in summ.items()]
    (out / "table.md").write_text("\n".join(L) + "\n")
    (out / "results.json").write_text(json.dumps({"summary": summ, "cells": cells}, indent=1, default=float))
    return summ


def part_per(a):
    names = a.receivers.split(",")
    only = {"modes": a.modes.split(",") if a.modes else None, "sizes": [int(v) for v in a.sizes.split(",")] if a.sizes else None,
            "channels": a.channels.split(",") if a.channels else None, "sfos": [float(v) for v in a.sfos.split(",")] if a.sfos else None}
    tasks = tasks_for(a.part, a.frames, a.smoke, names, only)
    print(f"{a.part}: {len(tasks)} chunks, receivers {names}", flush=True)
    a.out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    with WorkerPool(a.jobs) as pool:
        res = []
        for i, (_, r) in enumerate(pool.imap_unordered(run_chunk, tasks)):
            res.append(r)
            if i % max(1, len(tasks) // 50) == 0:
                print(f"  {i + 1}/{len(tasks)} chunks, {time.time() - t0:.0f} s", flush=True)
    write_points(res, a.out / f"points_{a.part}.csv")
    return tables(a.out)


# ----------------------------------------------------------------------------------------------------------------------- goodput
def part_goodput(a):
    """Exchange time and goodput of a 7936 B burst (64-QAM 5/6, 28.3 ksym/s) with the ACK start delayed by the decode time after the end of the burst.
    conservative = burst + 90 ms, protocol = burst + 53.25 ms (tnc/airtime, two_column_0052); the delay costs max(0, D - ta/2) (airtime.ack_delay_extra_s)."""
    n_user, mode, rate = 7936, "64-QAM 5/6", 0
    b = airtime.burst_s(n_user, fec.mode(mode)["id"], rate)
    cols = {"conservative": airtime.EXCHANGE_OVERHEAD_S, "protocol": airtime.EXCHANGE_OVERHEAD_S - airtime.HEADER_S}
    lat = json.loads((a.out / "latency.json").read_text()) if (a.out / "latency.json").exists() else []
    r = next((x for x in lat if x["mode"] == mode and x["bytes"] == n_user and x["rate"] == "28.3k"), None)
    air_ms = 1e3 * r["lat_end"] / F.FS if r else None
    scen = [("no decode wait (ideal, today's tables)", 0.0)]
    if air_ms is not None:
        scen += [(f"streaming: tail latency {air_ms:.1f} ms air time + 6 ms Viterbi of the last codeword (C++ estimate)", (air_ms + 6) / 1e3)]
    scen += [("batch, C++ NEON (performance-budget: 60-100 ms, use 80)", 0.080), ("batch, C++ scalar (240-280 ms, use 260)", 0.260)]
    py = a.python_decode_s
    if py:
        scen += [(f"batch, Python (measured {py:.1f} s after the burst)", py)]
    rows = []
    for name, d in scen:
        row = {"scenario": name, "ack_delay_s": d}
        for c, o in cols.items():
            t = b + o + airtime.ack_delay_extra_s(d)
            row[f"{c}_exchange_s"] = t
            row[f"{c}_kbps"] = 8 * n_user / t / 1e3
        rows.append(row)
    L = [f"Burst {b * 1e3:.1f} ms ({n_user} B, {mode}, 28.3 ksym/s); exchange = burst + overhead + max(0, D - ta/2), ta = {airtime.TA_S * 1e3:.1f} ms.", "",
         "| scenario (D = time from end of burst to ACK start) | D ms | conservative kbit/s | protocol kbit/s |", "|---|---|---|---|"]
    L += [f"| {r['scenario']} | {1e3 * r['ack_delay_s']:.1f} | {r['conservative_kbps']:.1f} | {r['protocol_kbps']:.1f} |" for r in rows]
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "goodput.md").write_text("\n".join(L) + "\n")
    (a.out / "goodput.json").write_text(json.dumps(rows, indent=1))
    print("\n".join(L))
    return rows


def python_decode_time():
    """Wall time (s) the Python batch decode needs after the last sample of a 7936 B 64-QAM 5/6 burst, and the model's compute time after the end."""
    mode, nb = "64-QAM 5/6", 7936
    bursts = [F.build_burst(F.Header(source="OE3TEC", seq=7), F.test_payload(7, nb), mode, RATE)]
    y, _ = synth_v1.recording(bursts, 30.0, seed=4)
    t0 = time.perf_counter()
    rx_v1.receive(y)
    batch = time.perf_counter() - t0
    rx = ST.StreamingReceiver(ST.StreamConfig())
    blk = 2264
    end = None
    t_after = 0.0
    for a in range(0, len(y), blk):
        t0 = time.perf_counter()
        rx.push(y[a:a + blk])
        dt = time.perf_counter() - t0
        ev = rx.pull()
        if any(e["kind"] == "burst_end" for e in ev):
            end = a
        if end is not None:
            t_after += dt
    t0 = time.perf_counter()
    rx.flush()
    t_after += time.perf_counter() - t0
    return batch, t_after


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--part", choices=["validate", "latency", "awgn", "fading", "goodput", "tables"], required=True)
    p.add_argument("--frames", type=int, default=200)
    p.add_argument("--receivers", default="batch,causal,grow", help="comma list of " + ",".join(CONFIGS))
    p.add_argument("--modes", help="restrict the cells: comma list of mode names, e.g. 'QPSK 1/2,64-QAM 5/6'")
    p.add_argument("--sizes", help="restrict: user bytes, comma list")
    p.add_argument("--channels", help="restrict (fading): ray5,ray13,rice5,rice13")
    p.add_argument("--sfos", help="restrict: clock offsets in ppm, comma list")
    p.add_argument("--out", type=Path, default=OUT)
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--no-excerpts", action="store_true")
    p.add_argument("--python-decode-s", type=float, default=0.0, help="goodput: measured Python batch decode time after the burst (s)")
    add_jobs_argument(p)
    a = p.parse_args(argv)
    if a.part == "validate":
        part_validate(a)
    elif a.part == "latency":
        part_latency(a)
    elif a.part == "goodput":
        part_goodput(a)
    elif a.part == "tables":
        print(json.dumps(tables(a.out), indent=1))
    else:
        print(json.dumps(part_per(a), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

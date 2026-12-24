# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0080 items 1-3: Raspberry Pi 4 TX build model, the Pi ACK chain (CHAIN_S) with its terms, the pi4_* presets, rule A, goodput, peer mismatch.

    python3 -m analysis.pi_profile_0080 [--jobs N] [--quick] [--out DIR]

Inputs (all measured on the Pi in the product configuration, `Placement:` lines in the logs):
* TX build: `results/pi_profile_0080/board_tx_pi0080.log` (cpp/tools/run_board_tx.sh, tx_bench, core 2 SCHED_FIFO 70 alone, 11 modes x 7936 / 2048 / 512 / 64 B x 3 rates, two passes,
  median of 21); fit with the method of task 0075 (`analysis.tx_build_model_0075`: unweighted least squares, both passes, t0 + t1 x info bits + t2[rate] x symbols).
* ACK chain: `results/pi_profile_0080/board_a1_pi0080.log` (cpp/tools/run_board_a1.sh, a1_bench whole receiver, worker variant A on core 2, scan 100 ms; section a1_scan20 the same
  with --scan-ms 20 for the short bursts), the loopback of task 0079 (`results/pi_i2s_loopback_0079/`: I/O wake-up lateness, FIFO / DMA round trip).
* Decode: the Pi fit of task 0079 item 4 (`analysis.decode_model_pi_0079`, board log of task 0078, 198 cells x 2 passes, NEON and scalar).
Outputs: results.json, tables.md. The presets in tnc/hwprofile.py carry the rounded numbers of this script (tests/test_pi_profile_0080.py checks them).
"""
import argparse
import json
import random
import re
from dataclasses import replace
from pathlib import Path

import numpy as np

from analysis import ack_ready_check_0071 as C
from analysis import ack_ready_sim_0069 as S
from analysis import decode_model_0076 as M
from analysis import decode_model_pi_0079 as P79
from analysis import tx_build_model_0075 as T75
from modem.parallel import add_jobs_argument, pmap
from tnc import hwprofile
from tnc.radio_ack import run_exchange

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "pi_profile_0080"
TX_LOG = OUT / "board_tx_pi0080.log"
A1_LOG = OUT / "board_a1_pi0080.log"
DEVICE_RATE, PERIOD = 192000, 128

# ------------------------------------------------------------------ ACK chain terms that are not measured by a1_bench here (sources in the docstrings of the report)
IO_LATE_P9999_S = 0.311e-3          # task 0079 loopback, 1 h, product loads, resident decode: p99.99 0.287 ms (32-bit slots) / 0.311 ms (24-bit); the larger
FIFO_DMA_FRAMES = 53                # task 0079 loopback: largest round trip of the 1000 + 1000 starts at 192 kS/s (44 - 53 frames; `starts.csv`)
ADAPTER_GROUP_S = 0.08e-3           # RX + TX adapter group delays: design value of the filters (board-spike addendum 4 S4), the same code on both boards
SCAN_FOUND_ON_AIR_FACTOR = 2.0      # a1 cases with burst air time > 2 x scan are found by a scan while on air: their (latency - worker wall) is the hand-over alone


def a1_rows(log=A1_LOG):
    sec, rows = None, []
    for ln in Path(log).read_text().splitlines():
        if ln.startswith("#section"):
            sec = ln.split()[1]
        elif ln.startswith("RESULT "):
            d = json.loads(ln[7:])
            d["section"] = sec
            rows.append(d)
    return rows


def a1_terms(rows):
    """Per burst case of section a1 (scan 100 ms): latency (burst end in the stream -> decoded), worker wall, their difference, ACK latency, ACK after decode."""
    out = []
    for d in rows:
        if d["case"] == "idle":
            continue
        w, la, tx = d["worker"], d["latency_s"], d["tx"]
        out.append(dict(section=d["section"], case=d["case"], scan_ms=d["scan_ms"], air_ms=d["burst_air_ms"], data_ms=1e3 * la["data_mean"], data_max_ms=1e3 * la["data_max"],
                        wall_ms=w["decode_wall_ms"]["mean"], cpu_ms=w["decode_cpu_ms"]["mean"], copy_ms=w["copy_ms_mean"], queue_max_ms=w["queue_wait_ms"]["max"],
                        wait_ms=1e3 * la["data_mean"] - w["decode_wall_ms"]["mean"], ack_lat_ms=1e3 * la["ack_mean"], ack_lat_max_ms=1e3 * la["ack_max"],
                        ack_after_ms=tx["ack_after_decode_ms"]["mean"], ack_after_max_ms=tx["ack_after_decode_ms"]["max"], idle_frac=d["idle_frac"],
                        io_late_max_ms=d["io"]["max_late_ms"]))
    return out


def chain(terms):
    """The Pi CHAIN_S: the part of the ACK chain outside demodulate() and the H3-era chip delay, as a sum of terms with their sources."""
    main = [t for t in terms if t["section"] == "a1"]
    on_air = [t for t in main if t["air_ms"] > SCAN_FOUND_ON_AIR_FACTOR * t["scan_ms"]]
    hand = float(np.mean([t["wait_ms"] for t in on_air])) * 1e-3
    ack = float(np.mean([t["ack_after_ms"] for t in main])) * 1e-3
    parts = [("I2S RX period (128 frames at 192 kS/s)", PERIOD / DEVICE_RATE, "arithmetic"),
             ("I/O wake-up lateness, p99.99", IO_LATE_P9999_S, "task 0079 loopback, 1 h, product loads"),
             ("I2S FIFO / DMA round trip", FIFO_DMA_FRAMES / DEVICE_RATE, "task 0079 loopback, largest of 2000 starts"),
             ("hand-over to the decode worker (burst end + RX_PAD + 2048 samples in the stream, block granularity, copy, queue)", hand,
              f"a1_bench, mean of (latency - worker wall) over the {len(on_air)} cases found while on air"),
             ("ACK build + TX adapter proxy after the decode", ack, "a1_bench ack_after_decode, mean over all cases (the TX adapter is a proxy: not ported)"),
             ("adapter group delays RX + TX", ADAPTER_GROUP_S, "design value, board-spike addendum 4 S4"),
             ("I2S TX period", PERIOD / DEVICE_RATE, "arithmetic")]
    return dict(total_s=sum(p[1] for p in parts), parts=[dict(term=a, s=b, source=c) for a, b, c in parts],
                on_air_cases=[t["case"] for t in on_air], hand_over_range_ms=(min(t["wait_ms"] for t in on_air), max(t["wait_ms"] for t in on_air)),
                ack_after_max_ms=max(t["ack_after_max_ms"] for t in main))


# ------------------------------------------------------------------ TX build
def build_fit(log=TX_LOG):
    rows = T75.board_rows(log)
    y = np.array([r["median_ms"] for r in rows]) / 1e3
    sy = np.array([r["symbols"] for r in rows], float)
    rt = np.array([r["rate"] for r in rows])
    A = np.stack([np.ones_like(y), np.array([r["info_bits"] for r in rows], float)] + [sy * (rt == k) for k in range(3)], 1)
    c, *_ = np.linalg.lstsq(A, y, rcond=None)
    rel = (A @ c - y) / y
    w = int(np.argmax(np.abs(rel)))
    by = []
    for b in (7936, 2048, 512, 64):
        for k in range(3):
            ix = [i for i, r in enumerate(rows) if r["bytes"] == b and r["rate"] == k]
            by.append(dict(bytes=b, rate=k, rms=float(np.sqrt(np.mean(rel[ix] ** 2))), largest=float(rel[ix][np.argmax(np.abs(rel[ix]))]),
                           board_ms=(float(min(y[ix]) * 1e3), float(max(y[ix]) * 1e3))))
    p1 = np.array([r["median_ms"] for r in rows if r["pass"] == 1])
    p2 = np.array([r["median_ms"] for r in rows if r["pass"] == 2])
    return dict(t0=float(c[0]), t1=float(c[1]), t2=tuple(float(v) for v in c[2:]), n=len(rows), rms=float(np.sqrt(np.mean(rel ** 2))),
                largest=dict(rel=float(rel[w]), **{k: rows[w][k] for k in ("mode", "bytes", "rate")}), max_abs_ms=float(1e3 * np.max(np.abs(A @ c - y))),
                pass_ratio=(float((p2 / p1).min()), float((p2 / p1).max())), by_size_rate=by)


def _r5(x):
    return float(f"{x:.5g}")


# ------------------------------------------------------------------ presets (built here; tnc/hwprofile.py carries the same rounded numbers)
def presets(chain_s, bf):
    rows = P79.pi_rows()
    build = dict(build_t0_s=_r5(bf["t0"]), build_t1_s_per_bit=_r5(bf["t1"]), build_t2_s_per_symbol=tuple(_r5(v) for v in bf["t2"]))
    out, fits = {}, {}
    for k, name in (("neon", "pi4_batch_neon"), ("scalar", "pi4_batch_scalar")):
        f = M.fit(rows[k])
        fits[k] = f
        out[name] = replace(hwprofile.PROTOCOL, name=name, decode_c0_s=_r5(f["c0"] + chain_s), decode_c1_s_per_bit=_r5(f["c1"]),
                            decode_c2_s_per_symbol=tuple(_r5(v) for v in f["c2"]), ack_ready_k=hwprofile.limits.DEFAULT_ACK_READY_K,
                            ack_ready_margin_s=hwprofile.PI4_ACK_READY_MARGIN_S, **build)   # 12.5 ms since 2026-12-16 (task 0094 B)
    out["pi4_unknown_peer"] = replace(out["pi4_batch_neon"], name="pi4_unknown_peer", ack_ready_k=1.5)
    return out, fits, rows


# ------------------------------------------------------------------ goodput (clean, lossless, the exchange model of tasks 0076-0079); real peer and assumed preset separate
def real_ready(rng, real_hw):
    """ready_fn: the receiver's true time = the REAL peer's model x lognormal spread + chip delay (H3-era 7 ms) + scheduler events (M.SPREAD, M.CHIP, M.HEAVY)."""
    def ready(r_model, mode, rate, n):
        return S.draw_r(rng, real_hw.decode_ready_s(mode, rate, n), M.SPREAD, M.HEAVY, M.CHIP)
    return ready


def gp_job(a):
    assumed, real, mode, rate, n, n_ex = a
    rng = random.Random(11)
    ready = real_ready(rng, real)
    b = C.fake_burst(mode, rate, n)
    d = assumed.start_delay_s(mode, rate, n)          # the sender's own build: the Pi's (assumed profiles carry the Pi build terms here)
    tp = tc = nb = sp = 0.0
    for _ in range(n_ex):
        o = run_exchange(b, 0.0, C.Lossless, None, flag_rule=False, hw=assumed, ready_fn=ready)
        tp += o.t_end + d
        tc += o.t_end + d + o.bursts * C.OVH_EXTRA
        nb += n
        sp += o.late_acks
    return dict(kbps_prot=8 * nb / tp / 1e3, kbps_cons=8 * nb / tc / 1e3, spurious_per_ex=sp / n_ex)


def with_pi_build(hw, pi):
    return replace(hw, build_t0_s=pi.build_t0_s, build_t1_s_per_bit=pi.build_t1_s_per_bit, build_t2_s_per_symbol=pi.build_t2_s_per_symbol)


MISMATCH_CELLS = [(m, n, 0) for m in (10, 6, 0) for n in (7936, 2048, 512)]


def run(a):
    terms = a1_terms(a1_rows(a.a1_log))
    ch = chain(terms)
    bf = build_fit(a.tx_log)
    pre, fits, rows = presets(ch["total_s"], bf)
    neon, scal, unk = pre["pi4_batch_neon"], pre["pi4_batch_scalar"], pre["pi4_unknown_peer"]
    h3n, h3s, h3u = (with_pi_build(hwprofile.PRESETS[x], neon) for x in ("h3_batch_neon", "h3_batch_scalar", "h3_unknown_peer"))
    out = dict(build=bf, h3_build=dict(t0=hwprofile.H3_BATCH_NEON.build_t0_s, t1=hwprofile.H3_BATCH_NEON.build_t1_s_per_bit, t2=hwprofile.H3_BATCH_NEON.build_t2_s_per_symbol),
               a1=terms, chain=ch, h3_chain_s=S.CHAIN_S, presets={k: v.to_dict() for k, v in pre.items()},
               fits={k: dict(c0=f["c0"], c1=f["c1"], c2=list(f["c2"]), rms=f["rms"], worst=f["worst"]) for k, f in fits.items()}, rule_a={})
    for lab, hw, k in (("pi4_batch_neon", neon, "neon"), ("pi4_batch_scalar", scal, "scalar"), ("pi4_unknown_peer", unk, "neon"),
                       ("h3_batch_neon on Pi times", h3n, "neon"), ("h3_unknown_peer on Pi times", h3u, "neon"), ("h3_batch_scalar on Pi times", h3s, "scalar")):
        s = M.rule_a_summary(M.rule_a(hw, rows[k], chain_s=ch["total_s"]))
        out["rule_a"][lab] = dict(rows=s["rows"], too_short=s["too_short"], min_margin_ms=s["min_margin_ms"],
                                  worst={x: s["worst"][x] for x in ("mode", "bytes", "rate", "pass_", "measured_ms", "f_ms", "timeout_ms", "margin_ms")})
    n_ex = 300 if a.quick else 4000
    cells = P79.cells(rows["neon"])
    jobs = [(hw, neon, m, rt, n, n_ex) for (m, n, rt) in cells for hw in (neon, h3n)]
    res = pmap(gp_job, jobs, jobs=a.jobs)
    gp = {}
    for (hw, _, m, rt, n, _), r in zip(jobs, res):
        gp.setdefault(f"{m}:{n}:{rt}", {})["pi" if hw is neon else "h3"] = r
    out["goodput"] = gp
    # what the measured Pi chain costs: the same Pi decode fit with the H3 CHAIN_S (the candidate of task 0079 item 4) against the Pi CHAIN_S (matched presets)
    old = replace(neon, name="pi_chain_h3", decode_c0_s=_r5(fits["neon"]["c0"] + S.CHAIN_S))
    cjobs = [(hw, hw, m, rt, n, n_ex) for (m, n, rt) in cells for hw in (old, neon)]
    cres = pmap(gp_job, cjobs, jobs=a.jobs)
    ce = {}
    for (hw, _, m, rt, n, _), r in zip(cjobs, cres):
        ce.setdefault(f"{m}:{n}:{rt}", {})["h3_chain" if hw is old else "pi_chain"] = r
    out["chain_effect"] = ce
    pairs = [("pi4_batch_neon", neon, "H3 NEON peer", hwprofile.H3_BATCH_NEON), ("pi4_batch_neon", neon, "H3 scalar peer", hwprofile.H3_BATCH_SCALAR),
             ("pi4_unknown_peer", unk, "H3 NEON peer", hwprofile.H3_BATCH_NEON), ("pi4_unknown_peer", unk, "H3 scalar peer", hwprofile.H3_BATCH_SCALAR),
             ("h3_unknown_peer (old default)", h3u, "Pi NEON peer", neon), ("pi4_unknown_peer (new default)", unk, "Pi NEON peer", neon),
             ("matched: pi4_batch_neon", neon, "Pi NEON peer", neon), ("matched: h3_batch_neon (H3 build)", hwprofile.H3_BATCH_NEON, "H3 NEON peer", hwprofile.H3_BATCH_NEON),
             ("matched: h3_batch_scalar (H3 build)", hwprofile.H3_BATCH_SCALAR, "H3 scalar peer", hwprofile.H3_BATCH_SCALAR)]
    mjobs = [(hw, real, m, rt, n, n_ex) for (_, hw, _, real) in pairs for (m, n, rt) in MISMATCH_CELLS]
    mres = pmap(gp_job, mjobs, jobs=a.jobs)
    mm, it = [], iter(mres)
    for (lab, _, rlab, _) in pairs:
        for (m, n, rt) in MISMATCH_CELLS:
            mm.append(dict(assumed=lab, real=rlab, cell=f"{m}:{n}:{rt}", **next(it)))
    out["mismatch"] = mm
    out["n_ex"] = n_ex
    return out


# ------------------------------------------------------------------ tables
def tables(o):
    L = ["## TX build fit (Pi) against the H3 coefficients", "", "| | t0 ms | t1 ns/bit | t2 us/symbol 28.3 / 14.15 / 7.08 ksym/s | rms | largest |", "|---|---:|---:|---|---:|---|"]
    b, h = o["build"], o["h3_build"]
    L.append(f"| Pi 4 | {1e3 * b['t0']:.4f} | {1e9 * b['t1']:.2f} | {' / '.join(f'{1e6 * v:.4f}' for v in b['t2'])} | {100 * b['rms']:.1f} % | {100 * b['largest']['rel']:+.1f} % "
             f"({b['largest']['mode']}:{b['largest']['bytes']}:{b['largest']['rate']}), max abs {b['max_abs_ms']:.2f} ms |")
    L.append(f"| H3 (`_H3_BUILD`) | {1e3 * h['t0']:.4f} | {1e9 * h['t1']:.2f} | {' / '.join(f'{1e6 * v:.4f}' for v in h['t2'])} | 2.7 % | 8.8 % |")
    L += ["", "| bytes | rate | rms | largest | board ms |", "|---:|---:|---:|---:|---|"]
    L += [f"| {r['bytes']} | {r['rate']} | {100 * r['rms']:.1f} % | {100 * r['largest']:+.1f} % | {r['board_ms'][0]:.2f} - {r['board_ms'][1]:.2f} |" for r in b["by_size_rate"]]
    L += ["", "## Pi CHAIN_S (terms)", "", "| term | ms | source |", "|---|---:|---|"]
    L += [f"| {p['term']} | {1e3 * p['s']:.3f} | {p['source']} |" for p in o["chain"]["parts"]]
    L.append(f"| **sum (Pi CHAIN_S)** | **{1e3 * o['chain']['total_s']:.3f}** | H3: {1e3 * o['h3_chain_s']:.2f} ms |")
    L += ["", "## a1_bench per case (burst end -> decoded; worker on core 2)", "",
          "| section | case | air ms | data latency mean / max ms | worker wall ms | latency - wall ms | ACK latency mean / max ms | ACK after decode mean / max ms | copy ms | idle chain core |",
          "|---|---|---:|---|---:|---:|---|---|---:|---:|"]
    L += [f"| {t['section']} | {t['case']} | {t['air_ms']:.0f} | {t['data_ms']:.1f} / {t['data_max_ms']:.1f} | {t['wall_ms']:.1f} | {t['wait_ms']:.1f} | {t['ack_lat_ms']:.1f} / {t['ack_lat_max_ms']:.1f} | "
          f"{t['ack_after_ms']:.2f} / {t['ack_after_max_ms']:.2f} | {t['copy_ms']:.2f} | {t['idle_frac']:.3f} |" for t in o["a1"]]
    L += ["", "## Presets", "", "| preset | c0 ms | c1 us/bit | c2 us/symbol | k | m ms | build t0 ms / t1 ns / t2 us |", "|---|---:|---:|---|---:|---:|---|"]
    for k, p in o["presets"].items():
        L.append(f"| `{k}` | {1e3 * p['decode_c0_s']:.4f} | {1e6 * p['decode_c1_s_per_bit']:.5f} | {' / '.join(f'{1e6 * v:.3f}' for v in p['decode_c2_s_per_symbol'])} | {p['ack_ready_k']} | "
                 f"{1e3 * p['ack_ready_margin_s']:.0f} | {1e3 * p['build_t0_s']:.4f} / {1e9 * p['build_t1_s_per_bit']:.2f} / {' / '.join(f'{1e6 * v:.4f}' for v in p['build_t2_s_per_symbol'])} |")
    L += ["", "## Rule A on the 198 cells x 2 passes (receiver: Pi board time + Pi CHAIN_S)", "", "| sender's preset | rows | too short | smallest margin ms | worst cell |", "|---|---:|---:|---:|---|"]
    for k, r in o["rule_a"].items():
        w = r["worst"]
        L.append(f"| {k} | {r['rows']} | {r['too_short']} | {r['min_margin_ms']:.2f} | {w['mode']}:{w['bytes']}:{w['rate']} pass {w['pass_']} |")
    L += ["", f"## Goodput per cell, clean, kbit/s (real peer: the Pi NEON model; {o['n_ex']} exchanges; batch decode = test configuration)", "",
          "| cell (mode:bytes:rate) | cons H3 default | cons Pi | diff | prot H3 default | prot Pi | diff |", "|---|---:|---:|---:|---:|---:|---:|"]
    for c, v in o["goodput"].items():
        h3, pi = v["h3"], v["pi"]
        L.append(f"| {c} | {h3['kbps_cons']:.2f} | {pi['kbps_cons']:.2f} | {pi['kbps_cons'] - h3['kbps_cons']:+.2f} | {h3['kbps_prot']:.2f} | {pi['kbps_prot']:.2f} | {pi['kbps_prot'] - h3['kbps_prot']:+.2f} |")
    L += ["", f"## What the measured Pi chain costs: Pi decode fit with the H3 CHAIN_S {1e3 * o['h3_chain_s']:.2f} ms (task 0079 candidate) against the Pi CHAIN_S {1e3 * o['chain']['total_s']:.2f} ms, matched, clean, kbit/s", "",
          "| cell | cons, H3 chain | cons, Pi chain | diff | prot, H3 chain | prot, Pi chain | diff |", "|---|---:|---:|---:|---:|---:|---:|"]
    for c, v in o["chain_effect"].items():
        h, p = v["h3_chain"], v["pi_chain"]
        L.append(f"| {c} | {h['kbps_cons']:.2f} | {p['kbps_cons']:.2f} | {p['kbps_cons'] - h['kbps_cons']:+.2f} | {h['kbps_prot']:.2f} | {p['kbps_prot']:.2f} | {p['kbps_prot'] - h['kbps_prot']:+.2f} |")
    L += ["", "## Peer mismatch, clean, kbit/s conservative / protocol, spurious time-outs per exchange", "", "| sender assumes | real peer | cell | cons | prot | spurious |", "|---|---|---|---:|---:|---:|"]
    L += [f"| {r['assumed']} | {r['real']} | {r['cell']} | {r['kbps_cons']:.2f} | {r['kbps_prot']:.2f} | {r['spurious_per_ex']:.3f} |" for r in o["mismatch"]]
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tx-log", type=Path, default=TX_LOG)
    ap.add_argument("--a1-log", type=Path, default=A1_LOG)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--quick", action="store_true")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    o = run(a)
    (a.out / "results.json").write_text(json.dumps(o, indent=1, default=float))
    (a.out / "tables.md").write_text(tables(o))
    print("Pi CHAIN_S ms", round(1e3 * o["chain"]["total_s"], 3), "rule A too short:", {k: v["too_short"] for k, v in o["rule_a"].items()})


if __name__ == "__main__":
    main()

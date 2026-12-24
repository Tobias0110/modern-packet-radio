# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0075 item 3c: PC loopback of the whole C++ modem against the Python modem: TX build -> channel (Python models) -> RX, frame error rate and goodput.

Per case (seeded): one data frame (mode, size, channel set); the channel is drawn ONCE (CFO uniform +-5 kHz, sample-clock offset uniform +-50 ppm, lead-in, ALPINE /
STRESS Rayleigh paths from sim/cmp.py draw_channel or clean AWGN, Es/N0, the noise seed) and applied to BOTH TX bursts by analysis.synth_v1.recording (the same call, the
same seed: the noise sequence is identical; the Es used for the noise scale is the one of the Python burst info, the C++ burst is the same waveform within float32).
  Python TX (sounder.frame_v1.build_burst) and C++ TX (cpp/tools/modem_loopback.cpp tx) -> the burst waveforms are compared (relative RMS difference);
  four decodes: Python TX -> Python RX, Python TX -> C++ RX, C++ TX -> Python RX, C++ TX -> C++ RX; plus Python TX -> Python RX with the float Viterbi (the Python
  default) for reference. "Python RX" = analysis.rx_v1.receive with the INTEGER Viterbi (modem.precision.configure(viterbi=sim.viterbi_int.make_decoder()), the normative
  decoder since 2026-11-17, as analysis/demod_port_0075.py). "C++ RX" = modem_loopback rx (decimator -> BurstSearch -> Demodulator per candidate, busy rule).
  The recording is rounded to complex64 (the receivers read float32 files) and is the same file for both receivers: no front-end filter is applied to either side
  (receive() has none; see the report).
A frame is received when the header is accepted, its sequence number is the sent one, every codeword CRC passes and the CRC-32 of the user bytes equals the sent bytes.
FER = 1 - received / cases. Goodput = (1 - FER) x 8 x user bytes / exchange time, exchange time = tnc.hwprofile exchange_time_s(burst air time) of the profile
(same value for both modems; the burst air time is that of the Python burst, the C++ burst has the same length).

    python3 -m analysis.loopback_0075 --cases 200 --jobs 2 --out analysis/results/loopback_0075
    python3 -m analysis.loopback_0075 --cases 20 --jobs 2 --out <scratch>                # estimate of the run time
    python3 -m analysis.loopback_0075 --cases 2000 --jobs 54 --build-dir /work/loop0075_build --out <dir>      # sim-box
"""
import argparse
import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zlib

import numpy as np

from analysis import rx_v1 as RX
from analysis import synth_v1
from analysis.rx_port_0073 import CALL_CHARS
from modem import fec
from modem import precision as PR
from modem.olla import DESIGN_DB
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
from sim import cmp as CMP
from sim import viterbi_int as VI
from sounder import frame_v1 as F
from tnc import hwprofile
from tools.gen_cpp_tx_vectors import user_gen

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BUILD_DEFAULT = os.path.join(REPO, "cpp", "build-loop0075")
BINARY_REL = os.path.join("native-release-vext", "bin", "modem_loopback")
MODES = (0, 6, 10)          # QPSK 1/2, 16-QAM 3/4, 64-QAM 5/6
SIZES = (256, 2048, 7936)
RATE = 0                    # 28.3 ksym/s
PROFILES = ("sdr-dev", "h3_batch_neon")
GOODPUT_PROFILES = {n: hwprofile.load(n) for n in PROFILES}


def cell_list(sets):
    """(name, mode, size, scenario, esn0 or None = design threshold of the mode + offset) of the requested sets: main = clean and ALPINE at 18 dB; thr = ALPINE at the design
    threshold of the mode (+0 dB), where the frame error rate is neither 0 nor 1."""
    cells = []
    for s in sets:
        for mode in MODES:
            for size in SIZES:
                if s == "main":
                    for scen in ("clean", "ALPINE"):
                        cells.append({"set": "main", "mode": mode, "size": size, "scenario": scen, "esn0": 18.0})
                elif s == "thr":
                    cells.append({"set": "thr", "mode": mode, "size": size, "scenario": "ALPINE", "esn0": float(DESIGN_DB[fec.MODES[mode]["name"]]) + 1.0})
                else:
                    raise ValueError(f"unknown set {s!r}")
    for c in cells:
        c["key"] = f"{c['set']}/{fec.MODES[c['mode']]['name']}/{c['size']}B/{c['scenario']}/{c['esn0']:g}dB"
    return cells


def find_binary(build_dir):
    p = os.path.join(build_dir, BINARY_REL)
    if not os.path.exists(p):
        raise FileNotFoundError(f"{p} missing: python3 cpp/build.py release --build-dir {build_dir}")
    return p


# ---------------------------------------------------------------- one chunk

def _draw(rng, cell, i):
    n = int(rng.integers(1, 9))
    c = {"i": i, "seed": int(rng.integers(0, 2 ** 31)), "lead": int(rng.integers(2000, 6001)), "cfo": float(rng.uniform(-5000, 5000)), "sfo": float(rng.uniform(-50, 50)),
         "gap_ms": 20.0, "user_seed": int(rng.integers(1, 2 ** 32)), "src": "".join(CALL_CHARS[int(k)] for k in rng.integers(0, len(CALL_CHARS), n)),
         "dest": int(rng.integers(0, 65535)), "seq": int(rng.integers(0, 65536)), "sinr": int(rng.integers(0, 255)), "paths": None}
    if cell["scenario"] != "clean":
        d, a = CMP.draw_channel(np.random.default_rng(c["seed"] + 1), CMP.PROFILES[cell["scenario"]])
        c["paths"] = [(float(di * F.FS), complex(ai)) for di, ai in zip(d, a)]
    return c


def _norm_py(rec_list, c, user_crc):
    """The comparison record of a Python receive() result (list of burst dicts)."""
    out = {"found": False, "hdr_ok": False, "seq_ok": False, "pay_ok": False, "crc_ok": False, "cw_ok": None, "sinr_pay_db": None, "n_bursts": len(rec_list), "success": False}
    cand = [r for r in rec_list if r["hdr_ok"]] or rec_list
    if not cand:
        return out
    r = cand[0]
    out["found"] = True
    out["hdr_ok"] = bool(r["hdr_ok"])
    if r["hdr_ok"]:
        out["seq_ok"] = r["header"].seq == c["seq"]
        if r.get("pay_ok") is not None:
            out["pay_ok"] = bool(r["pay_ok"])
            out["cw_ok"] = [int(bool(x)) for x in r["cw_ok"]]
            out["crc_ok"] = zlib.crc32(bytes(r["payload"])) == user_crc
            v = float(r["sinr_pay_db"])
            out["sinr_pay_db"] = v if np.isfinite(v) else None
    out["success"] = bool(out["hdr_ok"] and out["seq_ok"] and out["pay_ok"] and out["crc_ok"])
    return out


def _norm_cpp(line, c, user_crc):
    out = {"found": False, "hdr_ok": False, "seq_ok": False, "pay_ok": False, "crc_ok": False, "cw_ok": None, "sinr_pay_db": None, "n_bursts": 0, "success": False}
    if "error" in line:
        out["error"] = line["error"]
        return out
    bs = line["bursts"]
    out["n_bursts"] = len(bs)
    cand = [b for b in bs if b.get("header_ok")] or bs
    if not cand:
        return out
    b = cand[0]
    out["found"] = True
    out["hdr_ok"] = bool(b["header_ok"])
    if b["header_ok"]:
        out["seq_ok"] = b["seq"] == c["seq"]
        if b["n_codewords"] and b["user_len"]:
            out["pay_ok"] = bool(b["payload_ok"])
            out["cw_ok"] = list(b["cw_ok"])
            out["crc_ok"] = b["user_crc32"] == user_crc
            out["sinr_pay_db"] = b["sinr_pay_db"]
    out["success"] = bool(out["hdr_ok"] and out["seq_ok"] and out["pay_ok"] and out["crc_ok"])
    return out


def _run_cpp(binary, args, timeout=3600):
    p = subprocess.run([binary, *args], capture_output=True, text=True, errors="replace", timeout=timeout)
    if p.returncode not in (0, 1):
        raise RuntimeError(f"modem_loopback {args[0]} rc={p.returncode}: {p.stderr[-500:]}")
    return [json.loads(x) for x in p.stdout.splitlines() if x.startswith("{")]


def _work(task):
    cell, seed, n, first, binary, tmp_dir = task
    rng = np.random.default_rng(seed)
    cases = [_draw(rng, cell, first + k) for k in range(n)]
    work = tempfile.mkdtemp(prefix="loop0075_", dir=tmp_dir)
    t0 = time.time()
    try:
        # --- TX: Python bursts, C++ bursts from one spec file
        spec, py_tx = [], []
        user_crc = []
        for c in cases:
            user = user_gen(c["user_seed"], cell["size"])
            user_crc.append(zlib.crc32(user))
            h = F.Header(type=F.TYPE_DATA, source=c["src"], dest=c["dest"], seq=c["seq"], sinr=c["sinr"])
            py_tx.append(F.build_burst(h, user, cell["mode"], F.PAYLOAD_RATES[RATE], None, 4))
            spec.append(f"c{c['i']} data {c['src']} {c['dest']} {c['seq']} 0 {c['sinr']} {cell['mode']} {RATE} {cell['size']} {c['user_seed']}\n")
        with open(os.path.join(work, "spec.txt"), "w") as f:
            f.writelines(spec)
        txinfo = _run_cpp(binary, ["tx", os.path.join(work, "spec.txt"), work])
        t_tx = time.time() - t0
        # --- recordings: the same channel realisation for both bursts
        files, recs = [], []
        tx_rel = []
        for c, (pb, pinfo), ti, uc in zip(cases, py_tx, txinfo, user_crc):
            cb = np.fromfile(os.path.join(work, f"c{c['i']}.cf32"), dtype="<c8").astype(complex)
            if len(cb) != len(pb) or ti["samples"] != len(pb) or ti["user_crc32"] != uc:
                raise RuntimeError(f"case {c['i']}: TX length / user crc mismatch (python {len(pb)}, C++ {len(cb)})")
            tx_rel.append(float(np.sqrt(np.mean(np.abs(cb - pb) ** 2) / np.mean(np.abs(pb) ** 2))))
            ys = []
            for tag, b in (("p", pb), ("c", cb)):
                y, _ = synth_v1.recording([(b, pinfo)], cell["esn0"], gap_s=c["gap_ms"] * 1e-3, lead=c["lead"], cfo_hz=c["cfo"], sfo_ppm=c["sfo"], seed=c["seed"], paths=c["paths"])
                y32 = y.astype(np.complex64)
                path = os.path.join(work, f"y{tag}{c['i']}.cf32")
                y32.astype("<c8").tofile(path)
                files.append(path)
                ys.append(y32.astype(complex))
            recs.append(ys)
        # --- C++ RX over all files of the chunk
        t1 = time.time()
        cpp_lines = {os.path.basename(l["file"]): l for l in _run_cpp(binary, ["rx", *files])}
        t_cpp = time.time() - t1
        # --- Python RX
        t2 = time.time()
        rows = []
        for c, (yp, yc), (pb, pinfo), uc, rel in zip(cases, recs, py_tx, user_crc, tx_rel):
            PR.configure(viterbi=VI.make_decoder())
            try:
                pp = _norm_py(RX.receive(yp, test_payload=False), c, uc)
                cp = _norm_py(RX.receive(yc, test_payload=False), c, uc)
            finally:
                PR.reset()
            pf = _norm_py(RX.receive(yp, test_payload=False), c, uc)   # float Viterbi (Python default), Python TX, reference
            row = {"i": c["i"], "tx_rel_rms": rel, "burst_s": len(pb) / F.FS, "py_py": pp, "py_cpp": _norm_cpp(cpp_lines[f"yp{c['i']}.cf32"], c, uc), "cpp_py": cp,
                   "cpp_cpp": _norm_cpp(cpp_lines[f"yc{c['i']}.cf32"], c, uc), "py_pyfloat": pf, "cfo": c["cfo"], "sfo": c["sfo"], "seq": c["seq"]}
            rows.append(row)
        t_py = time.time() - t2
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return {"cell": cell["key"], "rows": rows, "t_tx": t_tx, "t_cpp": t_cpp, "t_py": t_py}


# ---------------------------------------------------------------- summary

ARMS = ("py_py", "py_cpp", "cpp_py", "cpp_cpp", "py_pyfloat")


def _reason(a, b):
    """Why two decoders of the same recording disagree: the first stage where they differ."""
    if a["found"] != b["found"]:
        return "burst found by one side only"
    if a["hdr_ok"] != b["hdr_ok"]:
        return "header accepted by one side only"
    if a["cw_ok"] != b["cw_ok"]:
        return "codeword CRC pattern differs"
    return "same codeword results, other check differs (seq / user crc)"


def summarise(chunks, cells, params, wall):
    by = {c["key"]: [] for c in cells}
    tt = {"t_tx": 0.0, "t_cpp": 0.0, "t_py": 0.0}
    for ch in chunks:
        by[ch["cell"]] += ch["rows"]
        for k in tt:
            tt[k] += ch[k]
    out_cells = []
    dis_all = []
    for c in cells:
        rows = by[c["key"]]
        n = len(rows)
        if not n:
            continue
        rec = {"cell": c["key"], "set": c["set"], "mode": fec.MODES[c["mode"]]["name"], "size": c["size"], "scenario": c["scenario"], "esn0_db": c["esn0"], "cases": n,
               "burst_s": float(np.mean([r["burst_s"] for r in rows])), "tx_rel_rms_max": max(r["tx_rel_rms"] for r in rows)}
        for arm in ARMS:
            rec["fer_" + arm] = 1.0 - sum(r[arm]["success"] for r in rows) / n
        for name, (a, b) in {"py_vs_cpp_rx": ("py_py", "cpp_cpp"), "same_rec_py_tx": ("py_py", "py_cpp"), "same_rec_cpp_tx": ("cpp_py", "cpp_cpp"), "tx_effect_py_rx": ("py_py", "cpp_py"),
                             "int_vs_float_viterbi": ("py_py", "py_pyfloat")}.items():
            dis = [r for r in rows if r[a]["success"] != r[b]["success"]]
            rec["disagree_" + name] = len(dis)
            if name != "int_vs_float_viterbi":
                for r in dis:
                    dis_all.append({"cell": c["key"], "case": r["i"], "pair": name, "reason": _reason(r[a], r[b]), "a": r[a], "b": r[b]})
        # per-codeword-pattern or header-level differences even where the frame outcome agrees
        rec["cw_pattern_differs_py_vs_cpp"] = sum(r["py_cpp"]["cw_ok"] != r["py_py"]["cw_ok"] or r["py_cpp"]["hdr_ok"] != r["py_py"]["hdr_ok"] for r in rows)
        rec["goodput_kbps"] = {}
        for pn, prof in GOODPUT_PROFILES.items():
            t_ex = prof.exchange_time_s(rec["burst_s"])
            rec["goodput_kbps"][pn] = {"exchange_s": t_ex, **{arm: (1.0 - rec["fer_" + arm]) * 8 * c["size"] / t_ex / 1e3 for arm in ARMS}}
        sp = [(r["py_py"]["sinr_pay_db"], r["py_cpp"]["sinr_pay_db"]) for r in rows if r["py_py"]["sinr_pay_db"] is not None and r["py_cpp"]["sinr_pay_db"] is not None]
        rec["sinr_pay_db_abs_diff_max"] = max((abs(a - b) for a, b in sp), default=None)
        out_cells.append(rec)
    return {"params": params, "wall_seconds": round(wall, 1), "cpu_seconds": {k: round(v, 1) for k, v in tt.items()}, "cells": out_cells, "disagreements": dis_all,
            "totals": {"cases": sum(c["cases"] for c in out_cells), **{arm: sum(round((1 - c["fer_" + arm]) * c["cases"]) for c in out_cells) for arm in ARMS},
                       "disagree_py_vs_cpp_rx": sum(c["disagree_py_vs_cpp_rx"] for c in out_cells), "disagree_cross": sum(c["disagree_same_rec_py_tx"] + c["disagree_same_rec_cpp_tx"] for c in out_cells),
                       "disagree_tx_effect": sum(c["disagree_tx_effect_py_rx"] for c in out_cells), "tx_rel_rms_max": max(c["tx_rel_rms_max"] for c in out_cells)}}


def run(cells, cases, chunk, seed, jobs, binary, tmp_dir=None, cases_thr=None):
    """cases per cell; the cells of the set "thr" get cases_thr (default: the same)."""
    tasks = []
    n_of = {c["key"]: (cases_thr if c["set"] == "thr" and cases_thr else cases) for c in cells}
    seeds = iter(spawn_seeds(seed, sum((n_of[c["key"]] + chunk - 1) // chunk for c in cells)))
    for c in cells:
        n = n_of[c["key"]]
        for k in range((n + chunk - 1) // chunk):
            tasks.append((c, next(seeds), min(chunk, n - k * chunk), k * chunk, binary, tmp_dir))
    return pmap(_work, tasks, jobs=jobs)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cases", type=int, default=200, help="cases per cell")
    ap.add_argument("--cases-thr", type=int, default=None, help="cases per cell of the set thr (default: --cases)")
    ap.add_argument("--chunk", type=int, default=10)
    ap.add_argument("--seed", type=int, default=75033)
    ap.add_argument("--sets", default="main,thr")
    ap.add_argument("--only", default=None, help="substring of the cell key")
    ap.add_argument("--build-dir", default=BUILD_DEFAULT)
    ap.add_argument("--tmp-dir", default=None)
    ap.add_argument("--out", default="analysis/results/loopback_0075")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    cells = [c for c in cell_list(a.sets.split(",")) if not a.only or a.only in c["key"]]
    binary = find_binary(a.build_dir)
    t0 = time.time()
    chunks = run(cells, a.cases, a.chunk, a.seed, a.jobs, binary, a.tmp_dir, a.cases_thr)
    params = {"cases_per_cell": a.cases, "cases_per_cell_thr": a.cases_thr or a.cases, "chunk": a.chunk, "seed": a.seed, "jobs": a.jobs, "sets": a.sets, "cells": len(cells)}
    os.makedirs(a.out, exist_ok=True)
    with gzip.open(os.path.join(a.out, "raw_rows.json.gz"), "wt") as f:   # the per-case outcomes, written before the summary can fail
        json.dump(chunks, f)
    res = summarise(chunks, cells, params, time.time() - t0)
    with open(os.path.join(a.out, "results.json"), "w") as f:
        json.dump(res, f, indent=1)
    from analysis.loopback_0075_report import write_report
    write_report(res, os.path.join(a.out, "report.md"), os.path.join(a.out, "notes.md"))
    print(json.dumps(res["totals"]), f"wall {res['wall_seconds']} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())

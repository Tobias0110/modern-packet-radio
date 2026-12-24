# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0075 item 3b (last part): the C++ demodulator core (cpp/src/rx/demodulator.h: header stage with the ambiguity rounds, header decode, payload
stage with the clock grid, batch payload decode, SINR figures) against the Python receiver (analysis/rx_v1.py receive) on generated recordings.

Per case (seeded generator, built on analysis.rx_port_0073: lead-in, CFO uniform +-5 kHz (8 % up to +-12 kHz), sample-clock offset uniform +-50 ppm,
build_burst + synth_v1.recording): a data burst (modes 0..10, payload rate 0..2, 1 byte to the 7936 B maximum with few long ones), a header-only ACK burst,
two bursts, or noise only; channel clean AWGN, ALPINE or STRESS (docs/decisions/0005, one Rayleigh draw per case, sim/cmp.py draw_channel); Es/N0 of the
payload around the design threshold of its mode (-3 .. +12 dB) or, for 8 % of the cases, near the detection threshold of the header (-4 .. +4 dB).
Python: S.detect(y) (search v2) gives the candidates; rx_v1.receive(y) runs on exactly those candidates (S.detect patched to return them) with the INTEGER Viterbi
(modem.precision.configure(viterbi=sim.viterbi_int.make_decoder()): the C++ integer decoder is normative, owner 2026-11-17; the Python default is the float
Viterbi). header_stage, payload_stage and the clock grid are wrapped to record the header taps, the equalised header symbols and the 13 clock costs.
The comparison runs in the standalone program cpp/tools/demod_port_check.cpp (reads a case file written here; also built with ASan + UBSan): header fields, CRCs,
user bytes, cw_ok exactly (classified float ties excepted, cpp/tools/tie_rule.h), start / CFO / sample-clock estimate / SINR figures / equalised symbols within bounds.

    python3 -m analysis.demod_port_0075 --cases 2000 --jobs 2 --out analysis/results/demod_port_0075                          # PC (jobs = cores - 2 by default)
    python3 -m analysis.demod_port_0075 --cases 100000 --jobs 54 --build-dir /work/demod0075_build --out <dir>               # sim-box
    python3 -m analysis.demod_port_0075 --cases 300 --binary cpp/build-demod0075/native-asan-vext/bin/demod_port_check --out <dir>   # sanitizer
    python3 -m analysis.demod_port_0075 --cases 8 --chunk 4 --jobs 1 --out <scratch>                                           # smoke
Task 0092 A (b): DEMOD_PORT_DC_FIT = 0 | 1 runs both sides with the DC regressor off / on (unset: rx_v1.DC_FIT); DEMOD_PORT_RX_LINE_DBC = X adds a line at the
receiver's DC, X dBc of the bursts' mean power, random phase per case (the cases are otherwise the same).

Chunks of --chunk cases with seeds from modem.parallel.spawn_seeds (the result does not depend on --jobs); case files go to $TMPDIR (or --tmp-dir) and are deleted at once
(kept with --keep-failed DIR when a chunk has a failure). The sim-box /tmp is noexec: give --build-dir on /work there.
"""
import argparse
import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time

import numpy as np

from analysis import rx_v1 as RX
from analysis import rx_v1_sync as S
from analysis import synth_v1
from analysis.rx_port_0073 import CALL_CHARS
from analysis.tx_port_0072 import PFFFT_C, PFFFT_DIR, cpp_sources, pffft_objects
from modem import fec
from modem import precision as PR
from modem.olla import DESIGN_DB as OLLA_DESIGN_DB
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
from sim import cmp as CMP
from sim import viterbi_int as VI
from sounder import frame_v1 as F

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CPP = os.path.join(REPO, "cpp")
TOOL = os.path.join(CPP, "tools", "demod_port_check.cpp")
MAX_AIR_SAMPLES = 2.6 * F.FS          # longest payload segment of a generated case (the checker's Demodulator is created for 3 s)
Z_STORE_MAX = 6000                    # payload blocks up to this many symbols are stored for the symbol comparison
PY_STATUS = {"ok": 0, "header": 1, "truncated": 2}


def build_binary(build_dir=None):
    """-O3 build of demod_port_check (vext kernel); reused when the sources are unchanged."""
    import glob
    srcs = [TOOL] + cpp_sources()   # (task 0092: the tool reads DEMOD_PORT_DC_FIT, set by _work)
    h = hashlib.sha1()
    for f in srcs + sorted(glob.glob(os.path.join(CPP, "src", "*", "*.h"))) + sorted(glob.glob(os.path.join(CPP, "generated", "*.h"))) + [os.path.join(CPP, "tools", "tie_rule.h")] \
            + [os.path.join(PFFFT_DIR, f) for f in PFFFT_C]:
        h.update(f.encode())
        h.update(open(f, "rb").read())
    d = build_dir or os.path.join(tempfile.gettempdir(), "demod_port_0075_build")
    os.makedirs(d, exist_ok=True)
    exe = os.path.join(d, f"demod_port_check_{h.hexdigest()[:12]}")
    if not os.path.exists(exe):
        tmp = f"{exe}.{os.getpid()}.tmp"
        flags = ["-std=c++17", "-O3", "-Wall", "-Wextra", "-Wpedantic", "-Wshadow", "-Werror", "-fno-exceptions", "-fno-rtti",
                 f"-I{CPP}/src", f"-I{CPP}/generated", f"-I{CPP}/tools", f"-I{CPP}/tests", f"-I{PFFFT_DIR}", "-DMODEM_SIMD_ID=1", "-DMODEM_HAVE_VEXT"]
        objs = pffft_objects(d)
        subprocess.run(["g++", *flags, "-o", tmp, *srcs, *objs, "-lm"], check=True)
        os.replace(tmp, exe)
    return exe


# ---------------------------------------------------------------- case generator

def _payload_samples(n_user, mode, rate):
    lay = F.payload_layout(F.payload_length(n_user), fec.mode(mode))
    return (F.TRAIN_LEN + len(F.pilot_mask(lay["n_data"]))) * F.PAYLOAD_SPS[rate]


def _draw_size(rng, mode, rate, large=False):
    r = 0.99 if large else rng.random()
    n = int(rng.integers(1, 25)) if r < 0.45 else int(rng.integers(25, 301)) if r < 0.80 else int(rng.integers(301, 2049)) if r < 0.97 else int(rng.integers(4000 if large else 2049, 7937))
    while n > 1 and _payload_samples(n, mode, rate) > MAX_AIR_SAMPLES:
        n = max(1, int(n * 0.7))
    return n


def draw_case(rng, case_id, large=False):
    """large: only data bursts of 2049 .. 7936 B (the longest bursts of the frame; payload rate 0 or 1 as far as the 2.6 s limit allows)."""
    r = rng.random()
    kind = "data" if large else "noise" if r < 0.05 else "two" if r < 0.15 else "ack" if r < 0.30 else "data"
    ch = rng.random()
    scen = "clean" if ch < 0.55 else "ALPINE" if ch < 0.85 else "STRESS"
    c = {"id": case_id, "kind": kind, "scenario": scen, "seed": int(rng.integers(0, 2 ** 31)), "lead": int(rng.integers(2000, 6001)),
         "cfo": float(rng.uniform(-5000, 5000) if rng.random() < 0.92 else rng.uniform(-12000, 12000)), "sfo": float(rng.uniform(-50, 50)),
         "gap_ms": float(rng.uniform(2, 30)), "n_noise": int(rng.integers(15000, 30001)), "low_snr": bool(rng.random() < 0.08), "bursts": [],
         "cut": None}
    if kind == "data" and rng.random() < (0.0 if large else 0.04):
        c["cut"] = float(rng.uniform(0.05, 0.9))     # the recording ends inside the burst (status "truncated" when the cut falls in the payload)
    for _ in range(2 if kind == "two" else 1 if kind != "noise" else 0):
        data = kind == "data" or (kind == "two" and rng.random() < 0.6)
        mode = int(rng.integers(0, 11))
        rate = int(rng.choice([0, 1, 2], p=[0.6, 0.25, 0.15])) if not large else int(rng.choice([0, 1], p=[0.7, 0.3]))
        n = int(rng.integers(1, 9))
        b = {"data": bool(data), "mode": mode, "rate": rate, "n_user": (_draw_size(rng, mode, rate, large) if data else 0),
             "src": "".join(CALL_CHARS[int(i)] for i in rng.integers(0, len(CALL_CHARS), n)), "dest": int(rng.integers(0, 65536)), "seq": int(rng.integers(0, 65536)),
             "user_seed": int(rng.integers(0, 2 ** 32)), "ack": int(rng.integers(0, 65536)), "sinr": int(rng.integers(0, 256))}
        # Es/N0 of the payload data symbols: around the design threshold of the mode (an ACK: around the base-rate threshold)
        b["esn0"] = float(rng.uniform(-4, 4) if c["low_snr"] else OLLA_DESIGN_DB[fec.MODES[mode]["name"]] + rng.uniform(-3, 12) if data else rng.uniform(0, 14))
        c["bursts"].append(b)
    c["esn0"] = min((b["esn0"] for b in c["bursts"]), default=10.0)
    c["paths"] = None
    if scen != "clean":
        d, a = CMP.draw_channel(np.random.default_rng(c["seed"] + 1), CMP.PROFILES[scen])
        c["paths"] = [(float(di * F.FS), complex(ai)) for di, ai in zip(d, a)]
    return c


def make_recording(c):
    if c["kind"] == "noise":
        rng = np.random.default_rng(c["seed"])
        n = c["n_noise"]
        y = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
        if rng.random() < 0.5:
            a = int(rng.integers(2000, n - 4000))
            y[a:a + int(rng.integers(200, 3000))] *= float(rng.uniform(1.5, 6.0))
        return y
    bursts = []
    for b in c["bursts"]:
        if b["data"]:
            h = F.Header(type=F.TYPE_DATA, source=b["src"], dest=b["dest"], seq=b["seq"], sinr=b["sinr"])
            user = np.random.default_rng(b["user_seed"]).integers(0, 256, b["n_user"], dtype=np.uint8).tobytes()
            bursts.append(F.build_burst(h, user, b["mode"], F.PAYLOAD_RATES[b["rate"]], None, 4))
        else:
            h = F.Header(type=F.TYPE_ACK, source=b["src"], dest=b["dest"], seq=b["seq"], ack=b["ack"], sinr=b["sinr"])
            bursts.append(F.build_burst(h, None, None, F.BASE_RATE, None, 4))
    # one Es/N0 per recording (synth_v1.recording): the lowest of the bursts, so that every burst is at or above its own value
    y, _ = synth_v1.recording(bursts, c["esn0"], gap_s=c["gap_ms"] * 1e-3, lead=c["lead"], cfo_hz=c["cfo"], sfo_ppm=c["sfo"], seed=c["seed"],
                              paths=c["paths"])
    line = os.environ.get("DEMOD_PORT_RX_LINE_DBC")   # task 0092 A (b): a line at the receiver's DC (after the carrier offset), dBc of the bursts' mean power
    if line:
        p_burst = float(np.mean([np.mean(np.abs(x) ** 2) for x, _ in bursts]))
        y = y + np.sqrt(p_burst * 10 ** (float(line) / 10)) * np.exp(2j * np.pi * np.random.default_rng(c["seed"] + 7).uniform())
    if c.get("cut") is not None:
        head = c["lead"] + F.BASE_SPS * 260
        y = y[:int(head + c["cut"] * (len(y) - c["lead"] - head))]
    return y


# ---------------------------------------------------------------- Python reference and the case file

def python_receive(y, groups):
    """rx_v1.receive(y) on the given candidate groups with the integer Viterbi; returns (bursts, per-start_f logs)."""
    hs_log, cost_log, refine_log = {}, {}, {}
    cur = {"costs": None}
    orig_hs, orig_ps, orig_cgs, orig_detect, orig_refine = RX.header_stage, RX.payload_stage, RX.clock_grid_search, S.detect, S.refine

    def hs_wrap(y_, start_f, cfo):
        r = orig_hs(y_, start_f, cfo)
        if r is not None:
            hs_log[float(start_f)] = r
        return r

    def refine_wrap(y_, n0, cfo):
        r = orig_refine(y_, n0, cfo)
        refine_log[(int(n0), float(cfo))] = r
        return r

    def cgs_wrap(grid, cost, n_sym):
        vals = []

        def cost2(e):
            v = cost(e)
            vals.append(float(v))
            return v
        out = orig_cgs(grid, cost2, n_sym)
        cur["costs"] = vals
        return out

    def ps_wrap(y_, rec, h, md):
        cur["costs"] = None
        ps = orig_ps(y_, rec, h, md)
        cost_log[float(rec["start_f"])] = cur["costs"]
        return ps

    PR.configure(viterbi=VI.make_decoder())
    RX.header_stage, RX.payload_stage, RX.clock_grid_search, S.detect, S.refine = hs_wrap, ps_wrap, cgs_wrap, (lambda y_, **kw: groups), refine_wrap
    dc_remove = RX.DC_REMOVE
    RX.DC_REMOVE = False   # task 0092: the stream-side DC stage is not part of the demodulator (the checker feeds the Demodulator directly)
    try:
        bursts = RX.receive(y, test_payload=False)
    finally:
        RX.header_stage, RX.payload_stage, RX.clock_grid_search, S.detect, S.refine = orig_hs, orig_ps, orig_cgs, orig_detect, orig_refine
        RX.DC_REMOVE = dc_remove
        PR.reset()
    return bursts, hs_log, cost_log, refine_log


def _pack_expected(g, rec, hs_log, cost_log, refine_log):
    """Expected result of one group: stage_ran (a Python header stage ran for one of the cells), found (a burst in the receive() list), the burst fields."""
    stage_ran = False
    for cell in g["cells"]:
        r = refine_log.get((int(cell["n0"]), float(cell["cfo_hz"])))
        if r is not None and float(r[1]) in hs_log:
            stage_ran = True
    out = [struct.pack("<ii", int(stage_ran), int(rec is not None))]
    if rec is None:
        return b"".join(out)
    h = rec["header"]
    hs = hs_log[float(rec["start_f"])]
    pay = rec.get("pay")
    out.append(struct.pack("<qdd", int(rec["start"]), float(rec["start_f"]), float(rec["cfo_hz"])))
    out.append(struct.pack("<iiii", int(rec["hdr_ok"]), int(hs["taps"]), PY_STATUS[rec["status"]], int(pay is not None)))
    if h is not None:
        out.append(struct.pack("<10i8s", h.type, h.version, h.dest, h.seq, h.mode, h.rate, h.length, h.ack, h.sinr, h.src_ssid, h.source.encode("ascii").ljust(8)))
    else:
        out.append(struct.pack("<10i8s", *([0] * 10), b" " * 8))
    out.append(struct.pack("<dd", float(hs["sinr_train_db"]), float(rec["sinr_hdr_db"])))
    out.append(np.asarray(hs["z"], "<c8").tobytes())
    if pay is None:
        return b"".join(out)
    user = rec["payload"]
    cw = [int(bool(x)) for x in rec["cw_ok"]]
    nz = len(pay["z"]) if len(pay["z"]) <= Z_STORE_MAX else 0
    costs = cost_log.get(float(rec["start_f"]))
    costs = costs if costs is not None and len(costs) == 13 else [float("nan")] * 13
    out.append(struct.pack("<iiiiii", len(cw), int(bool(rec["pay_ok"])), int(pay["taps"]), int(pay["half"]), len(user), nz))
    out.append(struct.pack("<dddddd", float(pay["sfo_ppm"]), float(pay["nv0"]), float(pay["sinr_train_db"]), float(pay["sinr_pilot_db"]),
                           float(rec["sinr_pay_db"]), float(len(pay["z"]))))
    out.append(bytes(cw) + bytes(16 - len(cw)))
    out.append(struct.pack("<13d", *costs))
    out.append(bytes(user))
    if nz:
        out.append(np.asarray(pay["z"], "<c8").tobytes())
    return b"".join(out)


def case_bytes(c):
    """The record of one case for demod_port_check: samples (float32), the candidate groups of the search and the Python result of each group."""
    y32 = make_recording(c).astype(np.complex64)
    y = y32.astype(complex)
    groups = S.detect(y)
    err = 0
    bursts = []
    hs_log, cost_log, refine_log = {}, {}, {}
    try:
        bursts, hs_log, cost_log, refine_log = python_receive(y, groups)
    except Exception as e:   # a Python failure is reported, the case is not compared
        err = 1
        print(f"python error in case {c['id']}: {e!r}", file=sys.stderr)
    by_edge = {b["metric"]: b for b in bursts}
    out = [struct.pack("<qiiii", c["id"], len(y32), len(groups), err, 0), y32.astype("<c8").tobytes()]
    stats = {"n_samples": len(y32), "n_groups": len(groups), "python_error": err, "found": len(bursts), "pay_stage": 0, "pay_ok": 0, "hdr_ok": 0}
    for g in groups:
        cells = g["cells"]
        out.append(struct.pack("<qii", g["edge"], len(cells), 0))
        for k in range(3):
            if k < len(cells):
                out.append(struct.pack("<qdd", cells[k]["n0"], cells[k]["cfo_hz"], cells[k]["rho"]))
            else:
                out.append(struct.pack("<qdd", 0, 0.0, 0.0))
        rec = None if err else by_edge.get(g["edge"])
        if err:
            out.append(struct.pack("<ii", 0, 0))
        else:
            out.append(_pack_expected(g, rec, hs_log, cost_log, refine_log))
            if rec is not None:
                stats["hdr_ok"] += int(rec["hdr_ok"])
                stats["pay_stage"] += int("pay" in rec)
                stats["pay_ok"] += int(bool(rec.get("pay_ok")))
    return b"".join(out), stats


def _work(task):
    chunk_id, n, seed, first_id, binary, tmp_dir, keep_dir, max_samples, large = task
    # task 0092 A (b): the DC regressor on both sides alike: DEMOD_PORT_DC_FIT = 0 | 1 sets rx_v1.DC_FIT, unset keeps the Python default; the checker gets the value
    dc_env = os.environ.get("DEMOD_PORT_DC_FIT")
    if dc_env in ("0", "1"):
        RX.DC_FIT = dc_env == "1"
    env = dict(os.environ, DEMOD_PORT_DC_FIT="1" if RX.DC_FIT else "0")
    rng = np.random.default_rng(seed)
    t0 = time.time()
    cases = [draw_case(rng, first_id + i, large) for i in range(n)]
    fd, path = tempfile.mkstemp(prefix=f"demod0075_{chunk_id}_", suffix=".bin", dir=tmp_dir)
    stats = []
    with os.fdopen(fd, "wb") as f:
        for c in cases:
            b, st = case_bytes(c)
            f.write(b)
            stats.append(st)
    t_py = time.time() - t0
    t1 = time.time()
    p = subprocess.run([binary, path, "--max-listed", "20", "--max-samples", str(max_samples)], capture_output=True, text=True, env=env)
    t_cpp = time.time() - t1
    res, mism = None, []
    for line in p.stdout.splitlines():
        if line.startswith("RESULT "):
            res = json.loads(line[7:])
        elif line.startswith("MISMATCH"):
            mm = dict(kv.split("=", 1) for kv in line.split()[1:] if "=" in kv)
            mism.append({"line": line, "case": cases[int(mm["case"]) - first_id] if "case" in mm else None})
    ok = res is not None and p.returncode in (0, 1)
    if ok and res["bad_cases"] == 0:
        os.remove(path)
    elif keep_dir:
        os.makedirs(keep_dir, exist_ok=True)
        shutil.move(path, os.path.join(keep_dir, os.path.basename(path)))
    else:
        os.remove(path)
    cov = {"kinds": {}, "modes": {}, "rates": {}, "scenarios": {}, "samples": 0, "groups": 0, "found": 0, "hdr_ok": 0, "pay_stage": 0, "pay_ok": 0, "python_errors": 0, "low_snr": 0,
           "n_user_gt_2048": 0, "cfo_abs_gt5k": 0}
    for c, st in zip(cases, stats):
        cov["kinds"][c["kind"]] = cov["kinds"].get(c["kind"], 0) + 1
        cov["scenarios"][c["scenario"]] = cov["scenarios"].get(c["scenario"], 0) + 1
        for b in c["bursts"]:
            if b["data"]:
                cov["modes"][str(b["mode"])] = cov["modes"].get(str(b["mode"]), 0) + 1
                cov["rates"][str(b["rate"])] = cov["rates"].get(str(b["rate"]), 0) + 1
                cov["n_user_gt_2048"] += int(b["n_user"] > 2048)
        cov["low_snr"] += int(c["low_snr"])
        cov["cfo_abs_gt5k"] += int(abs(c["cfo"]) > 5000 and c["kind"] != "noise")
        for k in ("samples", "groups", "found", "hdr_ok", "pay_stage", "pay_ok"):
            cov[k] += st["n_samples" if k == "samples" else "n_groups" if k == "groups" else k]
        cov["python_errors"] += st["python_error"]
    return {"chunk": chunk_id, "result": res, "rc": p.returncode, "stderr": p.stderr[-2000:], "mismatches": mism, "t_py": t_py, "t_cpp": t_cpp, "coverage": cov}


def run(cases, chunk, seed, jobs, binary, tmp_dir=None, keep_dir=None, max_samples=3 * 226400 + 1464, large=False):
    n_chunks = (cases + chunk - 1) // chunk
    seeds = spawn_seeds(seed, n_chunks)
    tasks = [(i, min(chunk, cases - i * chunk), seeds[i], i * chunk, binary, tmp_dir, keep_dir, max_samples, large) for i in range(n_chunks)]
    return pmap(_work, tasks, jobs=jobs)


def _json_default(o):
    """Case records hold complex path gains (and numpy scalars): [re, im] for a complex, plain Python for numpy values."""
    if isinstance(o, (complex, np.complexfloating)):
        return [float(o.real), float(o.imag)]
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(f"Object of type {type(o).__name__} is not JSON serializable")


def _merge_max(a, b):
    return {k: max(a.get(k, 0.0), b.get(k, 0.0)) for k in set(a) | set(b)}


def summarise(chunks, params, wall):
    sums, fails, ties, mx, counts = {}, {}, {}, {}, {}
    cov = {"kinds": {}, "modes": {}, "rates": {}, "scenarios": {}, "samples": 0, "groups": 0, "found": 0, "hdr_ok": 0, "pay_stage": 0, "pay_ok": 0, "python_errors": 0, "low_snr": 0,
           "n_user_gt_2048": 0, "cfo_abs_gt5k": 0}
    errs, mism = [], []
    t_py = t_cpp = 0.0
    for c in chunks:
        r = c["result"]
        if r is None:
            errs.append({"chunk": c["chunk"], "rc": c["rc"], "stderr": c["stderr"]})
            continue
        for k in ("cases", "bad_cases", "errors", "groups", "skipped_python_error", "python_error_cpp_status", "python_error_cpp_other", "busy_groups"):
            sums[k] = sums.get(k, 0) + r.get(k, 0)
        for k, v in r.get("python_error_cpp_by_status", {}).items():   # task 0089 A.3: the C++ status of the Python-error groups, per cause
            by_st = sums.setdefault("python_error_cpp_by_status", {})
            by_st[k] = by_st.get(k, 0) + v
        for k, v in r["fails"].items():
            fails[k] = fails.get(k, 0) + v
        for k, v in r["counts"].items():
            if isinstance(v, list):
                counts[k] = [x + y for x, y in zip(counts.get(k, [0] * len(v)), v)]
            else:
                counts[k] = counts.get(k, 0) + v
        for k, (n_t, m_t, n_f) in r["ties"].items():
            a = ties.setdefault(k, [0, 0.0, 0])
            a[0] += n_t
            a[1] = max(a[1], m_t)
            a[2] += n_f
        mx = _merge_max(mx, r["max_errors"])
        mism += c["mismatches"]
        t_py += c["t_py"]
        t_cpp += c["t_cpp"]
        for k in ("samples", "groups", "found", "hdr_ok", "pay_stage", "pay_ok", "python_errors", "low_snr", "n_user_gt_2048", "cfo_abs_gt5k"):
            cov[k] += c["coverage"][k]
        for k in ("kinds", "modes", "rates", "scenarios"):
            for a, v in c["coverage"][k].items():
                cov[k][a] = cov[k].get(a, 0) + v
    n_fail = sum(fails.values())
    ok = not errs and sums.get("cases") == params["cases"] and sums.get("bad_cases", 1) == 0 and sums.get("errors", 1) == 0 and n_fail == 0
    return {"params": params, "wall_seconds": round(wall, 1), "cases_per_second": round(sums.get("cases", 0) / wall, 3) if wall else None, "cpu_seconds_python": round(t_py, 1),
            "cpu_seconds_cpp": round(t_cpp, 1), "totals": sums, "counts": counts, "fails": fails, "fail_total": n_fail, "ties": ties, "max_errors": mx, "coverage": cov, "checker_failures": errs,
            "first_mismatches": mism[:20], "pass": bool(ok)}


def report(res):
    p, t = res["params"], res["totals"]
    cnt = res["counts"]
    L = ["# C++ demodulator core against the Python receiver (task 0075 item 3b)", "",
         f"Cases: {t.get('cases', 0):,} recordings ({res['coverage']['samples']:,} samples), {t.get('groups', 0):,} candidate groups compared. Wall time {res['wall_seconds']} s "
         f"({res['cases_per_second']} cases/s on {p['jobs']} jobs; CPU Python {res['cpu_seconds_python']} s, C++ checker {res['cpu_seconds_cpp']} s). "
         f"Params {json.dumps({k: v for k, v in p.items() if k != 'binary'})}.", "",
         f"Result: **{'PASS' if res['pass'] else 'FAIL'}** (failures: {res['fail_total']}, cases with a failure: {t.get('bad_cases')}, checker errors: {t.get('errors')}).", "",
         "## Coverage", "", f"Kinds {json.dumps(res['coverage']['kinds'])}; scenarios {json.dumps(res['coverage']['scenarios'])}; payload modes {json.dumps(dict(sorted(res['coverage']['modes'].items(), key=lambda kv: int(kv[0]))))}; "
         f"rates {json.dumps(res['coverage']['rates'])}; bursts above 2048 B: {res['coverage']['n_user_gt_2048']}; low-SNR cases {res['coverage']['low_snr']}; |CFO| above 5 kHz: {res['coverage']['cfo_abs_gt5k']}.",
         f"Python bursts found {res['coverage']['found']}, headers accepted {res['coverage']['hdr_ok']}, payload stages {res['coverage']['pay_stage']}, payloads with every CRC ok {res['coverage']['pay_ok']}; "
         f"Python errors (case not compared): {res['coverage']['python_errors']}; of their {t.get('skipped_python_error', 0)} groups the C++ receiver ran too: "
         f"{t.get('python_error_cpp_status', 0)} ended in one of the five not-decodable causes (HEADER_EQ_NOT_TRAINABLE, HEADER_POSITIONS_OUTSIDE, PAYLOAD_EQ_NOT_TRAINABLE, "
         f"PAYLOAD_CLOCK_NOT_ESTIMABLE, PAYLOAD_POSITIONS_OUTSIDE; task 0089 A.3) or an erased codeword (counted as equal, a recorded deviation), "
         f"{t.get('python_error_cpp_other', 0)} in another status (listed in the checker output, not a failure). "
         f"C++ status of these groups: {json.dumps({k: v for k, v in t.get('python_error_cpp_by_status', {}).items() if v})}.", "", "Counts compared: " + json.dumps(cnt), "",
         "## Failures (any mismatch not explained by a float tie)", "", "| kind | failures |", "|---|---:|"]
    for k, v in sorted(res["fails"].items()):
        L.append(f"| {k} | {v} |")
    L += ["", "## Float ties (cpp/tools/tie_rule.h; downstream of a tie is reported, not failed)", "", "| kind | ties | largest relative difference | FAIL |", "|---|---:|---:|---:|"]
    for k, (n_t, m_t, n_f) in sorted(res["ties"].items()):
        L.append(f"| {k} | {n_t} | {m_t:.3g} | {n_f} |")
    L += ["", "## Largest errors (C++ float32 against Python float64)", "", "```", json.dumps(res["max_errors"], indent=1, sort_keys=True), "```", ""]
    for m in res["first_mismatches"][:8]:
        L.append("MISMATCH " + m["line"] + (" " + json.dumps(m["case"], default=_json_default) if m["case"] else ""))
    for x in res["checker_failures"][:3]:
        L.append("CHECKER FAILURE " + json.dumps(x))
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cases", type=int, default=2000)
    ap.add_argument("--chunk", type=int, default=10)
    ap.add_argument("--seed", type=int, default=75031)
    ap.add_argument("--out", default="analysis/results/demod_port_0075")
    ap.add_argument("--build-dir", default=None)
    ap.add_argument("--binary", default=None, help="prebuilt demod_port_check (e.g. the ASan + UBSan build of cpp/build.py)")
    ap.add_argument("--large", action="store_true", help="only data bursts of 4000 .. 7936 B (longest bursts of the frame)")
    ap.add_argument("--tmp-dir", default=None)
    ap.add_argument("--keep-failed", default=None, help="directory for the case files of chunks with a failure")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    binary = a.binary or build_binary(a.build_dir)
    t0 = time.time()
    chunks = run(a.cases, a.chunk, a.seed, a.jobs, binary, a.tmp_dir, a.keep_failed, large=a.large)
    params = {"cases": a.cases, "chunk": a.chunk, "seed": a.seed, "jobs": a.jobs, "large": a.large, "binary": os.path.basename(binary),
              "dc_fit": os.environ.get("DEMOD_PORT_DC_FIT", "1" if RX.DC_FIT else "0") == "1", "rx_line_dbc": os.environ.get("DEMOD_PORT_RX_LINE_DBC")}
    res = summarise(chunks, params, time.time() - t0)
    os.makedirs(a.out, exist_ok=True)
    text = report(res)   # first: the report is written even if results.json fails
    with open(os.path.join(a.out, "report.md"), "w") as f:
        f.write(text)
    with open(os.path.join(a.out, "results.json"), "w") as f:
        json.dump(res, f, indent=1, default=_json_default)
    print(text)
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())

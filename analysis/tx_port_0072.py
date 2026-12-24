# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0072 item 5f (i) and (ii): the C++ TX chain (cpp/src/frame/tx_frame.h, cpp/src/tx/) against the Python builder
(sounder/frame_v1.py build_burst) on random frames, bit-exact for the integer stages, within a float bound for symbols and samples.

Per case (seeded generator, 11 modes x 3 payload symbol rates, payload 1 .. 7936 B log-uniform plus edge lengths around the codeword steps,
about 10 % header-only frames and ACKs, random header fields: callsign 1-8 characters of either case, dest, seq, version, flags, SINR byte, ACK bitmap):
  * coded header bits and payload bits (the bits Python's fec.qam_map receives)       identical
  * symbols of both segments after the pilots, before the shaping (a_h x [preamble, header block], a_p x [training, payload block]) within 1e-5 of RMS
  * samples of the burst (default ramp, natural scale)                                 within 1e-5 of the RMS of the burst
  * BurstInfo (length, peaks, symbol counts, codewords)                                  equal
  * PILOT SPACING: frame v1 fixes PILOT_SPACING = 16 (no header field, build_burst has no spacing argument), so whole bursts can only be
    compared at 16. The task's spacings 8 / 16 / 32 / 72 are covered at the stage: for every case C++ insert_pilots of the data symbols (payload,
    or the header symbols of a header-only frame) at a random spacing of {8, 16, 32, 72} against Python frame_v1.insert_pilots(..., spacing).
The comparison runs in the standalone program cpp/tools/tx_port_check.cpp (reads a case file written here; also built with ASan + UBSan).

    python3 -m analysis.tx_port_0072 --cases 100000 --jobs 54 --build-dir /work/tx0072_build --out analysis/results/tx_port_0072   # sim-box
    python3 -m analysis.tx_port_0072 --cases 10000 --jobs 2 --binary cpp/build/tx5f/native-asan-vext/bin/tx_port_check --out <dir>   # sanitizer
    python3 -m analysis.tx_port_0072 --cases 30 --chunk 5 --out <scratch>                                                          # smoke

Chunks of --chunk cases with seeds from modem.parallel.spawn_seeds (result independent of --jobs); big temporary case files go to
$TMPDIR (or --tmp-dir) and are deleted at once. The sim-box /tmp is noexec: give --build-dir on /work there.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from unittest import mock

import numpy as np

from modem import fec
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
from sounder import frame_v1 as F

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CPP = os.path.join(REPO, "cpp")
TOOL = os.path.join(CPP, "tools", "tx_port_check.cpp")
N_META = 64
SPACINGS = (8, 16, 32, 72)
EDGE_LENGTHS = (1, 2, 3, 4, 5, 6, 20, 250, 491, 492, 493, 494, 495, 496, 497, 498, 499, 500, 501, 502, 991, 992, 993, 994, 995, 1000, 1488, 1489, 1490,
                1985, 1986, 2000, 3968, 3969, 4000, 7935, 7936)
CALL_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-/"
# meta layout, mirrored in cpp/tools/tx_port_check.cpp
(M_HAS_PAYLOAD, M_MODE, M_RATE, M_N_USER, M_BPS, M_SPACING, M_TYPE, M_VERSION, M_SRC_LEN) = range(9)
M_SRC = 9
(M_DEST, M_SEQ, M_ACK, M_SINR, M_SRC_SSID, M_N_HDR_BITS, M_N_PAY_BITS, M_N_BASE, M_N_PAYSYM, M_N_SPACING, M_N_SAMPLES, M_LENGTH, M_PRE_PEAK,
 M_HDR_PEAK, M_TRAIN_PEAK, M_PAY_PEAK, M_N_HEADER, M_N_TRAINING, M_N_PAYLOAD, M_N_PAYLOAD_DATA, M_N_CODEWORDS, M_SPACING_SRC, M_CASE_ID) = range(17, 40)


# ---------------------------------------------------------------- C++ binary
def cpp_sources():
    """Module sources as cpp/build.py selects them for MODEM_SIMD=vext (with cpp/generated/*.cpp, the ErrorCode name table since task 0081)."""
    out = sorted(glob.glob(os.path.join(CPP, "generated", "*.cpp")))
    for f in sorted(glob.glob(os.path.join(CPP, "src", "*", "*.cpp"))):
        b = os.path.basename(f)
        if b.endswith(".test.cpp") or b.endswith("_kernel_neon.cpp") or ("_select_" in b and not b.endswith("_select_vext.cpp")):
            continue
        out.append(f)
    return out


PFFFT_DIR = os.path.join(CPP, "third_party", "pffft")
PFFFT_C = ["pffft.c", "pffft_common.c"]


def pffft_objects(d, pic=False):
    """PFFFT (third-party C, cpp/third_party/pffft, unchanged) compiled as cpp/build.py does for the vext build:
    gcc -std=gnu11 -w, the -O3 of this driver, no -DPFFFT_SIMD_DISABLE. Objects go to d; pic=True for shared libraries."""
    objs = []
    for f in PFFFT_C:
        o = os.path.join(d, f"pffft_{os.path.splitext(f)[0]}{'_pic' if pic else ''}.o")
        cmd = ["gcc", "-std=gnu11", "-w", "-O3", *(["-fPIC"] if pic else []), f"-I{PFFFT_DIR}",
               "-c", os.path.join(PFFFT_DIR, f), "-o", o + ".tmp"]
        subprocess.run(cmd, check=True)
        os.replace(o + ".tmp", o)
        objs.append(o)
    return objs


def build_binary(build_dir=None):
    """-O3 build of tx_port_check (vext kernel) next to the sources' hash; reused when the sources are unchanged."""
    srcs = [TOOL] + cpp_sources()
    h = hashlib.sha1()
    for f in srcs + sorted(glob.glob(os.path.join(CPP, "src", "*", "*.h"))) + sorted(glob.glob(os.path.join(CPP, "generated", "*.h"))) \
            + [os.path.join(PFFFT_DIR, f) for f in PFFFT_C]:
        h.update(f.encode()); h.update(open(f, "rb").read())
    d = build_dir or os.path.join(tempfile.gettempdir(), "tx_port_0072_build")
    os.makedirs(d, exist_ok=True)
    exe = os.path.join(d, f"tx_port_check_{h.hexdigest()[:12]}")
    if not os.path.exists(exe):
        tmp = f"{exe}.{os.getpid()}.tmp"
        flags = ["-std=c++17", "-O3", "-Wall", "-Wextra", "-Wpedantic", "-Wshadow", "-Werror", "-fno-exceptions", "-fno-rtti",
                 f"-I{CPP}/src", f"-I{CPP}/generated", f"-I{CPP}/tests", f"-I{PFFFT_DIR}", "-DMODEM_SIMD_ID=1", "-DMODEM_HAVE_VEXT"]
        objs = pffft_objects(d)
        subprocess.run(["g++", *flags, "-o", tmp, *srcs, *objs, "-lm"], check=True)
        os.replace(tmp, exe)
    return exe


# ---------------------------------------------------------------- cases
def draw_length(rng):
    if rng.random() < 0.2:
        return int(EDGE_LENGTHS[rng.integers(len(EDGE_LENGTHS))])
    return int(min(7936, max(1, round(np.exp(rng.uniform(0, np.log(7936.5)))))))


def draw_case(rng, case_id):
    r = rng.random()
    kind = "data" if r < 0.90 else "ack_only" if r < 0.945 else "data_only_header" if r < 0.96 else "ack_payload"
    has_payload = kind in ("data", "ack_payload")
    n = int(rng.integers(1, 9))
    src = "".join(CALL_CHARS[int(i)] for i in rng.integers(0, len(CALL_CHARS), n))
    if rng.random() < 0.15:
        src = src.lower()
    is_ack = kind in ("ack_only", "ack_payload")
    return {"id": case_id, "kind": kind, "has_payload": has_payload, "mode": int(rng.integers(0, 11)), "rate": int(rng.integers(0, 3)),
            "n_user": draw_length(rng) if has_payload else 0, "spacing": int(SPACINGS[rng.integers(4)]), "type": F.TYPE_ACK if is_ack else F.TYPE_DATA,
            "version": 1 if rng.random() < 0.9 else int(rng.integers(0, 16)), "source": src, "dest": int(rng.integers(0, 65536)),
            "seq": int(rng.integers(0, 65536)), "ack": int(rng.integers(0, 65536)) if is_ack else 0, "sinr": int(rng.integers(0, 256)),
            "src_ssid": int(rng.integers(0, 42)), "user_seed": int(rng.integers(0, 2 ** 32))}


def expected(c):
    """Run the Python builder once with qam_map / insert_pilots recording their arguments; return the meta row and the blobs."""
    user = np.random.default_rng(c["user_seed"]).integers(0, 256, c["n_user"], dtype=np.uint8).tobytes() if c["has_payload"] else b""
    h = F.Header(type=c["type"], version=c["version"], source=c["source"], dest=c["dest"], seq=c["seq"], ack=c["ack"], sinr=c["sinr"], src_ssid=c["src_ssid"])
    qam_calls, ip_calls = [], []
    real_map, real_ip = fec.qam_map, F.insert_pilots

    def rec_map(bits, bps):
        qam_calls.append(np.asarray(bits, np.uint8).copy())
        return real_map(bits, bps)

    def rec_ip(data, bps, spacing=F.PILOT_SPACING):
        out = real_ip(data, bps, spacing)
        ip_calls.append((np.asarray(data).copy(), out))
        return out

    with mock.patch.object(fec, "qam_map", rec_map), mock.patch.object(F, "insert_pilots", rec_ip):
        x, info = F.build_burst(h, user if c["has_payload"] else None, c["mode"] if c["has_payload"] else None,
                                F.PAYLOAD_RATES[c["rate"]] if c["has_payload"] else F.BASE_RATE)
    hdr_bits = qam_calls[0]
    pay_bits = np.concatenate(qam_calls[1:]) if len(qam_calls) > 1 else np.zeros(0, np.uint8)
    a_h = F.segment_amplitude(F.BASE_SPS)
    base = a_h * np.r_[F.PREAMBLE, ip_calls[0][1]]
    if c["has_payload"]:
        md = fec.mode(c["mode"])
        bps = md["bits_per_symbol"]
        a_p = F.segment_amplitude(F.PAYLOAD_SPS[c["rate"]])
        pay = a_p * np.r_[F.TRAINING, ip_calls[1][1]]
        sp_in, src = ip_calls[1][0], 0
    else:
        bps, pay = 2, np.zeros(0, complex)
        sp_in, src = ip_calls[0][0], 1
    sp_out = F.insert_pilots(sp_in, bps, c["spacing"])
    m = np.zeros(N_META, np.int32)
    m[M_HAS_PAYLOAD] = int(c["has_payload"]); m[M_MODE] = c["mode"] if c["has_payload"] else 0; m[M_RATE] = c["rate"] if c["has_payload"] else 0
    m[M_N_USER] = len(user); m[M_BPS] = bps; m[M_SPACING] = c["spacing"]; m[M_TYPE] = c["type"]; m[M_VERSION] = c["version"]
    m[M_SRC_LEN] = len(c["source"])
    for i, ch in enumerate(c["source"]):
        m[M_SRC + i] = ord(ch)
    m[M_DEST], m[M_SEQ], m[M_ACK], m[M_SINR], m[M_SRC_SSID] = c["dest"], c["seq"], c["ack"], c["sinr"], c["src_ssid"]
    m[M_N_HDR_BITS], m[M_N_PAY_BITS], m[M_N_BASE], m[M_N_PAYSYM] = len(hdr_bits), len(pay_bits), len(base), len(pay)
    m[M_N_SPACING], m[M_N_SAMPLES], m[M_LENGTH] = len(sp_out), len(x), info["length"]
    m[M_PRE_PEAK], m[M_HDR_PEAK] = info["preamble_peak"], info["header_peak"]
    m[M_TRAIN_PEAK] = -1 if info["training_peak"] is None else info["training_peak"]
    m[M_PAY_PEAK] = -1 if info["payload_peak"] is None else info["payload_peak"]
    m[M_N_HEADER], m[M_N_TRAINING], m[M_N_PAYLOAD], m[M_N_PAYLOAD_DATA] = info["n_header"], info["n_training"], info["n_payload"], info["n_payload_data"]
    m[M_N_CODEWORDS] = len(info["codewords"]); m[M_SPACING_SRC] = src; m[M_CASE_ID] = c["id"] & 0x7FFFFFFF
    cplx = lambda a: np.asarray(a, complex).view(np.float64).astype("<f8").tobytes()  # noqa: E731
    return m.astype("<i4").tobytes() + user + hdr_bits.tobytes() + pay_bits.tobytes() + cplx(base) + cplx(pay) + cplx(sp_out) + cplx(x)


def _work(task):
    """One chunk: draw the cases, build the expected results in Python, write the case file, run the C++ checker."""
    chunk_id, n, seed, first_id, binary, tmp_dir, keep_dir = task
    rng = np.random.default_rng(seed)
    t0 = time.time()
    cases = [draw_case(rng, first_id + i) for i in range(n)]
    fd, path = tempfile.mkstemp(prefix=f"tx0072_{chunk_id}_", suffix=".bin", dir=tmp_dir)
    with os.fdopen(fd, "wb") as f:
        for c in cases:
            f.write(expected(c))
    t_py = time.time() - t0
    t1 = time.time()
    p = subprocess.run([binary, path, "--max-listed", "20"], capture_output=True, text=True)
    t_cpp = time.time() - t1
    res = None
    mism = []
    for line in p.stdout.splitlines():
        if line.startswith("RESULT "):
            res = json.loads(line[7:])
        elif line.startswith("MISMATCH"):
            mm = dict(kv.split("=", 1) for kv in line.split()[1:])
            cid = int(mm["case"])
            mism.append({"line": line, "case": {k: v for k, v in cases[cid - first_id].items()}})
    ok = res is not None and p.returncode in (0, 1)
    if ok and res["bad_cases"] == 0:
        os.remove(path)
    elif keep_dir:
        os.makedirs(keep_dir, exist_ok=True)
        os.replace(path, os.path.join(keep_dir, os.path.basename(path)))
    else:
        os.remove(path)
    cov = {"modes_rates": {f"{c['mode']}/{c['rate']}": 1 for c in cases if c["has_payload"]}, "spacings": {}, "kinds": {}}
    for c in cases:
        cov["spacings"][c["spacing"]] = cov["spacings"].get(c["spacing"], 0) + 1
        cov["kinds"][c["kind"]] = cov["kinds"].get(c["kind"], 0) + 1
    mr = {}
    for c in cases:
        if c["has_payload"]:
            mr[f"{c['mode']}/{c['rate']}"] = mr.get(f"{c['mode']}/{c['rate']}", 0) + 1
    cov["modes_rates"] = mr
    n_users = [c["n_user"] for c in cases if c["has_payload"]]
    worst = None
    if res and res["worst_samples_case"] >= 0:
        worst = next(c for c in cases if c["id"] == res["worst_samples_case"])
    return {"chunk": chunk_id, "result": res, "rc": p.returncode, "stderr": p.stderr[-2000:], "mismatches": mism, "t_py": t_py, "t_cpp": t_cpp,
            "coverage": cov, "n_user_min": min(n_users) if n_users else None, "n_user_max": max(n_users) if n_users else None, "worst_case": worst}


# ---------------------------------------------------------------- run, report
def run(cases, chunk, seed, jobs, binary, tmp_dir=None, keep_dir=None):
    n_chunks = (cases + chunk - 1) // chunk
    seeds = spawn_seeds(seed, n_chunks)
    tasks = [(i, min(chunk, cases - i * chunk), seeds[i],
              i * chunk, binary, tmp_dir, keep_dir) for i in range(n_chunks)]
    return pmap(_work, tasks, jobs=jobs)


def summarise(chunks, params, wall):
    tot = {k: 0 for k in ("cases", "payload_cases", "header_only_cases", "bad_cases", "header_bits", "payload_bits", "samples")}
    cats = {}
    mx = {k: 0.0 for k in ("max_rel_base_symbols", "max_rel_payload_symbols", "max_rel_pilot_stage", "max_rel_samples")}
    worst, mism, errs = None, [], []
    cov_mr, cov_sp, cov_k = {}, {}, {}
    t_py = t_cpp = 0.0
    nmin, nmax = None, None
    for c in chunks:
        r = c["result"]
        if r is None:
            errs.append({"chunk": c["chunk"], "rc": c["rc"], "stderr": c["stderr"]})
            continue
        for k in tot:
            tot[k] += r[k]
        for k, v in r["mismatches"].items():
            cats[k] = cats.get(k, 0) + v
        for k in mx:
            if r[k] > mx[k] or r[k] != r[k]:
                mx[k] = r[k]
                if k == "max_rel_samples":
                    worst = c["worst_case"]
        mism += c["mismatches"]
        t_py += c["t_py"]; t_cpp += c["t_cpp"]
        for src, dst in ((c["coverage"]["modes_rates"], cov_mr), (c["coverage"]["spacings"], cov_sp), (c["coverage"]["kinds"], cov_k)):
            for k, v in src.items():
                dst[str(k)] = dst.get(str(k), 0) + v
        if c["n_user_min"] is not None:
            nmin = c["n_user_min"] if nmin is None else min(nmin, c["n_user_min"])
            nmax = c["n_user_max"] if nmax is None else max(nmax, c["n_user_max"])
    ok = not errs and tot["bad_cases"] == 0 and tot["cases"] == params["cases"] and all(v == 0 for v in cats.values())
    return {"params": params, "wall_seconds": round(wall, 1), "cases_per_second": round(tot["cases"] / wall, 2) if wall else None,
            "cpu_seconds_python": round(t_py, 1), "cpu_seconds_cpp": round(t_cpp, 1), "totals": tot, "mismatch_categories": cats,
            "largest_relative_errors": mx, "worst_samples_case": worst, "coverage": {"mode_rate": cov_mr, "pilot_spacing": cov_sp, "kinds": cov_k,
            "payload_bytes_min": nmin, "payload_bytes_max": nmax}, "checker_failures": errs, "first_mismatches": mism[:20], "pass": bool(ok)}


def report(res):
    p, t = res["params"], res["totals"]
    L = ["# C++ TX chain against the Python builder (task 0072 item 5f, parts i and ii)", "",
         f"Bursts: {t['cases']:,} ({t['payload_cases']:,} with payload, {t['header_only_cases']:,} header-only / ACK), {t['payload_bits']:,} payload and "
         f"{t['header_bits']:,} header coded bits, {t['samples']:,} samples compared. Wall time {res['wall_seconds']} s "
         f"({res['cases_per_second']} bursts/s on {p['jobs']} jobs; CPU Python {res['cpu_seconds_python']} s, C++ checker {res['cpu_seconds_cpp']} s). "
         f"Params {json.dumps({k: v for k, v in p.items() if k not in ('binary',)})}.", "",
         f"Result: **{'PASS' if res['pass'] else 'FAIL'}**: bursts with any mismatch {t['bad_cases']}.", "",
         "| stage | mismatching bursts |", "|---|---|"]
    for k, v in res["mismatch_categories"].items():
        L.append(f"| {k} | {v} |")
    e = res["largest_relative_errors"]
    L += ["", "Largest errors relative to the RMS of the compared array (bound 1e-5): " + ", ".join(f"{k[8:]} {v:.3g}" for k, v in e.items()) + ".", "",
          "Integer stages (coded header bits, coded payload bits, BurstInfo) are compared exactly; symbols and samples are float32 against Python float64.", "",
          "## What is compared and what is not", "",
          "- Whole bursts only at pilot spacing 16: frame v1 fixes PILOT_SPACING = 16 (no header field, `build_burst` has no spacing argument). The random pilot "
          "spacings 8 / 16 / 32 / 72 are covered at the stage: in every case C++ `insert_pilots` of the data symbols (payload, or the header symbols of a "
          "header-only frame) at a random spacing against Python `frame_v1.insert_pilots(..., spacing=...)`.",
          f"- Payload lengths {res['coverage']['payload_bytes_min']} .. {res['coverage']['payload_bytes_max']} B (about 20 % edge lengths at the codeword steps, the rest "
          "log-uniform), all 11 modes at all 3 payload symbol rates, random header fields (callsign of 1-8 characters in either case, dest, seq, version, flags, "
          "SINR byte, ACK bitmap).", ""]
    L += ["Cases per pilot spacing: " + ", ".join(f"{k}: {v}" for k, v in sorted(res["coverage"]["pilot_spacing"].items(), key=lambda kv: int(kv[0]))) + ".",
          "Cases per kind: " + ", ".join(f"{k}: {v}" for k, v in sorted(res["coverage"]["kinds"].items())) + ".",
          f"Mode / rate combinations covered: {len(res['coverage']['mode_rate'])} of 33 (smallest count {min(res['coverage']['mode_rate'].values()) if res['coverage']['mode_rate'] else 0}).", ""]
    if res["worst_samples_case"]:
        L.append("Case with the largest sample error: " + json.dumps(res["worst_samples_case"]))
    for m in res["first_mismatches"][:5]:
        L.append("MISMATCH " + m["line"] + " " + json.dumps(m["case"]))
    for x in res["checker_failures"][:3]:
        L.append("CHECKER FAILURE " + json.dumps(x))
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cases", type=int, default=100000)
    ap.add_argument("--chunk", type=int, default=20)
    ap.add_argument("--seed", type=int, default=72005)
    ap.add_argument("--out", default="analysis/results/tx_port_0072")
    ap.add_argument("--build-dir", default=None)
    ap.add_argument("--binary", default=None, help="prebuilt tx_port_check (e.g. the ASan + UBSan build of cpp/build.py)")
    ap.add_argument("--tmp-dir", default=None)
    ap.add_argument("--keep-failed", default=None, help="directory for the case files of chunks with a mismatch")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    binary = a.binary or build_binary(a.build_dir)
    t0 = time.time()
    chunks = run(a.cases, a.chunk, a.seed, a.jobs, binary, a.tmp_dir, a.keep_failed)
    params = {"cases": a.cases, "chunk": a.chunk, "seed": a.seed, "jobs": a.jobs, "binary": os.path.basename(os.path.dirname(os.path.dirname(binary))) or binary}
    res = summarise(chunks, params, time.time() - t0)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "results.json"), "w") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(a.out, "report.md"), "w") as f:
        f.write(report(res))
    print(report(res))
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Criterion A1 (task 0062 item 2a): receiver load for conforming traffic, i.e. data burst and its radio ACK in alternation.

exchange = data burst + 53.25 ms (tnc.airtime: TA_S 14.2 ms + ACK_S 39.05 ms). The receiver is assumed to hear and decode BOTH bursts
of every exchange (worst case for one receive channel). Load per second = gated idle search (runs all the time) + resampler
+ (CPU of the data burst + CPU of the ACK) / exchange time. Sensitivity line: the share of airtime carrying the data burst doubled
(collisions, retries; capped at 1), the ACK share as before.
Burst CPU: parse_results.burst_model (matched filter over all samples, 50 trainings, 3 equaliser applications, demap, Viterbi
NEON) with the real frame v1 burst length (tnc.airtime.burst_s, header at the base rate included).
ACK CPU: ESTIMATED, not measured: the same model for a header-only burst (preamble + header symbols, HEADER_BYTES info bits, 39 ms,
50 trainings, conservative: the ACK does not need the payload training search).
Task 0063 item 1a: --scalar computes A1 with the scalar Viterbi, the scalar fused filter and the scalar resampler. Fed with the
results of the cross-scalar build (-mfpu=vfpv4, no NEON at all) it is the fully scalar case; fed with a NEON build's results it is
"scalar source, NEON PFFFT and auto-vectorisation allowed".
Usage: python3 cpp-spike/a1_exchange.py RESULTS.txt [--scalar] [--markdown OUT.md]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import parse_results as P  # noqa: E402
import tnc.airtime as A  # noqa: E402
from modem import fec  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402

SIZES = (1, 64, 250, 2048, 7936)        # 1 B = smallest allowed data burst (payload_length(1) = 5 B, one codeword)
SECTION6 = (("64-QAM 5/6", 0), ("16-QAM 3/4", 1), ("QPSK 1/2", 2))
EXCHANGE_EXTRA_S = A.TA_S + A.ACK_S     # 53.25 ms


def data_burst(n_user, mode, rate):
    md = fec.mode(mode)
    n_data = F.payload_layout(F.payload_length(n_user), md)["n_data"]
    n_pay = len(F.pilot_mask(n_data))
    syms = F.PREAMBLE_LEN + A.HDR_SYMS + F.TRAIN_LEN + n_pay
    bits = 8 * (F.payload_length(n_user) + F.HEADER_BYTES)
    return {"symbols": syms, "info_bits": bits, "air_s": A.burst_s(n_user, mode, rate), "trainings": 50, "eq_applications": 3}


def ack_burst():
    return {"symbols": F.PREAMBLE_LEN + A.HDR_SYMS, "info_bits": 8 * F.HEADER_BYTES, "air_s": A.ACK_S,
            "trainings": 50, "eq_applications": 3}


def swap_kernel(res, neon, kernel, mode="single"):
    """Task 0063 item 1a: replace ONE scalar kernel of a scalar results set by its NEON measurement from a NEON build
    (kernel: viterbi, fused (the 125-tap 4:1 fused channel filter of the gated idle second), mf (the 81-tap burst matched
    filter)). Returns a new results dict; the substituted record is put first so that find() takes it."""
    def rec(bench, var, param, **kw):
        return dict(bench=bench, variant=var, param=param, mode=mode, **kw)
    if kernel == "viterbi":
        r = P.find(neon, "pipeline", "i16_neon", "viterbi_64000", mode, "rate")
        new = [rec("pipeline", "i16_scalar", "viterbi_64000", rate=r)]
    elif kernel == "fused":
        idle = P.find(res, "pipeline", "pffft_fused_gateB", "idle_second", mode)
        fs = P.find(res, "pipeline", "pffft_fused_gateB", "idle_fused_chfilter_125tap_4to1", mode)
        fn = P.find(neon, "pipeline", "pffft_fusedneon_gateB", "idle_fused_chfilter_125tap_4to1", mode)
        new = [rec("pipeline", "pffft_fused_gateB", "idle_second", median_s=idle - fs + fn)]
    elif kernel == "mf":
        r = P.find(neon, "pipeline", "neon_or_blocked", "burst_mf81", mode, "rate")
        new = [rec("pipeline", "neon_or_blocked", "burst_mf81", rate=r)]
    else:
        raise SystemExit("unknown kernel " + kernel)
    if None in [v for d in new for v in d.values()]:
        raise SystemExit("NEON results lack the %s kernel" % kernel)
    out = dict(res)
    out["meas"] = new + res["meas"]
    return out


def compute(res, mode="single", scalar=False):
    idle = None
    vit = "i16_scalar" if scalar else "i16_neon"
    for var in (("pffft_fused_gateB",) if scalar else ("pffft_fusedneon_gateB", "pffft_fused_gateB")):
        idle = P.find(res, "pipeline", var, "idle_second", mode)  # NEON fused filter (task 0062 item 4a) when measured
        if idle is not None:
            break
    rs = P.find(res, "tx", "scalar", "resample_192_to_226k4", mode)
    if not scalar:
        rs = P.find(res, "tx", "neon", "resample_192_to_226k4", mode) or rs
    ack = P.burst_model(res, mode, ack_burst(), vit)
    if None in (idle, rs, ack):
        raise SystemExit("results lack the gated idle second, the resampler or the %s Viterbi" % vit)
    rows = []
    for md in fec.MODES:
        for rate in range(len(F.PAYLOAD_RATES)):
            for n in SIZES:
                b = data_burst(n, md["name"], rate)
                cpu = P.burst_model(res, mode, b, vit)
                ex = b["air_s"] + EXCHANGE_EXTRA_S
                base = idle + rs
                load = base + (cpu + ack) / ex
                share = min(1.0, 2 * b["air_s"] / ex)
                sens = base + share * cpu / b["air_s"] + ack / ex
                rows.append({"mode": md["name"], "ksym_s": F.PAYLOAD_RATES[rate] / 1e3, "bytes": n,
                             "air_ms": b["air_s"] * 1e3, "cpu_ms": cpu * 1e3, "exchange_ms": ex * 1e3,
                             "load": load, "load_sensitivity": sens,
                             "section6": (md["name"], rate) in SECTION6})
    return {"viterbi": vit, "idle_gateB": idle, "resampler": rs, "ack_cpu_ms_estimated": ack * 1e3, "rows": rows}


def markdown(r):
    out = ["| mode | ksym/s | user B | burst air ms | burst CPU ms | exchange ms | A1 load | sensitivity (data share x2) |",
           "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for x in r["rows"]:
        if x["section6"]:
            out.append("| %s | %.2f | %d | %.1f | %.1f | %.1f | %.3f | %.3f |" % (
                x["mode"], x["ksym_s"], x["bytes"], x["air_ms"], x["cpu_ms"], x["exchange_ms"], x["load"], x["load_sensitivity"]))
    w = max(r["rows"], key=lambda x: x["load"])
    ws = max(r["rows"], key=lambda x: x["load_sensitivity"])
    out.append("")
    out.append("Base (all the time): gated idle search %.3f + resampler %.3f core; ACK decode %.2f ms per exchange (estimated)." % (
        r["idle_gateB"], r["resampler"], r["ack_cpu_ms_estimated"]))
    out.append("Maximum over all %d mode x rate x size cases: A1 **%.3f** (%s, %.2f ksym/s, %d B); sensitivity **%.3f** (%s, %.2f ksym/s, %d B)." % (
        len(r["rows"]), w["load"], w["mode"], w["ksym_s"], w["bytes"], ws["load_sensitivity"], ws["mode"], ws["ksym_s"], ws["bytes"]))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("results", nargs="+")
    ap.add_argument("--scalar", action="store_true", help="scalar Viterbi, scalar fused filter, scalar resampler")
    ap.add_argument("--swap", action="append", default=[], metavar="KERNEL=NEON_RESULTS",
                    help="with --scalar: take ONE kernel (viterbi, fused, mf) from a NEON build's results (repeatable)")
    ap.add_argument("--markdown")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    res = P.merge([P.parse_file(p) for p in a.results])
    for sw in a.swap:
        k, f = sw.split("=", 1)
        res = swap_kernel(res, P.parse_file(f), k)
    r = compute(res, scalar=a.scalar)
    md = markdown(r)
    print(md)
    if a.markdown:
        open(a.markdown, "w").write(md + "\n")
    if a.json:
        json.dump(r, open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()

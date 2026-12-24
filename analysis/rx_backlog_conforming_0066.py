# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0066 item 5 (part): largest receive backlog that conforming traffic reaches (A1 pattern, NEON per-stage times).

Reuses cpp-spike/a1_exchange.py (compute, data_burst) and the board results of 2026-11-08 (the files behind A1 0.426).
Model: input arrives 1 s/s. One core. Work: base = gated idle search + resampler per second of input (always running on the arriving
input, NOT gated off during bursts: conservative); decode jobs have priority over the base work. Backlog = input received - input
that has passed the base stage. Pattern: burst, ACK, burst, ACK ... back to back (exchange = burst + 53.25 ms, ACK after TA/2).
Decode models: "whole" = the burst decode (cpu from burst_model) starts when the burst has ended; "stream" = decoded codeword by
codeword while the burst arrives: (cpu - tail) spread over the air time, the tail codeword (TAIL_S, performance-budget item 3) at
the end. ACK decode (estimated, a1_exchange) is released at the end of the ACK. "retry" pattern (whole decode): burst, burst, ACK
(data share x2, the sensitivity line).
Limits: DEFAULT = bursts of at most 3 s and 7936 B (native-protocol); GRID = the A1 sizes up to 7936 B regardless of air time.
Usage: python3 analysis/rx_backlog_conforming_0066.py
"""
import json
import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "cpp-spike"))
import a1_exchange as X  # noqa: E402
import parse_results as P  # noqa: E402
import tnc.airtime as A  # noqa: E402
from modem import fec  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402

RES = [os.path.join(ROOT, "cpp-spike/results", f) for f in ("results-20261108-184305.txt", "results-20261108-simd062.txt")]
TAIL_S = 6.1e-3
DT = 1e-3
CAPS = (1.0, 0.5, 0.3)
MAX_AIR_S, MAX_BYTES = 3.0, 7936


def simulate(base, air, cpu, ack_cpu, pattern, streaming, n_cycles=6):
    """Returns peak backlog (s) over all cycles."""
    ta = A.TA_S / 2
    seq = []  # (kind, start, end, cpu)
    t = 0.0
    for _ in range(n_cycles):
        for _d in range(2 if pattern == "retry" else 1):
            seq.append(("d", t, t + air, cpu)); t += air + ta
        seq.append(("a", t, t + A.ACK_S, ack_cpu)); t += A.ACK_S + ta
    arrived = processed = pend = peak = 0.0
    for i in range(int(t / DT) + 1):
        t0, t1 = i * DT, (i + 1) * DT
        for (kind, s, e, c) in seq:
            if kind == "d" and streaming:
                ov = max(0.0, min(t1, e) - max(t0, s))
                pend += (c - TAIL_S) * ov / (e - s)
                if t0 < e <= t1:
                    pend += TAIL_S
            elif t0 < e <= t1:
                pend += c
        use = min(pend, DT); pend -= use
        arrived += DT
        processed = min(arrived, processed + (DT - use) / base)
        peak = max(peak, arrived - processed)
    return peak


def max_bytes_in(air_max, mode, rate):
    lo, hi = 1, MAX_BYTES
    if A.burst_s(hi, mode, rate) <= air_max:
        return hi
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if A.burst_s(mid, mode, rate) <= air_max:
            lo = mid
        else:
            hi = mid
    return lo


def main():
    res = P.merge([P.parse_file(p) for p in RES])
    r = X.compute(res)
    base = r["idle_gateB"] + r["resampler"]
    ack = r["ack_cpu_ms_estimated"] / 1e3
    out = {"base_core": base, "ack_cpu_ms": ack * 1e3, "tail_s": TAIL_S, "a1_max_grid": max(x["load"] for x in r["rows"]),
           "sens_max_grid": max(x["load_sensitivity"] for x in r["rows"]), "rows": []}
    for md in fec.MODES:
        for rate in range(len(F.PAYLOAD_RATES)):
            sizes = {n: "grid" for n in X.SIZES}
            sizes.setdefault(max_bytes_in(MAX_AIR_S, md["name"], rate), "3s")
            for n, tag in sorted(sizes.items()):
                b = X.data_burst(n, md["name"], rate)
                cpu = P.burst_model(res, "single", b, "i16_neon")
                air = b["air_s"]
                ex = air + X.EXCHANGE_EXTRA_S
                row = {"mode": md["name"], "ksym_s": F.PAYLOAD_RATES[rate] / 1e3, "bytes": n, "air_ms": air * 1e3,
                       "cpu_ms": cpu * 1e3, "a1": base + (cpu + ack) / ex, "within_default": air <= MAX_AIR_S + 1e-9}
                for name, pat, st in (("whole", "a1", False), ("stream", "a1", True), ("whole_retry", "retry", False)):
                    row["peak_ms_" + name] = simulate(base, air, cpu, ack, pat, st) * 1e3
                out["rows"].append(row)
    summ = {}
    for scope, filt in (("default_3s", lambda x: x["within_default"]), ("grid_all", lambda x: True)):
        for k in ("whole", "stream", "whole_retry"):
            w = max((x for x in out["rows"] if filt(x)), key=lambda x: x["peak_ms_" + k])
            pk = w["peak_ms_" + k]
            summ[scope + "/" + k] = {"peak_ms": pk, "case": "%s %.2f ksym/s %d B" % (w["mode"], w["ksym_s"], w["bytes"]),
                                     "margin_ms": {str(c): c * 1e3 - pk for c in CAPS}, "ratio": {str(c): c * 1e3 / pk for c in CAPS}}
    out["summary"] = summ
    pm = {}
    for x in out["rows"]:
        if x["within_default"]:
            m = pm.setdefault(x["mode"], {"whole": 0, "stream": 0, "whole_retry": 0, "a1": 0})
            for k in ("whole", "stream", "whole_retry"):
                m[k] = max(m[k], x["peak_ms_" + k])
            m["a1"] = max(m["a1"], x["a1"])
    out["per_mode_default"] = pm
    d = os.path.join(ROOT, "analysis/results/rx_backlog_conforming_0066")
    os.makedirs(d, exist_ok=True)
    json.dump(out, open(os.path.join(d, "results.json"), "w"), indent=1)
    print("base %.3f core, ACK %.1f ms, A1 max grid %.3f, sens %.3f; max A1 incl 3s sizes %.3f" % (
        base, ack * 1e3, out["a1_max_grid"], out["sens_max_grid"], max(x["a1"] for x in out["rows"])))
    for k, v in summ.items():
        print(k, "%.0f ms" % v["peak_ms"], v["case"], {c: "%+.0f ms (x%.2f)" % (v["margin_ms"][c], v["ratio"][c]) for c in v["margin_ms"]})
    for m, v in pm.items():
        print("%-11s whole %5.0f stream %5.0f retry %5.0f ms  A1max %.3f" % (m, v["whole"], v["stream"], v["whole_retry"], v["a1"]))


if __name__ == "__main__":
    main()

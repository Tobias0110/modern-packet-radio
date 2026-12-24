#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Parse a results file of cpp-spike/run_board.sh, print the tables of task 0035 and compare each
measured number with docs/cpp-port/performance-budget.json (pass / fail).

Usage: parse_results.py RESULTS.txt [MORE.txt ...] [--budget FILE] [--markdown OUT.md] [--strict]
Exit status: 0, or 1 with --strict if any budget criterion fails (or cannot be evaluated).
Throwaway spike tool: the budget numbers belong to the owner, this script only reads them.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_BUDGET = os.path.join(HERE, "..", "docs", "cpp-port", "performance-budget.json")


def parse_file(path):
    """-> dict(info={}, compile=[(name, seconds, rss_kb)], disasm=[dict], meas=[dict], errors=[str])"""
    res = {"info": {}, "compile": [], "disasm": [], "meas": [], "errors": []}
    with open(path, encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            line = raw.rstrip("\n")
            if not line.strip():
                continue
            if line.startswith("{"):
                try:
                    res["meas"].append(json.loads(line))
                except json.JSONDecodeError:
                    res["errors"].append("bad json line: " + line[:80])
            elif line.startswith("#info "):
                key, _, val = line[6:].partition(": ")
                res["info"][key.strip()] = val.strip()
            elif line.startswith("#compile "):
                parts = line.split()
                # "#compile [cross:] name secs rss"
                cross = parts[1] == "cross:"
                name = parts[2] if cross else parts[1]
                rest = parts[3:] if cross else parts[2:]
                try:
                    secs = float(rest[0])
                    rss = float(rest[1]) if len(rest) > 1 else 0.0
                except (ValueError, IndexError):
                    secs, rss = float("nan"), 0.0
                res["compile"].append({"name": name, "seconds": secs, "rss_kb": rss,
                                       "route": "cross" if cross else "native",
                                       "skipped": rest[:1] == ["skipped"]})
            elif line.startswith("#disasm "):
                parts = line.split()
                if len(parts) >= 4 and "=" in parts[-1]:
                    d = {"variant": parts[1], "func": parts[2]}
                    for kv in parts[3:]:
                        k, _, v = kv.partition("=")
                        d[k] = int(v) if v.isdigit() else v
                    res["disasm"].append(d)
            elif line.startswith("#error"):
                res["errors"].append(line)
    return res


def find(res, bench, variant=None, param=None, mode="single", key="median_s"):
    for m in res["meas"]:
        if m.get("bench") != bench or m.get("mode") != mode:
            continue
        if variant is not None and m.get("variant") != variant:
            continue
        if param is not None and m.get("param") != param:
            continue
        if key in m:
            return m[key]
    return None


def _rate(res, bench, variant, param, mode="single"):
    return find(res, bench, variant, param, mode, "rate")


def pipeline(res, param, mode="single", variants=("pffft", "naive_radix2", "neon_or_blocked", "scalar",
                                                   "i16_scalar", "proxy")):
    for v in variants:
        t = find(res, "pipeline", v, param, mode)
        if t is not None:
            return t
    return None


# ---------------------------------------------------------------- metrics

def idle_second(res, mode):
    """seconds of CPU per second of noise input, FFT library preferred (PFFFT), else naive."""
    for v in ("pffft", "naive_radix2"):
        t = find(res, "pipeline", v, "idle_second", mode)
        if t is not None:
            return t, v
    return None, None


def burst_model(res, mode, burst, viterbi="i16_scalar"):
    """CPU seconds to decode one burst. burst: dict(symbols, info_bits, air_s, trainings, eq_applications);
    viterbi: "i16_scalar" or "i16_neon" (task 0061)."""
    mf = _rate(res, "pipeline", "neon_or_blocked", "burst_mf81", mode)
    tr = find(res, "pipeline", "scalar", "train_64x15", mode)
    ea = _rate(res, "pipeline", "scalar", "eq_apply_15tap", mode)
    dm = _rate(res, "pipeline", "scalar", "demap64", mode)
    vt = _rate(res, "pipeline", viterbi, "viterbi_64000", mode)
    if None in (mf, tr, ea, dm, vt):
        return None
    samples = burst["air_s"] * 226400.0
    return (samples / mf + burst["trainings"] * tr + burst["eq_applications"] * burst["symbols"] / ea
            + burst["symbols"] / dm + burst["info_bits"] / vt)


def compute_metrics(res, budget, mode="single"):
    m = {}
    t, fft = idle_second(res, mode)
    if t is not None:
        m["idle_core_fraction"] = t  # per 1 s of input
        m["_idle_fft_variant"] = fft
    b = find(res, "pipeline", "proxy", "burst_7936B_64qam56", mode)
    if b is not None:
        m["burst_decode_ms"] = b * 1e3
    tail = find(res, "pipeline", "proxy", "tail_codeword_500B", mode)
    if tail is not None:
        m["end_of_burst_to_kiss_ms"] = tail * 1e3
    if b is not None and t is not None:
        air = budget["reference_burst"]["air_s"]
        m["receiver_cores"] = t + b / air  # idle search plus back-to-back bursts of this kind (100 % occupancy)
    v = _rate(res, "viterbi", "i16_scalar", "k7_64states", mode)
    if v is not None:
        m["viterbi_i16_steps_per_s"] = v
    f = None
    for var in ("real125_neon", "real125_blocked", "real125_scalar"):
        f = _rate(res, "fir", var, "125taps", mode)
        if f is not None:
            m["_fir125_variant"] = var
            break
    if f is not None:
        m["fir125_samples_per_s"] = f
    # ---- section 5 criteria (task 0061)
    ung = load_table(res, budget, mode, gated=False)
    if any("load_with_idle" in r for r in ung):
        m["rx_load_max_ungated"] = max(r.get("load_with_idle", r["load"]) for r in ung)
    gat = load_table(res, budget, mode, gated=True)
    if any("load_with_idle" in r for r in gat):
        m["rx_load_max_gated"] = max(r.get("load_with_idle", r["load"]) for r in gat)
    cmode = "concurrent" if mode == "single" else mode
    ratio = find(res, "concurrent", "ratio", "concurrent_over_alone_cpu", cmode, "value")
    if ratio is not None:
        m["rx_concurrent_over_alone"] = ratio
    rxc = find(res, "concurrent", "concurrent", "rx_cpu_per_s_of_input", cmode, "value")
    txl = find(res, "concurrent", "tx", "load_at_100pct_occupancy", cmode, "value")
    if rxc is not None and txl is not None:
        m["rx_plus_tx_cores"] = rxc + txl
    # task 0063 item 3a: TX adapter 226.4 -> 192 kS/s (scalar), core fraction = seconds per second of output; concurrent with the adapter
    ad = find(res, "tx", "scalar", "resample_226k4_to_192", mode)
    if ad is not None:
        m["tx_adapter_core_fraction"] = ad
    rxa = find(res, "concurrent", "ratio", "tx_adapt_over_alone_cpu", cmode, "value")
    txa = find(res, "concurrent", "tx_adapt", "load_at_100pct_occupancy", cmode, "value")
    if rxa is not None:
        m["rx_concurrent_tx_adapt_over_alone"] = rxa
    if rxc is not None and txa is not None:
        m["rx_plus_tx_adapt_cores"] = rxc + txa
    for var in ("neon", "scalar"):
        t = find(res, "tx", var, "tail500_plus_ack", mode)
        if t is not None:
            m["tail500_plus_ack_ms"] = t * 1e3
            m["_tail_ack_variant"] = var
            break
    for var in ("sched_fifo_80", "sched_other"):
        j = [x for x in res["meas"] if x.get("bench") == "jitter" and x.get("variant") == var and "p9999_us" in x]
        if j:
            m["jitter_p9999_us"] = max(x["p9999_us"] for x in j)
            m["jitter_max_us"] = max(x["max_us"] for x in j)
            m["_jitter_variant"] = var
            break
    # ---- planning update 52 (task 0062): A1, A2, D1 (D2 needs the I2S loopback: no metric yet)
    try:
        import a1_exchange  # same folder; needs the repo on sys.path (sounder, tnc, modem)
        a1 = a1_exchange.compute(res, mode)
        m["rx_load_a1"] = max(r["load"] for r in a1["rows"])
        m["rx_load_a1_sensitivity"] = max(r["load_sensitivity"] for r in a1["rows"])
    except (ImportError, SystemExit):
        pass
    rec = [x["value"] for x in res["meas"] if x.get("bench") == "overload" and x.get("param") == "recovery_ms"]
    if rec:
        m["overload_recovery_ms"] = max(rec) if min(rec) >= 0 else float("inf")  # -1: never recovered
    if "tail500_plus_ack_ms" in m and "jitter_max_us" in m:
        per = budget.get("d1_assumptions", {}).get("i2s_period_ms", 0.67)
        m["d1_chain_ms"] = per + m["jitter_max_us"] / 1e3 + m["tail500_plus_ack_ms"] + per
        m["_d1_chain_p9999_ms"] = per + m["jitter_p9999_us"] / 1e3 + m["tail500_plus_ack_ms"] + per
    return m


OPS = {"<=": lambda a, b: a <= b, ">=": lambda a, b: a >= b}


def compare(metrics, budget):
    """-> list of rows dict(id, name, measured, limit, op, unit, status, ratio)"""
    rows = []
    for c in budget["criteria"]:
        val = metrics.get(c["metric"])
        row = {"id": c["id"], "name": c["name"], "measured": val, "limit": c["limit"], "op": c["op"],
               "unit": c["unit"], "status": "n/a", "margin": None, "superseded": bool(c.get("superseded"))}
        if val is not None:
            ok = OPS[c["op"]](val, c["limit"])
            row["status"] = "PASS" if ok else "FAIL"
            row["margin"] = val / c["limit"]
            if ok and "target" in c and not OPS[c["op"]](val, c["target"]):
                row["status"] = "PASS (above the target %s)" % c["target"]
            elif ok and (row["margin"] > 0.7 if c["op"] == "<=" else row["margin"] < 1.4):
                row["status"] = "PASS (tight)"
        if row["superseded"]:
            row["status"] = "info (superseded): " + row["status"]
        rows.append(row)
    return rows


def verdict(rows):
    st = [r["status"] for r in rows if not r.get("superseded")]
    if any(s == "FAIL" for s in st):
        return "not feasible as budgeted (at least one criterion fails): the number needs the owner"
    if any(s == "n/a" for s in st):
        return "incomplete (a criterion could not be evaluated)"
    if any("tight" in s or "target" in s for s in st):
        return "feasible but tight"
    return "feasible"


# ---------------------------------------------------------------- load table of task 0035

def load_table(res, budget, mode="single", gated=False):
    """gated=False: ungated idle second (PFFFT) and scalar Viterbi (task 0060 table);
    gated=True: fused filter + gate B idle second and the NEON Viterbi (task 0061, criterion A)."""
    rows = []
    if gated:
        t = find(res, "pipeline", "pffft_fused_gateB", "idle_second", mode)
        fft, viterbi = "pffft_fused_gateB", "i16_neon"
        if t is None or _rate(res, "pipeline", viterbi, "viterbi_64000", mode) is None:
            return rows
        f = None
        parts = [find(res, "pipeline", fft, p, mode) for p in ("idle_gate_fft64", "idle_search_fft128")]
        if None not in parts:
            f = sum(parts)
        label = "idle detector (noise), fused filter + gate B"
    else:
        t, fft = idle_second(res, mode)
        viterbi = "i16_scalar"
        if t is None:
            return rows
        f = find(res, "pipeline", fft, "idle_fft1024_x3996", mode)
        label = "idle detector (noise)"
    rows.append({"case": label, "cpu_ms": t * 1e3, "air_ms": 1000.0, "load": t})
    fac = budget["impulse_fft_factor"]
    if f is not None:
        ti = t + (fac - 1.0) * f
        rows.append({"case": "impulse case (idle + %.0f %% more FFT work, task 0034 idle_noise)" % ((fac - 1) * 100),
                     "cpu_ms": ti * 1e3, "air_ms": 1000.0, "load": ti})
    for mdl in budget["burst_table"]:
        for nbytes in budget["burst_table_sizes_bytes"]:
            bits = nbytes * 8 + 16
            syms = bits / (mdl["bits_per_symbol"] * mdl["code_rate"]) * (1 + 1.0 / budget["pilot_spacing"]) \
                + budget["burst_overhead_symbols"]
            air = syms / (mdl["ksym_s"] * 1e3)
            cpu = burst_model(res, mode, {"symbols": syms, "info_bits": bits, "air_s": air,
                                          "trainings": 50, "eq_applications": 3}, viterbi)
            if cpu is None:
                continue
            rows.append({"case": "decode %d B, %s %.2f ksym/s" % (nbytes, mdl["mode"], mdl["ksym_s"]),
                         "cpu_ms": cpu * 1e3, "air_ms": air * 1e3, "load": cpu / air,
                         "load_with_idle": cpu / air + t})
    return rows


# ---------------------------------------------------------------- other tables

def compile_tables(res):
    out = []
    by = {}
    for c in res["compile"]:
        by.setdefault(c["route"], {})[c["name"]] = c
    if by:
        out.append("### Compile time and peak memory\n")
        out.append("| program | native s | native MB | cross s | cross MB |")
        out.append("|---|---:|---:|---:|---:|")
        names = []
        for r in ("native", "cross"):
            for n in by.get(r, {}):
                if n not in names:
                    names.append(n)
        for n in names:
            cells = []
            for r in ("native", "cross"):
                c = by.get(r, {}).get(n)
                if c is None or c["skipped"]:
                    cells += ["-", "-"]
                else:
                    cells += ["%.2f" % c["seconds"], "%.0f" % (c["rss_kb"] / 1024)]
            out.append("| %s | %s |" % (n, " | ".join(cells)))
        out.append("")
        for r in ("native", "cross"):
            e, p = by.get(r, {}).get("eigen_eigen"), by.get(r, {}).get("eigen_plain")
            if e and p and not e["skipped"] and p["seconds"] > 0:
                out.append("Eigen against plain (%s): compile time x%.1f, peak memory x%.1f (%.0f MB against %.0f MB)."
                           % (r, e["seconds"] / p["seconds"], e["rss_kb"] / max(p["rss_kb"], 1),
                              e["rss_kb"] / 1024, p["rss_kb"] / 1024))
        out.append("")
    return out


def kernel_tables(res, mode="single"):
    out = []
    def row(label, val, unit, fmt="%.4g"):
        return "| %s | %s | %s |" % (label, fmt % val if val is not None else "-", unit)
    out.append("### Kernels (mode %s)\n" % mode)
    out.append("| kernel | value | unit |\n|---|---:|---|")
    for n in (256, 1024):
        for v in ("naive_radix2", "pffft"):
            t = find(res, "fft", v, "n%d" % n, mode)
            out.append(row("FFT %d points, %s" % (n, v), t * 1e6 if t else None, "us / transform"))
    for v in ("real125_scalar", "real125_blocked", "real125_neon", "cplx65_scalar", "cplx65_planar"):
        r = _rate(res, "fir", v, "125taps" if v.startswith("real") else "65taps", mode)
        if r is not None:
            out.append(row("FIR " + v, r / 1e6, "MS/s (stream needs 0.2264)"))
    for v in ("f32_scalar", "i16_scalar"):
        r = _rate(res, "viterbi", v, "k7_64states", mode)
        if r is not None:
            out.append(row("Viterbi K=7 " + v, r / 1e3, "k steps/s (ADR 0017: 133)"))
    for v in ("chol9_f64", "chol9_f32"):
        t = find(res, "linalg", v, "chol_solve_9x9", mode)
        if t is not None:
            out.append(row("Cholesky + solve 9x9 complex, " + v, t * 1e6, "us"))
    for v in ("cmac_f64", "cmac_f32"):
        r = _rate(res, "linalg", v, "complex_mac_L1", mode)
        if r is not None:
            out.append(row("complex MAC " + v, r / 1e6, "M cmac/s"))
    a, b = _rate(res, "linalg", "cmac_f64", "complex_mac_L1", mode), _rate(res, "linalg", "cmac_f32", "complex_mac_L1", mode)
    if a and b:
        out.append(row("double / float MAC time ratio", b / a, "x (1 = no penalty)", "%.2f"))
    out.append("")
    return out


def flag_tables(res, mode="single"):
    out = ["### Compiler flag experiments\n", "| experiment | value | unit |", "|---|---:|---|"]
    for v in ("strict", "cx_limited_range"):
        for p in ("std_complex_float", "std_complex_double", "manual_float"):
            r = _rate(res, "cmul", v, p, mode)
            if r is not None and not (v == "cx_limited_range" and p == "manual_float"):
                out.append("| complex multiply %s, -fcx-limited-range %s | %.1f | M mul/s |" %
                           (p, "on" if v == "cx_limited_range" else "off", r / 1e6))
    for v in ("strict", "fast_math"):
        for p in ("dot4096_f32", "cfir65_f32"):
            r = _rate(res, "vec", v, p, mode)
            if r is not None:
                out.append("| %s, %s | %.1f | M/s |" % (p, "-ffast-math" if v == "fast_math" else "no fast-math", r / 1e6))
    for d in res["disasm"]:
        keys = ", ".join("%s=%s" % (k, v) for k, v in d.items() if k not in ("variant", "func"))
        out.append("| disassembly %s %s | %s | |" % (d["variant"], d["func"], keys))
    ev = {v: find(res, "eigen_vs_plain", v, "train_64x15", mode) for v in ("plain", "eigen")}
    for v, t in ev.items():
        if t is not None:
            out.append("| equalizer training 64x15, %s kernel | %.1f | us |" % (v, t * 1e6))
    out.append("")
    return out


def render(res, budget, rows, loads, metrics):
    o = []
    inf = res["info"]
    o.append("# Spike results\n")
    o.append("| record | value |\n|---|---|")
    for k in ("date", "host", "uname", "image", "cpu_model", "cpu_part", "cores", "gcc", "mem", "governor",
              "freq_start_kHz", "freq_max_kHz", "temp_start_mC", "temp_after_single_mC",
              "temp_after_busy4_mC", "temp_end_mC", "quick"):
        if k in inf:
            o.append("| %s | %s |" % (k, inf[k]))
    if inf.get("quick") == "1":
        o.append("\n**Quick run: numbers are not valid.**")
    o.append("")
    o.append("## Pass / fail against the performance budget (single core, other cores idle)\n")
    o.append("| criterion | measured | limit | unit | status |\n|---|---:|---:|---|---|")
    for r in rows:
        mv = "-" if r["measured"] is None else "%.4g" % r["measured"]
        o.append("| %s | %s | %s %s | %s | %s |" % (r["name"], mv, r["op"], r["limit"], r["unit"], r["status"]))
    o.append("\nVerdict: **%s**. A changed number needs the owner (budget file)." % verdict(rows))
    o.append("")
    busy = compute_metrics(res, budget, "busy4")
    if busy:
        o.append("With the other three cores busy (memory and thermal effect):\n")
        for r in compare(busy, budget):
            if r["measured"] is not None:
                o.append("* %s: %.4g (%s)" % (r["name"], r["measured"], r["status"]))
        o.append("")
    for title, tbl in (("ungated idle search, scalar Viterbi (task 0035 item 3)", loads),
                       ("fused filter + gate B, NEON Viterbi (task 0061, criterion A)",
                        load_table(res, budget, gated=True))):
        if not tbl:
            continue
        o.append("## Load of one core per second of input: %s\n" % title)
        o.append("| case | CPU ms | air / input ms | load of one core | load incl. idle search | real-time margin |")
        o.append("|---|---:|---:|---:|---:|---:|")
        for r in tbl:
            wi = r.get("load_with_idle")
            total = wi if wi is not None else r["load"]
            o.append("| %s | %.1f | %.0f | %.3f | %s | x%.1f |" % (
                r["case"], r["cpu_ms"], r["air_ms"], r["load"], "%.3f" % wi if wi is not None else "-", 1.0 / total))
        o.append("")
    extra = [("maximum load, ungated idle + scalar Viterbi", metrics.get("rx_load_max_ungated"), "core"),
             ("jitter scheduling class", metrics.get("_jitter_variant"), ""),
             ("tail + ACK variant", metrics.get("_tail_ack_variant"), "")]
    o += ["* %s: %s %s" % (k, ("%.4g" % v) if isinstance(v, float) else v, u) for k, v, u in extra if v is not None]
    o.append("\nNot counted: USB / SDR front end, resampling from the device rate, the Python wrapper, KISS framing, "
             "header decode, tracking loops, the blanker's event handling; see performance-budget.md.\n")
    o += kernel_tables(res)
    o += flag_tables(res)
    o += compile_tables(res)
    if res["errors"]:
        o.append("## Errors in the results file\n")
        o += ["* " + e for e in res["errors"]]
    return "\n".join(o) + "\n"


def merge(results):
    """several results files (the main run plus separate runs such as the jitter test) -> one dict;
    the record (#info) of the first file wins."""
    res = {"info": {}, "compile": [], "disasm": [], "meas": [], "errors": []}
    for r in results:
        for k, v in r["info"].items():
            res["info"].setdefault(k, v)
        for k in ("compile", "disasm", "meas", "errors"):
            res[k] += r[k]
    return res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("results", nargs="+", help="results file(s); later files add measurements (e.g. the jitter run)")
    ap.add_argument("--budget", default=DEFAULT_BUDGET)
    ap.add_argument("--markdown")
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args(argv)
    with open(a.budget, encoding="utf-8") as fh:
        budget = json.load(fh)
    res = merge([parse_file(p) for p in a.results])
    metrics = compute_metrics(res, budget)
    rows = compare(metrics, budget)
    loads = load_table(res, budget)
    text = render(res, budget, rows, loads, metrics)
    print(text)
    if a.markdown:
        with open(a.markdown, "w", encoding="utf-8") as fh:
            fh.write(text)
    if a.strict and any(r["status"] in ("FAIL", "n/a") for r in rows):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

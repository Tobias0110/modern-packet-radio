# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0053 item 6a: is the Python reference receiver block-size independent? (input of docs/cpp-port/module-interface.md)

    python3 analysis/block_independence_0053.py [--seeds 4] [--jobs 2] [--out analysis/results/block_independence_0053]

Per stage (channel-select filter, impulse blanker, burst search v2, full receiver) the stage is run on the synthetic vectors of sim/vectors/
once as a whole (the reference) and block-wise with random block sizes (log-uniform 256 .. 16384 samples, `--seeds` partitions per input).
Two block-wise variants per stage:
  naive     every block is processed alone by the unchanged Python function (no state, no context): shows whether the function is
            stateless, i.e. whether a stage object needs more than the current block.
  streaming the same function on a retained buffer (history + new samples, absolute sample counters kept), the result of a region is
            final once `lookahead` samples after it have arrived; this is the design of docs/cpp-port/module-interface.md. The
            experiment finds whether the unchanged function gives the whole-input result with a finite history / look-ahead and
            reports the smallest look-ahead of a grid that does.
The results (results.json, report.md) are the evidence for the per-stage state and latency tables of the interface document.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "sim"))

from analysis import channel_filter as CF, impulse_blanker as IB, rx_v1, rx_v1_search as SE  # noqa: E402
from modem.parallel import add_jobs_argument, pmap  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402

OUT = REPO / "analysis" / "results" / "block_independence_0053"
VEC = REPO / "sim" / "vectors"
D = SE.D
BLK_MIN, BLK_MAX = 256, 16384
LOOKAHEADS = (2048, 4096, 8192, 12288, 16384, 24576, 32768)   # search stage grid (samples at 226.4 kS/s)
HIST = 16384                                                   # retained samples before the frontier (search and receiver)


def load_cf32(path):
    return np.fromfile(path, np.float32).view(np.complex64).astype(np.complex128)


def random_blocks(n, seed, lo=BLK_MIN, hi=BLK_MAX):
    rng = np.random.default_rng(seed)
    out, p = [], 0
    while p < n:
        b = int(np.exp(rng.uniform(np.log(lo), np.log(hi))))
        out.append((p, min(n, p + b)))
        p += b
    return out


# ---------------------------------------------------------------- channel-select filter (FIR, linear phase, 125 taps)
def filter_naive(x, blocks):
    return np.concatenate([CF.apply(x[a:b]) for a, b in blocks])


def filter_streaming(x, blocks):
    """Overlap-save: history of ntaps-1 samples, causal FIR per block; output of sample n is final when n + (ntaps-1)/2 has arrived
    (the stage delays its output by `half`; at the end of the stream `half` zeros are flushed, as the whole-array 'same' call implies)."""
    h = CF.taps()
    nt = len(h)
    half = nt // 2
    hist = np.zeros(nt - 1, complex)
    chunks = []
    for a, b in list(blocks) + [(None, None)]:
        blk = x[a:b] if a is not None else np.zeros(half, complex)
        full = np.concatenate([hist, blk])
        chunks.append(np.convolve(full, h, "valid"))
        hist = full[-(nt - 1):]
    return np.concatenate(chunks)[half:half + len(x)]


def run_filter(x, seeds):
    ref = CF.apply(x)
    rms = float(np.sqrt(np.mean(np.abs(ref) ** 2)))
    res = {"stage": "channel_filter", "n_samples": len(x), "naive": [], "streaming": []}
    for s in range(seeds):
        bl = random_blocks(len(x), 1000 + s, 64, 4096)
        res["naive"].append(float(np.max(np.abs(filter_naive(x, bl) - ref)) / rms))
        res["streaming"].append(float(np.max(np.abs(filter_streaming(x, bl) - ref)) / rms))
    for tiny in (1, 7):
        n_tiny = 400 // tiny * tiny
        bl = [(p, p + tiny) for p in range(0, n_tiny, tiny)] + [(n_tiny, len(x))]
        res.setdefault("tiny_block_streaming", {})[str(tiny)] = float(np.max(np.abs(filter_streaming(x, bl) - ref)) / rms)
    res["verdict_naive"] = "differs" if max(res["naive"]) > 1e-9 else "identical"
    res["verdict_streaming"] = "identical" if max(res["streaming"]) < 1e-9 else "differs"
    return res


# ---------------------------------------------------------------- impulse blanker
def merge_events(ev):
    out = []
    for a, b in sorted(ev):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def blanker_blocks(x, blocks, p, chan_hz, ctx, aligned):
    """Events per block. naive: the block alone. streaming: block plus `ctx` samples of context on each side (buffer start on the
    absolute 9-sample grid when `aligned`); keep the events that start inside the block."""
    nblk = max(1, int(round(p.block_us * 1e-6 * F.FS)))
    ev = []
    for a, b in blocks:
        if ctx is None:
            e, _ = IB.detect(x[a:b], F.FS, chan_hz, p)
            ev += [(s + a, t + a) for s, t in e]
            continue
        lo = max(0, a - ctx)
        if aligned:
            lo -= lo % nblk
        hi = min(len(x), b + ctx)
        e, _ = IB.detect(x[lo:hi], F.FS, chan_hz, p)
        ev += [(s + lo, t + lo) for s, t in e if a <= s + lo < b]
    return merge_events(ev)


def run_blanker(x, chan_hz, p, seeds, ctx=4096):
    ref, _ = IB.detect(x, F.FS, chan_hz, p)
    ref = merge_events(ref)
    nref = len(ref)
    res = {"stage": "blanker", "n_samples": len(x), "events_whole": nref, "naive": [], "streaming": [], "streaming_unaligned": []}
    cover = lambda e: int(sum(b - a for a, b in e))     # noqa: E731
    for s in range(seeds):
        bl = random_blocks(len(x), 2000 + s)
        for key, ctxv, al in (("naive", None, False), ("streaming", ctx, True), ("streaming_unaligned", ctx, False)):
            e = blanker_blocks(x, bl, p, chan_hz, ctxv, al)
            res[key].append({"events": len(e), "identical": e == ref, "blanked_samples_diff": abs(cover(e) - cover(ref)),
                             "samples_in_symmetric_difference": int(np.sum(IB.mask_of(e, len(x)) != IB.mask_of(ref, len(x))))})
    for key in ("naive", "streaming", "streaming_unaligned"):
        res["verdict_" + key] = "identical" if all(r["identical"] for r in res[key]) else "differs"
    res["context_samples"] = ctx
    return res


# ---------------------------------------------------------------- search
def key_of(cands, base=0):
    return [(base + c["edge"], [(base + m["n0"], m["cfo_hz"], m["rho"]) for m in c["cells"]]) for c in cands]


def same_cands(a, b, tol_cfo=1e-3, tol_rho=1e-9):
    if len(a) != len(b):
        return False
    for (e1, c1), (e2, c2) in zip(a, b):
        if e1 != e2 or len(c1) != len(c2):
            return False
        for (n1, f1, r1), (n2, f2, r2) in zip(c1, c2):
            if n1 != n2 or abs(f1 - f2) > tol_cfo or abs(r1 - r2) > tol_rho:
                return False
    return True


def search_naive(y, blocks):
    out = []
    for a, b in blocks:
        out += key_of(SE.detect(y[a:b]), a)
    return out


def search_streaming(y, blocks, lookahead, hist=HIST):
    """Retained buffer; candidates with edge < end - lookahead are final; buffer start kept on the 4-sample decimation grid."""
    buf0, buf, frontier, out = 0, y[:0], 0, []
    for k, (a, b) in enumerate(blocks):
        buf = np.concatenate([buf, y[a:b]])
        end = b
        last = k == len(blocks) - 1
        limit = end + 1 if last else end - lookahead
        for edge, cells in key_of(SE.detect(buf), buf0):
            if frontier <= edge < limit:
                out.append((edge, cells))
        frontier = max(frontier, limit)
        new0 = max(0, frontier - hist)
        new0 -= new0 % D
        if new0 > buf0:
            buf = buf[new0 - buf0:]
            buf0 = new0
    return out


def run_search(y, seeds):
    ref = key_of(SE.detect(y))
    res = {"stage": "search", "n_samples": len(y), "candidates_whole": len(ref), "naive": [], "streaming": {}}
    for s in range(seeds):
        bl = random_blocks(len(y), 3000 + s)
        res["naive"].append(same_cands(search_naive(y, bl), ref))
        for la in LOOKAHEADS:
            res["streaming"].setdefault(str(la), []).append(same_cands(search_streaming(y, bl, la), ref))
    res["verdict_naive"] = "identical" if all(res["naive"]) else "differs"
    ok = [la for la in LOOKAHEADS if all(res["streaming"][str(la)])]
    res["min_lookahead_identical"] = ok[0] if ok else None
    res["verdict_streaming"] = "identical" if ok else "differs"
    return res


# ---------------------------------------------------------------- full receiver
def burst_key(r, base=0):
    h = r["header"]
    return (int(round(base + r["start_f"])), bool(r["hdr_ok"]), None if h is None else int(h.seq), r["pay_ok"], r["sinr_pay_db"])


def same_bursts(a, b, tol_start=0.01, tol_db=1e-6):
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if abs(x[0] - y[0]) > tol_start or x[1:4] != y[1:4]:
            return False
        if not (np.isnan(x[4]) and np.isnan(y[4])) and not abs(x[4] - y[4]) <= tol_db:
            return False
    return True


def rx_naive(y, blocks):
    out = []
    for a, b in blocks:
        out += [burst_key(r, a) for r in rx_v1.receive(y[a:b])]
    return out


def rx_streaming(y, blocks, lookahead, hist=HIST):
    """Retained buffer; a burst is final when its start + `lookahead` (the longest burst plus the equalizer pad) has arrived."""
    buf0, buf, frontier, out = 0, y[:0], 0, []
    for k, (a, b) in enumerate(blocks):
        buf = np.concatenate([buf, y[a:b]])
        last = k == len(blocks) - 1
        limit = b + 1 if last else b - lookahead
        for r in rx_v1.receive(buf):
            st = r["start_f"] + buf0
            if frontier <= st < limit:
                out.append(burst_key(r, buf0))
        frontier = max(frontier, limit)
        new0 = max(0, frontier - hist)
        new0 -= new0 % D
        if new0 > buf0:
            buf = buf[new0 - buf0:]
            buf0 = new0
    return out


RX_LOOKAHEADS = (4096, 8192, 12000, 16384, 24000, 40000)


def run_rx(y, seeds, lookahead=None):
    ref = [burst_key(r) for r in rx_v1.receive(y)]
    res = {"stage": "receiver", "n_samples": len(y), "bursts_whole": len(ref), "naive": [], "streaming": {}}
    las = RX_LOOKAHEADS if lookahead is None else lookahead
    for s in range(seeds):
        bl = random_blocks(len(y), 4000 + s)
        res["naive"].append(same_bursts(rx_naive(y, bl), ref))
        for la in las:
            res["streaming"].setdefault(str(la), []).append(same_bursts(rx_streaming(y, bl, la), ref))
    res["verdict_naive"] = "identical" if all(res["naive"]) else "differs"
    ok = [la for la in las if all(res["streaming"][str(la)])]
    res["min_lookahead_identical"] = ok[0] if ok else None
    res["verdict_streaming"] = "identical" if ok else "differs"
    return res


# ---------------------------------------------------------------- driver
def inputs():
    """name -> complex vector; the search and receiver vectors, the blanker vector, the channel-filter vector."""
    d = {}
    for n in ("clean", "two_bursts", "cfo_pos13k", "low_snr", "noise_only"):
        d["search/" + n] = load_cf32(VEC / "search" / f"{n}.cf32")
    for p in sorted((VEC / "stages").glob("burst_rx_*.cf32")):
        if "_hdr_" not in p.name and "_pay_" not in p.name:
            d["stages/" + p.stem] = load_cf32(p)
    return d


def task(t):
    kind, name, x, seeds, extra = t
    if kind == "filter":
        return name, run_filter(x, seeds)
    if kind == "blanker":
        return name, run_blanker(x, extra["chan_hz"], extra["p"], seeds)
    if kind == "search":
        return name, run_search(x, seeds)
    return name, run_rx(x, seeds, extra.get("lookahead"))


def build_tasks(seeds):
    from analysis import sync
    import blanker_vectors as BV
    tasks = []
    cf_in = load_cf32(VEC / "channel_filter" / "input.cf32")
    tasks.append(("filter", "channel_filter/input", cf_in, seeds, {}))
    bl_in = load_cf32(VEC / "blanker" / "input.cf32")
    p = IB.layout_params(IB.Params(), BV.LAYOUT)
    tasks.append(("blanker", "blanker/input", bl_in, seeds, {"chan_hz": BV.OFFSET, "p": p}))
    y0, _ = sync.to_baseband(bl_in, F.FS, BV.OFFSET, F.PAYLOAD_RATES[0], 8)
    for name, x in inputs().items():
        tasks.append(("search", name, x, seeds, {}))
        tasks.append(("rx", name, x, seeds, {}))
    tasks.append(("search", "blanker/input_baseband", y0, seeds, {}))
    tasks.append(("rx", "blanker/input_baseband", y0, seeds, {"lookahead": (12000, 24000, 40000)}))
    return tasks


def report(results):
    L = ["# Block-size independence of the Python reference (task 0053 item 6a)", "",
         "Generated by `analysis/block_independence_0053.py`. Naive = every block alone through the unchanged function; streaming = the same function on a",
         "retained buffer with history and look-ahead (the design of `docs/cpp-port/module-interface.md`). Random block sizes 256 .. 16384 samples.", ""]
    by = {}
    for name, r in results:
        by.setdefault(r["stage"], []).append((name, r))
    for stage, items in by.items():
        L += [f"## {stage}", "", "| input | samples | whole | naive | streaming | note |", "|---|---|---|---|---|---|"]
        for name, r in items:
            whole = r.get("events_whole", r.get("candidates_whole", r.get("bursts_whole", "")))
            note = ""
            if stage in ("search", "receiver"):
                note = f"smallest look-ahead of the grid that reproduces the whole result: {r['min_lookahead_identical']} samples"
            if stage == "channel_filter":
                note = f"max error / rms: naive {max(r['naive']):.2e}, streaming {max(r['streaming']):.2e}"
            if stage == "blanker":
                nb = max(x["samples_in_symmetric_difference"] for x in r["naive"])
                nu = max(x["samples_in_symmetric_difference"] for x in r["streaming_unaligned"])
                note = f"mask difference (samples, worst seed): naive {nb}, streaming with unaligned 9-sample grid {nu}; context {r['context_samples']} samples"
            L.append(f"| {name} | {r['n_samples']} | {whole} | {r['verdict_naive']} | {r['verdict_streaming']} | {note} |")
        L.append("")
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seeds", type=int, default=4, help="random block partitions per input")
    ap.add_argument("--out", default=str(OUT))
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    results = pmap(task, build_tasks(a.seeds), jobs=a.jobs)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps({n: r for n, r in results}, indent=1, default=str) + "\n")
    (out / "report.md").write_text(report(results))
    print(report(results))


if __name__ == "__main__":
    main()

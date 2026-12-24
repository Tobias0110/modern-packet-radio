# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Operation counts and CPU-time shares of the Python receiver per second of input (task 0034 item 1; sizing for the C++ port, task 0035).

    python3 -m analysis.rx_opcount [--inputs noise,idle1,idle2,idle3,rpm2300,idle_noise,ladder] [--jobs N] [--out DIR]
                                   [--ladder-snr 15] [--no-cprofile] [--recordings DIR] [--tmp DIR] [--window 10] [--search {v1,fast}]

The receiver is not changed: stage functions are wrapped at run time (monkeypatching inside the worker process, restored afterwards),
so the library stays bit-exact (tests/test_rx_opcount.py checks that the decoded result is identical with and without the wrappers).

Path: exactly the final path of analysis.field_check (blanker side-band detector + erase, channel-select filter, in-channel retry): every
window is decoded by field_check.blanked_window(..., cfilter=True); the window geometry (read_window, window_bounds, 10 s windows, 1 s
overlap, 0.1 s lead) is field_check's. File reading and the measurement path of field_check (burst power, clipping) are not part of it and
not counted.
Window overlap: every window decodes its own 10 s plus the overlap and lead. All counts and times are totals over what the workers really
processed, divided by the processed seconds (baseband samples / 226.4 kS/s), so the overlap does not bias the rates (the overlap region has
the same density as the rest); `overlap_factor` gives processed / own seconds. The per-second maxima (bins of 1 s of the recording) count
only events whose position lies in the window's own range, so each bin is counted once.

Instrumentation: a stack of stage frames; CPU time = time.process_time(), inclusive (with children) and exclusive (without), so the
exclusive times add up to the total of the path (what a frame does itself, e.g. array slicing in `receive`, stays with the frame). The
`fft` stage is every np.fft.fft call (coherent_search's rho_of and the pilot-ramp search in `_ramp`), counted by parent stage.
Each window is decoded three times in its worker: plain (reference CPU time and reference result), instrumented (counts and shares) and
optionally under cProfile (function-level tottime, wrappers off). Instrumentation overhead = instrumented / plain CPU time.
Estimates (marked "est"): FFT 5 N log2 N real flops per complex FFT, train() 2 n p^2 + 3 p^3 + 4 n p complex MACs, matched filter
2 n taps real MACs (direct form), Viterbi 64 add-compare-select per trellis step.

--search fast (task 0036): the burst search v2 (analysis.rx_v1_search, selected through analysis.rx_v1_sync.METHOD inside the worker) is
measured instead of v1. Its stage functions are wrapped the same way (decimate, window_edges as "power_edges", rank_hypotheses, coarse,
fine, mf_grid, mf_at, detect as "detect_v2"; scipy.fft.fft inside them as "fft"). FFT points, matched-filter MACs, decimation MACs and
rotator samples are taken from rx_v1_search.OPS (counters the search module increments itself; the wrapper's own FFT shape count is kept
as a cross-check, "fft_points_wrapper"). The matched-filter MACs are direct-form real MACs (2 x taps x outputs) of the outputs actually
needed (the polyphase form of the quarter-symbol grid, 1 output in 2 decimated samples); rows "coherent_search ..." then mean all search
stages: calls = coarse searches (CFO hypotheses kept), fine cells = fine() calls, FFT points = rank + coarse + fine (rank split out in
"search_rank_fft_points"). Rows of v1 are unchanged; fast-only rows are added when present.
Inputs: noise (60 s complex white noise at 226.4 kS/s, seeded), the Site A recordings of 2026-10-26 (idle1 085433, idle2 085842,
idle3 090352, rpm2300 090921, idle_noise 093104), ladder (180 s synthetic ladder stream at the field operating point: three rates
28300 / 14150 / 7080, 250 bytes, 10 bursts per mode, gap 20 ms, -12 dBFS, SNR 15 dB in 34 kHz as at Site A, CFO +3.2 kHz, white noise at
226.4 kS/s). Generated inputs are written as cf32 to --tmp and removed afterwards.
"""
import argparse
import contextlib
import cProfile
import json
import math
import pstats
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import scipy.fft
from scipy import signal

from modem import fec
from modem.parallel import add_jobs_argument, pmap
from sounder import frame_v1 as F

from . import channel_filter as CF, field_check as FC, impulse_blanker as IB, rx_v1, rx_v1_eq as EQ, rx_v1_search as RS, rx_v1_sync as S, sync

REPO = Path(__file__).resolve().parent.parent
FS = F.FS
WINDOW_S = 10.0
SITE_A = {"idle1": "085433", "idle2": "085842", "idle3": "090352", "rpm2300": "090921", "idle_noise": "093104"}
GENERATED = ("noise", "ladder")
DEFAULT_INPUTS = ("noise", "idle1", "idle2", "idle3", "rpm2300", "idle_noise", "ladder")
LADDER = {"rms_dbfs": -12.0, "gap_s": 0.02, "payload_bytes": 250, "rates": (28300, 14150, 7080), "bursts_per_mode": 10,
          "snr_db": 15.0, "cfo_hz": 3200.0, "seconds": 180.0, "seed": 7}
NOISE = {"seconds": 60.0, "seed": 1, "rms": 0.01}


# ---------------------------------------------------------------- instrumentation
class Recorder:
    """Stage stack with inclusive / exclusive CPU time, counters keyed 'name@parent', shape histograms and timestamped events."""

    def __init__(self):
        self.stack = []                                     # frames [name, t_start, child_time, position]
        self.stages = defaultdict(lambda: [0, 0.0, 0.0])    # name -> calls, inclusive s, exclusive s
        self.counts = Counter()
        self.shapes = defaultdict(Counter)
        self.events = []                                    # (kind, window-local sample index, value)
        self.burst = defaultdict(Counter)                   # (mode, rate) -> n, stage_s, decode_s, retry_s, pay_symbols
        self.seconds = 0.0                                  # processed baseband seconds
        self.djcalls = self.in_dj = 0                       # _decode_jobs calls in the current receive / inside one now
        self.dj_t0 = self.last_dt = 0.0
        self.owner = {}                                     # burst index -> (mode, rate), current receive
        self.keys = {}                                      # id(payload stage result) -> (mode, rate)
        self.kind = "payload"

    def parent(self):
        return self.stack[-1][0] if self.stack else "-"

    def pos(self):
        """Position (window sample index) of the innermost frame that has one, with its stage name."""
        return next(((f[3], f[0]) for f in reversed(self.stack) if f[3] is not None), (None, None))

    def add(self, key, n=1):
        self.counts[f"{key}@{self.parent()}"] += n

    def call(self, name, fn, args, kwargs, pre=None, post=None, tpos=None):
        if pre:
            pre(self, args, kwargs)
        frame = [name, time.process_time(), 0.0, tpos]
        self.stack.append(frame)
        try:
            res = fn(*args, **kwargs)
        finally:
            dt = time.process_time() - frame[1]
            self.stack.pop()
            st = self.stages[name]
            st[0] += 1
            st[1] += dt
            st[2] += dt - frame[2]
            self.last_dt = dt
            if self.stack:
                self.stack[-1][2] += dt
        if post:
            post(self, res, args)
        return res


def _len(x):
    return int(np.shape(x)[0])


def _train_macs(n, p):
    return 2 * n * p * p + 3 * p ** 3 + 4 * n * p


def _fft_wrapper(r, orig):
    def fft(a, n=None, axis=-1, *rest, **kw):
        arr = np.asarray(a)
        nf = int(n or arr.shape[axis])
        rows = int(arr.size // max(arr.shape[axis], 1))
        par = r.parent()
        r.counts[f"fft_calls@{par}"] += 1
        r.counts[f"fft_points@{par}"] += rows * nf
        r.counts[f"fft_flops_est@{par}"] += 5.0 * rows * nf * math.log2(max(nf, 2))
        r.shapes[f"fft(rows,nfft)@{par}"][(rows, nf)] += 1
        t, stage = r.pos()
        if t is not None and stage in FFT_EVENT_STAGES:
            r.events.append(("fft", t, rows * nf))
        return r.call("fft", orig, (a, n, axis) + rest, kw)
    return fft


def specs(search="v1"):
    """(owner, attribute, stage, pre hook, post hook, index of the position argument) of the wrapped functions (the position
    argument may also be a function of the call arguments giving the input sample index); search="fast" adds the stages of search v2."""
    def mf_pre(r, a, k):
        sps = a[1] if len(a) > 1 else k.get("sps", F.BASE_SPS)
        r.add("mf_calls")
        r.add("mf_samples", _len(a[0]))
        r.add("mf_taps_x_samples", _len(a[0]) * len(F._rrc(sps)))

    def edges_post(r, res, a):
        r.counts["edges"] += len(res)
        r.counts["edge_samples"] += _len(a[0])
        r.events.extend(("edge", int(e), 1) for e in res)

    def cs_pre(r, a, k):
        r.counts["coherent_search_calls"] += 1
        r.events.append(("cs", int(a[1]), 1))

    def cs_post(r, res, a):
        r.counts["coherent_search_none"] += res is None
        r.counts["coherent_search_fine_cells"] += 0 if res is None else len(res)

    def detect_post(r, res, a):
        r.counts["candidates"] += len(res)
        r.events.extend(("cand", int(g["cells"][0]["n0"]), 1) for g in res)

    def count(key):
        def pre(r, a, k):
            r.counts[key] += 1
        return pre

    def hs_pre(r, a, k):
        r.counts["header_attempts"] += 1
        r.events.append(("hdr", int(a[1]), 1))

    def ps_post(r, res, a):
        key = (int(a[2].mode), int(a[2].rate))
        b = r.burst[key]
        b["n"] += 1
        b["stage_s"] += r.last_dt
        if res is not None:
            b["pay_symbols"] += _len(res["z"])
            r.keys[id(res)] = key
            r.counts["payload_symbols"] += _len(res["z"])

    def reg_pre(r, a, k):
        r.shapes[f"regressors(n,p)@{r.parent()}"][(_len(a[1]), int(a[3]))] += 1
        r.counts["regressor_rows"] += _len(a[1])

    def ts_pre(r, a, k):
        r.shapes[f"train_select(R rows,cols)@{r.parent()}"][tuple(np.shape(a[0]))] += 1

    def tr_pre(r, a, k):
        n, p = np.shape(a[0])
        r.shapes[f"train(n,p)@{r.parent()}"][(int(n), int(p))] += 1
        r.counts["train_calls"] += 1
        r.counts[f"train_macs_est@{r.parent()}"] += _train_macs(n, p)

    def press_pre(r, a, k):
        r.shapes[f"press(n,taps)@{r.parent()}"][(_len(a[0]), int(a[2]))] += 1

    def trk_pre(r, a, k):
        r.shapes[f"track(len z,pilots)@{r.parent()}"][(_len(a[0]), _len(a[1]))] += 1

    def db_pre(r, a, k):
        sym = np.atleast_2d(a[0])
        r.kind = "header" if not r.in_dj else ("retry" if r.djcalls >= 2 else "payload")
        r.counts[f"codewords_{r.kind}"] += sym.shape[0]
        r.shapes[f"decode_blocks_{r.kind}(B,n,K)"][(sym.shape[0], sym.shape[1], int(a[2]))] += 1

    def sd_pre(r, a, k):
        r.counts[f"soft_demap_symbols_{r.kind}"] += int(np.size(a[0]))

    def vit_pre(r, a, k):
        llr = np.atleast_2d(a[0])
        steps = llr.shape[0] * (llr.shape[1] // 2)
        r.counts[f"viterbi_steps_{r.kind}"] += steps
        r.counts[f"viterbi_acs_est_{r.kind}"] += 64 * steps

    def recv_pre(r, a, k):
        r.djcalls, r.owner, r.keys = 0, {}, {}
        r.counts["receive_calls"] += 1

    def cwj_pre(r, a, k):
        r.owner[a[1]] = r.keys.get(id(a[3]))

    def dj_pre(r, a, k):
        r.djcalls += 1
        r.in_dj += 1
        r.dj_t0 = time.process_time()

    def dj_post(r, res, a):
        """CPU time of one batched decode, split over its codewords by trellis length and credited to the burst of each."""
        r.in_dj -= 1
        dt = time.process_time() - r.dj_t0
        tot = sum(len(its) * (K + fec.TAIL) for (_, K), its in a[0].items()) or 1
        for (_, K), its in a[0].items():
            for it in its:
                key = r.owner.get(it[0])
                if key is not None:
                    r.burst[key]["retry_s" if r.djcalls >= 2 else "decode_s"] += dt * (K + fec.TAIL) / tot

    def ibdet_post(r, res, a):
        r.counts["blanker_events"] += len(res[0])
        r.counts["blanker_detect_samples"] += _len(a[0])

    def tb_post(r, res, a):
        r.counts["to_baseband_samples_out"] += _len(res[0])
        r.seconds += _len(res[0]) / FS

    def der_pre(r, a, k):
        r.add("derotate_samples", _len(a[0]))

    def samples(key):
        def pre(r, a, k):
            r.counts[key] += _len(a[0])
        return pre

    base = [
        (FC, "blanked_window", "path_total", None, None, None),
        (signal, "resample_poly", "resample_in", samples("resample_in_samples"), None, None),
        (sync, "to_baseband", "to_baseband", None, tb_post, None),
        (IB, "detect", "blanker_detect", None, ibdet_post, None),
        (IB, "band_power", "blanker_bandpower", samples("blanker_bandpower_samples"), None, None),
        (IB, "apply", "blanker_apply", samples("blanker_apply_samples"), None, None),
        (CF, "apply", "channel_filter", samples("chfilter_samples"), None, None),
        (rx_v1, "receive", "receive", recv_pre, None, None),
        (S, "detect", "detect", None, detect_post, None),
        (S, "energy_steps", "power_edges", None, edges_post, None),
        (S, "coherent_search", "coherent_search", cs_pre, cs_post, 1),
        (S, "refine", "refine", count("refine_calls"), None, 1),
        (S, "matched_filter", "matched_filter", mf_pre, None, None),
        (S, "derotate", "derotate", der_pre, None, None),
        (rx_v1, "header_stage", "header_stage", hs_pre, None, 1),
        (rx_v1, "payload_stage", "payload_stage", count("payload_stage_calls"), ps_post, None),
        (rx_v1, "sample_clock", "sample_clock", count("sample_clock_calls"), None, None),
        (EQ, "regressors", "regressors", reg_pre, None, None),
        (EQ, "train_select", "train_select", ts_pre, None, None),
        (EQ, "train", "train", tr_pre, None, None),
        (EQ, "press", "press", press_pre, None, None),
        (EQ, "track", "track", trk_pre, None, None),
        (EQ, "track_adaptive", "track_adaptive", trk_pre, None, None),
        (EQ, "track_global", "track_global", trk_pre, None, None),
        (rx_v1, "outlier_symbols", "outlier_symbols", None, None, None),
        (rx_v1, "_cw_jobs", "cw_jobs", cwj_pre, None, None),
        (rx_v1, "_decode_jobs", "decode_jobs", dj_pre, dj_post, None),
        (rx_v1, "_finish", "finish", count("finish_calls"), None, None),
        (fec, "encode_block", "encode_block", count("encode_block_calls"), None, None),
        (fec, "decode_blocks", "decode_blocks", db_pre, None, None),
        (fec, "soft_demap", "soft_demap", sd_pre, None, None),
        (fec, "viterbi", "viterbi", vit_pre, None, None),
    ]
    return base + (fast_specs() if search == "fast" else [])


FAST_FFT_PARENTS = ("rank_hypotheses", "coarse", "fine")
FFT_EVENT_STAGES = ("coherent_search",) + FAST_FFT_PARENTS


def fast_specs():
    """Stage wrappers of the burst search v2 (rx_v1_search); positions are converted to input sample indices (x 4)."""
    def edges_post(r, res, a):
        r.counts["edges"] += len(res)
        r.events.extend(("edge", int(e), 1) for e in res)

    def decim_pre(r, a, k):
        r.counts["edge_samples"] += _len(a[0])

    def rank_pre(r, a, k):
        r.counts["rank_calls"] += 1

    def coarse_pre(r, a, k):
        r.counts["coherent_search_calls"] += 1
        r.events.append(("cs", int(RS.D * a[2]), 1))

    def fine_pre(r, a, k):
        r.counts["coherent_search_fine_cells"] += 1

    def mf_pre(r, a, k):
        r.counts["mf_calls"] += 1

    return [
        (RS, "decimate", "decimate", decim_pre, None, None),
        (RS, "window_edges", "power_edges", None, edges_post, None),
        (RS, "rank_hypotheses", "rank_hypotheses", rank_pre, None, lambda a: RS.D * a[2] + RS.RRC_DELAY),
        (RS, "coarse", "coarse", coarse_pre, None, lambda a: RS.D * a[2]),
        (RS, "fine", "fine", fine_pre, None, lambda a: RS.D * a[2]),
        (RS, "mf_grid", "mf_grid", mf_pre, None, None),
        (RS, "mf_at", "mf_at", mf_pre, None, None),
        (RS, "detect", "detect_v2", None, None, None),
    ]


def _scipy_fft_wrapper(r, orig):
    """scipy.fft.fft inside the search stages only (everything else calls the original): time as stage "fft", shapes as a cross-check."""
    def fft(a, n=None, axis=-1, *rest, **kw):
        if r.parent() not in FAST_FFT_PARENTS:
            return orig(a, n, axis, *rest, **kw)
        arr = np.asarray(a)
        nf = int(n or arr.shape[axis])
        rows = int(arr.size // max(arr.shape[axis], 1))
        par = r.parent()
        r.counts[f"fft_calls@{par}"] += 1
        r.counts[f"fft_points@{par}"] += rows * nf
        r.counts[f"fft_flops_est@{par}"] += 5.0 * rows * nf * math.log2(max(nf, 2))
        r.shapes[f"fft(rows,nfft)@{par}"][(rows, nf)] += 1
        t, stage = r.pos()
        if t is not None and stage in FFT_EVENT_STAGES:
            r.events.append(("fft", t, rows * nf))
        return r.call("fft", orig, (a, n, axis) + rest, kw)
    return fft


def alias_fast_counts(c, ops):
    """Search v2 counters in the names of the v1 rows. The wrapper's FFT counts of rank / coarse / fine are summed into the
    '@coherent_search' keys (rank kept separately); FFT points, MF MACs, decimation MACs and rotator samples come from OPS."""
    for key in ("fft_calls", "fft_points", "fft_flops_est"):
        tot = 0
        for st in FAST_FFT_PARENTS:
            v = c.pop(f"{key}@{st}", 0)
            tot += v
            if st == "rank_hypotheses" and key == "fft_points":
                c["search_rank_fft_points"] = v
        c[f"{key}@coherent_search"] = tot
    c["fft_points_wrapper"] = c["fft_points@coherent_search"]
    c["ops_fft_points"] = ops.get("fft_points", 0)
    c["fft_points@coherent_search"] = ops.get("fft_points", 0)        # the module's own count is the one reported
    c["mf_taps_x_samples"] = ops.get("mf_macs", 0) / 2                # OPS counts real MACs, the table row multiplies by 2
    c["mf_macs_ops"] = ops.get("mf_macs", 0)
    c["derotate_samples"] = ops.get("rot_samples", 0)
    c["decim_macs"] = ops.get("decim_macs", 0)
    c["searches_ops"] = ops.get("searches", 0)


@contextlib.contextmanager
def instrument(r, search="v1"):
    """Wrap the stage functions (and np.fft.fft) of the receiver chain for the duration of the block; everything is restored."""
    saved = []

    def wrap(owner, attr, stage, pre, post, tp):
        orig = getattr(owner, attr)

        def w(*a, **k):
            tpos = tp(a) if callable(tp) else int(a[tp]) if tp is not None and len(a) > tp else None
            return r.call(stage, orig, a, k, pre, post, tpos)
        saved.append((owner, attr, orig))
        setattr(owner, attr, w)

    try:
        for s in specs(search):
            wrap(*s)
        saved.append((np.fft, "fft", np.fft.fft))
        np.fft.fft = _fft_wrapper(r, np.fft.fft)
        if search == "fast":
            saved.append((scipy.fft, "fft", scipy.fft.fft))
            scipy.fft.fft = _scipy_fft_wrapper(r, scipy.fft.fft)
        yield r
    finally:
        for owner, attr, orig in reversed(saved):
            setattr(owner, attr, orig)


def burst_signature(bursts):
    """What must not change when the instrumentation is on: start, status, bit errors and the float results of every burst."""
    return [(int(b["start"]), b["status"], b["hdr_ok"], b["pay_ok"], b["bit_errors"], repr(b["start_f"]), repr(b["cfo_hz"]),
             repr(b["sinr_pay_db"]), repr(b["sinr_hdr_db"]), repr(b["sinr_pay_train_db"])) for b in bursts]


def run_instrumented(call, base0, k, w, search="v1"):
    """One call of the final path with the wrappers: (recorder, result, cpu seconds). Event positions become baseband sample
    indices of the recording and only those in the window's own range [k, k + w) are kept."""
    r = Recorder()
    t0 = time.process_time()
    ops0 = dict(RS.OPS)
    with instrument(r, search):
        out = call()
    cpu = time.process_time() - t0
    r.events = [(kind, t + base0, v) for kind, t, v in r.events if k <= t + base0 < k + w]
    if search == "fast":
        alias_fast_counts(r.counts, {key: v - ops0.get(key, 0) for key, v in RS.OPS.items()})
    return r, out, cpu


def work(task):
    """Worker: one window of one input; plain data back (no arrays). task = (name, info, window index, k, w, cprofile[, search
    [, sfo_grid]]); the search method is set as analysis.rx_v1_sync.METHOD (the grid as analysis.rx_v1.SFO_GRID) in this process
    for the call and restored afterwards."""
    name, info, i, k, w, cprof = task[:6]
    search = task[6] if len(task) > 6 else "v1"
    grid = task[7] if len(task) > 7 else rx_v1.SFO_GRID
    old, old_grid = S.METHOD, rx_v1.SFO_GRID
    S.METHOD, rx_v1.SFO_GRID = search, grid
    try:
        return _work(name, info, i, k, w, cprof, search)
    finally:
        S.METHOD, rx_v1.SFO_GRID = old, old_grid


def _work(name, info, i, k, w, cprof, search):
    lo_in, hi_in, base0 = FC.window_bounds(info, k, w)
    x_in = FC.read_window(info, lo_in, hi_in)

    def call():
        return FC.blanked_window(x_in, info, lo_in, k, w, base0, cfilter=True)

    t0 = time.process_time()
    plain = call()
    cpu_plain = time.process_time() - t0
    r, out, cpu_instr = run_instrumented(call, base0, k, w, search)
    same = burst_signature(out[0]) == burst_signature(plain[0]) and out[1:] == plain[1:]
    prof = None
    if cprof:
        pr = cProfile.Profile()
        pr.enable()
        call()
        pr.disable()
        prof = {f"{Path(f).name}:{n}": [v[1], v[2], v[3]] for (f, _, n), v in pstats.Stats(pr).stats.items() if v[2] > 1e-4}
    own = min(w, int(np.ceil(info["n"] * info["p"] / info["q"])) - k)
    return {"input": name, "window": i, "own_s": own / FS, "decoded_s": r.seconds, "cpu_plain": cpu_plain, "cpu_instr": cpu_instr,
            "identical": bool(same), "stages": {s: list(v) for s, v in r.stages.items()}, "counts": dict(r.counts),
            "shapes": {key: {str(s): n for s, n in c.items()} for key, c in r.shapes.items()}, "events": r.events,
            "burst": {f"{m},{rt}": dict(c) for (m, rt), c in r.burst.items()}, "n_bursts": len(out[0]),
            "cand_own": sum(e[0] == "cand" for e in r.events), "n_hdr_ok": sum(bool(b["hdr_ok"]) for b in out[0]), "n_pay_ok": sum(bool(b["pay_ok"]) for b in out[0]), "profile": prof}


# ---------------------------------------------------------------- inputs
def make_noise(path, seconds=NOISE["seconds"], seed=NOISE["seed"], rms=NOISE["rms"]):
    """Seeded complex white noise of RMS `rms` at 226.4 kS/s as cf32."""
    rng = np.random.default_rng(seed)
    n = int(round(seconds * FS))
    with open(path, "wb") as f:
        for a in range(0, n, 1 << 20):
            m = min(1 << 20, n - a)
            (rms / np.sqrt(2) * (rng.standard_normal(m) + 1j * rng.standard_normal(m))).astype(np.complex64).tofile(f)
    return path


def make_ladder(path, p=LADDER):
    """Ladder stream built with the transmitter's own generator (sounder.frame_v1.ladder_blocks_v1, as sounder.tx --ladder), CFO p['cfo_hz'],
    white noise for p['snr_db'] in 34 kHz (noise power in 34 kHz = per-sample variance * 34 / 226.4, signal power = burst RMS power)."""
    n = int(round(p["seconds"] * FS))
    gen = F.ladder_blocks_v1(p["rms_dbfs"], p["gap_s"], payload_bytes=p["payload_bytes"], rates=p["rates"], bursts_per_mode=p["bursts_per_mode"])
    x, got = [np.zeros(2000, complex)], 2000
    for _, blk in gen:
        x.append(blk)
        got += len(blk)
        if got >= n:
            break
    x = np.concatenate(x)[:n]
    x = x * np.exp(2j * np.pi * p["cfo_hz"] * np.arange(len(x)) / FS)
    sigma = np.sqrt(10 ** (p["rms_dbfs"] / 10) * 10 ** (-p["snr_db"] / 10) * FS / 34e3 / 2)
    rng = np.random.default_rng(p["seed"])
    x = x + sigma * (rng.standard_normal(len(x)) + 1j * rng.standard_normal(len(x)))
    x.astype(np.complex64).tofile(path)
    return path


def resolve_inputs(names, tmp, rec_dir, ladder_snr):
    """name -> (path, field_check file info, generated)."""
    out = {}
    g_gen = {"core:sample_rate": FS, "core:datatype": "cf32_le", "sounder:device": None}
    for nm in names:
        if nm == "noise":
            path = make_noise(Path(tmp) / "rx_opcount_noise.cf32")
            info = FC.file_info(path, g_gen, 0.0)
        elif nm == "ladder":
            path = make_ladder(Path(tmp) / "rx_opcount_ladder.cf32", LADDER | {"snr_db": ladder_snr})
            info = FC.file_info(path, g_gen, 0.0)
        else:
            path = Path(rec_dir) / f"rec_rtlsdr_20261026T{SITE_A[nm]}Z.cf32"
            g = FC.meta_global(path)["global"]
            info = FC.file_info(path, g, g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0)))
        out[nm] = (path, info, nm in GENERATED)
    return out


def tasks_of(inputs, window_s, cprof):
    w = int(window_s * FS)
    tasks = []
    for nm, (_, info, _) in inputs.items():
        nout = int(np.ceil(info["n"] * info["p"] / info["q"]))
        tasks += [(nm, info, i, k, w, cprof) for i, k in enumerate(range(0, nout, w))]
    return tasks


# ---------------------------------------------------------------- aggregation
def merge(parts):
    """Sum of the window results of one input."""
    out = {"stages": defaultdict(lambda: [0, 0.0, 0.0]), "counts": Counter(), "shapes": defaultdict(Counter), "burst": defaultdict(Counter),
           "profile": defaultdict(lambda: [0, 0.0, 0.0])}
    for key in ("own_s", "decoded_s", "cpu_plain", "cpu_instr", "n_bursts", "n_hdr_ok", "n_pay_ok", "cand_own"):
        out[key] = sum(p[key] for p in parts)
    out["identical"] = all(p["identical"] for p in parts)
    out["windows"] = len(parts)
    for p in parts:
        for s, v in p["stages"].items():
            for j in range(3):
                out["stages"][s][j] += v[j]
        out["counts"].update(p["counts"])
        for s, c in p["shapes"].items():
            out["shapes"][s].update(c)
        for b, c in p["burst"].items():
            out["burst"][b].update(c)
        for f, v in (p["profile"] or {}).items():
            for j in range(3):
                out["profile"][f][j] += v[j]
    return out


def bins_of(parts, seconds):
    """Events per 1 s bin of the recording (own ranges only, every bin once): kind -> counts per bin; 'fft_points' sums rows x nfft."""
    nb = int(np.ceil(seconds))
    b = {k: np.zeros(nb) for k in ("edge", "cs", "cand", "hdr", "fft", "fft_points")}
    for p in parts:
        for kind, t, v in p["events"]:
            j = int(t // FS)
            if 0 <= j < nb:
                b[kind][j] += 1
                if kind == "fft":
                    b["fft_points"][j] += v
    return b


def per_candidate(parts):
    """Per power edge: number of CFO hypotheses tried (coherent_search calls with the same centre) and FFT calls / points."""
    hist, fcalls, fpts = Counter(), [], []
    for p in parts:
        cs, ff, pt = Counter(), Counter(), Counter()
        for kind, t, v in p["events"]:
            if kind == "cs":
                cs[t] += 1
            elif kind == "fft":
                ff[t] += 1
                pt[t] += v
        hist.update(cs.values())
        fcalls += [ff[c] for c in cs]
        fpts += [pt[c] for c in cs]
    return {"edges_with_search": len(fcalls), "hypotheses_tried_histogram": {str(k): v for k, v in sorted(hist.items())},
            "hypotheses_tried_mean": float(np.average(list(hist), weights=list(hist.values()))) if hist else 0.0,
            "fft_calls_per_edge_mean": float(np.mean(fcalls)) if fcalls else 0.0, "fft_points_per_edge_mean": float(np.mean(fpts)) if fpts else 0.0}


def rate_times_of(m):
    """Per payload rate: ms of CPU per payload burst (payload_stage incl. sample_clock, batched decode share, retry decode share)."""
    acc = defaultdict(Counter)
    for key, c in m["burst"].items():
        a = acc[F.RATE_LABELS[int(key.split(",")[1])]]
        a.update(c)
    return {rate: {"bursts": int(a["n"]), "payload_stage_ms": 1e3 * a["stage_s"] / a["n"], "decode_ms": 1e3 * a["decode_s"] / a["n"],
                   "retry_ms": 1e3 * a["retry_s"] / a["n"],
                   "total_ms": 1e3 * (a["stage_s"] + a["decode_s"] + a["retry_s"]) / a["n"], "payload_symbols": a["pay_symbols"] / a["n"]}
            for rate, a in sorted(acc.items(), key=lambda kv: F.RATE_LABELS.index(kv[0]))}


def summarise(name, parts, info):
    """One input: rates per second of processed input, stage shares, per-second maxima, per-burst decode times."""
    m = merge(parts)
    sec = m["decoded_s"]
    total = m["stages"]["path_total"][1]
    st = {s: {"calls": v[0], "calls_per_s": v[0] / sec, "incl_ms_per_s": 1e3 * v[1] / sec, "excl_ms_per_s": 1e3 * v[2] / sec,
              "share_excl_pct": 100 * v[2] / total} for s, v in sorted(m["stages"].items(), key=lambda kv: -kv[1][2])}
    cnt = {k: {"total": float(v), "per_s": float(v) / sec} for k, v in sorted(m["counts"].items())}
    bins = bins_of(parts, info["n"] * info["p"] / info["q"] / FS)
    mx = {k: {"max": float(v.max()), "mean": float(v.mean()), "p99": float(np.percentile(v, 99)), "bins": len(v)} for k, v in bins.items()}
    prof = sorted(m["profile"].items(), key=lambda kv: -kv[1][1])
    ptot = sum(v[1] for _, v in prof)
    res = {"input": name, "windows": m["windows"], "own_s": m["own_s"], "processed_s": sec, "overlap_factor": sec / m["own_s"],
           "cpu_plain_s": m["cpu_plain"], "cpu_instrumented_s": m["cpu_instr"], "instrumentation_overhead": m["cpu_instr"] / m["cpu_plain"],
           "cpu_plain_s_per_s": m["cpu_plain"] / sec, "identical_with_and_without_instrumentation": m["identical"],
           "bursts_own_range": m["n_bursts"], "header_ok": m["n_hdr_ok"], "payload_ok": m["n_pay_ok"], "stages": st, "counts": cnt,
           "per_second_bins": mx, "per_candidate": per_candidate(parts),
           "shapes": {k: dict(sorted(c.items(), key=lambda kv: -kv[1])[:10]) for k, c in sorted(m["shapes"].items())},
           "cprofile_top": [{"function": f, "calls": v[0], "tottime_pct": 100 * v[1] / ptot, "tottime_ms_per_s": 1e3 * v[1] / sec / 3}
                            for f, v in prof[:20]] if ptot else []}
    res["candidates_own_range"] = m["cand_own"]
    res["false_candidates_per_s"] = (m["cand_own"] - m["n_hdr_ok"]) / m["own_s"]
    ha = m["stages"]["header_stage"][0]
    res["post_detect_ms_per_candidate"] = 1e3 * (m["stages"]["header_stage"][1] + m["stages"]["refine"][1]) / ha if ha else None
    if "ops_fft_points" in m["counts"]:
        res["fft_points_per_edge"] = m["counts"]["ops_fft_points"] / max(m["counts"]["edges"], 1)
    if m["stages"]["payload_stage"][0]:
        res["rate_times"] = rate_times_of(m)
        nb = m["stages"]["payload_stage"][0]
        rest = total - m["stages"]["payload_stage"][1] - m["stages"]["decode_jobs"][1]
        res["per_burst_other_ms"] = 1e3 * rest / (max(m["n_bursts"], 1) * res["overlap_factor"])
        res["payload_decodes"] = nb
    return res


# ---------------------------------------------------------------- report
OPS_ROWS = [  # (label, counter key (summed over parents when it has no '@'), unit, factor)
    ("input samples resampled 250k to 226.4k", "resample_in_samples", "kS", 1e-3),
    ("blanker detector samples", "blanker_detect_samples", "kS", 1e-3),
    ("blanker band-power samples", "blanker_bandpower_samples", "kS", 1e-3),
    ("blanker events", "blanker_events", "1", 1),
    ("channel filter samples (125 taps)", "chfilter_samples", "kS", 1e-3),
    ("power-edge samples (decimate 4)", "edge_samples", "kS", 1e-3),
    ("power edges", "edges", "1", 1),
    ("coherent_search calls (CFO hypotheses)", "coherent_search_calls", "1", 1),
    ("coherent_search fine cells (1024 pt)", "coherent_search_fine_cells", "1", 1),
    ("coherent_search FFT calls", "fft_calls@coherent_search", "1", 1),
    ("coherent_search FFT points rows x nfft", "fft_points@coherent_search", "k", 1e-3),
    ("coherent_search FFT flops (est)", "fft_flops_est@coherent_search", "Mflop", 1e-6),
    ("candidates (detect output)", "candidates", "1", 1),
    ("refine calls", "refine_calls", "1", 1),
    ("header attempts (header_stage)", "header_attempts", "1", 1),
    ("payload_stage calls", "payload_stage_calls", "1", 1),
    ("sample_clock grids (13 retrains each)", "sample_clock_calls", "1", 1),
    ("matched-filter calls", "mf_calls", "1", 1),
    ("matched-filter samples", "mf_samples", "kS", 1e-3),
    ("matched-filter MACs real, direct form (est)", "mf_taps_x_samples", "MMAC", 2e-6),
    ("derotate samples", "derotate_samples", "kS", 1e-3),
    ("regressor rows (Lagrange rows)", "regressor_rows", "k", 1e-3),
    ("train() calls", "train_calls", "1", 1),
    ("train() complex MACs (est)", "train_macs_est", "MMAC", 1e-6),
    ("FFT calls outside coherent_search (pilot ramp)", "fft_calls@other", "1", 1),
    ("header codewords decoded", "codewords_header", "1", 1),
    ("payload codewords decoded", "codewords_payload", "1", 1),
    ("retry codewords decoded", "codewords_retry", "1", 1),
    ("Viterbi trellis steps, header", "viterbi_steps_header", "k", 1e-3),
    ("Viterbi trellis steps, payload", "viterbi_steps_payload", "k", 1e-3),
    ("Viterbi trellis steps, retry", "viterbi_steps_retry", "k", 1e-3),
    ("soft-demap symbols, payload", "soft_demap_symbols_payload", "k", 1e-3),
]


OPS_ROWS_FAST = [("search v2: ranking FFT points (rank_hypotheses, part of the FFT points above)", "search_rank_fft_points", "k", 1e-3),
                 ("search v2: FFT points counted by the wrapper (cross-check = FFT points above)", "fft_points_wrapper", "k", 1e-3),
                 ("search v2: decimation MACs (81-tap FIR, 4:1, real MACs)", "decim_macs", "MMAC", 1e-6),
                 ("search v2: coarse searches counted by the module (rx_v1_search.OPS)", "searches_ops", "1", 1),
                 ("search v2: rank_hypotheses calls", "rank_calls", "1", 1)]


def count_of(res, key):
    """Per second of input of a counter; without '@' the sum over all parents; '@other': all parents but coherent_search."""
    c = res["counts"]
    if key.endswith("@other"):
        base = key[:-6]
        return sum(v["per_s"] for k, v in c.items() if k.startswith(base + "@") and not k.endswith("@coherent_search"))
    if key in c:
        return c[key]["per_s"]
    return sum(v["per_s"] for k, v in c.items() if k.startswith(key + "@"))


def fmt(v):
    return f"{v:,.0f}" if v >= 1000 else f"{v:.3g}"


def ops_table(results):
    names = list(results)
    lines = ["| per second of input | " + " | ".join(names) + " |", "|---|" + "---:|" * len(names)]
    rows = OPS_ROWS + (OPS_ROWS_FAST if any("fft_points_wrapper" in r["counts"] for r in results.values()) else [])
    for label, key, unit, fac in rows:
        lines.append(f"| {label} [{unit}] | " + " | ".join(fmt(fac * count_of(results[nm], key)) for nm in names) + " |")
    return "\n".join(lines)


STAGE_ORDER = ["resample_in", "to_baseband", "blanker_detect", "blanker_bandpower", "blanker_apply", "channel_filter", "decimate", "power_edges",
               "rank_hypotheses", "coarse", "fine", "mf_grid", "mf_at", "detect_v2", "coherent_search", "fft", "matched_filter", "derotate", "refine", "header_stage", "regressors", "train_select", "train",
               "press", "track", "track_adaptive", "track_global", "sample_clock", "payload_stage", "outlier_symbols", "soft_demap", "viterbi",
               "decode_blocks", "decode_jobs", "cw_jobs", "finish", "encode_block", "detect", "receive", "path_total"]


def share_table(results):
    names = list(results)
    lines = ["| stage: exclusive share of path CPU % (inclusive ms per s of input) | " + " | ".join(names) + " |", "|---|" + "---:|" * len(names)]
    for s in STAGE_ORDER:
        if all(s not in results[nm]["stages"] for nm in names):
            continue
        cells = ["-" if s not in results[nm]["stages"] else f"{results[nm]['stages'][s]['share_excl_pct']:.1f} ({results[nm]['stages'][s]['incl_ms_per_s']:.1f})"
                 for nm in names]
        lines.append(f"| {s} | " + " | ".join(cells) + " |")
    lines.append("| total CPU, plain run [ms per s of input] | " + " | ".join(f"{1e3 * results[nm]['cpu_plain_s_per_s']:.0f}" for nm in names) + " |")
    lines.append("| instrumentation overhead [x] | " + " | ".join(f"{results[nm]['instrumentation_overhead']:.2f}" for nm in names) + " |")
    lines.append("| result identical with / without wrappers | " + " | ".join(str(results[nm]["identical_with_and_without_instrumentation"]) for nm in names) + " |")
    return "\n".join(lines)


def max_table(results):
    lines = ["| per 1 s bin | input | mean | p99 | max |", "|---|---|---:|---:|---:|"]
    for nm, r in results.items():
        for k, label in (("edge", "power edges"), ("cs", "coherent_search calls"), ("cand", "candidates"), ("fft", "coherent-search FFT calls"),
                         ("fft_points", "coherent-search FFT points"), ("hdr", "header attempts")):
            b = r["per_second_bins"][k]
            lines.append(f"| {label} | {nm} | {b['mean']:.3g} | {b['p99']:.3g} | {b['max']:.0f} |")
    return "\n".join(lines)


def rate_table(rt):
    lines = ["| rate | payload bursts | payload_stage ms | decode ms | retry decode ms | total ms | payload symbols |", "|---|---:|---:|---:|---:|---:|---:|"]
    for rate, v in rt.items():
        lines.append(f"| {rate} | {v['bursts']} | {v['payload_stage_ms']:.1f} | {v['decode_ms']:.1f} | {v['retry_ms']:.1f} | {v['total_ms']:.1f} | {v['payload_symbols']:.0f} |")
    return "\n".join(lines)


def write_report(out_dir, results, setup):
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(json.dumps({"setup": setup, "inputs": results}, indent=1, default=float))
    md = ["# Receiver operation counts per second of input (task 0034 item 1)", "",
          "Final field path (blanker + channel filter + in-channel retry), windows of 10 s with 1 s overlap; rates per second of processed "
          "input (226.4 kS/s baseband). Setup in results.json.", "", "## Operations per second of input", "", ops_table(results), "",
          "## Share of Python CPU time", "", share_table(results), "", "## Per 1 s bin of the recording", "", max_table(results), ""]
    for nm, r in results.items():
        if "rate_times" in r:
            md += [f"## Decode time per payload burst by rate ({nm})", "", rate_table(r["rate_times"]), "",
                   f"Everything else (sync, header, blanker, filter, resample) per burst: {r['per_burst_other_ms']:.1f} ms.", ""]
        md += [f"## cProfile top ({nm}, % of profiled tottime)", ""] + [f"* {t['function']}: {t['tottime_pct']:.1f} %" for t in r["cprofile_top"][:10]] + [""]
    (out_dir / "table.md").write_text("\n".join(md))


def run(names, window_s, jobs, out_dir, tmp, rec_dir, ladder_snr, cprof=True, search="v1", sfo_grid=None):
    inputs = resolve_inputs(names, tmp, rec_dir, ladder_snr)
    try:
        t0 = time.time()
        sfo_grid = sfo_grid or rx_v1.SFO_GRID
        rows = pmap(work, [t + (search, sfo_grid) for t in tasks_of(inputs, window_s, cprof)], jobs)
        wall = time.time() - t0
    finally:
        for path, _, gen in inputs.values():
            if gen:
                Path(path).unlink(missing_ok=True)
    results = {nm: summarise(nm, [r for r in rows if r["input"] == nm], info) for nm, (_, info, _) in inputs.items()}
    setup = {"search": search, "sfo_grid": sfo_grid, "window_s": window_s, "overlap_s": FC.OVERLAP_S, "lead_s": FC.LEAD_S, "ladder": LADDER | {"snr_db": ladder_snr}, "noise": NOISE,
             "site a": {k: f"rec_rtlsdr_20261026T{v}Z" for k, v in SITE_A.items()}, "jobs": jobs, "wall_s": wall,
             "blanker_layout": FC.BLANKER_LAYOUT,
             "timing": "time.process_time per worker process; windows run concurrently on --jobs cores (cache / SMT contention included)"}
    write_report(Path(out_dir), results, setup)
    return results


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--inputs", default=",".join(DEFAULT_INPUTS), help="comma-separated: " + ",".join(DEFAULT_INPUTS))
    p.add_argument("--window", type=float, default=WINDOW_S)
    p.add_argument("--out", default=str(REPO / "analysis" / "results" / "rx_opcount_20261029"))
    p.add_argument("--recordings", default=str(REPO / "recordings"))
    p.add_argument("--tmp", default="/tmp", help="scratch directory for the generated inputs (deleted afterwards)")
    p.add_argument("--ladder-snr", type=float, default=LADDER["snr_db"], help="SNR in 34 kHz of the synthetic ladder stream, dB")
    p.add_argument("--no-cprofile", action="store_true")
    p.add_argument("--search", choices=["v2", "fast", "v1"], default="v2", help="burst search: v2 (default, alias fast; ADR 0025) or v1 (the earlier search)")
    p.add_argument("--clock-grid", "--sfo-grid", dest="sfo_grid", choices=list(rx_v1.CLOCK_GRIDS), default=None,
                   help="sample-clock grid (default: rx_v1.SFO_GRID, full; environment MODEM_CLOCK_GRID)")
    add_jobs_argument(p)
    a = p.parse_args(argv)
    res = run(a.inputs.split(","), a.window, a.jobs, a.out, a.tmp, a.recordings, a.ladder_snr, not a.no_cprofile, "fast" if a.search == "v2" else a.search,
              a.sfo_grid)
    print(ops_table(res), "", share_table(res), sep="\n")
    return res


if __name__ == "__main__":
    main()

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0076 item 5b: the options of the clock-grid page in ms on the board and kbit/s (no new simulation, no board run).

    python3 -m analysis.clock_grid_options_0076 [--jobs N] [--n-ex 2000] [--out DIR]

What it does, in four steps (everything is glue on existing tables and models):
1. Board stage times: the RESULT lines "stages_ms" of the section `##### stages_after` of `analysis/results/pinned_0076/board_runB0076.log` (item-2 build, pinned core 3);
   per key cell the mean of the two passes of each stage and of the call.
2. Saving in ms per option and cell from those stages (formulas in `OPTIONS`, assumptions in the strings: all 13 grid points cost the same, so `n` of 13 evaluations
   saves (13 - n) / 13 of every per-point grid stage; the bit-identical speed-ups are fractions of single stages, ESTIMATES, not measured).
3. Goodput: `tnc.radio_ack.run_exchange` on a clean channel (as `decode_model_0076.clean_job`, but with the symbol rate as a parameter), profile = `hwprofile.H3_BATCH_NEON`
   as the sender's and the receiver's model, the receiver's decode time scaled so that the MODEL time of the cell drops by the saved board milliseconds:
   new = chain + (model - chain - saved) / (model - chain) x (c0 - chain, c1, c2 terms), chain = 4.04 ms. The model underestimates the largest QPSK cells by up to 20 %; the
   saving is taken in absolute board ms, not as a fraction of the model. Same random seed in every variant (paired). Streaming = `hwprofile.H3_STREAMING` (tail codeword only).
4. dB -> kbit/s: the ladder of `analysis/streaming_goodput_0056.py` (`pick`, `fill_losses`, `best_goodput`; AWGN batch thresholds of the sim-box study of task 0054, all modes
   of the size group), every threshold shifted by the loss d, mean over the Es/N0 span (1 dB above the lowest threshold to 1 dB above the highest) of the relative goodput loss,
   conservative column; applied to the clean goodput of the key cell: loss kbit/s = mean % x goodput. This is an average over operating points, not the loss at one SNR.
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
from analysis import streaming_goodput_0056 as G
from modem.parallel import add_jobs_argument, pmap
from tnc import hwprofile
from tnc.radio_ack import run_exchange

REPO = Path(__file__).resolve().parent.parent
LOG = REPO / "analysis/results/pinned_0076/board_runB0076.log"
OUT = REPO / "analysis/results/clock_grid_options_0076"
CHAIN = S.CHAIN_S
CELLS = [("QPSK 1/2 7936 B", 0, 7936, 0), ("64-QAM 5/6 7936 B", 10, 7936, 0), ("QPSK 1/2 2048 B", 0, 2048, 0), ("64-QAM 5/6 2048 B", 10, 2048, 0), ("QPSK 1/2 7936 B r2", 0, 7936, 2)]
GRID = ("grid regressors", "grid PRESS+training", "grid tracking", "grid ramp FFT", "grid ramp magnitude", "grid rest")
REC_LIMIT = 20000   # symbols
# dB losses AGAINST THE FULL GRID (clock_grid_0053/table.md, pooled over three modes, mean AWGN loss against the oracle minus the `full` column) per user-byte row
# (mean, max-cell), 2048 and 7936 B rows.
DB = {"rec": {2048: (0.00, 0.00), 7936: (0.01, 0.00)}, "refine7": {2048: (0.00, 0.00), 7936: (0.10, 0.36)}, "proposal": {2048: (0.07, 0.27), 7936: (0.89, 3.02)}}
STREAM_PCT = {2048: 0.5, 7936: 0.9}   # grow receiver, mean % goodput loss, streaming_goodput_0056 table (4096 B row for 2048 B), AWGN +-50 ppm


def board_cells(log=LOG, section="stages_after"):
    """{(mode, bytes, rate): {stage: mean ms over the passes, 'call_ms': ...}} for the CELLS."""
    m = re.search(r"^##### " + section + r"\n(.*?)(?=^#####|\Z)", Path(log).read_text(), re.M | re.S)
    acc = {}
    for x in re.findall(r"^RESULT (\{.*\})$", m.group(1), re.M):
        d = json.loads(x)
        if "stages_ms" not in d:
            continue
        k = (d["mode"], d["bytes"], d["rate"])
        acc.setdefault(k, []).append(dict(d["stages_ms"], call_ms=d["call_ms"]))
    return {k: {s: float(np.mean([p[s] for p in v])) for s in v[0]} | {"passes": len(v)} for k, v in acc.items() if k in {(c[1], c[2], c[3]) for c in CELLS}}


def symbols(mode, rate, n):
    return S._dm().work(mode, rate, n)["symbols"]


# saving in ms of every option: function(stage dict, symbols) -> ms
def _grid(s):
    return sum(s[k] for k in GRID)


OPTIONS = {
    "i_A": ("bit-identical restructuring: weights of the Lagrange kernel once per row (frac of x equal for all taps, guard against a power-of-two crossing), hoisted checks; regressors -35 %, grid rest (divide by the gain) -25 %",
            lambda s, n: 0.35 * s["grid regressors"] + 0.25 * s["grid rest"]),
    "i_B": ("i_A + input-pruned ramp FFT (93 % of the 65 536 inputs are zero; first stages free, -20 % of the FFT); NOT bit-identical (other rounding), inside the tie rule only after a differential run",
            lambda s, n: 0.35 * s["grid regressors"] + 0.25 * s["grid rest"] + 0.20 * s["grid ramp FFT"]),
    "i_C": ("ceiling, NOT studied: float32 + NEON (armv7 NEON has no double): regressors, PRESS+training, grid rest -50 %, FFT -20 %; dB loss unknown",
            lambda s, n: 0.5 * (s["grid regressors"] + s["grid PRESS+training"] + s["grid rest"]) + 0.20 * s["grid ramp FFT"]),
    "ii_rec": ("rec: 7 of 13 evaluations below 20 000 symbols, full grid above", lambda s, n: (6 / 13) * _grid(s) if n < REC_LIMIT else 0.0),
    "iii_refine7": ("refine7 on all lengths: 7 of 13 evaluations", lambda s, n: (6 / 13) * _grid(s)),
    "iii_proposal": ("proposal: 5 of 13 evaluations (+-60 ppm, skip below 1000 symbols not relevant)", lambda s, n: (8 / 13) * _grid(s)),
}


def scaled_profile(base, model_ms, saved_ms, name):
    """base with the decode time of this cell reduced by saved_ms (absolute); chain stays."""
    f = 1.0 - saved_ms / (model_ms - 1e3 * CHAIN)
    return replace(base, name=name, decode_c0_s=CHAIN + (base.decode_c0_s - CHAIN) * f, decode_c1_s_per_bit=base.decode_c1_s_per_bit * f,
                   decode_c2_s_per_symbol=tuple(v * f for v in base.decode_c2_s_per_symbol))


def job(a):
    hw, mode, rate, n, n_ex = a
    rng = random.Random(11)
    ready = lambda r_model, m, r, nn: S.draw_r(rng, r_model, 0.10, 1, 0.007)
    b = C.fake_burst(mode, rate, n)
    d = hw.start_delay_s(mode, rate, n)
    tp = tc = nb = 0.0
    for _ in range(n_ex):
        o = run_exchange(b, 0.0, C.Lossless, None, flag_rule=False, hw=hw, ready_fn=ready)
        tp += o.t_end + d
        tc += o.t_end + d + o.bursts * C.OVH_EXTRA
        nb += n
    return dict(kbps_cons=8 * nb / tc / 1e3, kbps_prot=8 * nb / tp / 1e3, decode_ms=1e3 * hw.decode_ready_s(mode, rate, n))


def mean_loss_pct(thr, nbytes, d_db, column="conservative"):
    lo, hi = min(thr.values()), max(thr.values())
    grid = np.arange(np.floor(lo * 4) / 4, hi + 1.0 + 1e-9, G.STEP)
    acc = []
    for x in grid:
        gb, _ = G.best_goodput(thr, nbytes, x, column)
        gs, _ = G.best_goodput({m: t + d_db for m, t in thr.items()}, nbytes, x, column)
        if gb > 0 and x >= lo + 1.0:
            acc.append(100.0 * (1 - gs / gb))
    return float(np.mean(acc))


def awgn_thr(nbytes):
    groups = G.fill_losses(G.pick(G.load()))
    return {m: d["thr"] for m, d in groups[("awgn", nbytes)].items()}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n-ex", type=int, default=2000)
    ap.add_argument("--out", type=Path, default=OUT)
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    cells = board_cells()
    base = hwprofile.H3_BATCH_NEON
    jobs, keys = [], []
    res = {}
    for lab, mode, n, rate in CELLS:
        s = cells[(mode, n, rate)]
        sym = symbols(mode, rate, n)
        model_ms = 1e3 * base.decode_ready_s(mode, rate, n)
        res[lab] = dict(board_call_ms=s["call_ms"], board_grid_ms=_grid(s), symbols=sym, model_ms=model_ms, stages={k: s[k] for k in GRID}, opt={})
        jobs.append((replace(base, name="base"), mode, rate, n, a.n_ex)); keys.append((lab, "base"))
        for k, (_, f) in OPTIONS.items():
            saved = f(s, sym)
            res[lab]["opt"][k] = dict(saved_ms=saved, board_after_ms=s["call_ms"] - saved)
            jobs.append((scaled_profile(base, model_ms, saved, k), mode, rate, n, a.n_ex)); keys.append((lab, k))
        jobs.append((replace(hwprofile.H3_STREAMING, name="stream"), mode, rate, n, a.n_ex)); keys.append((lab, "streaming"))
    out = pmap(job, jobs, jobs=a.jobs)
    for (lab, k), r in zip(keys, out):
        if k == "base":
            res[lab]["base"] = r
        elif k == "streaming":
            res[lab]["streaming"] = r
        else:
            res[lab]["opt"][k].update(r)
    thr = {n: awgn_thr(n) for n in (4096, 7936)}
    for lab, mode, n, rate in CELLS:
        r = res[lab]
        b = r["base"]["kbps_cons"]
        row = "7936" if n == 7936 else "2048"
        for k in ("ii_rec", "iii_refine7", "iii_proposal"):
            o = r["opt"][k]
            key = k.split("_")[1]
            for tag, i in (("mean", 0), ("max", 1)):
                d = DB[key][n][i]
                pct = mean_loss_pct(thr[7936 if n == 7936 else 4096], n, d)
                o[f"db_{tag}"] = d
                o[f"loss_pct_{tag}"] = pct
                o[f"loss_kbps_{tag}"] = pct / 100 * b
                o[f"net_kbps_{tag}"] = o["kbps_cons"] - b - pct / 100 * b
        r["streaming"]["loss_pct"] = STREAM_PCT[n]
        r["streaming"]["net_kbps"] = r["streaming"]["kbps_cons"] - b - STREAM_PCT[n] / 100 * b
        for k in ("i_A", "i_B", "i_C"):
            r["opt"][k]["gain_kbps"] = r["opt"][k]["kbps_cons"] - b
        for k in ("ii_rec", "iii_refine7", "iii_proposal"):
            r["opt"][k]["gain_kbps"] = r["opt"][k]["kbps_cons"] - b
    (a.out / "results.json").write_text(json.dumps(res, indent=1, default=float))
    print("cell | board call | grid | base kbit/s(cons) | " + " | ".join(OPTIONS) + " | streaming")
    for lab, *_ in CELLS:
        r = res[lab]
        print(lab, f"{r['board_call_ms']:.0f} grid {r['board_grid_ms']:.0f} sym {r['symbols']} model {r['model_ms']:.0f} base {r['base']['kbps_cons']:.2f}/{r['base']['kbps_prot']:.2f}")
        for k, o in r["opt"].items():
            extra = f" loss_mean {o['loss_kbps_mean']:.2f} ({o['loss_pct_mean']:.2f}%) net {o['net_kbps_mean']:+.2f} | max-dB loss {o['loss_kbps_max']:.2f} net {o['net_kbps_max']:+.2f}" if "net_kbps_mean" in o else ""
            print(f"   {k}: saved {o['saved_ms']:.0f} ms -> {o['board_after_ms']:.0f}; gain {o['gain_kbps']:+.2f} kbit/s{extra}")
        s = r["streaming"]
        print(f"   streaming: decode {s['decode_ms']:.0f} ms; kbit/s {s['kbps_cons']:.2f}; gain {s['kbps_cons'] - r['base']['kbps_cons']:+.2f}; net {s['net_kbps']:+.2f} (loss {s['loss_pct']}%)")


if __name__ == "__main__":
    main()

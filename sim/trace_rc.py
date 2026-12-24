# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""
trace_rc.py : predict mode availability and closed-loop goodput from a MEASURED fading trace (frames.csv of analysis.analyze).

The extraction lives in analysis/trace.py (validated on the emulator recordings of task 0011, docs/test-plan.md "Trace-driven prediction on
emulator recordings"): amplitude from the received power / main tap (not from snr_db, which saturates when the channel changes within a frame),
phase of the main tap made coherent between frames (analyze.py derotates each frame with its own CFO), deconvolved and interpolated band-limited
to 1 kHz in the complex plane, missing frames filled by Wiener interpolation; mean SNR from the noise floor of P_i / snr_i. The trace is fed to
the rate-control model of ratecontrol.py (same ladder, abstraction and OLLA controller as the Jakes simulations).

usage: python3 trace_rc.py RUN_DIR_or_frames.csv [--burst 512,2048] [--tx-pep-offset 0] [--base 7075] [--convention pep|avg] [--seed 3] [--lower-db 0] [--out FILE.json] [--jobs N]
The controller runs (burst size x strategy base/olla/genie) are independent cells with one seed each (modem.parallel), so the output does not depend on --jobs.
SNR convention: snr_db of frames.csv is the average-power SNR in 34 kHz; Es/N0 at 28.3 ksym/s is 0.797 dB more. ratecontrol.run takes the peak-referenced
SNR (average SNR of a constellation = snr_peak - PAPR): convention pep (default, a PEP-limited transmitter: QPSK average = measured, 16/64-QAM
1.7 dB lower) passes avg + PAPR 5.41 dB; convention avg (equal mean power in all modes, as analysis/link_test on the cabled loopback) zeroes the PAPR
terms and passes the average SNR directly. --tx-pep-offset adds dB of TX power.
--lower-db X (default 0): OLLA thresholds lowered by X dB (task 0032 candidate; PER model and genie unchanged). Each controller run also reports
mode changes per minute (ping-pong) and, for olla, the fraction of bursts one rung too low (ratecontrol.too_low); --out writes all runs as json.
"""
import os, sys, argparse, pathlib
import numpy as np
_SIM = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(_SIM)); sys.path.insert(0, str(_SIM.parent))
_cwd = os.getcwd(); os.chdir(_SIM)
try:
    import ratecontrol as rc
finally:
    os.chdir(_cwd)
from analysis import trace as T
from modem.parallel import add_jobs_argument, pmap, spawn_seeds

PAPR_SOUNDER = T.PAPR_SOUNDER

def load_trace(path):
    """(t, snr_db, sinr_eq15_db, h): h is the complex gain per frame (amplitude sqrt of the received power, phase of the main tap made coherent
    between frames, see analysis.trace.coherent_gain), or None without the main-tap columns."""
    fr = T.load_frames(path)
    return fr["t"], fr["snr_db"], fr["sinr_eq15_db"], fr["hc"]

def gain_series(t, snr_db, h=None, fs=1000.0):
    """(tg, g, mean_esn0_db): power gain on a 1 kHz grid, mean 1, and the mean Es/N0 at 28.3 ksym/s (= average SNR in 34 kHz + 0.797 dB).
    With the complex gain h from load_trace: band-limited interpolation in the complex plane (deconvolved, gaps filled); h with random phase
    (raw main-tap columns) falls back to linear interpolation of |h|^2; without h snr_db is the amplitude (inaccurate above fd of a few Hz)."""
    t = np.asarray(t, float)
    fr = {"t": t, "snr_db": np.asarray(snr_db, float), "h": h, "hc": h, "power_db": np.full(len(t), np.nan), "counter": None,
          "phase_info": {}}
    if h is not None:
        fr["power_db"] = 10 * np.log10(np.abs(h) ** 2 + 1e-300)
    tr = T.extract(fr)
    return tr.tg, tr.g, tr.mean_snr34_db + T.ES_N0_OFFSET_DB

def availability(sinr_db, margin=1.0, pep_limited=False, base=7075.0):
    """fraction of frames in which a mode (at each symbol rate) meets Es/N0 >= PER10 threshold + margin; sinr_db = Es/N0 at 28.3 k of the sounder."""
    out = {}
    for m in rc.LAD:
        for rs in (28300.0, 14150.0, 7075.0):
            es = sinr_db + 10 * np.log10(28300.0 / rs) - ((rc.PAPR[m["mod"]] - PAPR_SOUNDER) if pep_limited else 0.0)
            out[(m["name"], int(rs))] = float(np.mean(es >= m["t10"] + rc.LOSS[m["mod"]] * 0 + margin))
    return out

def run_cell(arg):
    """One controller run (work function for modem.parallel.pmap); returns goodput_kbps and cw_per."""
    convention, base, snr_model, B, strat, T_run, g, lower_db, seed = arg
    with T.ratecontrol_model(convention, base) as r2:
        r = r2.run(snr_model, 0.0, B, strat, T_run, seed=seed, g=g, lower_db=lower_db, rung_metric=(strat == "olla"))
    return {"goodput_kbps": float(r["goodput_kbps"]), "cw_per": float(r["cw_per"]), "mode_changes_per_min": float(r["mode_changes_per_min"]),
            "rung_low_frac": r["rung_low_frac"], "lower_db": lower_db}

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("run"); ap.add_argument("--burst", default="512,2048")
    ap.add_argument("--tx-pep-offset", type=float, default=0.0); ap.add_argument("--base", type=float, default=7075.0)
    ap.add_argument("--convention", choices=["pep", "avg"], default="pep")
    ap.add_argument("--duration", type=float, default=None); ap.add_argument("--seed", type=int, default=3)
    ap.add_argument("--lower-db", type=float, default=0.0); ap.add_argument("--out", default=None)
    add_jobs_argument(ap); a = ap.parse_args()
    fr = T.load_frames(a.run)
    tr = T.extract(fr)
    T_run = (tr.tg[-1] - tr.tg[0]) if a.duration is None else min(a.duration, tr.tg[-1] - tr.tg[0])
    snr34 = tr.mean_snr34_db
    snr_model = T.snr_for_model(snr34, a.convention, a.tx_pep_offset)
    print(f"trace: {len(fr['t'])} frames over {T_run:.1f} s ({tr.n_missing} missing, bridged), amplitude {tr.amp}, interpolation {tr.interp}, phase {tr.phase_info and tr.phase_info.get('phase')}")
    print(f"mean SNR: average power in 34 kHz {snr34:.1f} dB, Es/N0 at 28.3 k {snr34 + T.ES_N0_OFFSET_DB:.1f} dB; model SNR argument {snr_model:.1f} dB ({a.convention} convention)")
    rc.set_base(a.base)
    av = availability(fr["sinr_eq15_db"], pep_limited=(a.convention == "pep"))
    print("mode availability (share of frames with Es/N0 >= PER10 + 1 dB), 28.3 k / 14.15 k / 7.075 k:")
    for m in rc.LAD:
        print(f"  {m['name']:12s} " + "  ".join(f"{100 * av[(m['name'], r)]:5.1f} %" for r in (28300, 14150, 7075)))
    bursts = [int(x) for x in a.burst.split(",")]; strats = ("base", "olla", "genie")
    cells = [(a.convention, a.base, float(snr_model), B, strat, float(T_run - 1.0), tr.g, a.lower_db) for B in bursts for strat in strats]
    out = iter(pmap(run_cell, [c + (sd,) for c, sd in zip(cells, spawn_seeds(a.seed, len(cells)))], jobs=a.jobs))
    res = {}
    for B in bursts:
        row = []
        for strat in strats:
            r = res.setdefault(str(B), {})[strat] = next(out)
            row.append(f"{strat} {r['goodput_kbps']:.1f} kbps (cw PER {r['cw_per']:.2f}, {r['mode_changes_per_min']:.1f} changes/min"
                       + ("" if r["rung_low_frac"] is None else f", {100 * r['rung_low_frac']:.1f} % one rung too low") + ")")
        print(f"burst {B:5d} B (olla lower_db {a.lower_db:g}): " + " | ".join(row))
    if a.out:
        import json
        json.dump({"run": str(a.run), "lower_db": a.lower_db, "convention": a.convention, "snr_model_db": float(snr_model),
                   "duration_s": float(T_run), "results": res}, open(a.out, "w"), indent=1)
if __name__ == "__main__":
    main()

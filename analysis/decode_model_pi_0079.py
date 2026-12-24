# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0079 item 4 (proposal only): decode model of the Raspberry Pi 4 fitted with the method of task 0076 to the Pi log of task 0078.

    python3 -m analysis.decode_model_pi_0079 --jobs 3 [--quick]

Fits NEON (section demod_neon, core 3) and scalar (demod_none) on the 198 cells, builds candidate profiles inside this script (H3 profile with the Pi decode coefficients,
c0 = fitted c0 + CHAIN_S, H3 TX build model kept), runs rule A on all rows, and the clean-channel goodput per (mode, bytes, rate) cell for the H3 preset and the Pi candidate.
No preset is added to tnc/hwprofile.py and nothing else is changed.
"""
import argparse
import json
from dataclasses import replace
from pathlib import Path

import numpy as np

from analysis import decode_model_0076 as M
from modem.parallel import add_jobs_argument, pmap
from tnc import hwprofile

ROOT = Path(__file__).resolve().parent
LOG = ROOT / "results" / "raspi_0078" / "board_pi0078.log"
OUT = ROOT / "results" / "decode_model_pi_0079"
SECTIONS = {"neon": "demod_neon", "scalar": "demod_none"}
H3 = {"neon": hwprofile.H3_BATCH_NEON, "scalar": hwprofile.H3_BATCH_SCALAR}


def pi_rows(log=LOG):
    return {k: M.board_rows(log, s) for k, s in SECTIONS.items()}


def pi_profiles(rows):
    """{'neon': (fit, profile), 'scalar': ...}: H3 preset with the Pi decode coefficients (build_s, prep_s, blind_s, policy kept)."""
    out = {}
    for k, r in rows.items():
        f = M.fit(r)
        out[k] = (f, M.profile_from_fit(f, H3[k], "pi_" + k))
    return out


def _slim(s):
    d = dict(s)
    d["worst"] = {k: v for k, v in s["worst"].items()}
    d["list"] = [dict(x) for x in s["list"]]
    return d


def cells(rows):
    return sorted({(r["mode"], r["bytes"], r["rate"]) for r in rows})


def goodput_cell(a):
    hw, mode, rate, n, n_ex = a
    return M.clean_job((hw, mode, n, n_ex)) if rate == 0 else _rate_job(hw, mode, rate, n, n_ex)


def _rate_job(hw, mode, rate, n, n_ex):
    from analysis import a1_worker_0077 as W
    return dict(W.goodput_job((hw, mode, rate, n, n_ex)))


def run(a):
    rows = pi_rows(a.log)
    prof = pi_profiles(rows)
    out = dict(log=str(a.log.relative_to(ROOT.parent)) if a.log.is_relative_to(ROOT.parent) else str(a.log), chain_s=M.CHAIN_S, fit={}, rule_a={}, coefficients={}, h3_reference={})
    for k, (f, hw) in prof.items():
        rel = M.profile_residuals(hw, rows[k])
        out["fit"][k] = dict(c0_fit=f["c0"], c0_profile=hw.decode_c0_s, c1=f["c1"], c2=list(f["c2"]), n=f["n"], rms=f["rms"], worst=f["worst"], max_over=f["max_over"], max_under=f["max_under"],
                             profile_rms=float(np.sqrt(np.mean(rel ** 2))), profile_largest=float(rel[np.argmax(np.abs(rel))]), by_size_rate=M.size_rate_table(rel, rows[k]))
        out["rule_a"][k] = {}
        for lab, p in (("pi", hw), ("h3_preset_on_pi_times", H3[k])):
            s = M.rule_a_summary(M.rule_a(p, rows[k]))
            out["rule_a"][k][lab] = _slim(dict(s, worst={x: s["worst"][x] for x in ("mode", "bytes", "rate", "pass_", "measured_ms", "f_ms", "timeout_ms", "margin_ms")}))
        out["coefficients"][k] = dict(pi=hw.to_dict(), h3=H3[k].to_dict())
    # goodput: one job per (profile, cell); the H3 column is the unchanged preset
    gp = {}
    n_ex = 300 if a.quick else 4000
    for k, (f, hw) in prof.items():
        cl = cells(rows[k])
        profs = {"h3": replace(H3[k], name="h3"), "pi": replace(hw, name="pi")}
        args = [(p, m, rt, n, n_ex) for (m, n, rt) in cl for p in profs.values()]
        res = pmap(goodput_cell, args, jobs=a.jobs)
        for (p, m, rt, n, _), r in zip(args, res):
            gp.setdefault(k, {}).setdefault(f"{m}:{n}:{rt}", {})[p.name] = dict(cons=r["kbps_cons"], prot=r["kbps_prot"])
    out["goodput"] = gp
    out["n_ex"] = n_ex
    return out, rows, prof


def _row(k, v):
    h, p = v["h3"], v["pi"]
    return f"| {k} | {h['cons']:.2f} | {p['cons']:.2f} | {p['cons'] - h['cons']:+.2f} | {h['prot']:.2f} | {p['prot']:.2f} | {p['prot'] - h['prot']:+.2f} |"


def goodput_table(g):
    L = ["| cell (mode:bytes:rate) | cons H3 | cons Pi | diff | prot H3 | prot Pi | diff |", "|---|---:|---:|---:|---:|---:|---:|"]
    return "\n".join(L + [_row(k, v) for k, v in g.items()])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", type=Path, default=LOG)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--quick", action="store_true")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    out, rows, prof = run(a)
    (a.out / "results.json").write_text(json.dumps(out, indent=1, default=float))
    for k in ("neon", "scalar"):
        (a.out / f"goodput_{k}.md").write_text(goodput_table(out["goodput"][k]) + "\n")
        print(k, {x: out["fit"][k][x] for x in ("c0_fit", "c1", "c2", "rms", "profile_rms", "profile_largest")}, "rule A too short", out["rule_a"][k]["pi"]["too_short"], "min margin",
              out["rule_a"][k]["pi"]["min_margin_ms"])


if __name__ == "__main__":
    main()

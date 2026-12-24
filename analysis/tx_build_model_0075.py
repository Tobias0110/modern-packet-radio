# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0075 item 1: the TX build model `build_s = t0 + t1 x info bits + t2[rate] x symbols` of the h3 presets (tnc.hwprofile `build_t0_s`, `build_t1_s_per_bit`,
`build_t2_s_per_symbol`), its fit against the board build times, and the goodput before (fixed prep_s 0.045 of task 0074) and after (prep_s 0.010 + build_s).

    python3 -m analysis.tx_build_model_0075 [--jobs N] [--quick] [--out DIR]

Fit (`fit()`): `analysis/results/tx_board_0075/board_tx0075.log`, BOTH passes together (264 rows = 2 passes x 4 sizes (7936, 2048, 512, 64 B) x 3 symbol rates x 11 modes, board
medians of 21), unweighted least squares on the build time with five parameters (t0, t1, t2 of rate 0, 1, 2); the symbol counts and information bits are those of
`decode_model_0069.work`. `fit_item1()` is the first fit of task 0075 item 1 (kept for the history row of the report): one size (7936 B, 28.3 ksym/s, pass 1 of
tx_board_0072), t0 and t1 not separable (t0 = 0), t2 at 14.15 / 7.08 ksym/s scaled by the shaping part.
ALPINE cells: 24 seeds x 600 s (0073 and 0074 used 4: the per-seed spread of 49.6-51.2 kbit/s makes a 4-seed cell +-0.4 kbit/s).
Reuses `analysis.tx_start_0073` (clean_job / fade_job, the `model` variant = the profile's start delay) and `analysis.prep_s_0074` (the real RadioLink path).
"""
import argparse
import json
from pathlib import Path

import numpy as np

from analysis import ack_ready_sim_0069 as S
from analysis import prep_s_0074 as P
from analysis import tx_start_0073 as T
from modem.parallel import add_jobs_argument, pmap


LOG75 = T.LOG.parent.parent / "tx_board_0075" / "board_tx0075.log"


def board_rows(log=LOG75):
    """RESULT lines of the log in file order (pass 1 then pass 2), each with `pass`, `info_bits`."""
    import re
    rows = [json.loads(m.group(1)) for m in re.finditer(r"^RESULT (\{.*\})$", Path(log).read_text(), re.M)]
    n = len(rows) // 2
    for k, r in enumerate(rows):
        r["pass"] = 1 if k < n else 2
        r["info_bits"] = S._dm().work(r["mode"], r["rate"], r["bytes"])["info_bits"]
    return rows


def fit():
    """Full model on both passes together -> dict(t0, t1, t2 (3 rates), rows (all rows with board_ms)). Unweighted least squares."""
    rows = board_rows()
    y = np.array([r["median_ms"] for r in rows]) / 1e3
    sy = np.array([r["symbols"] for r in rows], float)
    rt = np.array([r["rate"] for r in rows])
    A = np.stack([np.ones_like(y), np.array([r["info_bits"] for r in rows], float)] + [sy * (rt == k) for k in range(3)], 1)
    c, *_ = np.linalg.lstsq(A, y, rcond=None)
    return dict(t0=float(c[0]), t1=float(c[1]), t2=tuple(float(v) for v in c[2:]), rows=[dict(r, board_ms=1e3 * v) for r, v in zip(rows, y)])


def fit_item1(pass_index=0):
    """The first fit of item 1 (history): board_tx0072, 7936 B, rate 0 only; total = a + b x symbols, t0 = 0, t1 = a / bits, t2 scaled by the shaping per symbol."""
    import re
    rows = [json.loads(m.group(1)) for m in re.finditer(r"^RESULT (\{.*\})$", T.LOG.read_text(), re.M)]
    rows = rows[11 * pass_index:11 * pass_index + 11]
    sy = np.array([r["symbols"] for r in rows], float)
    t = np.array([r["median_ms"] for r in rows]) / 1e3
    sh = np.array([r["shaping_median_ms"] for r in rows]) / 1e3
    bits = S._dm().work(rows[0]["mode"], 0, rows[0]["bytes"])["info_bits"]
    (a, b), *_ = np.linalg.lstsq(np.vstack([np.ones_like(sy), sy]).T, t, rcond=None)
    s_sh = float(sh.sum() / sy.sum())
    return dict(t0=0.0, t1=float(a) / bits, t2=tuple(float(b) + (2 ** r - 1) * s_sh for r in range(3)), a=float(a), b=float(b), shaping_per_symbol=s_sh, bits=bits)


def residuals(hw):
    """Every board row (both passes) with the model value of `hw` and the relative / absolute error."""
    out = []
    for r in fit()["rows"]:
        m = 1e3 * hw.build_s(r["mode"], r["rate"], r["bytes"])
        out.append(dict(pass_=r["pass"], mode=r["mode"], bytes=r["bytes"], rate=r["rate"], board_ms=r["board_ms"], model_ms=m, rel=(m - r["board_ms"]) / r["board_ms"],
                        abs_ms=m - r["board_ms"]))
    return out


def residual_table(res):
    """Per (bytes, rate): max / rms relative error, worst mode (pass), max absolute error in ms."""
    t = []
    for b in (7936, 2048, 512, 64):
        for rt in range(3):
            g = [r for r in res if r["bytes"] == b and r["rate"] == rt]
            w = max(g, key=lambda r: abs(r["rel"]))
            t.append(dict(bytes=b, rate=rt, max_rel=max(abs(r["rel"]) for r in g), rms_rel=float(np.sqrt(np.mean([r["rel"] ** 2 for r in g]))), worst_mode=w["mode"],
                          worst_pass=w["pass_"], max_abs_ms=max(abs(r["abs_ms"]) for r in g), board_ms_range=(min(r["board_ms"] for r in g), max(r["board_ms"] for r in g))))
    return t


def run(jobs=None, quick=False, seeds=24, seconds=600.0, n_ex=4000):
    from dataclasses import replace
    from tnc import hwprofile
    if quick:
        seeds, seconds, n_ex = 1, 60.0, 300
    VARS = ("prep10", "prep45", "model")
    clean = pmap(T.clean_job, [(v, m, n, n_ex) for _, m, n in T.CLEAN for v in VARS], jobs=jobs)
    fade = pmap(T.fade_job, [(v, cap, 18.0, seconds, sd) for cap in (7936, 2048) for v in VARS for sd in range(1, seeds + 1)], jobs=jobs)
    agg = {}
    for r in fade:
        g = agg.setdefault((r["n"], r["variant"]), dict(t_prot=0.0, t_cons=0.0, bytes=0, exchanges=0, delay_s=0.0))
        for f in g:
            g[f] += r[f]
    alpine = [dict(cap=k[0], variant=k[1], kbps_prot=8 * g["bytes"] / g["t_prot"] / 1e3, kbps_cons=8 * g["bytes"] / g["t_cons"] / 1e3,
                   exchanges=g["exchanges"], mean_start_delay_ms=1e3 * g["delay_s"] / g["exchanges"]) for k, g in agg.items()]
    h = T.HW                  # 0069-0075 decode coefficients (frozen, task 0076 item 7)
    h45 = replace(h, prep_s=T.PREP45_S, build_t0_s=0.0, build_t1_s_per_bit=0.0, build_t2_s_per_symbol=(0.0, 0.0, 0.0))
    h10 = replace(h45, prep_s=0.010)
    real = pmap(P.real_path_job, [(hw, 10, n, 30) for n in (7900, 2048) for hw in (h10, h45, h)], jobs=jobs)
    return dict(clean=clean, alpine=alpine, real=real, seconds=seconds, seeds=seeds, n_ex=n_ex, labels={str(m): l for l, m, _ in T.CLEAN})


def main(argv=None):
    from tnc import hwprofile
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("analysis/results/tx_build_model_0075"))
    ap.add_argument("--quick", action="store_true")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    f = fit()
    res = run(a.jobs, a.quick)
    rs = residuals(hwprofile.H3_BATCH_NEON)
    res.update(fit=dict(t0=f["t0"], t1=f["t1"], t2=f["t2"], rows=len(f["rows"])), fit_item1=fit_item1(), residuals=rs, residual_table=residual_table(rs),
               residual_all=dict(max_rel=max(abs(r["rel"]) for r in rs), rms_rel=float(np.sqrt(np.mean([r["rel"] ** 2 for r in rs])))),
               profile={n: dict(prep_s=hwprofile.load(n).prep_s, t0=hwprofile.load(n).build_t0_s, t1=hwprofile.load(n).build_t1_s_per_bit,
                                t2=list(hwprofile.load(n).build_t2_s_per_symbol)) for n in hwprofile.PRESET_NAMES})
    (a.out / "results.json").write_text(json.dumps(res, indent=1))
    c = {(r["mode"], r["n"], r["variant"]): r for r in res["clean"]}
    for lab, m, n in T.CLEAN:
        print("clean", lab, *[(round(c[(m, n, v)]["kbps_cons"], 2), round(c[(m, n, v)]["kbps_prot"], 2)) for v in ("prep10", "prep45", "model")])
    for r in res["alpine"]:
        print("alpine", r["cap"], r["variant"], round(r["kbps_cons"], 2), round(r["kbps_prot"], 2), round(r["mean_start_delay_ms"], 1))
    for r in res["real"]:
        print("real", r)
    print("fit", f["t0"], f["t1"], f["t2"], res["residual_all"])


if __name__ == "__main__":
    main()

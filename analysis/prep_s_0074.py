# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0074 item 1: goodput of the h3 presets before (prep_s 10 ms) and after (prep_s 45 ms), the six cells of task 0073 item 3.

    python3 -m analysis.prep_s_0074 [--jobs N] [--quick] [--out DIR]

Reuses `analysis.tx_start_0073` (clean_job / fade_job, variants prep10, prep45 = the profile's fixed start delay, batch = 10 ms + the per-mode build time of 0073) and, as the
real path, `tnc.radiolink.radio_pair` with a profile (RadioMedium.prep_s comes from the profile): clean 64-QAM 5/6, native messages of 7900 B (the largest that fits one burst),
SNR 40 dB, forced mode; before = the same profile with prep_s 0.010.
"""
import argparse
import json
from dataclasses import replace
from pathlib import Path

from analysis import tx_start_0073 as T
from modem.parallel import add_jobs_argument, pmap
from tnc import hwprofile, radiolink

VARS = ("prep10", "prep45", "batch")


class _VC:
    t = 0.0

    def __call__(self):
        return self.t


def real_path_job(a):
    """Goodput (kbit/s) of back-to-back native messages through two RadioLinks over a clean channel, start delay from the profile."""
    hw, mode, n, count = a
    vc = _VC()
    la, lb = radiolink.radio_pair(snr_db=40.0, fd_hz=0, seed=1, clock=vc, mode=mode, rate=0, hw=hw)
    t, tot, secs = 50.0, 0, 0.0
    for i in range(count):
        vc.t, got = t, {}
        la.send_native("OE3BBB", bytes([i % 250 + 1]) * n, done=lambda r, got=got: got.update(s=r.status))
        while len(la.agg):
            vc.t = max(vc.t, la.medium.busy_until, la.agg.oldest_t() + la.medium.prep_s)
            la.poll()
        end = la.medium.busy_until
        tot += n if got.get("s") == "delivered" else 0
        secs, t = secs + end - t, end
        vc.t = end
        lb.poll()
    return dict(prep_s=la.medium.prep_s, kbps=8 * tot / secs / 1e3, delivered=tot)


def run(jobs=None, quick=False, seeds=4, seconds=600.0, n_ex=4000):
    if quick:
        seeds, seconds, n_ex = 1, 60.0, 300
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
    real = pmap(real_path_job, [(replace(h, prep_s=0.010), 10, 7900, 30), (h, 10, 7900, 30),
                                (replace(h, prep_s=0.010), 10, 2048, 30), (h, 10, 2048, 30)], jobs=jobs)
    return dict(clean=clean, alpine=alpine, real=real, seconds=seconds, seeds=seeds, n_ex=n_ex, labels={str(m): l for l, m, _ in T.CLEAN},
                prep_s={n: hwprofile.load(n).prep_s for n in hwprofile.PRESET_NAMES})


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("analysis/results/prep_s_0074"))
    ap.add_argument("--quick", action="store_true")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    res = run(a.jobs, a.quick)
    (a.out / "results.json").write_text(json.dumps(res, indent=1))
    c = {(r["mode"], r["n"], r["variant"]): r for r in res["clean"]}
    for lab, m, n in T.CLEAN:
        print("clean", lab, *[(round(c[(m, n, v)]["kbps_cons"], 2), round(c[(m, n, v)]["kbps_prot"], 2)) for v in VARS])
    for r in res["alpine"]:
        print("alpine", r["cap"], r["variant"], round(r["kbps_cons"], 2), round(r["kbps_prot"], 2), round(r["mean_start_delay_ms"], 1))
    for r in res["real"]:
        print("real", r)


if __name__ == "__main__":
    main()

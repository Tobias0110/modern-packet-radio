# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0051 item 1(d): goodput of the changed defaults (first contact b2, expiry cost, profile auto) against legacy (the behaviour before task 0048).

    python3 -m analysis.defaults_0051 [--part mix|link|native|all] [--seeds N] [--quick] [--out DIR] [--jobs N]
    sim-box: sim-start d0051 python3 -m analysis.defaults_0051 --part all --seeds 100 --jobs 54

All numbers are END-TO-END goodput in kbit/s: delivered user bytes x 8 / (sum over the messages of arrival -> end of the last exchange of the
message), messages one after the other (the study's metric, analysis/rate_start_0048.py; the burst is not counted alone, probes, pings, retries and
the exchange overhead are in the time).
  mix     the study's traffic mix (60 messages of 256 .. 7936 B, gaps log-uniform 1 .. 600 s, channels awgn / fade5 / fade13 / drift / steps / walk ...,
          SNR 10 / 16 / 22 dB, `Sim` of the study = one station, ack_policy all): legacy | new (b2 + cost + auto) | new_a (the new profile but first contact a,
          i.e. the effect of b2 alone is new - new_a) | new_fixed | new_mobile
  link    the same mix through two RadioLinks (radio_pair, the TNC's own aggregator and ack_policy urgent), KISS path (`send`: AX.25 I frames of 256 B,
          sizes up to 7936 B) and native path (`send_native`: one message per item; automatic mode refuses more than max_frame = 2414 B, so the native
          mix has sizes up to 2048 B only), rate_start legacy | default, awgn and 5 Hz Rayleigh fading, SNR 10 / 16 / 22 dB
  native  analysis/native_goodput_0048.py rerun (forced modes: the policy must be a no-op) against the committed results of task 0048
"""
import argparse
import json
import math
import time
from pathlib import Path

import numpy as np

from analysis import rate_start_0048 as R
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
from tnc import ax25, radiolink

OUT = Path(__file__).resolve().parent / "results" / "defaults_0051"
NEW = dict(first_contact="b2", expiry="cost", profile="fixed", detect=True)
R.MIX_POL.update({"legacy": (None, 0.0, False), "new": (NEW, 0.0, False), "new_a": (dict(NEW, first_contact="a"), 0.0, False),
                  "new_fixed": (dict(NEW, detect=False), 0.0, False), "new_mobile": (dict(NEW, profile="mobile", detect=False), 0.0, False)})
MIX_POLS = ("legacy", "new", "new_a", "new_fixed", "new_mobile")
LINK_CH = (("awgn", 0.0), ("fade5", 5.0))
HDR = len(ax25.i_frame("OE3BBB-1", "OE3AAA-1", 0, 0, b""))
NATIVE_SIZES = (256, 512, 1024, 2048)


class VClock:
    t = 0.0

    def __call__(self):
        return self.t


def link_run(task):
    path, pol, ch, snr, seed = task
    fd = dict(LINK_CH)[ch]
    rng = np.random.default_rng(seed + 12345)
    sizes = rng.choice(R.MIX_SIZES if path == "kiss" else NATIVE_SIZES, R.N_MSG)
    gaps = np.exp(rng.uniform(math.log(1.0), math.log(600.0), R.N_MSG))
    vc = VClock()
    a, b = radiolink.radio_pair(snr_db=snr, fd_hz=fd, seed=seed % (2 ** 31), clock=vc, rate_start="legacy" if pol == "legacy" else "default")
    t, tot, secs, lost, pings = 50.0, 0, 0.0, 0, 0
    for i, (n, g) in enumerate(zip(sizes, gaps)):
        t += g
        vc.t, n = t, int(n)
        got = {"n": 0}
        if path == "native":
            a.send_native("OE3BBB", bytes([i % 250 + 1]) * n, done=lambda r, got=got, n=n: got.update(n=n if r.status == "delivered" else 0))
        else:
            for j in range(-(-n // 256)):
                a.send(ax25.i_frame("OE3BBB-1", "OE3AAA-1", j % 8, 0, bytes([i % 250 + 1]) * min(256, n - 256 * j)), "OE3BBB")     # hop = b's full call (task 0093 A: same bursts as before)
        while not a.idle() and len(a.agg):
            q = a.agg.oldest_t()
            vc.t = max(vc.t, a.medium.busy_until, q + a.medium.prep_s)
            a.poll()
        end = a.medium.busy_until
        if path == "kiss":
            vc.t = end + 1.0
            got["n"] = sum(len(f) - HDR for f, _ in b.poll())              # delivered user bytes = AX.25 information fields
        vc.t = max(vc.t, end)
        b.poll()
        tot, secs, lost, t = tot + got["n"], secs + (end - t), lost + n - got["n"], max(t, end)
    pings = sum(r.probe for r in a.results)
    return dict(gp=R.gp(tot, secs), bytes=tot, secs=secs, lost_frac=lost / int(sizes.sum()), pings=pings, exchanges=a.stats["exchanges"])


def stat(vals):
    return R.ci(vals)


def run_mix(seeds, jobs, quick):
    chs, snrs = (("awgn", "fade5"), (16.0,)) if quick else (R.MIX_CH, R.SNR0)
    tasks = [(k, s, p, sd) for k in chs for s in snrs for p in MIX_POLS for sd in seeds]
    t = time.time()
    res = pmap(R.mix_run, tasks, jobs=jobs)
    by = {}
    for tk, r in zip(tasks, res):
        by.setdefault(tk[:3], []).append(r)
    cells = {}
    for (k, s, p), rs in by.items():
        rl = by[(k, s, "legacy")]
        c = {"gp": stat([r["gp"] for r in rs]), "lost_frac": stat([r["lost_frac"] for r in rs]), "pings": stat([r["pings"] for r in rs]),
             "d_gp_vs_legacy": R.paired([r["gp"] for r in rs], [r["gp"] for r in rl])}
        for cl in rs[0]["cls"]:
            c["gp_" + cl] = stat([r["cls"][cl] for r in rs])
        cells[f"{k}|{s}|{p}"] = c
    print(f"mix: {len(tasks)} runs in {time.time() - t:.0f} s", flush=True)
    return cells


def run_link(seeds, jobs, quick):
    snrs = (16.0,) if quick else R.SNR0
    tasks = [(pa, p, ch, s, sd) for pa in ("kiss", "native") for ch, _ in LINK_CH for s in snrs for p in ("legacy", "default") for sd in seeds]
    t = time.time()
    res = pmap(link_run, tasks, jobs=jobs)
    by = {}
    for tk, r in zip(tasks, res):
        by.setdefault(tk[:4], []).append(r)
    cells = {}
    for (pa, p, ch, s), rs in by.items():
        rl = by[(pa, "legacy", ch, s)]
        cells[f"{pa}|{ch}|{s}|{p}"] = {"gp": stat([r["gp"] for r in rs]), "lost_frac": stat([r["lost_frac"] for r in rs]), "pings": stat([r["pings"] for r in rs]),
                                       "d_gp_vs_legacy": R.paired([r["gp"] for r in rs], [r["gp"] for r in rl])}
    print(f"link: {len(tasks)} runs in {time.time() - t:.0f} s", flush=True)
    return cells


def run_native(jobs, out):
    from analysis import native_goodput_0048 as N
    d = out / "native_goodput"
    N.main(["--out", str(d), "--jobs", str(jobs), "--seeds", "6"])      # 6 seeds as the committed run of task 0048
    new = json.loads((d / "results.json").read_text())
    old = json.loads((N.Path(N.__file__).parent / "results" / "native_goodput_0048" / "results.json").read_text())
    return {"new": new, "old": old}


def write_csv(res, out):
    """mix.csv / link.csv: goodput in kbit/s (mean, 95 % half width) per cell and variant, and the paired difference to legacy."""
    for part in ("mix", "link"):
        if part in res:
            rows = ["cell,variant,gp_kbps,gp_ci,d_vs_legacy_kbps,d_ci,pings,lost_frac"]
            for k, c in sorted(res[part].items()):
                *cell, var = k.split("|")
                rows.append(",".join([";".join(cell), var, f"{c['gp'][0]:.3f}", f"{c['gp'][1]:.3f}", f"{c['d_gp_vs_legacy'][0]:.3f}", f"{c['d_gp_vs_legacy'][1]:.3f}",
                                      f"{c['pings'][0]:.2f}", f"{c['lost_frac'][0]:.4f}"]))
            (out / f"{part}.csv").write_text("\n".join(rows) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--part", choices=["mix", "link", "native", "csv", "all"], default="all")
    ap.add_argument("--seeds", type=int, default=100)
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--master-seed", type=int, default=510001)
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    seeds = spawn_seeds(a.master_seed, 4 if a.quick else a.seeds)
    f = a.out / "results.json"
    res = json.loads(f.read_text()) if f.exists() and not a.quick else {}
    res["meta"] = dict(seeds=len(seeds), master_seed=a.master_seed, n_msg=R.N_MSG, quick=a.quick, new=NEW)
    if a.part in ("mix", "all"):
        res["mix"] = run_mix(seeds, a.jobs, a.quick)
    if a.part in ("link", "all"):
        res["link"] = run_link(seeds, a.jobs, a.quick)
    if a.part in ("native", "all"):
        res["native"] = run_native(a.jobs, a.out)
    f.write_text(json.dumps(res, indent=1, sort_keys=True, default=float))
    write_csv(res, a.out)
    print("wrote", f)


if __name__ == "__main__":
    main()

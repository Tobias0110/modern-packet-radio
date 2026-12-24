# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0051 item 5 (low-priority study follow-ups; simulation and analysis only, nothing transmits, no default is changed).

    python3 -m analysis.followups_0051 [--part bias|gap|all] [--seeds N] [--quick] [--out DIR] [--jobs N]
    sim-box: sim-start fu0051 python3 -m analysis.followups_0051 --part all --seeds 100 --jobs 54

(a) per-rate header bias `hdr_bias_db=FIELD_HDR_BIAS_DB` (tnc/ratestart.py, option): the study mix and the first-contact cases of
    analysis/rate_start_0048.py with the NEW defaults (first contact b2, expiry cost, profile fixed + detector), with and without the bias. The
    emulator of the study has no header bias, so the bias is run against an emulator whose header report is 0.7 dB low (what the field comparison
    says; `emu07`) and against the unchanged emulator (`emu0`; the cost if the field value were wrong for the channel). Paired seeds.
(b) attack and decay of the rate controller (modem/olla.py) on drift / steps / walk (+ awgn, fade5 as controls): counterfactual runs (margin frozen,
    oracle estimate) that split the oracle gap, a per-burst classification, time series, and a sweep of the controller constants
    (ANALYSIS ONLY, nothing is adopted). `mix` = the study's mix (60 messages, gaps 1 s .. 10 min), `dense` = 1 .. 4 kB messages every 5 .. 30 s (the
    controller sees a burst every few seconds: what attack and decay are about).
All numbers are end-to-end goodput in kbit/s (user bytes over arrival -> end of the last exchange of each message, as the study).
"""
import argparse
import json
import math
import random
import time
from pathlib import Path

import numpy as np

from analysis import rate_start_0048 as R
from modem import olla
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
from tnc.aggregator import DESIGN, TxFrame
from tnc.radio_ack import run_exchange
from tnc.radiolink import ChannelEnv
from tnc.ratestart import FIELD_HDR_BIAS_DB

OUT = Path(__file__).resolve().parent / "results" / "followups_0051"
NEW = dict(first_contact="b2", expiry="cost", profile="fixed", detect=True)
MARGIN0 = 1.0


class LowEnv(ChannelEnv):
    """The study's emulator with a header SINR report `low` dB below the truth (field: payload minus header snr34 = +0.7 dB at the fast rates)."""

    def __init__(self, *a, low=0.0, **k):
        super().__init__(*a, **k)
        self.low = low

    def report_hdr(self, t):
        return super().report_hdr(t) - self.low


class Sim2(R.Sim):
    """The study's Sim with (1) a header bias in the emulator, (2) Olla constants, (3) a richer burst log."""

    def __init__(self, ch, pol_kw, seed, hdr_low=0.0, ok=None, oracle=False, margin_frozen=False):
        super().__init__(ch, pol_kw, seed, oracle=oracle)
        self.env = LowEnv(ch, random.Random(seed), low=hdr_low)
        ok = dict(ok or {})
        if margin_frozen:
            ok.update(up=0.0, down=0.0, lost_margin=0.0)
        self.rates.factory = lambda key: olla.Olla(DESIGN, margin=MARGIN0, **ok)
        self.blog = []

    def message(self, t_arr, n):
        self._hear_until(t_arr)
        t = max(t_arr, self.t_free) + 0.01
        nf = -(-n // 256)
        sizes = [256] * (nf - 1) + [n - 256 * (nf - 1)]
        self.mid += 1
        pay = {}
        for i, s in enumerate(sizes):
            fb = ((self.mid << 8) | i).to_bytes(4, "big") + bytes(s + 12)
            pay[fb[:4]] = s
            self.agg.add_tx(TxFrame(fb, R.KEY, t_arr))
        got = failed = bursts = 0
        while len(self.agg):
            o = self.rates._o(R.KEY)
            if self.oracle and self.mid > 1:
                o.est = R.local_mean(self.ch, t)
            est, mar = o.est, o.margin
            b = self.agg.build(t, until=t)
            out = run_exchange(b, t, self.env, self.rates)
            r = out.result
            if b.probe:
                self.pings += 1
                if r.status == "unreachable":
                    self.unreach += 1
                    r.failed_frames = self.agg.fail_queue(R.KEY, t)
                    failed += sum(pay.pop(f.frame[:4], 0) for f in r.failed_frames)
            else:
                bursts += 1
                self.gave_up += r.status == "gave_up"
                tr = R.local_mean(self.ch, t)
                self.blog.append((t, out.t_end, b.opt.info_rate, R.oracle_option(tr, MARGIN0).info_rate, est, tr, mar, r.transmissions, r.status))
                for _, f in out.frames:
                    got += pay.pop(f[:4], 0)
            t = out.t_end
        self.t_free = t
        return dict(t_arr=t_arr, t_end=t, n=n, delivered=got, failed=failed, bursts=bursts)


def traffic(kind, seed):
    rng = np.random.default_rng(seed + 12345)
    if kind == "dense":
        n = 90
        return rng.choice((1024, 2048, 4096), n), rng.uniform(5.0, 30.0, n)
    return rng.choice(R.MIX_SIZES, R.N_MSG), np.exp(rng.uniform(math.log(1.0), math.log(600.0), R.N_MSG))


def run_traffic(sim, sizes, gaps):
    t, tot, secs, lost = 50.0, 0, 0.0, 0
    for n, g in zip(sizes, gaps):
        t += g
        m = sim.message(t, int(n))
        tot, secs, lost, t = tot + m["delivered"], secs + (m["t_end"] - t), lost + int(n) - m["delivered"], max(t, m["t_end"])
    return tot, secs, lost, int(sizes.sum())


# ---------------------------------------------------------------- (a) bias
BIAS_VARIANTS = {          # name -> (hdr_bias_db of the policy, hdr_low of the emulator)
    "nobias_emu0": (0.0, 0.0), "bias_emu0": (FIELD_HDR_BIAS_DB, 0.0),
    "nobias_emu07": (0.0, 0.7), "bias_emu07": (FIELD_HDR_BIAS_DB, 0.7),
}


def pol_kw(bias):
    return dict(NEW, hdr_bias_db=bias)


def bias_mix(task):
    kind, snr0, var, seed = task
    bias, low = BIAS_VARIANTS[var]
    sizes, gaps = traffic("mix", seed)
    sim = Sim2(R.make_channel(kind, snr0, seed), pol_kw(bias), seed, hdr_low=low)
    tot, secs, lost, tb = run_traffic(sim, sizes, gaps)
    return dict(gp=R.gp(tot, secs), lost_frac=lost / tb, pings=sim.pings)


def bias_first(task):
    kind, snr0, size, var, seed = task
    bias, low = BIAS_VARIANTS[var]
    ch = R.make_channel(kind, snr0, seed)
    t0 = 100.0 + (seed % 997) * 1.3
    sim = Sim2(ch, pol_kw(bias), seed, hdr_low=low)
    t, tot, msgs = t0, 0, []
    for _ in range(10):
        m = sim.message(t, size)
        msgs.append(m)
        t, tot = m["t_end"], tot + m["delivered"]
    f = sim.blog[0]
    orc = R.oracle_option(f[5]).info_rate
    return dict(gp=R.gp(tot, t - t0), t_msg1=msgs[0]["t_end"] - t0, rate_rel=f[2] / orc, hi=float(f[2] > orc * 1.001),
                lost=sum(m["n"] - m["delivered"] for m in msgs) / (10 * size))


def agg_cells(tasks, res):
    """tasks = (cell..., variant, seed): cell -> variant -> {metric: ci} with the paired difference of `gp` to the no-bias variant on the same emulator."""
    by = {}
    for tk, r in zip(tasks, res):
        by.setdefault(tk[:-1], []).append(r)
    cells = {}
    for k, rs in by.items():
        cell, var = k[:-1], k[-1]
        rr = by[cell + ("nobias_" + var.split("_")[1],)]
        c = {m: R.ci([r[m] for r in rs]) for m in rs[0]}
        c["d_gp"] = R.paired([r["gp"] for r in rs], [r["gp"] for r in rr])
        cells["|".join(map(str, cell)) + "|" + var] = c
    return cells


def run_bias(seeds, jobs, quick):
    out = {}
    chs, snrs = (("awgn", "fade5", "walk"), (16.0,)) if quick else (R.MIX_CH, R.SNR0)
    tasks = [(k, s, v, sd) for k in chs for s in snrs for v in BIAS_VARIANTS for sd in seeds]
    t = time.time()
    out["mix"] = agg_cells(tasks, pmap(bias_mix, tasks, jobs=jobs))
    print(f"bias mix: {len(tasks)} runs in {time.time() - t:.0f} s", flush=True)
    chs, snrs, sizes = (("awgn", "fade5"), (16.0,), (256, 2048)) if quick else (R.FIRST_CH, R.SNR0, R.SIZES3)
    tasks = [(k, s, z, v, sd) for k in chs for s in snrs for z in sizes for v in BIAS_VARIANTS for sd in seeds]
    t = time.time()
    out["first"] = agg_cells(tasks, pmap(bias_first, tasks, jobs=jobs))
    print(f"bias first: {len(tasks)} runs in {time.time() - t:.0f} s", flush=True)
    return out


# ---------------------------------------------------------------- (b) attack / decay
GAP_CH = ("awgn", "fade5", "drift", "steps", "walk")
VARIANTS = {          # counterfactuals: frozen margin (up = down = lost = 0, margin 1 dB), oracle estimate (the channel's local mean)
    "base": {},
    "m_frozen": dict(frozen=True),
    "orc": dict(oracle=True),
    "orc_frozen": dict(oracle=True, frozen=True),
}
SWEEP = {              # one constant at a time around the new defaults (alpha 0.15 from the fixed profile); NOT adopted
    "alpha0.25": dict(pol=dict(alpha=0.25)), "alpha0.35": dict(pol=dict(alpha=0.35)), "alpha0.5": dict(pol=dict(alpha=0.5)),
    "up0.15": dict(ok=dict(up=0.15)), "up0.5": dict(ok=dict(up=0.5)),
    "down0.07": dict(ok=dict(down=0.07)), "down0.1": dict(ok=dict(down=0.1)), "down0.2": dict(ok=dict(down=0.2)),
    "lost0.5": dict(ok=dict(lost_margin=0.5)), "lost2": dict(ok=dict(lost_margin=2.0)),
    "lo0": dict(ok=dict(lo=0.0)), "hi4": dict(ok=dict(hi=4.0)), "hi6": dict(ok=dict(hi=6.0)),
    "drop_a": dict(ok=dict(dropout_rule="a")), "drop_b": dict(ok=dict(dropout_rule="b")), "drop_c": dict(ok=dict(dropout_rule="c")),
    "l_base3": dict(pol=dict(lost_to_base=3)), "l_base1": dict(pol=dict(lost_to_base=1)),
    "combo1": dict(pol=dict(alpha=0.25), ok=dict(down=0.1, dropout_rule="c")),
    "combo2": dict(pol=dict(alpha=0.25), ok=dict(down=0.1, hi=6.0, dropout_rule="c")),
    "combo3": dict(pol=dict(alpha=0.35), ok=dict(up=0.2, down=0.2, hi=6.0, dropout_rule="c")),
    "hi3": dict(ok=dict(hi=3.0)),
    "hi4_down0.2": dict(ok=dict(hi=4.0, down=0.2)),
    "hi4_up0.2_down0.15": dict(ok=dict(hi=4.0, up=0.2, down=0.15)),
    "hi4_up0.15_down0.2_a0.25": dict(pol=dict(alpha=0.25), ok=dict(hi=4.0, up=0.15, down=0.2)),
}
ALLV = {**VARIANTS, **SWEEP}


def make_sim(var, ch, seed):
    v = ALLV[var]
    kw = dict(NEW, overrides=v["pol"]) if "pol" in v else dict(NEW)
    return Sim2(ch, kw, seed, ok=v.get("ok"), oracle=v.get("oracle", False), margin_frozen=v.get("frozen", False))


def classify(blog):
    """Time share and info-rate deficit (kbit/s averaged over the run) per class of data exchange: the chosen rate against the rate an oracle with
    the channel's local mean picks (margin 1 dB). high = chosen above the oracle (the attack case: failures, retries); low_margin = below it and
    the controller margin is more than 0.5 dB above its start value (decay too slow); low_est = below it with the margin normal (the estimate lags)."""
    total = sum(b[1] - b[0] for b in blog)          # exchange time (silent gaps are not counted)
    cls = {k: [0.0, 0.0] for k in ("equal", "high", "low_margin", "low_est")}
    retry = 0.0
    for t0, t1, c, o, est, tr, mar, tx, st in blog:
        dt = t1 - t0
        k = "equal" if abs(c - o) < 1.0 else "high" if c > o else ("low_margin" if mar > MARGIN0 + 0.5 else "low_est")
        cls[k][0] += dt
        cls[k][1] += abs(o - c) * dt
        retry += dt * (tx > 1)
    mar = sum((b[1] - b[0]) * b[6] for b in blog) / total
    hi = sum((b[1] - b[0]) * (b[6] > MARGIN0 + 2.0) for b in blog) / total
    return {k: [v[0] / total, v[1] / total / 1e3] for k, v in cls.items()} | {"retry_share": retry / total, "mean_margin_db": mar, "margin_over3_share": hi}


def gap_run(task):
    kind, snr0, traf, var, seed, series = task
    sizes, gaps = traffic(traf, seed)
    sim = make_sim(var, R.make_channel(kind, snr0, seed), seed)
    tot, secs, lost, tb = run_traffic(sim, sizes, gaps)
    r = dict(gp=R.gp(tot, secs), lost_frac=lost / tb, pings=sim.pings)
    if var in ("base", "m_frozen"):
        r["cls"] = classify(sim.blog)
        r["err_db"] = float(np.mean([b[4] - b[5] for b in sim.blog if b[4] is not None]))
        r["abs_err_db"] = float(np.mean([abs(b[4] - b[5]) for b in sim.blog if b[4] is not None]))
    if series and var == "base":
        r["series"] = [[round(float(x), 2) if x is not None else None for x in b[:7]] for b in sim.blog]
    return r


def run_gap(seeds, jobs, quick):
    chs, snrs = (("awgn", "drift", "walk"), (16.0,)) if quick else (GAP_CH, R.SNR0)
    vars_ = list(ALLV) if not quick else ["base", "m_frozen", "orc", "orc_frozen", "alpha0.5", "drop_c"]
    tasks = [(k, s, tf, v, sd, i < 2) for k in chs for s in snrs for tf in ("mix", "dense") for v in vars_ for i, sd in enumerate(seeds)]
    t = time.time()
    res = pmap(gap_run, tasks, jobs=jobs)
    by, cells, series = {}, {}, {}
    for tk, r in zip(tasks, res):
        by.setdefault(tk[:4], []).append(r)
        if "series" in r:
            series[f"{tk[0]}|{tk[1]}|{tk[2]}|{tk[4]}"] = r["series"]
    for (k, s, tf, v), rs in by.items():
        rb = by[(k, s, tf, "base")]
        c = {"gp": R.ci([r["gp"] for r in rs]), "lost_frac": R.ci([r["lost_frac"] for r in rs]), "pings": R.ci([r["pings"] for r in rs]),
             "d_gp_vs_base": R.paired([r["gp"] for r in rs], [r["gp"] for r in rb])}
        if "cls" in rs[0]:
            for kk in rs[0]["cls"]:
                if kk in ("retry_share", "mean_margin_db", "margin_over3_share"):
                    c[kk] = R.ci([r["cls"][kk] for r in rs])
                else:
                    for j, nm in enumerate(("share", "deficit_kbps")):
                        c[f"{kk}_{nm}"] = R.ci([r["cls"][kk][j] for r in rs])
            c["err_db"], c["abs_err_db"] = R.ci([r["err_db"] for r in rs]), R.ci([r["abs_err_db"] for r in rs])
        cells[f"{k}|{s}|{tf}|{v}"] = c
    print(f"gap: {len(tasks)} runs in {time.time() - t:.0f} s", flush=True)
    return cells, series


def write_csv(res, out):
    if "bias" in res:
        for part in ("mix", "first"):
            rows = ["cell,variant,gp_kbps,gp_ci,d_vs_nobias_same_emulator_kbps,d_ci"]
            for k, c in sorted(res["bias"][part].items()):
                *cell, var = k.split("|")
                rows.append(",".join([";".join(cell), var, f"{c['gp'][0]:.3f}", f"{c['gp'][1]:.3f}", f"{c['d_gp'][0]:.3f}", f"{c['d_gp'][1]:.3f}"]))
            (out / f"bias_{part}.csv").write_text("\n".join(rows) + "\n")
    if "gap" in res:
        rows = ["channel,snr,traffic,variant,gp_kbps,gp_ci,d_vs_base_kbps,d_ci,lost_frac"]
        for k, c in sorted(res["gap"].items()):
            ch, s, tf, v = k.split("|")
            rows.append(",".join([ch, s, tf, v, f"{c['gp'][0]:.3f}", f"{c['gp'][1]:.3f}", f"{c['d_gp_vs_base'][0]:.3f}", f"{c['d_gp_vs_base'][1]:.3f}", f"{c['lost_frac'][0]:.4f}"]))
        (out / "gap.csv").write_text("\n".join(rows) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--part", choices=["bias", "gap", "csv", "all"], default="all")
    ap.add_argument("--seeds", type=int, default=100)
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--master-seed", type=int, default=510501)
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    seeds = spawn_seeds(a.master_seed, 3 if a.quick else a.seeds)
    f = a.out / "results.json"
    res = json.loads(f.read_text()) if f.exists() and not a.quick else {}
    res["meta"] = dict(seeds=len(seeds), master_seed=a.master_seed, quick=a.quick, new=NEW, field_bias=FIELD_HDR_BIAS_DB)
    if a.part in ("bias", "all"):
        res["bias"] = run_bias(seeds, a.jobs, a.quick)
    if a.part in ("gap", "all"):
        res["gap"], ser = run_gap(seeds, a.jobs, a.quick)
        (a.out / "series.json").write_text(json.dumps(ser))
    f.write_text(json.dumps(res, indent=1, sort_keys=True, default=float))
    write_csv(res, a.out)
    print("wrote", f)


if __name__ == "__main__":
    main()

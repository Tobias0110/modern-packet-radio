# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Oracle check of the implemented TNC aggregator + radio ACK (task 0040 item 4) against the study of task 0037 (sim/tnc_aggregate.py).

    MODEM_JOBS=2 python3 -m sim.tnc_aggregator_check [--jobs N] [--seeds 8] [--quick] [--out analysis/results/tnc_aggregator_20261030]

`ImplSim` is the study's simulator (`sim.tnc_aggregate.Sim`: same event loop, AX.25 sender/receiver models, trace replay) with its burst
building and exchange replaced by the code in `tnc/` (Aggregator, RateBook, radio_ack.run_exchange, tnc.pack); the loss draws come from
the study's logistic curve and its random generator in the study's order, so on the same seed the two simulators see the same random
numbers. What may differ: the implemented burst cap counts the offset fields (the study the 2-byte length prefixes only), the study's
'offset' packing is what tnc.pack does, partial delivery on give-up ('part'), and the ACK rule: ack_policy 'all' (as simulated: ACK
after every burst) and 'aggregated' (the rule of the design: no ACK for single-frame single-codeword bursts, probe ACK for the rate controller).
Compared: goodput, burst counts, ACK bursts, frames per burst, retries (transfers) and bursts, frames per burst, air time, latency
(trace replay), study variant 'agg_offset_part' with and without 'rack'.
"""
import argparse
import json
import os
import sys
from dataclasses import replace

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from modem.parallel import add_jobs_argument, pmap     # noqa: E402
from sim import tnc_aggregate as T                                   # noqa: E402
from tnc import radio_ack                                            # noqa: E402
from tnc import trace as tnctrace                                    # noqa: E402
from tnc.aggregator import BCAST, Aggregator, RateBook, TxFrame      # noqa: E402

REPO = T.REPO


class SimRates(RateBook):
    """The study's mode choice and feedback behind the RateBook interface (so that the same Olla objects and calls are used)."""

    def __init__(self, sim, stn):
        super().__init__()
        self.sim, self.stn = sim, stn

    def choose(self, key):
        return self.sim.option(self.stn, key)

    def update(self, key, ack, cw_ok=(), snr34_db=None):
        if self.sim.p.rate_ctrl == "olla" and key != BCAST:
            self.stn.olla[key].update(ack, cw_ok, snr34_db=snr34_db)

    def needs_feedback(self, key):
        return False


class SimEnv:
    """Loss draws in the order of Sim._exchange: header, codewords, ACK (only if the header was decoded), SNR report."""

    def __init__(self, sim, key):
        p = sim.p
        self.rng, self.sim, self.key = sim.rng, sim, key
        self.snr = sim.snr(key) if key != BCAST else p.snr34
        self.lossless = p.lossless
        self.phdr = 0.0 if p.lossless else T.cw_per(T.BASE.threshold_db, T.esn0(self.snr, T.BASE.symbol_rate))

    def hdr_ok(self, opt, t, d):
        return self.rng.random() >= self.phdr

    def cw_ok(self, opt, n, t, d):
        pcw = 0.0 if self.lossless else T.cw_per(opt.threshold_db, T.esn0(self.snr, opt.symbol_rate))
        return [self.rng.random() >= pcw for _ in range(n)]

    def ack_ok(self, t, hdr_ok):
        return hdr_ok and self.rng.random() >= self.phdr

    def report(self, t):
        # the study draws the measurement noise only when the controller uses it (rate_ctrl 'olla'): keep the random stream identical
        return self.snr + self.rng.gauss(0, 1.0) if self.sim.p.rate_ctrl == "olla" else self.snr


class ImplSim(T.Sim):
    """sim.tnc_aggregate.Sim with the TX side of the implementation. ack_policy: 'all' or 'aggregated' (when p.rack), else 'none'."""

    def __init__(self, p, seed=1, stations=("A", "B"), ack_policy="all"):
        super().__init__(p, seed, stations)
        pol = ack_policy if p.rack else "none"
        self.agg = {n: Aggregator(max_burst_bytes=p.max_bytes, max_burst_airtime_s=p.max_air_s, aggregate=p.agg, prio=p.prio, ack_policy=pol,
                                  rates=SimRates(self, self.st[n])) for n in stations}
        self.byid, self.ids = {}, 0

    def host_tx(self, name, qf):
        qf.t = self.now
        self.ids += 1
        qf._id = self.ids
        self.byid[self.ids] = qf
        self.st[name].queue.append(qf)
        frame = self.ids.to_bytes(4, "big") + bytes(max(0, qf.n - 4))
        key = BCAST if (qf.bcast and self.p.bcast_base) else qf.hop
        self.agg[name].add_tx(TxFrame(frame, key, qf.t, qf.urgent, qf.bcast and self.p.bcast_base, qf))
        self.kick()

    def _exchange(self, stn):
        p, S = self.p, self.stats
        burst = self.agg[stn.name].build(self.now, until=self.now)
        key, opt = burst.key, burst.opt
        for tf in burst.frames:
            stn.queue.remove(tf.meta)
        prev = self.last_opt.get((stn.name, key))
        if prev is not None and prev != (opt.mode, opt.rate):
            S["mode_changes"] += 1
        self.last_opt[(stn.name, key)] = (opt.mode, opt.rate)
        peer = [s for s in self.st.values() if s is not stn][0]
        out = radio_ack.run_exchange(burst, self.now + p.access_delay_s, SimEnv(self, key), self.agg[stn.name].rates, p.retry_max, flag_rule=False)
        S["frames"] += len(burst.frames)
        S["frames_per_burst"].append(len(burst.frames))
        S["bursts"] += out.bursts + out.ack_bursts
        S["ack_bursts"] += out.ack_bursts
        S["air_s"] += out.air_s
        S["retries"] += out.result.retries
        S["cw_sent"] += out.cw_sent
        S["cw_lost"] += out.cw_lost
        S["gave_up"] += out.result.status == radio_ack.GAVE_UP
        self.busy_until = out.t_end
        at = out.t_deliver + p.rx_latency_s
        for _, fr in out.frames:
            f = self.byid[int.from_bytes(fr[:4], "big")]
            self.at(at, self._deliver, peer, f)
            S["lat"].append(at - f.t)
            if f.urgent:
                S["lat_urgent"].append(at - f.t)
            S["lat_hop"].setdefault(f.hop, []).append(at - f.t)
        self.at(self.busy_until, self._kick_fire)


def transfer_impl(p, seed, ack_policy):
    """sim.tnc_aggregate.transfer with ImplSim."""
    sim = ImplSim(p, seed, ack_policy=ack_policy)
    snd, rcv = T.Sender(sim, "A", "B", p), T.Receiver(sim, "B", "A", p)
    sim.at(0.0, snd.pump)
    sim.run(done=lambda: snd.t_end is not None)
    S = sim.stats
    ok = snd.t_end is not None
    dur = (snd.t_end if ok else p.max_time_s) - (snd.t_start or 0.0)
    acked = min(snd.va * p.paclen, p.total_bytes)
    kb = max(acked, 1) / 1000.0
    return dict(done=ok, duration_s=dur, goodput_bps=8 * acked / dur if dur > 0 else 0.0, bursts=S["bursts"], ack_bursts=S["ack_bursts"],
                bursts_per_kB=S["bursts"] / kb, air_s=S["air_s"], t1_timeouts=snd.s_t1, retx_frames=snd.s_retx_frames, retries=S["retries"],
                gave_up=S["gave_up"], mean_frames_per_burst=float(np.mean(S["frames_per_burst"])), cw_loss=S["cw_lost"] / max(1, S["cw_sent"]))


def replay_impl(events, p, seed, ack_policy):
    """sim.tnc_aggregate.replay with ImplSim."""
    sim = ImplSim(replace(p), seed, ack_policy=ack_policy)
    qfs = []
    for e in events:
        if e["dir"] != "tx" or e["type"] in ("K", "X"):
            continue
        kind = {"I": "I", "UI": "UI", "S": e["sub"] or "RR", "U": e["sub"] or "U"}[e["type"]]
        qfs.append((e["t_s"], T.QF(0, e["len"], e["hop"] or e["peer"], kind)))
    for t, qf in qfs:
        sim.at(t, sim.host_tx, "A", qf)
    sim.run(until=1e9)
    S, n = sim.stats, len(qfs)
    dur = (qfs[-1][0] - qfs[0][0]) if n > 1 else 1.0
    kbytes = sum(q.n for _, q in qfs) / 1000.0
    return dict(frames=n, bursts=S["bursts"], bursts_per_kB=S["bursts"] / max(kbytes, 1e-9), air_s=S["air_s"],
                frames_per_burst_mean=float(np.mean(S["frames_per_burst"])), lat_p95_s=T._pct(S["lat"], 95), lat_max_s=max(S["lat"]),
                lat_urgent_p95_s=T._pct(S["lat_urgent"], 95), mode_changes=S["mode_changes"])


def sim_transfer_row(p, seed):
    r = T.transfer(p, seed)
    return {k: r[k] for k in ("done", "duration_s", "goodput_bps", "bursts", "ack_bursts", "bursts_per_kB", "air_s", "t1_timeouts",
                              "retx_frames", "retries", "gave_up", "mean_frames_per_burst", "cw_loss")}


def run_cell(c):
    p, seed, who = T.P(**c["p"]), c["seed"], c["who"]
    if c["kind"] == "transfer":
        r = sim_transfer_row(p, seed) if who == "sim" else transfer_impl(p, seed, who)
    else:
        ev = tnctrace.read_trace(c["trace"])
        if who == "sim":
            r = T.replay(ev, p, seed)
            r = {k: r[k] for k in ("frames", "bursts", "bursts_per_kB", "air_s", "frames_per_burst_mean", "lat_p95_s", "lat_max_s",
                                   "lat_urgent_p95_s", "mode_changes")}
        else:
            r = replay_impl(ev, p, seed, who)
    return {**c["tag"], "who": who, **r}


WHO = ("sim", "all", "aggregated", "urgent")     # implemented with ack_policy: 'all' = ACK after every burst as simulated; 'aggregated' = the design's rule; 'urgent' = plus bursts with an S/U frame


def mean_by(rows, keys, metrics):
    g = {}
    for r in rows:
        g.setdefault(tuple(r[k] for k in keys), []).append(r)
    out = []
    for k, rs in g.items():
        d = dict(zip(keys, k))
        for m in metrics:
            v = np.array([float(r[m]) for r in rs])
            d[m], d[m + "_se"] = float(v.mean()), float(v.std(ddof=1) / np.sqrt(len(v))) if len(v) > 1 else 0.0
        d["n"] = len(rs)
        out.append(d)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    add_jobs_argument(ap)
    ap.add_argument("--out", default=os.path.join(REPO, "analysis/results/tnc_aggregator_20261030"))
    ap.add_argument("--traces", default=os.path.join(REPO, "analysis/results/kiss_synth_20261030"))
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    nseed = 2 if a.quick else a.seeds
    base = dict(agg=True, rack=True, pack="offset", delivery="part", max_air_s=3.0)
    R, cells = {}, []

    def add(kind, tag, who_list, p, seeds, **extra):
        for k in range(seeds):
            for w in who_list:
                cells.append(dict(kind=kind, tag=dict(tag, k=k), who=w, p=p, seed=20261030 + k, **extra))   # same seed for study and implementation

    # lossless transfers (deterministic), 64-QAM 5/6 at 28 dB and a robust mode at 12 dB
    for snr in (28.0, 12.0):
        for w in (1, 2, 4, 7):
            for t2 in (0.5, 0.1):
                add("transfer", dict(exp="lossless", snr34=snr, window=w, t2=t2, paclen=256), WHO,
                    dict(base, snr34=snr, window=w, t2=t2, paclen=256, lossless=True), 1)
    # loss: 16-QAM 3/4 at 28.3 ksym/s, codeword PER 2 / 5 / 10 / 20 % by the study's logistic curve
    o = T.opt_by(6, 0)
    for per in (0.02, 0.05, 0.10, 0.20):
        snr = T.snr_for_cw_per(o, per)
        for w in (4, 7):
            add("transfer", dict(exp="loss", cw_per=per, window=w), WHO,
                dict(base, snr34=snr, force=(6, 0), window=w, t2=0.1, t1_min=1.0, total_bytes=16384), nseed * 3)
    # trace replay (lossless): burst counts and latency
    names = sorted(f[:-10] for f in os.listdir(a.traces) if f.endswith(".trace.csv"))
    for n in names:
        for cap in (3.0, 0.5):
            add("replay", dict(exp="replay", trace=n, max_air_s=cap), WHO,
                dict(base, snr34=24.0, lossless=True, max_air_s=cap), 1, trace=os.path.join(a.traces, n + ".trace.csv"))
    rows = pmap(run_cell, cells, jobs=a.jobs)

    tm = ("goodput_bps", "duration_s", "bursts", "ack_bursts", "bursts_per_kB", "mean_frames_per_burst", "retries", "gave_up", "t1_timeouts",
          "retx_frames", "air_s")
    R["lossless_transfer"] = mean_by([r for r in rows if r["exp"] == "lossless"], ["snr34", "window", "t2", "who"], tm)
    R["loss_transfer"] = mean_by([r for r in rows if r["exp"] == "loss"], ["cw_per", "window", "who"], tm)
    rm = ("bursts", "bursts_per_kB", "air_s", "frames_per_burst_mean", "lat_p95_s", "lat_max_s", "lat_urgent_p95_s")
    R["replay"] = mean_by([r for r in rows if r["exp"] == "replay"], ["trace", "max_air_s", "who"], rm)

    def ratio(tab, keys, metric):
        """implementation / study for the same cell, and the difference in standard errors."""
        out = []
        by = {}
        for r in tab:
            by.setdefault(tuple(r[k] for k in keys), {})[r["who"]] = r
        for k, d in by.items():
            for w in ("all", "aggregated", "urgent"):
                if "sim" in d and w in d:
                    s, i = d["sim"], d[w]
                    se = (s[metric + "_se"] ** 2 + i[metric + "_se"] ** 2) ** 0.5
                    out.append(dict(zip(keys, k), who=w, study=s[metric], impl=i[metric], ratio=i[metric] / s[metric] if s[metric] else float("nan"),
                                    z=(i[metric] - s[metric]) / se if se > 0 else 0.0))
        return out

    R["compare"] = dict(
        lossless_goodput=ratio(R["lossless_transfer"], ["snr34", "window", "t2"], "goodput_bps"),
        lossless_bursts=ratio(R["lossless_transfer"], ["snr34", "window", "t2"], "bursts"),
        loss_goodput=ratio(R["loss_transfer"], ["cw_per", "window"], "goodput_bps"),
        loss_bursts=ratio(R["loss_transfer"], ["cw_per", "window"], "bursts"),
        replay_bursts=ratio(R["replay"], ["trace", "max_air_s"], "bursts"),
        replay_air=ratio(R["replay"], ["trace", "max_air_s"], "air_s"))
    with open(os.path.join(a.out, "results.json"), "w") as fh:
        json.dump(R, fh, separators=(",", ":"))
    print(summary(R))
    return R


def summary(R):
    lines = []
    for name, rows in R["compare"].items():
        for w in ("all", "aggregated", "urgent"):
            r = [x["ratio"] for x in rows if x["who"] == w and np.isfinite(x["ratio"])]
            z = [abs(x["z"]) for x in rows if x["who"] == w]
            if r:
                lines.append(f"{name:18s} {w:10s} ratio impl/study: min {min(r):.4f} median {np.median(r):.4f} max {max(r):.4f}   max |z| {max(z):.2f}  (n={len(r)})")
    return "\n".join(lines)


if __name__ == "__main__":
    main()

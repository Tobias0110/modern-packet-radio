# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Probe fallback of the ARDOP-profile session (task 0052 item 5): what a DATA item's repeats are, measured on the emulator with a virtual clock.

    python3 -m analysis.ping_fallback_0052 [--out DIR] [--jobs N] [--scale X] [--only dead,recover,goodput,loss]

Variants: `legacy` (probe_after = 0: the old behaviour, 16 radio transmissions = 4 exchanges as full bursts, then link lost), `N3` and `N4` (probe_after = 3 / 4: that
many failed exchanges of full bursts, then header-only probes about once a second, the item is repeated only when a probe is answered, link lost when no probe was
answered for `link_lost_s` = 20 s or after 16 exchanges of the item). Fixed 64-QAM 5/6 and 16-QAM 3/4 at 28.3 ksym/s (as tasks 0048-0052), channel at the SNR with 10 %
codeword PER (measured PER tables) unless stated; outages are intervals in which the SNR of both directions is -10 dB (nothing decodes).
  dead     a 256 kB stream, the channel dies for good 3 s after the start: radiated air time and channel occupation (exchange start to end) from the outage to DISCONNECTED,
           split into full bursts and probes, and the time to DISCONNECTED.
  recover  the same stream with an outage of 1 / 5 / 15 s: stall = first delivery at the receiver after the outage ends minus the end of the outage (and whether the stream
           ended in DISCONNECTED).
  goodput  1 MB stream at 10 % codeword PER, no outage: kbit/s as emulated (protocol) and in the table convention (conservative: + header time 36.75 ms per exchange), paired
           seeds with legacy.
  loss     fraction of 1 MB streams (10 % PER) that end in DISCONNECTED (or do not deliver all bytes): no outage, single outages of 5 / 10 / 15 / 25 / 40 s, and a random
           outage process (Poisson, one per 30 s on average, exponential duration with mean 5 s).
"""
import argparse
import json
import math
import random
import time
from pathlib import Path

import numpy as np

from modem.parallel import add_jobs_argument, pmap
from tnc import airtime

from analysis.ardop_goodput_0049 import Rig
from analysis.native_goodput_0048 import snr_for_per

MODES = (("64-QAM 5/6", 10), ("16-QAM 3/4", 6))
VARIANTS = {"legacy": 0, "N3": 3, "N4": 4}
LINK_LOST_S = 20.0
T_OUT = 3.0                       # outage start, s after the write
SEEDS = dict(dead=6, recover=30, goodput=24, loss=40)


class FRig(Rig):
    """Rig with the probe timers of the session as wake-up events, outage windows on the channel and a record of the receiver's deliveries and of every exchange."""

    def __init__(self, mode, snr, seed, probe_after, windows=()):
        super().__init__(mode, snr, seed)
        for s in (self.sa, self.sb):
            s.probe_after, s.link_lost_s = probe_after, LINK_LOST_S
        self.windows = list(windows)
        for l in (self.a, self.b):
            l.env.ch.snr_fn = self._snr_fn(l.env.ch.snr_db)
        self.deliv, self.exch = [], []
        self._air = 0.0
        self.a.tx_listeners.append(self._on_exchange)
        orig = self._deliver("b")

        def deliver(tag, data):
            orig(tag, data)
            if tag == "ARQ":
                self.deliv.append(self.vc.t)
        self.sb.deliver = deliver

    def _snr_fn(self, base):
        def f(t):
            t = np.asarray(t, float)
            out = np.full(t.shape, base)
            for t0, t1 in self.windows:
                out = np.where((t >= t0) & (t < t1), -10.0, out)
            return out
        return f

    def _on_exchange(self, t0, t1):
        air = self.a.stats["air_s"]
        self.exch.append((t0, t1, air - self._air, self.sa.stats["probes"]))
        self._air = air

    def next_time(self):
        t = super().next_time()
        for s in (self.sa, self.sb):
            d = s.next_deadline()
            if d is not None and d > self.vc.t:
                t = min(t, d)
        return t


def stream(rig, size, until_s=None):
    data = bytes((i * 7 + 3) % 251 for i in range(size))
    rig.connect()
    t0 = rig.vc.t
    rig.sa.write(data)
    return t0


def finished(rig, size):
    return rig.sa.conn is None or (rig.sa.buffer_bytes() == 0 and rig.rx["b"] == size)


def dead(args):
    mode, v, seed = args
    snr = snr_for_per(mode, 0.10)
    rig = FRig(mode, snr, seed, VARIANTS[v])
    size = 256 * 1024
    t0 = stream(rig, size)
    rig.windows.append((t0 + T_OUT, 1e9))                        # the link dies for good T_OUT s after the write
    rig.until(lambda: rig.sa.conn is None or rig.vc.t > t0 + 400)
    t_out = t0 + T_OUT
    ex = [e for e in rig.exch if e[0] >= t_out]
    n_probe = rig.sa.stats["probes"]
    air = sum(e[2] for e in ex)
    probe_air = n_probe * airtime.ACK_S                           # a probe nobody answers: the 39 ms header-only burst once
    t_end = next((t for t, l in rig.ev["a"] if l == "DISCONNECTED"), None)
    return {"mode": mode, "variant": v, "seed": seed, "t_to_disc_s": None if t_end is None else t_end - t_out, "air_s": air, "probe_air_s": probe_air,
            "full_burst_air_s": air - probe_air, "occupied_s": sum(e[1] - e[0] for e in ex), "exchanges": len(ex), "probes": n_probe, "lost": rig.sa.stats["lost"]}


def recover(args):
    mode, v, dur, seed = args
    snr = snr_for_per(mode, 0.10)
    rig = FRig(mode, snr, seed, VARIANTS[v])
    size = 256 * 1024
    t0 = stream(rig, size)
    rig.windows.append((t0 + T_OUT, t0 + T_OUT + dur))
    rig.until(lambda: finished(rig, size) or rig.vc.t > t0 + 600)
    t_end = t0 + T_OUT + dur
    after = [t for t in rig.deliv if t >= t_end]
    done = rig.sa.conn is not None and rig.rx["b"] == size
    return {"mode": mode, "variant": v, "outage_s": dur, "seed": seed, "stalled": done and bool(after), "stall_s": (after[0] - t_end) if done and after else None,
            "completed": done, "disconnected": rig.sa.conn is None, "span_s": rig.vc.t - t0, "probes": rig.sa.stats["probes"], "resumes": rig.sa.stats["resumes"]}


def goodput(args):
    mode, v, seed = args
    return run_stream(mode, v, seed, (), 1 << 20)


def run_stream(mode, v, seed, windows, size):
    snr = snr_for_per(mode, 0.10)
    rig = FRig(mode, snr, seed, VARIANTS[v])
    t0 = stream(rig, size)
    ex0 = rig.a.stats["exchanges"]
    rig.windows = [(t0 + a, t0 + b) for a, b in windows]
    rig.until(lambda: finished(rig, size) or rig.vc.t > t0 + 1500)
    ok = rig.sa.conn is not None and rig.rx["b"] == size
    span = rig.sa.last_ack_t - t0
    n_ex = rig.a.stats["exchanges"] - ex0
    return {"mode": mode, "variant": v, "seed": seed, "ok": ok, "span_s": span, "kbps": size * 8 / span / 1e3 if ok else None,
            "kbps_table": size * 8 / (span + n_ex * airtime.HEADER_S) / 1e3 if ok else None, "exchanges": n_ex, "probes": rig.sa.stats["probes"], "retries": rig.a.stats["retries"]}


def loss(args):
    mode, v, scen, seed = args
    if scen == "none":
        w = ()
    elif scen == "random":
        rng, t, w = random.Random(10_000 + seed), 0.0, []
        while t < 150:
            t += rng.expovariate(1 / 30)
            d = rng.expovariate(1 / 5.0)
            w.append((t, t + d))
            t += d
    else:
        w = ((T_OUT + (seed % 20), T_OUT + (seed % 20) + float(scen)),)       # single outage, start varied over 20 s of the stream
    r = run_stream(mode, v, seed, w, 1 << 20)
    return {**r, "scenario": scen}


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (c - h) / d), min(1.0, (c + h) / d))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=Path(__file__).parent / "results" / "ping_fallback_0052")
    p.add_argument("--scale", type=float, default=1.0, help="multiplier of the number of seeds")
    p.add_argument("--only", default="dead,recover,goodput,loss")
    add_jobs_argument(p)
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    only = set(a.only.split(","))
    n = {k: max(2, round(v * a.scale)) for k, v in SEEDS.items()}
    t0 = time.time()
    res = {"what": "task 0052 item 5: probe fallback of the ARDOP session, emulator, virtual clock", "variants": VARIANTS, "link_lost_s": LINK_LOST_S, "seeds": n}
    lines = []
    if "dead" in only:
        out = pmap(dead, [(m, v, s) for _, m in MODES for v in VARIANTS for s in range(1, n["dead"] + 1)], a.jobs)
        rows = [{"mode": name, "variant": v, **{k: mean([x[k] for x in out if x["mode"] == m and x["variant"] == v]) for k in
                                               ("t_to_disc_s", "air_s", "full_burst_air_s", "probe_air_s", "occupied_s", "exchanges", "probes")}}
                for name, m in MODES for v in VARIANTS]
        res["dead"] = rows
        lines += ["### Dead link (outage for good 3 s after the start of a 256 kB write; from the outage start to DISCONNECTED)", "",
                  "| mode | variant | time to DISCONNECTED | radiated air | of it full bursts | of it probes | channel occupied | exchanges | probes |", "|---|---|---|---|---|---|---|---|---|"]
        lines += [f"| {r['mode']} | {r['variant']} | {r['t_to_disc_s']:.1f} s | {r['air_s']:.2f} s | {r['full_burst_air_s']:.2f} s | {r['probe_air_s']:.2f} s | {r['occupied_s']:.1f} s | "
                  f"{r['exchanges']:.0f} | {r['probes']:.0f} |" for r in rows]
        lines.append("")
    if "recover" in only:
        out = pmap(recover, [(m, v, d, s) for _, m in MODES for v in VARIANTS for d in (1, 5, 15) for s in range(1, n["recover"] + 1)], a.jobs)
        rows = []
        for name, m in MODES:
            for v in VARIANTS:
                for d in (1, 5, 15):
                    xs = [x for x in out if (x["mode"], x["variant"], x["outage_s"]) == (m, v, d)]
                    st = [x["stall_s"] for x in xs if x["stall_s"] is not None]
                    rows.append({"mode": name, "variant": v, "outage_s": d, "runs": len(xs), "completed": sum(x["completed"] for x in xs), "disconnected": sum(x["disconnected"] for x in xs),
                                 "stall_mean_s": mean(st), "stall_max_s": max(st) if st else None, "probes_mean": mean([x["probes"] for x in xs])})
        res["recover"] = rows
        lines += ["### Recovery after an outage (stall = first delivery after the end of the outage minus the end of the outage; 256 kB stream)", "",
                  "| mode | variant | outage | runs | completed | DISCONNECTED | stall mean | stall max | probes (mean) |", "|---|---|---|---|---|---|---|---|---|"]
        lines += [f"| {r['mode']} | {r['variant']} | {r['outage_s']} s | {r['runs']} | {r['completed']} | {r['disconnected']} | "
                  f"{'-' if r['stall_mean_s'] is None else format(r['stall_mean_s'], '.2f') + ' s'} | {'-' if r['stall_max_s'] is None else format(r['stall_max_s'], '.2f') + ' s'} | {r['probes_mean']:.1f} |" for r in rows]
        lines.append("")
    if "goodput" in only:
        out = pmap(goodput, [(m, v, s) for _, m in MODES for v in VARIANTS for s in range(1, n["goodput"] + 1)], a.jobs)
        rows = []
        for name, m in MODES:
            for v in VARIANTS:
                xs = [x for x in out if (x["mode"], x["variant"]) == (m, v)]
                rows.append({"mode": name, "variant": v, "runs": len(xs), "failed": sum(not x["ok"] for x in xs), "kbps_protocol": mean([x["kbps"] for x in xs]),
                             "kbps_conservative": mean([x["kbps_table"] for x in xs]), "exchanges": mean([x["exchanges"] for x in xs]), "probes": sum(x["probes"] for x in xs)})
        res["goodput"] = rows
        paired = {}
        for name, m in MODES:
            lg = {x["seed"]: x for x in out if x["mode"] == m and x["variant"] == "legacy"}
            for v in ("N3", "N4"):
                paired[f"{name} {v}"] = sum(1 for x in out if x["mode"] == m and x["variant"] == v and x["span_s"] == lg[x["seed"]]["span_s"])
        res["goodput_identical_runs_vs_legacy"] = paired
        lines += ["### 1 MB stream at 10 % codeword PER (no outage), paired seeds", "",
                  "| mode | variant | runs | failed | goodput protocol (as emulated) | goodput conservative (table convention) | exchanges | probes sent |", "|---|---|---|---|---|---|---|---|"]
        lines += [f"| {r['mode']} | {r['variant']} | {r['runs']} | {r['failed']} | {r['kbps_protocol']:.2f} kbit/s | {r['kbps_conservative']:.2f} kbit/s | {r['exchanges']:.1f} | {r['probes']} |" for r in rows]
        lines += ["", f"Runs with exactly the same span as the legacy run of the same seed: {paired}", ""]
    if "loss" in only:
        scens = ("none", "5", "10", "15", "25", "40", "random")
        out = pmap(loss, [(m, v, sc, s) for _, m in MODES for v in VARIANTS for sc in scens for s in range(1, n["loss"] + 1)], a.jobs)
        rows = []
        for name, m in MODES:
            for v in VARIANTS:
                for sc in scens:
                    xs = [x for x in out if (x["mode"], x["variant"], x["scenario"]) == (m, v, sc)]
                    k = sum(not x["ok"] for x in xs)
                    lo, hi = wilson(k, len(xs))
                    rows.append({"mode": name, "variant": v, "scenario": sc, "runs": len(xs), "lost": k, "loss_pct": 100 * k / len(xs), "ci95_pct": [100 * lo, 100 * hi],
                                 "kbps_protocol_ok": mean([x["kbps"] for x in xs if x["ok"]])})
        res["loss"] = rows
        lines += ["### Streams of 1 MB that end in DISCONNECTED (10 % codeword PER plus the outage scenario)", "",
                  "| mode | variant | scenario | runs | lost | loss | 95 % interval | goodput of the survivors (protocol) |", "|---|---|---|---|---|---|---|---|"]
        lines += [f"| {r['mode']} | {r['variant']} | {r['scenario'] if r['scenario'] in ('none', 'random') else r['scenario'] + ' s outage'} | {r['runs']} | {r['lost']} | {r['loss_pct']:.1f} % | "
                  f"{r['ci95_pct'][0]:.1f}..{r['ci95_pct'][1]:.1f} % | {'-' if r['kbps_protocol_ok'] is None else format(r['kbps_protocol_ok'], '.1f')} |" for r in rows]
        lines.append("")
    res["seconds"] = time.time() - t0
    (a.out / "results.json").write_text(json.dumps(res, indent=1))
    (a.out / "table.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"{time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()

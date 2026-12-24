# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0081 part A: the search-scan wait and the hand-over to the decode worker as terms of rule A and of the exchange model (analysis only:
no preset, constant or default is changed).

    python3 -m analysis.scan_wait_0081 [--jobs N] [--quick] [--out DIR]

Input: `results/scan_wait_0081/board_scan_pi0081.log`: a1_bench on the Raspberry Pi 4 (product configuration, worker variant A), one section per
(--scan-ms, --block) = (100, 50, 20, 10) x (4096, 2048, 1024), the short-burst cases of a1_worker_0077 and one long control (10:7936:0), two passes.
Model of the receiving station (per variant v):
  r_real = draw_r(decode of the Pi model without the hand-over term, spread 0.10, scheduler tail, chip 7 ms) + W_rx
  W_rx   = H_v (the hand-over: burst end + RX_PAD + 2048 samples in the stream, block granularity, copy, queue; measured on the bursts found while on air)
           + U(0, S_v) for a burst whose air time is shorter than two effective scan periods S_v (it is found only by the next scan)
  S_v    = the effective scan period: a scan is checked once per block, so S_v = ceil(scan / block) x block (in time).
The sender's detection of the ACK (a header-only burst, always shorter than two scans) takes D_ack = the measured ACK latency of the variant
(burst end -> decoded at the sender), drawn uniformly over [mean - S_v/2, mean + S_v/2]. Two readings of the real time-out, because the real link
does not exist yet (tnc/radio_ack.py:224 compares modelled times; docs/tnc-design.md:104 does not say whether t_end is stream time or host time):
  "stream"  the sender judges the ACK by its position in the sample stream: D_ack only delays the next burst (by D_ack - TA/2 beyond the model);
  "host"    the sender judges by the time it has decoded the ACK: the ACK must also be detected before the time-out (a + ACK + D_ack <= t_out).
Worst case: W_rx = max hand-over + S_v for short bursts; D_ack = the measured maximum.
"""
import argparse
import json
import math
import random
from dataclasses import replace
from pathlib import Path

import numpy as np

from analysis import ack_ready_check_0071 as C
from analysis import ack_ready_sim_0069 as S
from analysis import decode_model_0076 as M
from analysis import decode_model_pi_0079 as P79
from analysis import pi_profile_0080 as P80
from modem.parallel import add_jobs_argument, pmap
from tnc import hwprofile
from tnc.radio_ack import run_exchange

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "scan_wait_0081"
LOG = OUT / "board_scan_pi0081.log"
DEVICE_RATE = 192000
PI_HANDOVER_0080_S = 0.018310      # the hand-over term inside the Pi CHAIN_S (task 0080): removed here and replaced by W_rx of each variant
PRESETS = ("pi4_batch_neon", "pi4_batch_scalar", "pi4_unknown_peer")
REFERENCE = (100, 4096)            # the present receiver
GP_CELLS = [(m, n, 0) for m in (10, 6, 0) for n in (7936, 2048, 512)] + [(10, 2048, 1), (10, 512, 2)]


# ------------------------------------------------------------------ board data
def a1_sections(log=LOG):
    """Parse the sections with both tokens (scan, block) and the RESULT lines of a1_bench."""
    sec, res = None, {}
    for ln in Path(log).read_text().splitlines():
        if ln.startswith("#section"):
            _, s, b = ln.split()
            sec = (int(s[4:]), int(b[5:]))
        elif ln.startswith("RESULT ") and sec is not None:
            d = json.loads(ln[7:])
            res.setdefault(sec, []).append(d)
    return res


def summarise(res):
    """Per variant: effective scan period, hand-over (bursts found on air), scan-affected cases, ACK latency, loads."""
    out = {}
    for (scan, block), ds in sorted(res.items()):
        blk_s = block / DEVICE_RATE
        S_eff = math.ceil(scan * 1e-3 / blk_s - 1e-9) * blk_s
        cases, idle = [], [d for d in ds if d["case"] == "idle"]
        for d in ds:
            if d["case"] == "idle":
                continue
            w, la, tx = d["worker"], d["latency_s"], d["tx"]
            on_rx = w["decode_wall_ms"]["mean"] == 0.0          # decoded whole by the RX thread's probe (1-byte bursts): its own decode time instead
            wall = d["decode_ms"]["data_mean"] if on_rx else w["decode_wall_ms"]["mean"]
            cases.append(dict(case=d["case"], air_ms=d["burst_air_ms"], data_ms=1e3 * la["data_mean"], data_max_ms=1e3 * la["data_max"], wall_ms=wall, on_rx=on_rx,
                              wall_max_ms=w["decode_wall_ms"]["max"], wait_ms=1e3 * la["data_mean"] - wall,
                              wait_max_ms=1e3 * la["data_max"] - wall, ack_ms=1e3 * la["ack_mean"], ack_max_ms=1e3 * la["ack_max"],
                              copy_ms=w["copy_ms_mean"], queue_max_ms=w["queue_wait_ms"]["max"], dropped=w["burst_dropped_busy"], idle_frac=d["idle_frac"],
                              load3=d["load_core"]["3"], load2=d["load_core"]["2"], rt3=d["rt_second"]["core3"], lag_max_s=d["lag_s"]["max"],
                              over_cap=d["lag_s"]["over_cap"], decoded=d["decoded"]["data_ok"], sent=d["decoded"]["data_sent"], all_ok=d["all_ok"]))
        on_air = [c for c in cases if c["air_ms"] * 1e-3 > 2 * S_eff]
        short = [c for c in cases if c["air_ms"] * 1e-3 <= 2 * S_eff]
        H_mean = float(np.mean([c["wait_ms"] for c in on_air])) * 1e-3 if on_air else float("nan")
        H_max = float(max(c["wait_max_ms"] for c in on_air)) * 1e-3 if on_air else float("nan")
        out[f"{scan}:{block}"] = dict(scan_ms=scan, block=block, block_ms=1e3 * blk_s, S_eff_s=S_eff, H_mean_s=H_mean, H_max_s=H_max,
                                      on_air=[c["case"] for c in on_air], short=[c["case"] for c in short],
                                      short_wait_model_ms=1e3 * (H_mean + S_eff / 2), short_wait_measured_ms=float(np.mean([c["wait_ms"] for c in short])) if short else None,
                                      ack_mean_s=float(np.mean([c["ack_ms"] for c in cases])) * 1e-3, ack_max_s=float(max(c["ack_max_ms"] for c in cases)) * 1e-3,
                                      idle_frac=float(np.mean([d["idle_frac"] for d in idle])) if idle else float(np.mean([c["idle_frac"] for c in cases])),     # the cases' own idle-chain load when no idle case ran
                                      load3_max=max(c["load3"] for c in cases), rt3_max=max(c["rt3"] for c in cases), lag_max_s=max(c["lag_max_s"] for c in cases),
                                      over_cap=sum(c["over_cap"] for c in cases), dropped=sum(c["dropped"] for c in cases),
                                      decoded_ok=all(c["all_ok"] for c in cases), cases=cases)
    return out


# ------------------------------------------------------------------ the receiver's and the sender's waits
def nearest_case(v, air):
    """The measured case of the variant whose air time is nearest (log scale) to `air` s; both passes merged: (mean wait s, max wait s)."""
    best = min(v["cases"], key=lambda c: abs(math.log(c["air_ms"] * 1e-3 / max(air, 1e-4))))
    same = [c for c in v["cases"] if c["case"] == best["case"]]
    return float(np.mean([c["wait_ms"] for c in same])) * 1e-3, max(c["wait_max_ms"] for c in same) * 1e-3


def _draw(rng, mean, mx):
    """Uniform with the measured mean and maximum: U(max(0, 2 mean - max), max)."""
    return rng.uniform(max(0.0, 2 * mean - mx), mx)


def w_rx(v, air, rng=None, model="measured"):
    """Wait of the receiving station between the burst end in the stream and the start of its decode (scan, search look-ahead, hand-over, copy,
    queue) for a burst of `air` s. "measured": the nearest measured case (worst case = its maximum). "uniform": the model of the task text,
    H + U(0, S) for a burst shorter than two effective scans (worst case H_max + S). rng None: worst case."""
    if model == "uniform":
        short = air <= 2 * v["S_eff_s"]
        if rng is None:
            return v["H_max_s"] + (v["S_eff_s"] if short else 0.0)
        return v["H_mean_s"] + (rng.uniform(0.0, v["S_eff_s"]) if short else 0.0)
    mean, mx = nearest_case(v, air)
    return mx if rng is None else _draw(rng, mean, mx)


def d_ack(v, rng=None):
    """The sender's detection of the ACK (burst end -> decoded at the sender): the measured ACK latency of the variant (mean, max)."""
    return v["ack_max_s"] if rng is None else _draw(rng, v["ack_mean_s"], v["ack_max_s"])


def base_profile(hw):
    """The Pi preset's decode model without the task-0080 hand-over term (the variant's W_rx replaces it)."""
    return replace(hw, decode_c0_s=hw.decode_c0_s - PI_HANDOVER_0080_S)


# ------------------------------------------------------------------ rule A per board row
def rule_a(hw, rows, v, reading, model="measured"):
    """Margin of every board row: time-out of the sender's preset against the end (stream) or the detection (host) of the ACK of a receiver with
    r = board time + Pi chain without hand-over + W_rx (worst case). Returns the summary and the needed extra m (s) and k."""
    chain_base = P80.chain(P80.a1_terms(P80.a1_rows()))["total_s"] - PI_HANDOVER_0080_S
    res = []
    for r in rows:
        b = C.fake_burst(r["mode"], r["rate"], r["bytes"])
        t_out = hw.ack_timeout_for(b)
        rr = r["median_ms"] / 1e3 + chain_base + w_rx(v, b_air(r), None, model)
        a = max(hw.ack_floor, hw.min_ack_delay_s, rr)
        end = a + hw.ack_s + (d_ack(v) if reading == "host" else 0.0)
        f = hw.decode_ready_s(r["mode"], r["rate"], r["bytes"])
        res.append(dict(mode=r["mode"], bytes=r["bytes"], rate=r["rate"], pass_=r["pass"], margin_ms=1e3 * (t_out - end), f_ms=1e3 * f, r_ms=1e3 * rr))
    bad = [x for x in res if x["margin_ms"] < 0]
    worst = min(res, key=lambda x: x["margin_ms"])
    need_m_ms = max(0.0, -worst["margin_ms"])
    # k that covers every row: margin grows by f x dk where g = f (1 + k) > TA/2 (the max(0, g - TA/2) term); conservative: dk = -margin / f per row
    need_dk = max([max(0.0, -x["margin_ms"]) / x["f_ms"] for x in res] + [0.0])
    return dict(rows=len(res), too_short=len(bad), min_margin_ms=worst["margin_ms"], worst={k: worst[k] for k in ("mode", "bytes", "rate", "pass_")},
                need_m_ms=need_m_ms, need_k=hw.ack_ready_k + need_dk if need_dk else hw.ack_ready_k,
                by_size={str(n): sum(1 for x in bad if x["bytes"] == n) for n in sorted({x["bytes"] for x in res})})


_AIR = {}


def b_air(r):
    key = (r["mode"], r["rate"], r["bytes"])
    if key not in _AIR:
        _AIR[key] = S._dm().work(r["mode"], r["rate"], r["bytes"])["symbols"] / (28300.0 / 2 ** r["rate"])
    return _AIR[key]


# ------------------------------------------------------------------ goodput (lossless exchange model of tasks 0076-0080, plus W_rx and D_ack)
class _Sender:
    """The sender's preset with its time-out shortened by the ACK detection delay of this attempt ("host" reading); everything else delegated."""
    def __init__(self, hw, reading, v, rng):
        self._hw, self._reading, self._v, self._rng = hw, reading, v, rng
        self.last_d = 0.0

    def __getattr__(self, name):
        return getattr(self._hw, name)

    def ack_timeout_for(self, burst, n_user=None, min_ack_delay_s=None):
        self.last_d = d_ack(self._v, self._rng)
        t = self._hw.ack_timeout_for(burst, n_user, min_ack_delay_s)
        return t - self.last_d if self._reading == "host" else t


def gp_job(a):
    hw_name, vkey, v, reading, mode, rate, n, n_ex, with_waits = a
    hw = hwprofile.PRESETS[hw_name]
    real = base_profile(hwprofile.PRESETS["pi4_batch_neon"]) if with_waits else hwprofile.PRESETS["pi4_batch_neon"]
    rng = random.Random(11)
    air = S._dm().work(mode, rate, n)["symbols"] / (28300.0 / 2 ** rate)

    def ready(r_model, m, rt, nn):
        r = S.draw_r(rng, real.decode_ready_s(m, rt, nn), M.SPREAD, M.HEAVY, M.CHIP)
        return r + (w_rx(v, air, rng) if with_waits else 0.0)
    snd = _Sender(hw, reading if with_waits else "stream", v, rng) if with_waits else hw
    b = C.fake_burst(mode, rate, n)
    d = hw.start_delay_s(mode, rate, n)
    tp = tc = nb = sp = 0.0
    for _ in range(n_ex):
        o = run_exchange(b, 0.0, C.Lossless, None, flag_rule=False, hw=snd, peer_hw=real, ready_fn=ready)
        late = max(0.0, snd.last_d - hw.ta_s / 2) if (with_waits and o.ack_bursts) else 0.0     # the next burst waits for the ACK detection
        tp += o.t_end + d + late
        tc += o.t_end + d + late + o.bursts * C.OVH_EXTRA
        nb += n
        sp += o.late_acks
    return dict(preset=hw_name, variant=vkey, reading=reading, with_waits=with_waits, mode=mode, rate=rate, n=n,
                kbps_prot=8 * nb / tp / 1e3, kbps_cons=8 * nb / tc / 1e3, spurious_per_ex=sp / n_ex)


def run(a):
    res = a1_sections(a.log)
    summ = summarise(res)
    rows = P79.pi_rows()
    out = dict(variants=summ, reference=f"{REFERENCE[0]}:{REFERENCE[1]}", rule_a={})
    for vkey, v in summ.items():
        if math.isnan(v["H_mean_s"]):
            continue
        for p in PRESETS:
            k = "scalar" if p == "pi4_batch_scalar" else "neon"
            for reading in ("stream", "host"):
                out["rule_a"][f"{vkey}|{p}|{reading}"] = rule_a(hwprofile.PRESETS[p], rows[k], v, reading)
                out["rule_a"][f"{vkey}|{p}|{reading}|uniform"] = rule_a(hwprofile.PRESETS[p], rows[k], v, reading, "uniform")
    n_ex = 300 if a.quick else 3000
    jobs = []
    for vkey, v in summ.items():
        if math.isnan(v["H_mean_s"]):
            continue
        for reading in ("stream", "host"):
            for (m, n, rt) in GP_CELLS:
                jobs.append(("pi4_batch_neon", vkey, v, reading, m, rt, n, n_ex, True))
    ref = summ[out["reference"]]
    for (m, n, rt) in GP_CELLS:
        jobs.append(("pi4_batch_neon", "model_0080", ref, "stream", m, rt, n, n_ex, False))        # the 0080 model (no scan wait, mean hand-over in c0)
    out["goodput"] = pmap(gp_job, jobs, jobs=a.jobs)
    out["n_ex"] = n_ex
    return out


# ------------------------------------------------------------------ tables
def tables(o):
    L = ["## Variants (a1_bench on the Pi; two passes each)", "",
         "| scan ms | block (ms) | effective scan ms | hand-over mean / max ms (cases on air) | short cases: wait measured / model ms | ACK latency mean / max ms | idle core | core 3 max | RT s core 3 | lag max s | over cap | dropped | all decoded |",
         "|---:|---|---:|---|---|---|---:|---:|---:|---:|---:|---:|---|"]
    for k, v in o["variants"].items():
        sm = "-" if v["short_wait_measured_ms"] is None else f"{v['short_wait_measured_ms']:.1f} / {v['short_wait_model_ms']:.1f}"
        L.append(f"| {v['scan_ms']} | {v['block']} ({v['block_ms']:.1f}) | {1e3 * v['S_eff_s']:.1f} | {1e3 * v['H_mean_s']:.1f} / {1e3 * v['H_max_s']:.1f} ({len(v['on_air'])}) | {sm} | "
                 f"{1e3 * v['ack_mean_s']:.1f} / {1e3 * v['ack_max_s']:.1f} | {v['idle_frac']:.3f} | {v['load3_max']:.3f} | {v['rt3_max']:.3f} | {v['lag_max_s']:.3f} | {v['over_cap']} | {v['dropped']} | {v['decoded_ok']} |")
    L += ["", "## Per case (mean over the two passes is not taken: each pass is one row)", "",
          "| variant | case | air ms | burst end -> decoded mean / max ms | worker wall ms | beyond the decode mean / max ms | ACK latency mean / max ms | copy ms |", "|---|---|---:|---|---:|---|---|---:|"]
    for k, v in o["variants"].items():
        for c in v["cases"]:
            L.append(f"| {k} | {c['case']} | {c['air_ms']:.0f} | {c['data_ms']:.1f} / {c['data_max_ms']:.1f} | {c['wall_ms']:.1f} | {c['wait_ms']:.1f} / {c['wait_max_ms']:.1f} | "
                     f"{c['ack_ms']:.1f} / {c['ack_max_ms']:.1f} | {c['copy_ms']:.2f} |")
    L += ["", "## Rule A, worst case, 198 cells x 2 passes: too short / smallest margin ms / extra m ms needed / k that covers every row", "",
          "Measured waits (the nearest measured case); the last column is the uniform model of the task text (hand-over + U(0, scan)), stream reading.", "",
          "| variant | preset | measured, stream reading | measured, host reading | uniform model, stream reading |", "|---|---|---|---|---|"]
    keys = sorted({k.rsplit("|", 1)[0] for k in o["rule_a"] if not k.endswith("|uniform")}, key=lambda s: (s.split("|")[1], int(s.split(":")[0]), -int(s.split("|")[0].split(":")[1])))

    def cell(r):
        return f"{r['too_short']} / {r['min_margin_ms']:.1f} / {r['need_m_ms']:.1f} / {r['need_k']:.2f}"
    for k in keys:
        vk, p = k.split("|")
        L.append(f"| {vk} | {p} | {cell(o['rule_a'][k + '|stream'])} | {cell(o['rule_a'][k + '|host'])} | {cell(o['rule_a'][k + '|stream|uniform'])} |")
    L += ["", f"## Goodput, clean, kbit/s conservative / protocol, spurious time-outs per exchange ({o['n_ex']} exchanges; sender and real peer pi4_batch_neon; batch decode = test configuration)", ""]
    g = o["goodput"]
    cells = sorted({(x["mode"], x["n"], x["rate"]) for x in g}, key=lambda c: (-c[0], -c[1], c[2]))
    cols = [("model_0080", "stream")] + [(k, rd) for k in o["variants"] for rd in ("stream", "host")]
    idx = {(x["variant"], x["reading"], x["mode"], x["n"], x["rate"]): x for x in g}
    L.append("| variant, reading | " + " | ".join(f"{m}:{n}:{rt}" for (m, n, rt) in cells) + " |")
    L.append("|---|" + "---:|" * len(cells))
    for (vk, rd) in cols:
        if (vk, rd, cells[0][0], cells[0][1], cells[0][2]) not in idx:
            continue
        L.append(f"| {vk}, {rd} | " + " | ".join(f"{idx[(vk, rd, m, n, rt)]['kbps_cons']:.2f} / {idx[(vk, rd, m, n, rt)]['kbps_prot']:.2f} ({idx[(vk, rd, m, n, rt)]['spurious_per_ex']:.2f})" for (m, n, rt) in cells) + " |")
    ref = o["reference"]
    L += ["", f"## Goodput against the present receiver ({ref}), same reading, kbit/s conservative / protocol", "",
          "| variant, reading | " + " | ".join(f"{m}:{n}:{rt}" for (m, n, rt) in cells) + " |", "|---|" + "---:|" * len(cells)]
    for (vk, rd) in cols[1:]:
        if (vk, rd, cells[0][0], cells[0][1], cells[0][2]) not in idx:
            continue
        L.append(f"| {vk}, {rd} | " + " | ".join(
            f"{idx[(vk, rd, m, n, rt)]['kbps_cons'] - idx[(ref, rd, m, n, rt)]['kbps_cons']:+.2f} / {idx[(vk, rd, m, n, rt)]['kbps_prot'] - idx[(ref, rd, m, n, rt)]['kbps_prot']:+.2f}"
            for (m, n, rt) in cells) + " |")
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", type=Path, default=LOG)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--quick", action="store_true")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    o = run(a)
    (a.out / "results.json").write_text(json.dumps(o, indent=1, default=float))
    (a.out / "tables.md").write_text(tables(o))
    print({k: v["too_short"] for k, v in o["rule_a"].items() if v["too_short"]} or "rule A: no short cell in any variant")


if __name__ == "__main__":
    main()

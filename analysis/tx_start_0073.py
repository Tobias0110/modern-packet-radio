# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0073 item 3a: what the batch TX build before a data burst costs in goodput, and what a first-block start would give back.

    python3 -m analysis.tx_start_0073 [--jobs N] [--quick] [--out DIR]

Model: `tnc.radio_ack.run_exchange` with the `h3_batch_neon` profile (the driver of `analysis.ack_ready_check_0071` / `analysis.ack_mismatch_0072`), the start of every
exchange delayed by prep_s + build time of the burst: the next burst's mode is only known after the ACK (rate controller), so the whole build is on the critical path
of the first burst of an exchange. Retries are built during the sender's time-out wait and are not charged; the ACK burst is not charged (run_exchange has no prep_s,
its build is the 4.04 ms ACK chain inside `decode_c0_s`). Variants: prep10 (today), batch (10 ms + build), block (10 ms + bits / symbols part + shaping of the first block).
Build time of a burst: board log of task 0072 (7936 B, 28.3 ksym/s, pass 1 medians), per symbol for the non-shaping part and per sample for the RRC shaping part
(samples per symbol 8 / 16 / 32 at 28.3 / 14.15 / 7.08 ksym/s: the shaping part is scaled by samples, the other part by symbols), symbols from `decode_model_0069.work`.
"""
import argparse
import json
import random
import re
from functools import lru_cache
from pathlib import Path

from analysis import ack_ready_check_0071 as C
from analysis import ack_ready_sim_0069 as S
from modem import olla
from modem.parallel import add_jobs_argument, pmap
from tnc import hwprofile
from tnc.radio_ack import run_exchange

LOG = Path(__file__).resolve().parent / "results" / "tx_board_0072" / "board_tx0072.log"
HW = C.profile("neon", 1.0, 0.010, base=C.HIST_NEON)          # the 0069-0075 decode coefficients (task 0076 item 7 changed the presets)
PREP_S = 0.010
PREP45_S = 0.045                       # the fixed start delay of task 0074 (variant prep45), kept here as a constant: the h3 profiles carry prep_s 0.010 + build model since task 0075
BLOCKS = (1024, 2048)                  # samples per shaped block (at 226.4 kS/s: 4.5 / 9.0 ms of air)
SPREAD, CHIP = 0.10, 0.007
OVH_EXTRA = C.OVH_EXTRA
VARIANTS = ("prep10", "batch", "replace", "block1024", "block2048")


@lru_cache(maxsize=None)
def board():
    """mode -> (symbols, build_s, shaping_s) of pass 1 (the first 11 RESULT lines) of the 0072 board log."""
    rows = [json.loads(m.group(1)) for m in re.finditer(r"^RESULT (\{.*\})$", LOG.read_text(), re.M)][:11]
    return {r["mode"]: (r["symbols"], r["median_ms"] / 1e3, r["shaping_median_ms"] / 1e3) for r in rows}


def build_parts(mode, rate, n_user):
    """(non-shaping s, shaping s, samples) of the batch build of a burst: linear in symbols (non-shaping) and samples (shaping); rate 0 / 1 / 2 = 8 / 16 / 32 samples per symbol."""
    sy0, b0, sh0 = board()[mode]
    w = S._dm().work(mode, rate, n_user)
    ns_per_sym, sh_per_sample = (b0 - sh0) / sy0, sh0 / (sy0 * 8)
    return ns_per_sym * w["symbols"], sh_per_sample * w["mf_samples"], w["mf_samples"]


def build_s(mode, rate, n_user):
    a, b, _ = build_parts(mode, rate, n_user)
    return a + b


def first_block_s(mode, rate, n_user, block):
    """TX start of a block-wise build: bits / symbols part at once, then the shaping of the first `block` samples."""
    a, b, ns = build_parts(mode, rate, n_user)
    return a + b * min(1.0, block / ns)


def start_delay_s(variant, mode, rate, n_user):
    if variant == "prep10":
        return PREP_S
    if variant == "prep45":                        # task 0074: the start delay of the h3 profile (prep_s 0.045), a fixed value
        return PREP45_S
    if variant == "model":                         # task 0075: prep_s + build_s(burst) of the h3 profile (tnc.hwprofile TX build model)
        return hwprofile.H3_BATCH_NEON.start_delay_s(mode, rate, n_user)
    if variant == "batch":
        return PREP_S + build_s(mode, rate, n_user)
    if variant == "replace":                       # the planning chat's reading: the 10 ms already contain a build, the batch build replaces them (delay = build)
        return max(PREP_S, build_s(mode, rate, n_user))
    return PREP_S + first_block_s(mode, rate, n_user, int(variant[5:]))


def clean_job(a):
    variant, mode, n, n_ex = a
    rng = random.Random(11)
    ready = C.make_ready(rng, "neon", SPREAD, 1, CHIP)
    b = C.fake_burst(mode, 0, n)
    d = start_delay_s(variant, mode, 0, n)
    tp = tc = nb = 0.0
    for _ in range(n_ex):
        o = run_exchange(b, 0.0, C.Lossless, None, flag_rule=False, hw=HW, ready_fn=ready)
        tp += o.t_end + d
        tc += o.t_end + d + o.bursts * OVH_EXTRA
        nb += n
    return dict(kind="clean", variant=variant, mode=mode, n=n, kbps_prot=8 * nb / tp / 1e3, kbps_cons=8 * nb / tc / 1e3, delay_ms=1e3 * d)


def fade_job(a):
    from sounder.channel_emu import Emulator
    from tnc.radiolink import Channel, ChannelEnv
    variant, n_user, snr, seconds, seed = a
    rng = random.Random(seed)
    env = ChannelEnv(Channel(snr, Emulator(226_400.0, 5.0, seed, profile="ALPINE")), rng)
    ready = C.make_ready(rng, "neon", SPREAD, 1, CHIP)
    ctl = olla.Olla(olla.design_options(rates=tuple(olla.RATES[i] for i in (0, 1, 2))))
    ad = C.Adaptor(ctl)
    tp = tc = dsum = 0.0
    nb = n_ex = 0
    while tp < seconds:
        o = ctl.choose()
        rate = olla.RATES.index(o.symbol_rate)
        n = min(n_user, S.cap_bytes(o.mode, rate))
        b = C.fake_burst(o.mode, rate, n)
        d = start_delay_s(variant, o.mode, rate, n)
        out = run_exchange(b, tp + d, env, ad, flag_rule=False, hw=HW, ready_fn=ready)
        nb += sum(b.sizes[i] for i in out.rx_cw)
        tc += (out.t_end - tp) + out.bursts * OVH_EXTRA
        tp, n_ex, dsum = out.t_end, n_ex + 1, dsum + d
    return dict(kind="alpine", variant=variant, n=n_user, seed=seed, t_prot=tp, t_cons=tc, bytes=nb, exchanges=n_ex, delay_s=dsum)


CLEAN = [("64-QAM 5/6, 7936 B", 10, 7936), ("64-QAM 5/6, 2048 B", 10, 2048), ("QPSK 1/2, 7936 B", 0, 7936), ("QPSK 1/2, 2048 B", 0, 2048)]


def run(jobs=None, quick=False, seeds=4, seconds=600.0, n_ex=4000):
    if quick:
        seeds, seconds, n_ex = 1, 60.0, 300
    cj = [(v, m, n, n_ex) for _, m, n in CLEAN for v in VARIANTS]
    clean = pmap(clean_job, cj, jobs=jobs)
    fj = [(v, cap, 18.0, seconds, sd) for cap in (7936, 2048) for v in VARIANTS for sd in range(1, seeds + 1)]
    fade = pmap(fade_job, fj, jobs=jobs)
    agg = {}
    for r in fade:
        g = agg.setdefault((r["n"], r["variant"]), dict(t_prot=0.0, t_cons=0.0, bytes=0, exchanges=0, delay_s=0.0))
        for f in g:
            g[f] += r[f]
    alpine = [dict(cap=k[0], variant=k[1], kbps_prot=8 * g["bytes"] / g["t_prot"] / 1e3, kbps_cons=8 * g["bytes"] / g["t_cons"] / 1e3,
                   exchanges=g["exchanges"], mean_start_delay_ms=1e3 * g["delay_s"] / g["exchanges"]) for k, g in agg.items()]
    table = [dict(mode=m, bytes=n, build_ms=1e3 * build_s(m, 0, n), first_block_1024_ms=1e3 * first_block_s(m, 0, n, 1024), first_block_2048_ms=1e3 * first_block_s(m, 0, n, 2048))
             for _, m, n in CLEAN]
    return dict(clean=clean, alpine=alpine, build=table, seconds=seconds, seeds=seeds, n_ex=n_ex, labels={str(m): l for l, m, _ in CLEAN})


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("analysis/results/tx_start_0073"))
    ap.add_argument("--quick", action="store_true")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    res = run(a.jobs, a.quick)
    (a.out / "results.json").write_text(json.dumps(res, indent=1))
    for r in res["clean"]:
        print("clean", r["mode"], r["n"], r["variant"], round(r["kbps_cons"], 2), round(r["kbps_prot"], 2), round(r["delay_ms"], 1))
    for r in res["alpine"]:
        print("alpine", r["cap"], r["variant"], round(r["kbps_cons"], 2), round(r["kbps_prot"], 2), round(r["mean_start_delay_ms"], 1))
    for r in res["build"]:
        print("build", r)


if __name__ == "__main__":
    main()

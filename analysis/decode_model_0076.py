# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0076 item 7: the decode model of the h3 presets (route C), fitted to the PINNED board runs of the product configuration; one step per command.

    python3 -m analysis.decode_model_0076 --step step1 \\
        --neon-log analysis/results/pinned_0076/board_base0076.log --neon-section demod \\
        --scalar-log analysis/results/pinned_0076/board_runA0076.log --scalar-section demod_none [--jobs N] [--quick] [--no-goodput]

Step 2 (after the speed-ups of item 2) is the same command with the new logs and `--step step2` (results.json keeps one entry per step, `tables_<step>.md` the tables).

Fit (`fit()`): `RESULT` lines of `demod_bench` (mode, bytes, rate, header_only, symbols, median_ms), all cells of both passes (198 = 2 x 11 modes x 3 sizes x 3 rates; the header-only
candidate rows are not cells), `scipy.optimize.nnls` on the rows [1, info bits, symbols at that rate] weighted by 1 / y (relative error), as the 0075 proposal. The measured time is
`demodulate()` alone: the profile's c0 also contains the 4.04 ms rest of the ACK chain D1 (`ack_ready_sim_0069.CHAIN_S`), so `profile c0 = fitted c0 + CHAIN_S`.
Rule A check (`rule_a()`): sender's time-out `HwProfile.ack_timeout_for` against the ACK of a receiver that needs the measured decode + CHAIN_S (the late-ACK condition of
`tnc.radio_ack.run_exchange`: a + ACK > time-out, a = max(TA/2, r)).
Goodput (`run()`): `run_exchange` with the profile as the sender's AND the receiver's model; the receiver's ready time is that profile's own `decode_ready_s` times the lognormal
spread 0.10, the 7 ms chip delay and the rare scheduler events (`ready_fn` = `preset_ready`; the legacy `ack_ready_check_0071.make_ready` draws from the 0069 kernel model and would
ignore the new coefficients); start delay = `hw.start_delay_s` (prep + TX build, task 0075); real path = `prep_s_0074.real_path_job` (RadioLink: the receiver's profile gives the
ready time directly, no ready_fn). Old = the 0074 / 0075 coefficients (`OLD_NEON`, `OLD_SCALAR`).
"""
import argparse
import json
import random
import re
from dataclasses import replace
from pathlib import Path

import numpy as np
from scipy.optimize import nnls

from analysis import ack_ready_check_0071 as C
from analysis import ack_ready_sim_0069 as S
from analysis import prep_s_0074 as P
from analysis import tx_start_0073 as T
from modem.parallel import add_jobs_argument, pmap
from tnc import hwprofile
from tnc.radio_ack import run_exchange

CHAIN_S = S.CHAIN_S
RESULT_DIR = Path(__file__).resolve().parent / "results" / "decode_model_0076"
SPREAD, CHIP, HEAVY = 0.10, 0.007, 1
# The coefficients before this task (tasks 0069-0075, spike proxy of task 0062), kept for the "old" column and the tests of the old behaviour.
OLD_NEON, OLD_SCALAR, OLD_UNKNOWN = C.HIST_NEON, C.HIST_SCALAR, C.HIST_UNKNOWN      # frozen in analysis.ack_ready_check_0071


# ------------------------------------------------------------------ fit
def board_rows(log, section):
    """Cells (header-only rows dropped) of one `##### section` of a board log: dicts with mode, bytes, rate, symbols, median_ms, info_bits, pass (1 / 2 = order in the file)."""
    m = re.search(r"^##### " + re.escape(section) + r"\n(.*?)(?=^#####)", Path(log).read_text(), re.M | re.S)
    allrows = [json.loads(x) for x in re.findall(r"^RESULT (\{.*\})$", m.group(1), re.M)]
    n = len(allrows) // 2
    out = []
    for k, r in enumerate(allrows):
        if r["header_only"]:
            continue
        w = S._dm().work(r["mode"], r["rate"], r["bytes"])
        assert w["symbols"] == r["symbols"], r
        out.append(dict(r, info_bits=w["info_bits"], **{"pass": 1 if k < n else 2}))
    return out


def fit(rows):
    """nnls weighted by 1 / y -> dict(c0, c1, c2 (3), rel (per row), rms, worst). c0 is the fitted constant of demodulate() alone (no chain)."""
    y = np.array([r["median_ms"] for r in rows]) / 1e3
    A = np.array([[1.0, r["info_bits"]] + [r["symbols"] * (r["rate"] == k) for k in range(3)] for r in rows])
    c, _ = nnls(A / y[:, None], np.ones_like(y))
    rel = (A @ c - y) / y
    w = int(np.argmax(np.abs(rel)))
    r = rows[w]
    return dict(c0=float(c[0]), c1=float(c[1]), c2=tuple(float(v) for v in c[2:]), rel=rel, n=len(rows), rms=float(np.sqrt(np.mean(rel ** 2))),
                worst=dict(rel=float(rel[w]), mode=r["mode"], bytes=r["bytes"], rate=r["rate"], pass_=r["pass"], board_ms=r["median_ms"], model_ms=float((A @ c)[w] * 1e3)),
                mean_rel=float(rel.mean()), max_over=float(rel.max()), max_under=float(rel.min()))


def _r5(x):
    return float(f"{x:.5g}")


def profile_from_fit(f, base, name=None):
    """`base` with the decode coefficients of the fit (profile c0 = fitted c0 + CHAIN_S), rounded to the 5 significant digits of the presets."""
    return replace(base, name=name or base.name, decode_c0_s=_r5(f["c0"] + CHAIN_S), decode_c1_s_per_bit=_r5(f["c1"]), decode_c2_s_per_symbol=tuple(_r5(v) for v in f["c2"]))


def profile_residuals(hw, rows):
    """Model (profile without the chain) against the board median: per-row relative error."""
    return np.array([((hw.decode_ready_s(r["mode"], r["rate"], r["bytes"]) - CHAIN_S) - r["median_ms"] / 1e3) / (r["median_ms"] / 1e3) for r in rows])


def size_rate_table(rel, rows):
    """Per (bytes, rate): rms, largest signed error."""
    t = []
    for b in (7936, 2048, 512):
        for rt in range(3):
            ix = [i for i, r in enumerate(rows) if r["bytes"] == b and r["rate"] == rt]
            g = rel[ix]
            t.append(dict(bytes=b, rate=rt, rms=float(np.sqrt(np.mean(g ** 2))), largest=float(g[np.argmax(np.abs(g))]),
                          board_ms=(min(rows[i]["median_ms"] for i in ix), max(rows[i]["median_ms"] for i in ix))))
    return t


# ------------------------------------------------------------------ rule A in every cell
def rule_a(hw, rows, chain_s=CHAIN_S):
    """For every board row: the sender's time-out `hw.ack_timeout_for` against the end of the ACK of a receiver with r = measured + chain. margin_s < 0: the ACK is late (spurious time-out)."""
    out = []
    for r in rows:
        b = C.fake_burst(r["mode"], r["rate"], r["bytes"])
        t_out = hw.ack_timeout_for(b)
        rr = r["median_ms"] / 1e3 + chain_s
        a = max(hw.ack_floor, hw.min_ack_delay_s, rr)
        out.append(dict(pass_=r["pass"], mode=r["mode"], bytes=r["bytes"], rate=r["rate"], measured_ms=1e3 * rr, f_ms=1e3 * hw.decode_ready_s(r["mode"], r["rate"], r["bytes"]),
                        timeout_ms=1e3 * t_out, margin_ms=1e3 * (t_out - (a + hw.ack_s)),
                        strict_margin_ms=1e3 * (hw.ack_expect_s(r["mode"], r["rate"], r["bytes"]) + hw.ack_margin_total_s - rr),     # the 0075 criterion: r <= f x (1 + k) + m, without the TA / 2
                        k_min=max(0.0, (rr - hw.ack_margin_total_s - hw.ta_s / 2) / hw.decode_ready_s(r["mode"], r["rate"], r["bytes"]) - 1.0)))
    return out


def rule_a_summary(res):
    bad = [r for r in res if r["margin_ms"] < 0]
    return dict(rows=len(res), too_short=len(bad), min_margin_ms=min(r["margin_ms"] for r in res), worst=min(res, key=lambda r: r["margin_ms"]), list=bad,
                strict_too_short=sum(r["strict_margin_ms"] < 0 for r in res), strict_min_margin_ms=min(r["strict_margin_ms"] for r in res), k_min=max(r["k_min"] for r in res))


# ------------------------------------------------------------------ goodput through the exchange model
def preset_ready(rng, hw, s=SPREAD, heavy=HEAVY, chip_s=CHIP):
    """`ready_fn` of run_exchange: the receiver's true ready time = the model of `hw` (its own decode_ready_s, chain inside c0) x lognormal spread + chip delay + scheduler events."""
    def ready(r_model, mode, rate, n):
        return S.draw_r(rng, r_model, s, heavy, chip_s)
    return ready


def clean_job(a):
    hw, mode, n, n_ex = a
    rng = random.Random(11)
    ready = preset_ready(rng, hw)
    b = C.fake_burst(mode, 0, n)
    d = hw.start_delay_s(mode, 0, n)
    tp = tc = nb = sp = 0.0
    for _ in range(n_ex):
        o = run_exchange(b, 0.0, C.Lossless, None, flag_rule=False, hw=hw, ready_fn=ready)
        tp += o.t_end + d
        tc += o.t_end + d + o.bursts * C.OVH_EXTRA
        nb += n
        sp += o.late_acks
    return dict(mode=mode, n=n, name=hw.name, kbps_prot=8 * nb / tp / 1e3, kbps_cons=8 * nb / tc / 1e3, spurious_per_ex=sp / n_ex)


def fade_job(a):
    from sounder.channel_emu import Emulator
    from modem import olla
    from tnc.radiolink import Channel, ChannelEnv
    hw, n_user, snr, seconds, seed = a
    rng = random.Random(seed)
    env = ChannelEnv(Channel(snr, Emulator(226_400.0, 5.0, seed, profile="ALPINE")), rng)
    ready = preset_ready(rng, hw)
    ctl = olla.Olla(olla.design_options(rates=tuple(olla.RATES[i] for i in (0, 1, 2))))
    ad = C.Adaptor(ctl)
    tp = tc = dsum = sp = 0.0
    nb = n_ex = 0
    while tp < seconds:
        o = ctl.choose()
        rate = olla.RATES.index(o.symbol_rate)
        n = min(n_user, S.cap_bytes(o.mode, rate))
        b = C.fake_burst(o.mode, rate, n)
        d = hw.start_delay_s(o.mode, rate, n)
        out = run_exchange(b, tp + d, env, ad, flag_rule=False, hw=hw, ready_fn=ready)
        nb += sum(b.sizes[i] for i in out.rx_cw)
        tc += (out.t_end - tp) + out.bursts * C.OVH_EXTRA
        tp, n_ex, dsum, sp = out.t_end, n_ex + 1, dsum + d, sp + out.late_acks
    return dict(name=hw.name, n=n_user, seed=seed, t_prot=tp, t_cons=tc, bytes=nb, exchanges=n_ex, delay_s=dsum, late=sp)


CLEAN = [("64-QAM 5/6, 7936 B", 10, 7936), ("64-QAM 5/6, 2048 B", 10, 2048), ("QPSK 1/2, 7936 B", 0, 7936), ("QPSK 1/2, 2048 B", 0, 2048), ("16-QAM 3/4, 7936 B", 6, 7936)]


def run_goodput(profiles, jobs=None, quick=False, seeds=24, seconds=600.0, n_ex=4000, fade_labels=None):
    """profiles: {label: HwProfile}; ALPINE and the real path only for `fade_labels` (default all). Returns dict(clean, alpine, real)."""
    if quick:
        seeds, seconds, n_ex = 1, 60.0, 300
    fp = {k: h for k, h in profiles.items() if fade_labels is None or k in fade_labels}
    clean = pmap(clean_job, [(h, m, n, n_ex) for _, m, n in CLEAN for h in profiles.values()], jobs=jobs)
    fade = pmap(fade_job, [(h, cap, 18.0, seconds, sd) for cap in (7936, 2048) for h in fp.values() for sd in range(1, seeds + 1)], jobs=jobs)
    agg = {}
    for r in fade:
        g = agg.setdefault((r["n"], r["name"]), dict(t_prot=0.0, t_cons=0.0, bytes=0, exchanges=0, delay_s=0.0, late=0.0))
        for f in g:
            g[f] += r[f]
    alpine = [dict(cap=k[0], name=k[1], kbps_prot=8 * g["bytes"] / g["t_prot"] / 1e3, kbps_cons=8 * g["bytes"] / g["t_cons"] / 1e3, exchanges=g["exchanges"],
                   mean_start_delay_ms=1e3 * g["delay_s"] / g["exchanges"], late_per_ex=g["late"] / g["exchanges"]) for k, g in agg.items()]
    cells = [(n, h) for n in (7900, 2048) for h in fp.values()]
    real = pmap(P.real_path_job, [(h, 10, n, 30) for n, h in cells], jobs=jobs)
    real = [dict(r, name=h.name, n=n) for r, (n, h) in zip(real, cells)]
    return dict(clean=clean, alpine=alpine, real=real, seeds=seeds, seconds=seconds, n_ex=n_ex, labels={str(m) + "/" + str(n): l for l, m, n in CLEAN})


def k_check(hw, ks=(1.0, 0.5, 0.3), jobs=None, quick=False, seeds=24, seconds=600.0):
    """ALPINE 18 dB with the margin k of the sender's time-out varied (clean exchanges do not depend on k: the ACK starts at the ready time). -> rows (k, cap, kbit/s, late ACKs per exchange)."""
    if quick:
        seeds, seconds = 1, 60.0
    out = []
    for k in ks:
        h = replace(hw, ack_ready_k=k)
        rs = pmap(fade_job, [(h, cap, 18.0, seconds, sd) for cap in (7936, 2048) for sd in range(1, seeds + 1)], jobs=jobs)
        for cap in (7936, 2048):
            g = [r for r in rs if r["n"] == cap]
            out.append(dict(k=k, cap=cap, kbps_cons=8 * sum(r["bytes"] for r in g) / sum(r["t_cons"] for r in g) / 1e3, kbps_prot=8 * sum(r["bytes"] for r in g) / sum(r["t_prot"] for r in g) / 1e3,
                            late_per_ex=sum(r["late"] for r in g) / sum(r["exchanges"] for r in g)))
    return out


# ------------------------------------------------------------------ tables
def _coef_row(name, hw):
    return f"| {name} | {1e3 * hw.decode_c0_s:.2f} | {1e6 * hw.decode_c1_s_per_bit:.3f} | " + " / ".join(f"{1e6 * v:.2f}" for v in hw.decode_c2_s_per_symbol) + f" | {hw.ack_ready_k:g} |"


def goodput_markdown(gp, old, new, fade=True):
    c = {(r["mode"], r["n"], r["name"]): r for r in gp["clean"]}
    a = {(r["cap"], r["name"]): r for r in gp["alpine"]}
    re_ = {(r["n"], r["name"]): r for r in gp["real"]}
    L = ["| case | old model (cons / prot) | new model (cons / prot) | change (cons / prot) | late ACKs per exchange old / new |", "|---|---|---|---|---|"]
    for lab, m, n in CLEAN:
        o, w = c[(m, n, old)], c[(m, n, new)]
        L.append(f"| clean {lab} | {o['kbps_cons']:.2f} / {o['kbps_prot']:.2f} | {w['kbps_cons']:.2f} / {w['kbps_prot']:.2f} | {w['kbps_cons'] - o['kbps_cons']:+.2f} / {w['kbps_prot'] - o['kbps_prot']:+.2f} | "
                 f"{o['spurious_per_ex']:.3f} / {w['spurious_per_ex']:.3f} |")
    for cap in (7936, 2048) if fade else ():
        o, w = a[(cap, old)], a[(cap, new)]
        L.append(f"| ALPINE 18 dB, cap {cap} B, {gp['seeds']} seeds | {o['kbps_cons']:.2f} / {o['kbps_prot']:.2f} | {w['kbps_cons']:.2f} / {w['kbps_prot']:.2f} | {w['kbps_cons'] - o['kbps_cons']:+.2f} / "
                 f"{w['kbps_prot'] - o['kbps_prot']:+.2f} | {o['late_per_ex']:.3f} / {w['late_per_ex']:.3f} |")
    for n in (7900, 2048) if fade else ():
        o, w = re_[(n, old)], re_[(n, new)]
        L.append(f"| real path (RadioLink), 64-QAM 5/6, {n} B | {o['kbps']:.2f} | {w['kbps']:.2f} | {w['kbps'] - o['kbps']:+.2f} | |")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--step", required=True, help="name of the step in results.json (step1, step2, ...)")
    ap.add_argument("--neon-log", type=Path, required=True)
    ap.add_argument("--neon-section", default="demod")
    ap.add_argument("--scalar-log", type=Path, required=True)
    ap.add_argument("--scalar-section", default="demod_none")
    ap.add_argument("--out", type=Path, default=RESULT_DIR)
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--no-goodput", action="store_true")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    rows = {"neon": board_rows(a.neon_log, a.neon_section), "scalar": board_rows(a.scalar_log, a.scalar_section)}
    fits = {k: fit(v) for k, v in rows.items()}
    cur = hwprofile.H3_BATCH_NEON
    new = {"neon": profile_from_fit(fits["neon"], hwprofile.H3_BATCH_NEON, "h3_batch_neon"), "scalar": profile_from_fit(fits["scalar"], hwprofile.H3_BATCH_SCALAR, "h3_batch_scalar")}
    new["unknown"] = replace(new["neon"], name="h3_unknown_peer", ack_ready_k=hwprofile.H3_UNKNOWN_PEER.ack_ready_k)
    old = {"neon": OLD_NEON, "scalar": OLD_SCALAR, "unknown": OLD_UNKNOWN}
    out = dict(step=a.step, logs=dict(neon=str(a.neon_log), scalar=str(a.scalar_log)), chain_s=CHAIN_S, fit={}, rule_a={}, coefficients={})
    for k in rows:
        f = fits[k]
        rel_p = profile_residuals(new[k], rows[k])
        out["fit"][k] = dict(c0_fit=f["c0"], c0_profile=new[k].decode_c0_s, c1=f["c1"], c2=list(f["c2"]), n=f["n"], rms=f["rms"], worst=f["worst"], max_over=f["max_over"], max_under=f["max_under"],
                             profile_rms=float(np.sqrt(np.mean(rel_p ** 2))), by_size_rate=size_rate_table(rel_p, rows[k]))
    for k in ("neon", "scalar", "unknown"):
        rr = rows["scalar" if k == "scalar" else "neon"]
        out["rule_a"][k] = {}
        for lab, hw in (("old", old[k]), ("new", new[k])):
            s = rule_a_summary(rule_a(hw, rr))
            out["rule_a"][k][lab] = dict(rows=s["rows"], too_short=s["too_short"], min_margin_ms=s["min_margin_ms"], worst=s["worst"], list=s["list"],
                                          strict_too_short=s["strict_too_short"], strict_min_margin_ms=s["strict_min_margin_ms"], k_min=s["k_min"])
        out["coefficients"][k] = dict(old=old[k].to_dict(), new=new[k].to_dict())
    out["current_preset_equals_new"] = {k: (cur.decode_c0_s, cur.decode_c1_s_per_bit, cur.decode_c2_s_per_symbol) == (new["neon"].decode_c0_s, new["neon"].decode_c1_s_per_bit, new["neon"].decode_c2_s_per_symbol)
                                       for k in ("neon",)}
    md = ["| profile | c0 incl. chain (ms) | c1 (us per info bit) | c2 at 28.3 / 14.15 / 7.08 ksym/s (us per symbol) | k |", "|---|---:|---:|---|---:|"]
    for k, nm in (("neon", "h3_batch_neon"), ("scalar", "h3_batch_scalar"), ("unknown", "h3_unknown_peer")):
        md += [_coef_row(nm + " old (0075)", old[k]), _coef_row(nm + f" {a.step}", new[k])]
    if not a.no_goodput:
        profs = {"old_neon": OLD_NEON, "new_neon": new["neon"], "old_scalar": OLD_SCALAR, "new_scalar": new["scalar"], "old_unknown": OLD_UNKNOWN, "new_unknown": new["unknown"]}
        # old and new carry distinct names so the tables can key on them
        profs = {k: replace(v, name=k) for k, v in profs.items()}
        gp = run_goodput(profs, a.jobs, a.quick, fade_labels=("old_neon", "new_neon"))
        out["goodput"] = gp
        out["goodput_markdown"] = {k: goodput_markdown(gp, "old_" + k, "new_" + k, k == "neon") for k in ("neon", "scalar", "unknown")}
        out["k_check"] = k_check(new["neon"], jobs=a.jobs, quick=a.quick)
    res_file = a.out / "results.json"
    allres = json.loads(res_file.read_text()) if res_file.exists() else {}
    allres[a.step] = json.loads(json.dumps(out, default=float))
    res_file.write_text(json.dumps(allres, indent=1))
    (a.out / f"tables_{a.step}.md").write_text("\n".join(md) + "\n" + "".join(f"\n### goodput, {k}\n\n{out['goodput_markdown'][k]}\n" for k in out.get("goodput_markdown", {})))
    for k in rows:
        print(k, "c0 fit %.4g ms profile %.4g ms c1 %.4g c2 %s rms %.2f%% worst %s" % (1e3 * fits[k]["c0"], 1e3 * new[k].decode_c0_s, fits[k]["c1"], fits[k]["c2"], 100 * fits[k]["rms"], fits[k]["worst"]))
        print(k, "rule A old/new too short", out["rule_a"][k if k != "unknown" else "neon"]["old"]["too_short"], out["rule_a"][k]["new"]["too_short"])
    print("\n".join(md))


if __name__ == "__main__":
    main()

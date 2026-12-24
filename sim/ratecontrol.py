# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""
ratecontrol.py : closed-loop mode selection on a time-varying Rayleigh channel (ADR 0014/0015).
Link abstraction: EESM per constellation (beta, delta from abstraction_params.json) on the AWGN PER curves of fec_K2000_thresholds.json.
Burst = preamble 64 + header-v1 182 symbols (base mode QPSK 1/2 @14.15 ksym/s) + 32 training symbols + codewords (<= 500 byte) at the chosen mode
and symbol rate (pilots 1 in 16), then turnaround 5 ms, header-only ACK (17.4 ms), turnaround 5 ms, access gap 5 ms.
Controller: OLLA margin (+0.3 dB per failed codeword, -0.033 dB per success -> 10 % codeword PER, tuned), SNR = EWMA (alpha 0.5) of the ACK reports (+-1 dB error).
Genie: sees the actual fading of the coming burst and picks the option with the best expected goodput.
run(..., lower_db=X) lowers the thresholds of the OLLA decision only (t10 + LOSS + margin - X; not the channel/PER model, not the genie), default 0.
Extra keys of the result: lower_db; mode_changes_per_min (changes of (mode, symbol rate) between consecutive bursts per minute, ping-pong rate);
rung_low_frac (only with rung_metric=True, else None): fraction of bursts for which too_low() holds, i.e. an option with a higher information
rate than the chosen one would have had an expected codeword PER (mean over the codewords) below 10 % at the actual channel of that burst.
"""
import json, sys, numpy as np
from fading_coded import jakes
thr = json.load(open("fec_K2000_thresholds.json")); thr160 = json.load(open("fec_K160_thresholds.json"))
ab = json.load(open("abstraction_params.json"))
PAPR = {"QPSK": 5.41, "16QAM": 7.12, "64QAM": 7.22}; LOSS = {"QPSK": 0.6, "16QAM": 0.75, "64QAM": 1.05}
BITS = {"QPSK": 2, "16QAM": 4, "64QAM": 6}; RT = {"1/2": .5, "2/3": 2/3, "3/4": .75, "5/6": 5/6}
FS = 1000.0
def logistic(key, table=thr):
    v = table[key]; s = (v["EsN0_dB_PER1"] - v["EsN0_dB_PER10"]) / 2.3979; return v["EsN0_dB_PER10"] - 2.1972 * s, s
def build_options():
    ms = []
    for k, v in thr.items():
        mod, r = k.split(); r = r[1:] if r.startswith("r") else r
        t50, s = logistic(k)
        ms.append(dict(name=k, mod=mod, rate=r, bps=BITS[mod] * RT[r], t10=v["EsN0_dB_PER10"], t50=t50, s=s, key=k))
    ms.sort(key=lambda m: m["t10"]); lad = []; best = 0
    for m in ms:
        if m["bps"] > best + 1e-9: lad.append(m); best = m["bps"]
    return lad
LAD = build_options(); RSL = [28300.0, 14150.0, 7080.0]
OPTIONS = [(m, rs) for rs in RSL for m in LAD]
BASE_RS = 14150.0
HDR_SYM = 64 + 196          # preamble 64 + header block 196 (182 coded + 14 pilots), frame v1 as built
BASE = (LAD[0], BASE_RS); HDR_S = HDR_SYM / BASE_RS; ACK_S = HDR_S; TURN = 0.005; GAP = 0.005; TRAIN = 32
def set_base(rs):
    """choose the base symbol rate (header, preamble, ACK and base mode): 14150 or 7080"""
    global BASE_RS, BASE, HDR_S, ACK_S
    BASE_RS = float(rs); BASE = (LAD[0], BASE_RS); HDR_S = HDR_SYM / BASE_RS; ACK_S = HDR_S
T50H, SH = logistic("QPSK 1/2", thr160)          # header: 22 byte, K=176 ~ the K=160 curve
def eesm_db(g_es_lin, beta):
    x = -g_es_lin / beta; mx = x.max()
    return 10 * np.log10(np.maximum(-beta * (mx + np.log(np.mean(np.exp(x - mx)))), 1e-9))
def per_cw(opt, K, snr_peak_db, gwin):
    m, rs = opt; mod = m["mod"]
    g_es = 10 ** ((snr_peak_db - PAPR[mod]) / 10) * gwin * (34e3 / rs)
    ge = eesm_db(g_es, ab[mod]["beta"]) - ab[mod]["delta_db"] - LOSS[mod] - 0.35 * np.log2(K / 2000.0)
    return 1.0 / (1.0 + np.exp((ge - m["t50"]) / m["s"]))
def per_hdr(snr_peak_db, gwin):
    g_es = 10 ** ((snr_peak_db - PAPR["QPSK"]) / 10) * gwin * (34e3 / BASE_RS)
    ge = eesm_db(g_es, ab["QPSK"]["beta"]) - ab["QPSK"]["delta_db"] - LOSS["QPSK"]
    return 1.0 / (1.0 + np.exp((ge - T50H) / SH))
def window(g, t0, dur):
    i0 = int(t0 * FS); i1 = max(i0 + 1, int(np.ceil((t0 + dur) * FS)))
    if i1 <= len(g): return g[i0:i1]
    return g[np.arange(i0, i1) % len(g)]            # fading is stationary: wrap around
def cw_split(B): 
    n = int(np.ceil(B / 500.0)); sizes = [500] * (n - 1) + [B - 500 * (n - 1)]; return sizes
def burst_plan(opt, B):
    m, rs = opt; secs = []
    for sz in cw_split(B):
        K = 8 * sz; sym = np.ceil((K + 6) / (RT[m["rate"]] * BITS[m["mod"]])) * 17 / 16; secs.append((sz, K, sym / rs))
    return secs
def eval_burst(opt, B, t0, snr_peak, g):
    """per-component success probabilities and total time of one exchange"""
    m, rs = opt; secs = burst_plan(opt, B)
    ph = per_hdr(snr_peak, window(g, t0, HDR_S)); t = t0 + HDR_S + TRAIN / rs
    pers = []
    for sz, K, d in secs:
        pers.append(per_cw(opt, K, snr_peak, window(g, t, d))); t += d
    t_ack0 = t + TURN
    pack = per_hdr(snr_peak, window(g, t_ack0, ACK_S))
    t_end = t_ack0 + ACK_S + TURN + GAP
    return ph, pers, pack, t_end - t0, [s for s, _, _ in secs]
def too_low(opt, B, t, snr_peak, g, limit=0.1):
    """True when an option with a higher information rate than `opt` (ladder x symbol rates) has an expected codeword PER (mean over the
    codewords of the burst, same abstraction, actual fading g of this burst at t) below `limit` ("one rung too low")."""
    r0 = opt[1] * opt[0]["bps"]
    for o in OPTIONS:
        if o[1] * o[0]["bps"] > r0 + 1e-9:
            pers = eval_burst(o, B, t, snr_peak, g)[1]
            if sum(pers) / len(pers) < limit:
                return True
    return False
def run(snr_peak, fd, B, strategy, T, seed=1, alpha=0.5, g=None, olla_mode="cw", up=0.3, down=0.033, lower_db=0.0, rung_metric=False,
        dropout_rule="none", drop_n=2, fast_step=0.5, reset_snr_db=3.0, trace=None, lost_to_base=None):
    rng = np.random.default_rng(seed)
    if g is None:
        t = np.arange(int(T * FS)) / FS; g = np.abs(jakes(rng, fd, t, 1, M=24)[0]) ** 2
    t = 1.0; good = 0.0; margin = 1.0; est = None; bursts = 0; cwfail = 0; cwtot = 0; stale = 0
    usage = {}
    pend = None; prev = None; changes = 0; low = 0
    lostrun = 0; run_margin = run_est = fast_target = None     # dropout rule (task 0033), same arithmetic as modem/olla.py
    while t < T - 2.0:
        # ---- choose option
        if strategy == "base":
            opt = BASE
        elif strategy == "genie":
            bestv = -1; opt = BASE
            for o in OPTIONS:
                ph, pers, pack, dt, sizes = eval_burst(o, B, t, snr_peak, g)
                ev = (1 - ph) * sum((1 - p) * s for p, s in zip(pers, sizes)) / dt
                if ev > bestv: bestv = ev; opt = o
        else:  # olla
            if est is None or (lost_to_base and lostrun >= lost_to_base): opt = BASE      # lost_to_base: as modem/olla.py (default None = off, as before)
            else:
                bestr = -1; opt = BASE
                for (m, rs) in OPTIONS:
                    es = est - PAPR[m["mod"]] + 10 * np.log10(34e3 / rs) if False else None
                    snr_mode = est - PAPR[m["mod"]]                     # estimated average-power SNR in 34 kHz for this constellation
                    esn0 = snr_mode + 10 * np.log10(34e3 / rs)
                    if esn0 >= m["t10"] + LOSS[m["mod"]] + margin - lower_db:
                        r = rs * m["bps"]
                        if r > bestr: bestr = r; opt = (m, rs)
        key = (opt[0]["name"], int(opt[1])); changes += prev is not None and key != prev; prev = key
        if rung_metric: low += too_low(opt, B, t, snr_peak, g)
        usage[(opt[0]["name"], int(opt[1]))] = usage.get((opt[0]["name"], int(opt[1])), 0) + 1
        ph, pers, pack, dt, sizes = eval_burst(opt, B, t, snr_peak, g)
        hdr_ok = rng.random() > ph
        ok = [hdr_ok and (rng.random() > p) for p in pers]
        cwtot += len(ok); cwfail += sum(1 for o in ok if not o)
        newbytes = sum(s for s, o in zip(sizes, ok) if o)
        ack_ok = hdr_ok and (rng.random() > pack)
        good += newbytes
        # ---- controller feedback
        if strategy == "olla":
            if ack_ok:
                g_eff_db = eesm_db(10 ** ((snr_peak - PAPR[opt[0]["mod"]]) / 10) * window(g, t, dt - ACK_S - 2 * TURN - GAP) , ab[opt[0]["mod"]]["beta"])
                rep = g_eff_db + PAPR[opt[0]["mod"]] + rng.normal(0, 1.0)          # SNR_peak estimate
                if dropout_rule != "none" and lostrun >= drop_n and run_margin is not None:
                    if dropout_rule in ("b", "c") and run_est is not None and abs(rep - run_est) <= reset_snr_db:
                        margin = min(margin, run_margin)
                    elif dropout_rule in ("a", "c"):
                        fast_target = run_margin
                lostrun = 0; run_margin = run_est = None
                if olla_mode == "cw":
                    for o in ok:
                        if o and fast_target is not None:
                            if margin > fast_target: margin = max(fast_target, margin - fast_step)
                            else: fast_target = None; margin -= down
                        else: margin = margin + (-down if o else up)
                else:   # one update per burst, failure when any codeword failed
                    margin = margin + (up if not all(ok) else -down)
                est = rep if est is None else (1 - alpha) * est + alpha * rep
            else:
                if lostrun == 0: run_margin, run_est = margin, est
                lostrun += 1
                margin += 1.0; stale += 1
            margin = float(np.clip(margin, -2.0, 12.0))
        if trace is not None: trace.append((t, dt, newbytes, margin))
        t += dt; bursts += 1
    return dict(goodput_kbps=good * 8 / (t - 1.0) / 1e3, cw_per=cwfail / max(cwtot, 1), bursts=bursts, margin=margin, usage=usage, stale=stale,
                lower_db=lower_db, mode_changes_per_min=changes * 60.0 / (t - 1.0), rung_low_frac=low / max(bursts, 1) if rung_metric else None)
if __name__ == "__main__":
    import time
    t0 = time.time()
    for strat in ("base", "olla", "genie"):
        r = run(25.0, 5.0, 2048, strat, 120.0)
        top = sorted(r["usage"].items(), key=lambda kv: -kv[1])[:3]
        print(strat, {k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items() if k != "usage"}, top, f"{time.time()-t0:.1f}s")

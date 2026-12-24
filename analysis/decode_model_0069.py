# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Decode-time model of the C++ receiver on the H3 (task 0069 item 1): time from the END of a data burst until the ACK can be sent.

    python3 -m analysis.decode_model_0069 [--out DIR]

Work counts of the burst model (`cpp-spike/src/pipeline_proxy.h` `burst_decode` / `tail_codeword`, `docs/cpp-port/performance-budget.md`
section 3 and 4) times the kernel costs measured on the NanoPi at 1296 MHz (`docs/cpp-port/board-spike-20261108.md` section 1 item 2,
A2, A3, addendum 3 C1; raw lines in `cpp-spike/results/results-20261108-184305.txt` and `results-20261110-scalar063.txt`).

What is counted AFTER the end of the burst (this is what the proxy and board-spike A3 measure):
  batch      matched filter over the whole payload (118 000 samples for 14 716 symbols), 50 equaliser trainings per 14 716 symbols,
             3 equaliser passes, soft demap, Viterbi over all codewords (64 000 steps for the 7936 B burst), then the ACK build.
  streaming  only the LAST codeword: one training, one equaliser pass, demap, Viterbi of that codeword, then the ACK build. The matched filter
             and all earlier codewords are done while the burst arrives (assumption: the receiver keeps up in real time; the proxy's
             tail_codeword does not contain a matched filter).
NOT in the proxy and therefore not in the model (done during the burst or unmodelled): preamble search, header decode (7.7 ms in the Python
prototype; the header comes at the start of the burst), sample-clock grid retrains, CRC / descramble / KISS framing, I/O chain (I2S period, wake-up
lateness, chip filter delays: unknown, swept by the simulation), spread / jitter of the real receiver (the proxy has none; swept by the simulation).

Variants (kernel sets of the spike):
  neon         NEON matched filter + NEON Viterbi (proxy_neonvit: 83.3 ms burst, 2.1 ms tail); ACK build NEON 1.46 ms.
  scalar       what board-spike A3 / item 2 call "scalar": scalar Viterbi but the matched filter is still the NEON kernel (`fir_best`):
               151.1 ms burst, 6.9 ms tail; ACK build scalar 1.14 ms.
  scalar_full  nothing NEON (`cross-scalar` build of task 0063, `a1-exchange-scalar-20261110.md`): 312.3 ms burst, 7.57 ms tail (extra, not asked).

Calibration: matched filter, training, equaliser, demap are the measured per-unit costs; the Viterbi cost is `steps x v + o` with v and o
solved from the two board checks (7936 B 64-QAM 5/6 burst, 500 B tail codeword) on the model's own work counts. The stand-alone Viterbi rates
(bench_viterbi 614.6 k / 2.42 M steps/s) do not reproduce the proxy totals (see report.md), hence the calibration.
"""
import argparse
import json
from functools import lru_cache
from pathlib import Path

import numpy as np

from sounder import frame_v1 as F
from tnc import limits

MODES = tuple(range(11))
RATES = (0, 1, 2)                                      # F.PAYLOAD_RATES index: 28.3 / 14.15 / 7.08 ksym/s
SIZES = (1, 64, 250, 496, 1024, 2048, 4096, 7936)      # user bytes of the grid, plus the 3 s cap size per (mode, rate)
MAX_BURST_BYTES = limits.DEFAULT_MAX_BURST_BYTES       # 7936
MAX_BURST_AIRTIME_S = limits.DEFAULT_MAX_BURST_AIRTIME_S   # 3.0 s (ADR 0026)

# ---- proxy burst model (pipeline_proxy.h / performance-budget.md): the 7936 B 64-QAM 5/6 burst at 28.3 ksym/s ----
PROXY_SYMS = 14716                 # SYMS: 0.52 s x 28.3 ksym/s (air time, not the payload symbol count, see PROXY_OVERCOUNT)
PROXY_MF_SAMPLES = 118000          # matched filter samples of the proxy
PROXY_TRAININGS = 50               # per burst (49 in the ladder)
PROXY_EQ_PASSES = 3
PROXY_TAIL_SYMS, PROXY_TAIL_STEPS = 800, 4000
BASE_SPS = 8                       # samples per symbol of the proxy (28.3 ksym/s at 226.4 kS/s)

# ---- measured kernel costs on the board (seconds), 1296 MHz ----
# mf: burst_mf81 118 000 samples; train: train_64x15 one training; eq: eq_apply_15tap over 14 716 symbols (one pass);
# demap: demap64 over 14 716 symbols; burst / tail: proxy totals; ack: ack_build_8832 (A2; scalar 1.14 ms, NEON 1.46 ms: the NEON one is slower).
KERNELS = {
    "neon": dict(mf=0.038476194 / PROXY_MF_SAMPLES, train=0.00016701131, eq=0.00408726766 / PROXY_SYMS, demap=0.000792309661 / PROXY_SYMS,
                 burst=0.083253452, tail=0.002117404, ack=0.0014608568),
    "scalar": dict(mf=0.038476194 / PROXY_MF_SAMPLES, train=0.00016701131, eq=0.00408726766 / PROXY_SYMS, demap=0.000792309661 / PROXY_SYMS,
                   burst=0.151144734, tail=0.00690662899, ack=0.0011362998),
    "scalar_full": dict(mf=0.179980212 / PROXY_MF_SAMPLES, train=0.00016691884, eq=0.00244685867 / PROXY_SYMS,
                        demap=0.000790865667 / PROXY_SYMS, burst=0.312326911, tail=0.0075703362, ack=0.0011500328),
}
VARIANTS = tuple(KERNELS)


# ---------------------------------------------------------------- work counts
@lru_cache(maxsize=None)
def _layout(n_user, mode):
    md = F.fec.mode(mode)
    lay = F.payload_layout(F.payload_length(n_user), md)
    return md, lay


@lru_cache(maxsize=None)
def work(mode, rate, n_user):
    """Work counts of a burst of n_user user bytes: dict (mode id, rate index, bytes, codewords, info bits, Viterbi steps, symbols, ...).

    info_bits = 8 x bytes on air (CRC-32 per codeword included); vit_steps = info bits + 6 tail bits per codeword (one trellis step per
    information bit; the decoder depunctures, so the rate only changes the number of coded bits, not the steps); symbols = training +
    payload symbols with pilots; mf_samples = symbols x samples per symbol at 226.4 kS/s (8 / 16 / 32), matched filter outputs at every sample
    as in the proxy (taps fixed, see report). The result is cached: do not modify it."""
    md, lay = _layout(n_user, mode)
    sizes = lay["bytes"]
    n_pay = len(F.pilot_mask(lay["n_data"]))
    syms = F.TRAIN_LEN + n_pay
    sps = F.PAYLOAD_SPS[rate]
    steps = sum(8 * b + F.fec.TAIL for b in sizes)
    w = dict(mode=int(mode), rate=int(rate), n_user=int(n_user), bps=md["bits_per_symbol"], n_cw=len(sizes), cw_bytes=sizes,
             info_bits=8 * sum(sizes), vit_steps=steps, data_syms=lay["n_data"], symbols=syms, sps=sps, mf_samples=syms * sps,
             tail_bytes=sizes[-1], tail_syms=lay["symbols"][-1], tail_steps=8 * sizes[-1] + F.fec.TAIL)
    w["burst_s"] = (F.PREAMBLE_LEN + 196) / F.BASE_RATE + syms / F.PAYLOAD_RATES[rate] + 0.0023   # same as tnc.airtime.burst_s
    return w


def _overcount():
    """The proxy's 14 716 symbols are the air time x 28.3 k (header and preamble at the payload rate included); the frame layout of the same
    burst has training + payload symbols only. Ratio kept as a conservative factor on all symbol-proportional work of the batch decode."""
    return PROXY_SYMS / work(10, 0, 7936)["symbols"]


PROXY_OVERCOUNT = _overcount()


def _nontrellis_batch(k, w):
    """Matched filter + trainings + equaliser passes + demap of the batch decode (seconds)."""
    ws = w["symbols"] * PROXY_OVERCOUNT
    n_train = max(1, round(PROXY_TRAININGS * ws / PROXY_SYMS))
    return (k["mf"] * ws * w["sps"] + n_train * k["train"] + PROXY_EQ_PASSES * k["eq"] * ws + k["demap"] * (w["bps"] / 6) * ws)


def _nontrellis_tail(k, w):
    """One training, one equaliser pass, demap of the last codeword's data symbols (proxy tail_codeword)."""
    n = w["tail_syms"]
    return k["train"] + k["eq"] * n + k["demap"] * (w["bps"] / 6) * n


def calibration(variant):
    """Viterbi cost per step v and fixed cost per decode call o (seconds), solved from the two board checks."""
    k = KERNELS[variant]
    wb, wt = work(10, 0, 7936), work(10, 0, 7936)
    a = np.array([[wb["vit_steps"], 1.0], [wt["tail_steps"], 1.0]])
    b = np.array([k["burst"] - _nontrellis_batch(k, wb), k["tail"] - _nontrellis_tail(k, wt)])
    v, o = np.linalg.solve(a, b)
    return float(v), float(o)


_CAL = {}


def cal(variant):
    if variant not in _CAL:
        _CAL[variant] = calibration(variant)
    return _CAL[variant]


# ---------------------------------------------------------------- decode times
def decode_s(mode, rate, n_user, variant="neon", payload="batch"):
    """Decode time after the end of the burst, without the ACK build (batch: whole payload; streaming: last codeword)."""
    k, (v, o) = KERNELS[variant], cal(variant)
    w = work(mode, rate, n_user)
    if payload == "batch":
        return _nontrellis_batch(k, w) + w["vit_steps"] * v + o
    if payload == "streaming":
        return _nontrellis_tail(k, w) + w["tail_steps"] * v + o
    raise ValueError(payload)


def ack_build_s(variant="neon"):
    return KERNELS[variant]["ack"]


def decode_ready_s(mode, rate, n_user, variant="neon", payload="batch"):
    """Time after the END of the burst until the ACK can be sent: decode (batch: all codewords; streaming: the tail codeword) + ACK build."""
    return decode_s(mode, rate, n_user, variant, payload) + ack_build_s(variant)


# ---------------------------------------------------------------- grid and fit
@lru_cache(maxsize=None)
def cap_size(mode, rate):
    """Largest user size with air time <= 3 s and <= 7936 B (0 if even one byte does not fit)."""
    def ok(n):
        return work(mode, rate, n)["burst_s"] <= MAX_BURST_AIRTIME_S
    if not ok(1):
        return 0
    lo, hi = 1, MAX_BURST_BYTES
    while lo < hi:
        mid = (lo + hi + 1) // 2
        lo, hi = (mid, hi) if ok(mid) else (lo, mid - 1)
    return lo


def grid():
    """(mode, rate, n_user) of the fit: SIZES plus the cap size, only bursts within the 3 s cap."""
    out = []
    for m in MODES:
        for r in RATES:
            cap = cap_size(m, r)
            sizes = sorted({n for n in SIZES if n <= cap} | ({cap} if cap else set()))
            out += [(m, r, n) for n in sizes]
    return out


def fit_coeffs(variant="neon", payload="batch", rates=RATES, mf_term=False):
    """Least-squares f = c0 + c1 x info_bits + c2 x symbols over the grid (batch: whole decode; streaming: of the tail codeword, regressors of
    the tail codeword). c0 includes the ACK build. mf_term=True adds c3 x matched-filter samples (symbols x samples per symbol), which the
    matched filter cost follows; without it the fit over all three rates is poor (c2 differs per rate), so also fit per rate (rates=(r,)). Returns dict(c0, c1, c2, rows=[...], per_mode={mode: {max_abs_s, max_rel, rms_s}}, ...)."""
    rows = []
    for m, r, n in grid():
        if r not in rates:
            continue
        w = work(m, r, n)
        x = (w["info_bits"], w["symbols"]) if payload == "batch" else (8 * w["tail_bytes"], w["tail_syms"])
        y = decode_ready_s(m, r, n, variant, payload)
        rows.append(dict(mode=m, rate=r, n_user=n, info_bits=x[0], symbols=x[1], mf=x[1] * w["sps"], y=y))
    a = np.array([[1.0, rw["info_bits"], rw["symbols"]] + ([rw["mf"]] if mf_term else []) for rw in rows])
    y = np.array([rw["y"] for rw in rows])
    c, *_ = np.linalg.lstsq(a, y, rcond=None)
    res = y - a @ c
    per = {}
    for m in MODES:
        idx = [i for i, rw in enumerate(rows) if rw["mode"] == m]
        if idx:
            per[m] = dict(max_abs_s=float(np.abs(res[idx]).max()), max_rel=float(np.abs(res[idx] / y[idx]).max()), rms_s=float(np.sqrt((res[idx] ** 2).mean())))
    for i, rw in enumerate(rows):
        rw["fit"], rw["resid"] = float(a[i] @ c), float(res[i])
    return dict(variant=variant, payload=payload, c0=float(c[0]), c1=float(c[1]), c2=float(c[2]), c3=float(c[3]) if mf_term else 0.0, n=len(rows), per_mode=per,
                max_abs_s=float(np.abs(res).max()), max_rel=float(np.abs(res / y).max()), rows=rows)


def predict(coef, info_bits, symbols, mf_samples=0):
    return coef["c0"] + coef["c1"] * info_bits + coef["c2"] * symbols + coef.get("c3", 0.0) * mf_samples


# ---------------------------------------------------------------- CLI
def build_results():
    out = dict(assumptions=dict(overcount=PROXY_OVERCOUNT, max_burst_bytes=MAX_BURST_BYTES, max_burst_airtime_s=MAX_BURST_AIRTIME_S),
               calibration={}, fits={}, table_28k3={}, cap_sizes={})
    for v in VARIANTS:
        vs, o = cal(v)
        out["calibration"][v] = dict(viterbi_s_per_step=vs, viterbi_steps_per_s=1 / vs, fixed_s_per_decode=o, ack_build_s=ack_build_s(v),
                                     checks=dict(burst_7936B_mode10_s=decode_s(10, 0, 7936, v), tail_500B_s=decode_s(10, 0, 7936, v, "streaming")))
        for p in ("batch", "streaming"):
            f = fit_coeffs(v, p)
            out["fits"][f"{v}/{p}"] = {k: f[k] for k in ("c0", "c1", "c2", "n", "per_mode", "max_abs_s", "max_rel")}
            f = fit_coeffs(v, p, mf_term=True)
            out["fits"][f"{v}/{p}/mfterm"] = {k: f[k] for k in ("c0", "c1", "c2", "c3", "n", "per_mode", "max_abs_s", "max_rel")}
            for r in RATES:                                  # the matched filter cost per symbol grows with samples per symbol: fit per rate too
                f = fit_coeffs(v, p, rates=(r,))
                out["fits"][f"{v}/{p}/rate{r}"] = {k: f[k] for k in ("c0", "c1", "c2", "n", "per_mode", "max_abs_s", "max_rel")}
        out["table_28k3"][v] = {str(m): {str(n): dict(batch_s=decode_ready_s(m, 0, n, v, "batch"), streaming_s=decode_ready_s(m, 0, n, v, "streaming"))
                                         for n in (250, 2048, 7936)} for m in MODES}
    out["cap_sizes"] = {f"{m}/{r}": cap_size(m, r) for m in MODES for r in RATES}
    return out


def report(res):
    L = ["# Decode-time model (task 0069 item 1)", "",
         "`decode_ready_s` = time after the END of the burst until the ACK can be sent (decode + ACK build). Variants: neon (NEON matched filter + Viterbi), "
         "scalar (scalar Viterbi, NEON matched filter, as the spike's A3 figures), scalar_full (nothing NEON, extra). Details and assumptions: docstring of "
         "`analysis/decode_model_0069.py`. Spread and chip filter delays are not in the model (swept by the simulation).", "",
         "## Calibration", "", "| variant | Viterbi us/step (M steps/s) | fixed ms per decode | ACK build ms | burst 7936 B ms | tail 500 B ms |", "|---|---:|---:|---:|---:|---:|"]
    for v, c in res["calibration"].items():
        L.append(f"| {v} | {c['viterbi_s_per_step'] * 1e6:.3f} ({c['viterbi_steps_per_s'] / 1e6:.2f}) | {c['fixed_s_per_decode'] * 1e3:.3f} | {c['ack_build_s'] * 1e3:.2f} | "
                 f"{c['checks']['burst_7936B_mode10_s'] * 1e3:.1f} | {c['checks']['tail_500B_s'] * 1e3:.2f} |")
    L += ["", "## Fit f = c0 + c1 x info_bits + c2 x symbols (ms; c0 includes the ACK build)", "",
          "| variant / payload | c0 ms | c1 us/bit | c2 us/symbol | max abs resid ms | max rel resid |", "|---|---:|---:|---:|---:|---:|"]
    for k, f in res["fits"].items():
        L.append(f"| {k} | {f['c0'] * 1e3:.3f} | {f['c1'] * 1e6:.3f} | {f['c2'] * 1e6:.3f}" + (f" (+ c3 {f['c3'] * 1e6:.3f} us/MF-sample)" if f.get("c3") else "") + f" | {f['max_abs_s'] * 1e3:.2f} | {f['max_rel'] * 100:.1f} % |")
    for k in ("neon/batch", "neon/batch/rate0", "scalar/batch", "scalar/batch/rate0"):
        L += ["", f"Residual per mode, {k} (max abs ms / max relative):", "", "| mode | " + " | ".join(str(m) for m in MODES) + " |", "|---|" + "---:|" * len(MODES),
              "| max abs ms | " + " | ".join(f"{res['fits'][k]['per_mode'][m]['max_abs_s'] * 1e3:.2f}" for m in MODES) + " |",
              "| max rel % | " + " | ".join(f"{res['fits'][k]['per_mode'][m]['max_rel'] * 100:.1f}" for m in MODES) + " |"]
    L += ["", "## decode_ready_s at 28.3 ksym/s (ms; batch / streaming)", "", "| mode | variant | 250 B | 2048 B | 7936 B |", "|---|---|---:|---:|---:|"]
    for v in ("neon", "scalar"):
        for m in MODES:
            t = res["table_28k3"][v][str(m)]
            L.append(f"| {m} {F.fec.mode(m)['name']} | {v} | " + " | ".join(f"{t[str(n)]['batch_s'] * 1e3:.1f} / {t[str(n)]['streaming_s'] * 1e3:.1f}" for n in (250, 2048, 7936)) + " |")
    L += ["", "Cap sizes (user bytes at 3 s / 7936 B) per mode/rate: " + ", ".join(f"{k}: {v}" for k, v in res["cap_sizes"].items()), ""]
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default="analysis/results/decode_model_0069")
    a = ap.parse_args()
    res = build_results()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(res, indent=1))
    (out / "report.md").write_text(report(res))
    print(report(res))


if __name__ == "__main__":
    main()

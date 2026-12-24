# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0087 item B: which terms do the exchange-time functions contain, against the IQ loop's real exchange (analysis only; nothing is changed).

    MODEM_SERVER=/abs/path/modem_server python3 -m analysis.exchange_accounting_0087 [--out DIR]

Functions compared for five cases (QPSK 1/2 1000 B, 16-QAM 3/4 1000 B, 64-QAM 5/6 1000 B, QPSK 1/2 1 B, 64-QAM 5/6 2048 B, all at 28.3 ksym/s):
  run_exchange   tnc.radio_ack.run_exchange / radiolink: airtime.burst_s + hw.ta_s + hw.ack_s (+ extra, 0 here)
  linkrate       apps.filexfer.linkrate.frame_airtime_s: links.burst_airtime_s + 90 ms
  hwprofile      HwProfile.exchange_time_s: airtime.burst_s + exchange_overhead_s (90 ms) + extra
  loop           the real C++ chain through sim/iqloop (ideal timing, no offsets, AWGN 40 dB): real burst and ACK lengths from modem_server,
                 the link clock of the loop = run_exchange driving IqEnv.
The corrected accounting is a copy of the formula in THIS script (exact_burst_s + TA + exact ACK); no function of the repo is edited.
It uses no parallel work (a handful of bursts), so modem/parallel.py is not needed.
"""
import argparse
import json
import os
import types
from pathlib import Path

import numpy as np

from modem import fec, olla
from sim.iqloop import medium, timing
from sim.iqloop.chip import ChipParams
from sim.iqloop.layer import LayerServer
from sounder import frame_v1 as F
from tnc import aggregator, airtime, hwprofile, links
from tnc.radio_ack import run_exchange

HW = hwprofile.PROTOCOL
MS = 1e3
TAIL_SYMS = F.RRC_SPAN // 2                  # 8 symbols of RRC tail at each end (docs/frame-v1.md)
CASES = [("QPSK 1/2, 1000 B", 0, 1000), ("16-QAM 3/4, 1000 B", 6, 1000), ("64-QAM 5/6, 1000 B", 10, 1000),
         ("QPSK 1/2, 1 B (ACK-like)", 0, 1), ("64-QAM 5/6, 2048 B (aggregate)", 10, 2048)]


# ------------------------------------------------------------------ the corrected accounting (copy of the formula, not an edit)
def n_pay(n_user, mode):
    md = fec.mode(mode)
    return len(F.pilot_mask(F.payload_layout(F.payload_length(n_user), md)["n_data"]))


def tail_s(rate):
    """Filter tails of a data burst: 8 symbols at the base rate (start) + 8 symbols at the payload rate (end)."""
    return TAIL_SYMS / F.BASE_RATE + TAIL_SYMS / F.PAYLOAD_RATES[rate]


def exact_burst_s(n_user, mode, rate):
    """Real air time of a data burst = preamble + header (with pilots) + training + payload (with pilots) + the two filter tails."""
    return airtime.HEADER_S + (F.TRAIN_LEN + n_pay(n_user, mode)) / F.PAYLOAD_RATES[rate] + tail_s(rate)


ACK_EXACT_S = airtime.HEADER_S + 2 * TAIL_SYMS / F.BASE_RATE          # header-only burst: both tails at the base rate


def corrected_exchange_s(n_user, mode, rate, hw=HW, extra_s=0.0):
    """Proposed: exchange = real burst (header included) + TA + real ACK (+ extra of the ACK slot). No 90 ms."""
    return exact_burst_s(n_user, mode, rate) + hw.ta_s + ACK_EXACT_S + extra_s


def kbps(n, t):
    return n * 8 / t / 1e3


# ------------------------------------------------------------------ terms of each function
def terms(n, mode, rate=0):
    """Term table (ms) of every function for one case."""
    pre = F.PREAMBLE_LEN / F.BASE_RATE * MS
    hdr_pilots = (airtime.HEADER_S * MS) - pre
    hdr_links = (F.HEADER_SYMBOLS + 1) / F.BASE_RATE * MS
    train = F.TRAIN_LEN / F.PAYLOAD_RATES[rate] * MS
    pay = n_pay(n, mode) / F.PAYLOAD_RATES[rate] * MS
    name = fec.MODES[mode]["name"]
    z = dict(preamble=0.0, header=0.0, training=0.0, payload=0.0, tail=0.0, ack=0.0, turnarounds=0.0, switching=0.0, probe=0.0, decode_ready=0.0,
             unnamed_overhead=0.0)
    rows = {}
    r = dict(z, preamble=pre, header=hdr_pilots, training=train, payload=pay, tail=airtime.RAMP_S * MS, ack=HW.ack_s * MS, turnarounds=HW.ta_s * MS)
    r["total"] = sum(r.values())
    assert abs(r["total"] / MS - (airtime.burst_s(n, mode, rate) + HW.ta_s + HW.ack_s)) < 1e-9
    rows["run_exchange"] = r
    r = dict(z, preamble=pre, header=hdr_links, training=train, payload=pay, unnamed_overhead=HW.exchange_overhead_s * MS)
    r["total"] = sum(r.values())
    assert abs(r["total"] / MS - (links.burst_airtime_s(n, name, rate) + 0.090)) < 1e-9
    rows["linkrate"] = r
    r = dict(z, preamble=pre, header=hdr_pilots, training=train, payload=pay, tail=airtime.RAMP_S * MS, unnamed_overhead=HW.exchange_overhead_s * MS)
    r["total"] = sum(r.values())
    assert abs(r["total"] / MS - HW.exchange_time_s(airtime.burst_s(n, mode, rate))) < 1e-9
    rows["hwprofile"] = r
    r = dict(z, preamble=pre, header=hdr_pilots, training=train, payload=pay, tail=tail_s(rate) * MS, ack=ACK_EXACT_S * MS, turnarounds=HW.ta_s * MS)
    r["total"] = sum(r.values())
    rows["corrected"] = r
    return rows


# ------------------------------------------------------------------ the loop
class Loop:
    """run_exchange driving the real C++ chain through sim/iqloop's IqEnv: ideal timing, zero decode time, no offsets, AWGN 40 dB."""

    def __init__(self, binary):
        self.chip = ChipParams(zero_offsets=True, rx_filter_delay_s=0.0)
        self.w = medium.make_world(lambda: LayerServer(binary, self.chip.device_rate, 4096, 100.0), self.chip, "AWGN", 40.0, timing.load("zero"), 1, "ideal")
        self.w.a.callsign, self.w.b.callsign = "OE3AAA", "OE3BBB"
        link = types.SimpleNamespace(hw=HW, min_ack_delay_s=0.0, callsign="OE3AAA")
        self.env = medium.IqEnv(self.w, self.w.a, self.w.b, link)
        self.opts = olla.design_options()
        self.t = 0.0

    def close(self):
        for s in (self.w.a, self.w.b):
            s.server.close()

    def exchange(self, mode, n, rate=0):
        opt = next(o for o in self.opts if o.mode == mode and o.rate == rate)
        cws = [bytes(s) for s in airtime.codeword_user_sizes(n)]
        b = aggregator.Burst(1, "OE3BBB", [], opt, cws, n, airtime.burst_s(n, mode, rate), False, True, 0.0, src="OE3AAA")
        o = run_exchange(b, self.t, self.env, hw=HW)
        self.env.flush()
        r = self.w.log[-1]
        assert o.result.status == "acked" and r["ack"], (mode, n, o.result.status)
        self.t = o.t_end
        e = o.t_end - r["t"]
        d_real, ack_len = r["d_real"], r["ack_len_s"]
        gap1 = r["t_ack_air"] - r["t_air"] - d_real                 # data end -> ACK start (includes the I2S period rounding of both starts)
        return dict(exchange_s=e, burst_model_s=r["d"], burst_real_s=d_real, ack_real_s=ack_len, gap_data_to_ack_s=gap1,
                    gap_ack_to_next_s=e - d_real - gap1 - ack_len, i2s_period_s=self.chip.period_frames / self.chip.device_rate,
                    physical_s=d_real + HW.ta_s + ack_len)

    def real_burst_s(self, mode, n, rate):
        h = dict(type=F.TYPE_DATA, source="OE3AAA", dest=1, seq=1, sinr=0, src_ssid=0, mode=mode, rate=rate)
        return self.w.a.server.tx_burst(h, bytes(n))[2] / F.FS


def burst_length_check(loop):
    """exact_burst_s against the C++ burst over every mode, rate and three sizes; airtime.burst_s against it too."""
    rows, worst_exact, worst_model, by_rate = [], 0.0, 0.0, {}
    for rate in range(3):
        for mode in range(len(fec.MODES)):
            for n in (1, 250, 1000):
                real = loop.real_burst_s(mode, n, rate)
                ex, mo = exact_burst_s(n, mode, rate), airtime.burst_s(n, mode, rate)
                worst_exact = max(worst_exact, abs(ex - real))
                worst_model = max(worst_model, mo - real)
                by_rate.setdefault(rate, []).append(mo - real)
    return dict(worst_abs_diff_exact_s=worst_exact, worst_model_minus_real_s=worst_model,
                model_minus_real_by_rate_s={r: (min(v), max(v)) for r, v in by_rate.items()}, points=3 * len(fec.MODES) * 3)


# ------------------------------------------------------------------ effects on tables
def effect_competition():
    """docs/competition-vara-fm.md / tnc-design.md section 3: burst (links) + 90 ms against the corrected exchange; 28.3 ksym/s, clean channel."""
    sizes = (256, 512, 1024, 2048, 4096, 7936)
    out = []
    for name, mode in (("64-QAM 5/6", 10), ("16-QAM 3/4", 6), ("QPSK 1/2", 0)):
        for n in sizes:
            now = kbps(n, links.burst_airtime_s(n, name, 0) + 0.090)
            col = kbps(n, corrected_exchange_s(n, mode, 0))
            out.append(dict(mode=name, bytes=n, now=now, protocol_0052=kbps(n, links.burst_airtime_s(n, name, 0) + HW.ta_s + HW.ack_s), corrected=col))
    return out


def effect_hat_group3():
    """analysis/results/hat_bringup_0084 group 3 table (analysis/items123_goodput: 254-byte messages, AWGN, 90 ms)."""
    from analysis import items123_goodput as I
    from analysis import threshold_check as T
    snrs = (0, 5, 10, 15, 20, 25, 30, 35, 40)

    def good(snr34):
        g_now, m, per = I.goodput(snr34, 0.0, 0.1)
        o = next(o for o in olla.design_options(lower_db=0.0) if f"{fec.MODES[o.mode]['name']} @{I.RATE_LAB[o.symbol_rate]}" == m)
        rate = olla.RATES.index(o.symbol_rate)
        return g_now, 8 * I.NB * (1 - per) / corrected_exchange_s(I.NB, o.mode, rate) / 1e3, m
    rows = []
    for s in snrs:
        a, ac, _ = good(s)
        b, bc, _ = good(s - 19.4)
        rows.append(dict(snr=s, inside_now=a, inside_corrected=ac, at437_now=b, at437_corrected=bc, cost_now=b - a, cost_corrected=bc - ac))
    return rows


def effect_native_goodput_0048():
    """analysis/native_goodput_0048: the column table_formula (links + 90 ms) against the corrected exchange of the same message."""
    p = Path(__file__).parent / "results" / "native_goodput_0048" / "results.json"
    d = json.load(open(p))
    ids = {m["name"]: i for i, m in enumerate(fec.MODES)}
    out = []
    for r in d["rows"]:
        mode = ids[r["mode"]]
        out.append(dict(mode=r["mode"], size=r["size"], table_formula=r["table_formula"], emu_model=r["emu_model"],
                        corrected=kbps(r["size"], corrected_exchange_s(r["n_user"], mode, 0)), lossless_run=r["lossless"]["kbps"]))
    return out


def effect_ack_delay_0047():
    """analysis/ack_delay_cost_0047: 2048 B, rate 28.3k, minimum ACK delay 0 and 59.5 ms (HackRF)."""
    out = []
    for name, mode in (("64-QAM 5/6", 10), ("16-QAM 3/4", 6), ("QPSK 1/2", 0)):
        n = 2048
        row = dict(mode=name, bytes=n)
        for d in (0.0, 0.0595):
            row[f"now_{d * 1e3:g}ms"] = kbps(n, HW.exchange_time_s(airtime.burst_s(n, mode, 0), d))
            row[f"corrected_{d * 1e3:g}ms"] = kbps(n, corrected_exchange_s(n, mode, 0, extra_s=HW.ack_delay_extra_s(d)))
        out.append(row)
    return out


def effect_presets():
    """hwprofile.exchange_time_s on the presets used by the loop / loopback tables (64-QAM 5/6, 2048 B, ready_s 0)."""
    out = []
    for name in ("protocol", "h3_batch_neon", "pi4_batch_neon", "sdr-dev", "sdr-dev-stamped", "sdr-dev-burststart"):
        p = hwprofile.load(name)
        for label, mode, n in (("64-QAM 5/6, 2048 B", 10, 2048), ("QPSK 1/2, 1000 B", 0, 1000)):
            now = kbps(n, p.exchange_time_s(airtime.burst_s(n, mode, 0)))
            cor = kbps(n, corrected_exchange_s(n, mode, 0, hw=p))
            out.append(dict(profile=name, case=label, overhead_minus_ta_minus_ack_ms=(p.exchange_overhead_s - p.ta_s - p.ack_s) * MS, now=now, corrected=cor))
    return out


def effect_linkrate():
    """apps/filexfer/linkrate.frame_airtime_s users: rate_hint (first estimate x 0.85), measure.py ceiling, simchannel (the sim medium's frame time).
    Single-frame exchange: the corrected time replaces 'burst + 90 ms'. Block sizes: the default 256 and the maximum 7875 (frame = block + 27)."""
    from apps.filexfer import linkrate
    out = []
    for name, mode in (("QPSK 1/2", 0), ("16-QAM 3/4", 6), ("64-QAM 5/6", 10)):
        for blk in (256, 1000, 7875):
            frame = blk + 27
            t_now = linkrate.frame_airtime_s(frame, mode, 0)
            t_cor = corrected_exchange_s(frame + 2, mode, 0)
            out.append(dict(mode=name, block=blk, frame_s_now=t_now, frame_s_corrected=t_cor, now=kbps(blk, t_now), corrected=kbps(blk, t_cor),
                            rate_hint_now=0.85 * kbps(blk, t_now), rate_hint_corrected=0.85 * kbps(blk, t_cor)))
    return out


def effect_tnc_design_rule_a():
    """docs/tnc-design.md rule-A table (conservative column, burst + 90 ms; 64-QAM 5/6, 7936 B, h3_streaming 103.31): corrected = minus the header."""
    n = 7936
    now = kbps(n, airtime.burst_s(n, 10, 0) + 0.090)
    return dict(n=n, now=now, corrected=kbps(n, corrected_exchange_s(n, 10, 0)))


def fmt(x, k=1):
    return f"{x:.{k}f}"


# ------------------------------------------------------------------ report
def md(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows])


def report(res):
    c, e, K = res["cases"], res["effects"], res["constants_ms"]
    f1 = lambda x: f"{x:.1f}"      # noqa: E731
    f2 = lambda x: f"{x:.2f}"      # noqa: E731
    cols = ("preamble", "header", "training", "payload", "tail", "ack", "turnarounds", "unnamed_overhead")
    t_rows = []
    for x in c:
        for fn in ("run_exchange", "linkrate", "hwprofile", "corrected"):
            t = x["terms_ms"][fn]
            t_rows.append([x["label"] if fn == "run_exchange" else "", fn] + [f2(t[k]) if t[k] else "-" for k in cols] + [f"**{f2(t['total'])}**"])
    t_rows_loop = [[x["label"], f2(x["exchange_s"]["run_exchange"] * MS), f2(x["loop"]["exchange_s"] * MS), f2(x["loop"]["burst_real_s"] * MS),
                    f2(x["loop"]["gap_data_to_ack_s"] * MS), f2(x["loop"]["ack_real_s"] * MS), f2(x["loop"]["gap_ack_to_next_s"] * MS),
                    f2(x["loop"]["physical_s"] * MS), f2(x["exchange_s"]["corrected"] * MS)] for x in c]
    g_rows = [[x["label"]] + [f2(x["goodput_kbps"][k]) for k in ("loop", "run_exchange", "linkrate", "hwprofile", "corrected")] for x in c]
    chk = res["burst_length_check"]
    comp = [[r["mode"], r["bytes"], f1(r["now"]), f1(r["protocol_0052"]), f1(r["corrected"]), f"{r['corrected'] - r['now']:+.1f}"] for r in e["competition"]]
    hat = [[r["snr"], f2(r["inside_now"]), f2(r["inside_corrected"]), f2(r["at437_now"]), f2(r["at437_corrected"]), f2(r["cost_now"]), f2(r["cost_corrected"])] for r in e["hat_group3"]]
    nat = [[r["mode"], r["size"], f1(r["table_formula"]), f1(r["emu_model"]), f1(r["corrected"]), f"{r['corrected'] - r['table_formula']:+.1f}"] for r in e["native_goodput_0048"]]
    ack = [[r["mode"], r["bytes"], f1(r["now_0ms"]), f1(r["corrected_0ms"]), f1(r["now_59.5ms"]), f1(r["corrected_59.5ms"])] for r in e["ack_delay_0047"]]
    pre = [[r["profile"], r["case"], f2(r["overhead_minus_ta_minus_ack_ms"]), f1(r["now"]), f1(r["corrected"]), f"{r['corrected'] - r['now']:+.1f}"] for r in e["presets"]]
    lr = [[r["mode"], r["block"], f"{r['frame_s_now'] * MS:.0f}", f"{r['frame_s_corrected'] * MS:.0f}", f1(r["now"]), f1(r["corrected"]), f1(r["rate_hint_now"]), f1(r["rate_hint_corrected"])]
          for r in e["linkrate"]]
    ra = e["tnc_design_rule_a"]
    pil = (airtime.HEADER_S - (F.PREAMBLE_LEN + F.HEADER_SYMBOLS + 1) / F.BASE_RATE) * MS
    d_lr = c[2]["exchange_s"]["linkrate"] - c[2]["exchange_s"]["run_exchange"]
    d_hw = c[2]["exchange_s"]["hwprofile"] - c[2]["exchange_s"]["run_exchange"]
    by = chk["model_minus_real_by_rate_s"]
    return f"""<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) 2026 Tobias Ecker and Matthias Preymann -->
Written for: the project owner and the planning chat

# Exchange-time accounting: three functions, one exchange (task 0087 item B, analysis only)

Made by `analysis/exchange_accounting_0087.py` (numbers in `results.json`; test `tests/test_exchange_accounting_0087.py`). Nothing was transmitted and no function, profile or published table was changed.

## Answer

1. **Yes, the header is counted twice in `hwprofile.exchange_time_s` / `exchange_overhead_s` and in `linkrate.frame_airtime_s` (and in everything that adds `exchange_overhead_s` or 90 ms to a burst time): by {f2(K['header'])} ms per exchange.** The 90 ms is `overhead_proto_s` of `analysis/link_test.py`: the protocol time of a whole exchange (data burst + turn-around + ACK burst + turn-around + gap) minus the PAYLOAD symbol time only. It contains the data burst's own preamble and header (9.0 + 27.7 ms), its training, the ACK (36.7 ms) and 3 x 5 ms. Every burst time that is added to it (`airtime.burst_s`, `links.burst_airtime_s`) already holds that preamble and header. The constants say so: `TA_S = 90 ms - HEADER_S - ACK_S`, so 90 ms = header {f2(K['header'])} + ACK {f2(K['ack_model'])} + TA {f2(K['ta'])}; in every preset `exchange_overhead_s - ta_s - ack_s` is exactly {f2(K['header'])} ms (table 4.5). **This was found in task 0051; the owner decided on 2026-11-03 (task 0052) on two columns, conservative = burst + 90 ms as the headline and protocol = burst + 53.25 ms.** The loop now supplies the measurement for the second column.
2. **`run_exchange` / `radiolink` (burst + TA + ACK) is the right accounting.** The loop with the real C++ bursts and ACKs agrees with it: its link clock is `run_exchange`'s, and the physical time (real burst + TA + real ACK) is 0.9 ms shorter (0.2-1.0 % of the exchange). At 64-QAM 5/6, 1000 B `linkrate` is {f1(d_lr * MS)} ms too long (the header's {f2(K['header'])} ms less the {f2(K['ramp_model'])} ms ramp and the {f2(pil)} ms header pilots that `links.burst_airtime_s` leaves out) and `hwprofile` {f1(d_hw * MS)} ms (the header exactly).
3. **The 180.2 / 187.5 / 217.0 ms of the review package (5.4 item 3) are not one case.** 187.5 ms is `linkrate` for a 1000 B burst (`links.burst_airtime_s` 97.5 ms + 90 ms); 180.2 ms and 217.0 ms are `run_exchange` and `hwprofile` for a burst of 126.95 ms (about 1.42 kB at 64-QAM 5/6, the burst the loop run sent). At equal bursts: `hwprofile` - `run_exchange` = {f2(K['header'])} ms (217.0 - 180.2 = 36.8 is exactly that), `linkrate` - `run_exchange` = {f1(d_lr * MS)} ms (table 2).
4. **`airtime.burst_s` is {by[0][0] * MS:.3f} ms (payload rate 28.3 k), {by[1][0] * MS:.3f} ms (14.15 k), {by[2][0] * MS:.3f} ms (7.075 k) longer than the real C++ burst, constant, independent of mode and size ({chk['points']} points).** Cause: `RAMP_S = 2.3 ms` is the tail of a header-only (ACK) burst, 2 x 8 symbols at the base rate 7.075 ksym/s = 2.2615 ms, rounded up to 2.3. In a data burst the second tail (8 symbols, half the RRC span of 16) is at the PAYLOAD rate: 8 / 28300 = 0.283 ms instead of 1.131 ms at rate 0. Real tails = 8 / 7075 + 8 / payload rate. With that, `exact_burst_s` equals the C++ burst to {chk['worst_abs_diff_exact_s']:.0e} s on all points (not block rounding, not the I2S period). The ACK: model 39.049 ms, real 39.011 ms (the same 2.3 against 2.2615 ms).
5. **Effect in kbit/s** (section 4): replacing "burst + 90 ms" by "real burst + TA + ACK" raises the published conservative figures. 64-QAM 5/6, 28.3 ksym/s: 256 B 14.4 -> 18.9, 2048 B 65.2 -> 75.3, 7936 B 104.1 -> 110.2 kbit/s; 16-QAM 3/4 2048 B 49.0 -> 54.4; QPSK 1/2 2048 B 21.8 -> 22.8; the HAT group 3 sensitivity table (254 B messages) 14.33 -> 18.76 kbit/s at its plateau, the cost of the X1 filter at 437.700 MHz at 20 dB SNR -8.6 -> -12.3 kbit/s. **No goodput is reduced by the correction (it removes a double count and the ramp error); the published figures are low by 0.3 to 11.1 kbit/s at 1 kB and above and by up to 31 % for single 256 B frames.** The owner decides; section 5 proposes the formulas and lists the tables.

## 1. Where the 90 ms comes from and what it was meant to cover

- `docs/decisions/0016-rate-controller-and-burst-size.md` (line 14): the fixed overhead "preamble, header, ACK, turnarounds" is "about 45 ms" in the first text (an assumption); task 0011 measured it on the cabled loopback: 90-92 ms (ADR update 2026-10-18; 90-91 ms after task 0013). `docs/tnc-design.md` section 16 keeps 90 ms as `exchange_overhead_s` (its 0.045 in the text of that section is a different quantity, the burst-build start delay, replaced by the TX build model of task 0075).
- `analysis/link_test.py:149-154`: `dt = t_data + turn + t_ack + turn + gap`, `overhead_proto_s = dt - t_payload_s`. `docs/test-plan.md:440` breaks it down: preamble 9.0 + header 27.7 + training + ACK 36.7 + 3 x 5 ms = 88.5 ms + training 1.3-5.1 ms. It is protocol time from symbol counts, not wall clock.
- So it was meant to cover **everything of one exchange except the payload symbols**: the right quantity to add to the PAYLOAD time, the wrong one to add to a burst time (which holds preamble, header and training). `git log -S`: `EXCHANGE_OVERHEAD_S = 0.090` first appears in the task 0037 / 0040 commits (2026-10-30; `tnc/links.py`, `tnc/airtime.py`); `HwProfile.exchange_overhead_s` took it over in task 0053 (2026-11-04); `links.EXCHANGE_OVERHEAD_S` aliases it. The convention text is in `docs/tnc-design.md` section 3 (owner 2026-11-03); `analysis/exchange_convention_0051.py` and `two_column_0052.py` made the two columns.
- "Switching" in the comments of `hwprofile.py` / `links.py` is not a separate term: chip and TX turn-arounds are inside `ta_s` (the `sdr-dev*` presets add 2 x `tx_latency_s` to `ta_s` and to the overhead alike). The "header" in that comment is the data header, which is what makes the double count when a burst with its header is added.

## 2. Terms of each function (ms, 28.3 ksym/s)

Columns: preamble, header (with pilots; `links` leaves the pilots out: 34.9 against 36.7 ms), training, payload (with pilots), tail / ramp, ACK burst, turn-arounds (both), "unnamed" = the 90 ms as one lump. In no function (all zero in this protocol-profile run): the probe (header-only probes use `ack_s` as their burst), the receiver's decode-ready term `r` (`HwProfile.decode_ready_s`; `run_exchange` and `exchange_time_s(ready_s=)` both add `max(0, r - TA/2)`, so they agree on that term), a minimum ACK delay (same), the TX build / start delay (`start_s`, only in `exchange_time_s`), switching as a separate term. `corrected` = the proposal: real burst + TA + real ACK.

{md(['case', 'function', 'preamble', 'header', 'training', 'payload', 'tail', 'ACK', 'TA', 'unnamed 90', 'total'], t_rows)}

Goodput (user bits / exchange time, clean channel, kbit/s):

{md(['case', 'loop', 'run_exchange', 'linkrate', 'hwprofile', 'corrected'], g_rows)}

## 3. The loop's timeline (ground truth)

`sim/iqloop` with the real C++ chain (`modem_server`), ideal timing, zero decode time, no offsets, AWGN 40 dB, one data burst and its real ACK per case, `run_exchange` driving `IqEnv`. Times in ms. "loop" = the loop's link clock; the physical timeline is the real burst, the gap to the ACK start (TA/2 plus the burst-model overrun, rounded to the I2S period of {c[0]['loop']['i2s_period_s'] * MS:.3f} ms at both starts), the real ACK, the gap to the next start. TA is an INPUT of the loop (profile `protocol`, 14.2 ms, chip turn-around 0): the loop measures lengths, not a turn-around. `physical` = real burst + TA + real ACK.

{md(['case', 'run_exchange', 'loop (link clock)', 'real burst', 'gap data -> ACK', 'real ACK', 'gap ACK -> next', 'physical', 'corrected'], t_rows_loop)}

The loop equals `run_exchange` exactly (its link clock is `run_exchange`'s). The real bursts are shorter by the ramp constant, so the real exchange is 0.9 ms shorter; the corrected formula equals the physical time to within 1e-6 s (the test checks it).

## 4. Effect in kbit/s per table

Clean channel, 28.3 ksym/s unless said. "now" = the published formula, "corrected" = real burst + TA + ACK. The "protocol column" of task 0052 is burst + 53.25 ms (the same without the ramp / pilot exactness).

**4.1 `docs/competition-vara-fm.md`, `docs/tnc-design.md` sections 3 and 13, field-day 2026-11-01 figures** (these documents already show a protocol column next to the headline "now"; `exchange_convention_0051.py`, `two_column_0052.py`):

{md(['mode', 'user bytes', 'now (burst + 90)', 'protocol column (burst + 53.25)', 'corrected', 'corrected - now'], comp)}

The rule-A table of `docs/tnc-design.md` (64-QAM 5/6, 7936 B, `h3_streaming` 103.31, batch rows) is the conservative column too (`ack_ready_check_0071.py`: `OVH_EXTRA` = 90 ms instead of TA + ACK per round): every row gains 36.75 ms less per exchange, the streaming column 103.3 -> about {f1(ra['corrected'])} kbit/s (burst + 90: {f1(ra['now'])}).

**4.2 HAT group 3 sensitivity table** (`analysis/results/hat_bringup_0084/report.md`, via `analysis/items123_goodput.py`: 254 B messages, AWGN, real-threshold PER, default profile; SNR in 34 kHz at 430 MHz):

{md(['SNR dB', 'inside, now', 'inside, corrected', '437.7 MHz, now', '437.7 MHz, corrected', 'cost now', 'cost corrected'], hat)}

The cost in kbit/s grows because the whole scale grows by 31 %; the loss in dB (19.4) does not change. The other outputs of `items123_goodput.py` (task 0046, lower_db candidates, mean goodput over SNR -2..26) scale by the same exchange-time ratio for the same bursts; the ranking of the candidates does not change.

**4.3 `analysis/native_goodput_0048.py` / `results/native_goodput_0048/report.md`** (`table_formula` = burst + 90; `emu_model` = `airtime.burst_s` + TA + ACK, already protocol; the emulator runs (`lossless_run`) come from `run_exchange` and are unchanged):

{md(['mode', 'bytes', 'table_formula (now)', 'emu_model', 'corrected', 'corrected - now'], nat)}

**4.4 `analysis/ack_delay_cost_0047.py` (`exchange_time_s`, 2048 B, minimum ACK delay 0 / 59.5 ms HackRF):**

{md(['mode', 'bytes', 'now 0 ms', 'corrected 0 ms', 'now 59.5 ms', 'corrected 59.5 ms'], ack)}

The cost of the HackRF delay at 64-QAM 5/6: now -10.9 kbit/s, corrected -14.6 (the ACK extra falls on a shorter exchange).

**4.5 Presets through `hwprofile.exchange_time_s`** (task 0075 loopback goodput `analysis/loopback_0075.py` with `sdr-dev` and `h3_batch_neon`; `ack_ready_check_0071` / `ack_ready_sim_0069` conservative columns; `blanker_order_0063` e2e column = burst samples / 226.4 kS/s + 90 ms). `overhead - TA - ACK` is {f2(K['header'])} ms in EVERY preset, so the correction is the same 36.75 ms per exchange (+ 0.9 ms ramp) everywhere:

{md(['profile', 'case', 'overhead - TA - ACK ms', 'now', 'corrected', 'corrected - now'], pre)}

`loopback_0075` gives the same goodput for the Python and the C++ modem in every cell ("no decision reduces goodput"); the correction scales both equally, no verdict changes. `blanker_order_0063` adds 90 ms to the real burst samples (tails and header included): its e2e figures are low by 36.75 ms per exchange (about 11 kbit/s at 64-QAM 5/6 and 2 kB, 5 kbit/s at 16-QAM 3/4); its paired comparisons between blanker variants use the same bursts and are unaffected.

**4.6 `apps/filexfer/linkrate.frame_airtime_s` users** (`engine.rate_hint` x 0.85 = the file engine's first rate estimate; `measure.py` "single-frame ceiling"; `simchannel.py` = the per-frame time of the application-test medium, which has NO radio ACK, so the 90 ms stands for the whole exchange and the same correction applies). Single-frame transfer, block 256 / 1000 / 7875 B (frame = block + 27, burst of frame + 2 user bytes):

{md(['mode', 'block B', 'frame ms now', 'frame ms corrected', 'ceiling now', 'ceiling corrected', 'rate hint now', 'rate hint corrected'], lr)}

`links.EmulatedLink.send` delays a frame by burst + 90 ms: a latency (36.75 ms too late), not a goodput figure. `sim/tnc_aggregate.py` has its own `EXCHANGE_OVERHEAD_S`; not recomputed.

## 5. Proposal (the owner decides; nothing is applied)

1. **One definition**: `exchange = exact burst (preamble + header with pilots + training + payload with pilots + tails 8 / 7075 + 8 / payload rate) + ta_s + ack_s (+ extra of the ACK slot + start delay)`; `ack_s = HEADER_S + 16 / 7075 = {f2(K['ack_exact'])} ms` (now 39.05), `ta_s` stays 14.20 ms (a protocol parameter; the chip turn-around is added to it as now).
2. **Code, in a later task**: (a) `airtime.RAMP_S` becomes a function of the payload rate (8 / 7075 + 8 / payload rate; ACK 16 / 7075), so `airtime.burst_s` equals the C++ burst and the loop's `finding_airtime_model_differs` stays 0; (b) `hwprofile.exchange_overhead_s` is derived (`ta_s + ack_s`, 53.2 ms) instead of a stored 90 ms and `exchange_time_s` = burst + `ta_s` + `ack_s` + extra + start; (c) the aliases `links.` / `linkrate.` / `airtime.EXCHANGE_OVERHEAD_S` follow (`tests/test_hwprofile_0053.py` checks them); (d) `links.burst_airtime_s` delegates to `airtime.burst_s` or is dropped (it lacks the header pilots 1.84 ms and the tails); (e) the wording of ADR 0016 and of the `hwprofile.py` comment: "90 ms = protocol time without the payload symbols, never added to a burst".
3. **Tables the correction touches** (4.1-4.6): `docs/competition-vara-fm.md`, `docs/tnc-design.md` (sections 3, 13, the rule-A table, the preset section), the field-day 2026-11-01 report, `results/native_goodput_0048`, `ack_delay_cost_0047`, `items123_goodput` and with it the HAT group 3 sensitivity table, `loopback_0075` and `ack_ready_*` conservative columns, `blanker_order_0063` e2e column, the file engine's `rate_hint` and `simchannel`, `docs/hardware/radio-interface-requirements.md` ("90 ms per exchange"). Unchanged because built from `run_exchange` / `radiolink`: the model column of `loop_0086`, `emu_model`, the file-transfer runs on `nativesim`.
4. **Goodput rule:** the correction lowers no goodput; it raises the published conservative figures (section 4). The conservative column was a deliberate margin of the owner (2026-11-03); if it stays a headline it should be called "burst + 90 ms (header counted twice)", and the loop-confirmed protocol figure be the headline.

## Assumptions and interpretations

- "Loop's real exchange" = `run_exchange` driving `IqEnv` with the real C++ data and ACK bursts (ideal timing, no offsets). TA (14.2 ms) is the profile's input; the loop cannot measure it (HAT groups 4-5 measure the chip turn-around). The physical column uses the real lengths with the profile's TA.
- Five cases at 28.3 ksym/s (rate index 0), one burst with one ACK, no retry; "1000 B" = 1000 user bytes of the burst (`n_user`), the aggregate 2048, "1 B" one user byte.
- "Corrected" columns are computed by formulas inside this script (`exact_burst_s`, `corrected_exchange_s`); a corrected HAT figure keeps the PER and mode choice of the original calculation. The "now" columns reproduce the published numbers to 0.1 kbit/s.

Reused: `tnc/radio_ack.run_exchange`, `sim/iqloop` (`IqEnv`, `make_world`, `ModemServer`), `tnc/airtime.py`, `tnc/links.py`, `tnc/hwprofile.py`, `apps/filexfer/linkrate.py`, `analysis/exchange_convention_0051.py` and `two_column_0052.py` (the earlier double-count finding and the owner's two columns), `analysis/items123_goodput.py`, `results/native_goodput_0048`, `analysis/ack_delay_cost_0047.py`, the harness pattern of `tests/test_iqloop_0086.py`. New: the per-function term table, the exact tail formula and its cause, the loop timeline per case, the effect lists.
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path(__file__).parent / "results" / "exchange_accounting_0087")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    binary = os.environ.get("MODEM_SERVER") or "cpp/build/native-release-vext/bin/modem_server"
    loop = Loop(binary)
    try:
        cases = []
        for label, mode, n in CASES:
            t = terms(n, mode, 0)
            lp = loop.exchange(mode, n, 0)
            fns = {"run_exchange": airtime.burst_s(n, mode, 0) + HW.ta_s + HW.ack_s,
                   "linkrate": links.burst_airtime_s(n, fec.MODES[mode]["name"], 0) + 0.090,
                   "hwprofile": HW.exchange_time_s(airtime.burst_s(n, mode, 0)),
                   "corrected": corrected_exchange_s(n, mode, 0)}
            cases.append(dict(label=label, mode=mode, n_user=n, terms_ms=t, exchange_s=fns, loop=lp,
                              goodput_kbps={k: kbps(n, v) for k, v in fns.items()} | {"loop": kbps(n, lp["exchange_s"])}))
        check = burst_length_check(loop)
    finally:
        loop.close()
    res = dict(cases=cases, burst_length_check=check, constants_ms=dict(header=airtime.HEADER_S * MS, ack_model=airtime.ACK_S * MS, ack_exact=ACK_EXACT_S * MS,
                                                                        ta=HW.ta_s * MS, ramp_model=airtime.RAMP_S * MS, tail_rate0=tail_s(0) * MS,
                                                                        tail_rate1=tail_s(1) * MS, tail_rate2=tail_s(2) * MS, overhead=HW.exchange_overhead_s * MS),
               effects=dict(competition=effect_competition(), hat_group3=effect_hat_group3(), native_goodput_0048=effect_native_goodput_0048(),
                            ack_delay_0047=effect_ack_delay_0047(), presets=effect_presets(), linkrate=effect_linkrate(), tnc_design_rule_a=effect_tnc_design_rule_a()))
    (a.out / "results.json").write_text(json.dumps(res, indent=1, default=float))
    (a.out / "report.md").write_text(report(res))
    print(json.dumps({c["label"]: {k: round(v * MS, 2) for k, v in c["exchange_s"].items()} | {"loop": round(c["loop"]["exchange_s"] * MS, 2)} for c in cases}, indent=1))
    print(check)


if __name__ == "__main__":
    main()

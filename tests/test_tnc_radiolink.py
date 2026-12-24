# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""tnc/per_tables.py and tnc/radiolink.py (task 0040 item 3): measured PER curves, correlated losses, the emulated link end to end."""
import json
import math
import random
import time

import numpy as np
import pytest

from modem import fec, olla
from tnc import airtime, ax25, pack, per_tables, radiolink
from tnc.radiolink import Channel, ChannelEnv

ME, PEER = "OE3AAA", "OE3BBB"           # radio_pair's calls (task 0093 A: the next hop is the full call, so the AX.25 addresses name the stations; "-1" before)
HOP_A, HOP_B = ME, PEER


# ------------------------------------------------------------------ PER tables
def test_fit_reproduces_the_measured_points():
    d = json.load(open(per_tables.TABLE))
    worst = 0.0
    for t in d["thresholds"]:
        off = per_tables._esn0_shift_db(t["mode"], t["rate"])   # table axis: SNR in 34 kHz (real_threshold definition)
        for s, p in zip(t["snr_db"], t["per"]):
            q = per_tables.payload_per(t["mode"], t["rate"], s + off)
            worst = max(worst, abs(q - p))
    assert worst < 0.12                                               # 100 bursts per point: binomial noise up to 0.05, logistic shape error


def test_table_axis_is_snr34_not_esn0():
    # the measured table is in SNR (34 kHz): at 7.08 ksym/s the payload Es/N0 is 6.8 dB higher, so the 10 % point moves up by that much
    t = {(x["mode"], x["rate"]): x for x in json.load(open(per_tables.TABLE))["thresholds"]}[("QPSK 1/2", "7.08k")]
    assert per_tables.payload_per("QPSK 1/2", "7.08k", t["real_db"] + per_tables._esn0_shift_db("QPSK 1/2", "7.08k")) == pytest.approx(0.1, abs=0.07)   # steep cell (0.39 -> 0.06 in 0.5 dB): logistic fit   # logistic fit vs log-linear interpolation


def test_curves_are_monotone_and_ordered_by_mode():
    for m in range(11):
        for r in range(3):
            v = [per_tables.payload_per(m, r, e) for e in np.arange(-10, 30, 0.5)]
            assert all(a >= b - 1e-12 for a, b in zip(v, v[1:])) and v[0] > 0.95 and v[-1] < 1e-3
    # the 10 % point of the fit is near the measured real threshold, which is below the design threshold of ADR 0014 (real receiver)
    d = {(t["mode"], t["rate"]): t for t in json.load(open(per_tables.TABLE))["thresholds"]}
    t = d[("16-QAM 3/4", "28.3k")]
    assert per_tables.payload_per("16-QAM 3/4", "28.3k", t["real_db"] + per_tables._esn0_shift_db("16-QAM 3/4", "28.3k")) == pytest.approx(0.1, abs=0.04)
    assert t["real_db"] < olla.DESIGN_DB["16-QAM 3/4"]
    # mode index and rate index address the same cell as the names
    assert per_tables.payload_per(6, 0, 12.0) == per_tables.payload_per("16-QAM 3/4", "28.3k", 12.0)
    assert fec.MODES[6]["name"] == "16-QAM 3/4"


def test_exact_table_option_interpolates_the_measured_points():
    t = json.load(open(per_tables.TABLE))["thresholds"][0]
    s, p = np.asarray(t["snr_db"]) + per_tables._esn0_shift_db(t["mode"], t["rate"]), np.minimum.accumulate(t["per"])
    assert per_tables.payload_per(0, 0, s[3], exact=True) == pytest.approx(p[3])
    assert per_tables.payload_per(0, 0, (s[3] + s[4]) / 2, exact=True) == pytest.approx((p[3] + p[4]) / 2)


def test_header_per_follows_the_documented_decode_rates():
    for e, rate in ((0, 0.05), (0.5, 0.16), (1, 0.35), (2, 0.74), (3, 0.94), (4, 0.994), (5, 0.998)):
        assert per_tables.header_per(e) == pytest.approx(1 - rate, rel=0.01)
    assert per_tables.header_per(-3) == 1.0 and per_tables.header_per(8) < per_tables.header_per(5) < 0.01
    assert per_tables.esn0_header(0.0) == pytest.approx(6.8, abs=0.05)         # the header is at 7.075 ksym/s
    assert per_tables.esn0_payload(10.0, 28300.0) == pytest.approx(10 + 0.8, abs=0.05)


# ------------------------------------------------------------------ channel and loss draws
def test_constant_channel_and_lossless_env():
    ch = Channel(20.0)
    assert ch.snr34([0.0, 5.0]).tolist() == [20.0, 20.0]
    env = ChannelEnv(ch, random.Random(1), lossless=True)
    opt = olla.design_options()[0]
    assert env.hdr_ok(opt, 0, 0.1) and env.cw_ok(opt, 3, 0, 0.1) == [True] * 3


def test_loss_rate_follows_the_table_at_constant_snr():
    opt = [o for o in olla.design_options() if (o.mode, o.rate) == (6, 0)][0]
    c, k = per_tables.fit_params(6, 0)
    snr34 = c + 0.5 - 10 * math.log10(olla.REF_BW / opt.symbol_rate)          # Es/N0 = centre + 0.5 dB
    want = per_tables.payload_per(6, 0, c + 0.5)
    env = ChannelEnv(Channel(snr34), random.Random(7))
    lost = sum(not ok for _ in range(4000) for ok in env.cw_ok(opt, 1, 0.0, 0.3))
    assert lost / 4000 == pytest.approx(want, abs=0.03)


def test_correlated_losses_with_fading():
    """With Rayleigh fading the loss of a codeword predicts the loss of the next burst; with constant SNR of the same mean it does not."""
    from sounder.channel_emu import Emulator
    opt = [o for o in olla.design_options() if (o.mode, o.rate) == (6, 0)][0]
    c, _ = per_tables.fit_params(6, 0)
    snr34 = c + 6.0 - 10 * math.log10(olla.REF_BW / opt.symbol_rate)         # 6 dB above the 50 % point: losses only in fades
    gap, n = 0.01, 6000                                                      # a burst every 20 ms of channel time, fd = 5 Hz (autocorrelation of the fade 0.65 at 20 ms, 0 at 60 ms)

    def series(channel, seed):
        env, out = ChannelEnv(channel, random.Random(seed)), []
        for i in range(n):
            out.append(not env.cw_ok(opt, 1, i * 2 * gap, gap)[0])
        return np.array(out, float)

    fade = series(Channel(snr34, Emulator(226_400.0, 5.0, 3, None)), 1)
    flat = series(Channel(snr34 - 1.0), 1)
    def cond(x):
        a, b = x[:-1], x[1:]
        return (b[a == 1].mean() if a.sum() else 0.0), x.mean()
    cf, mf = cond(fade)
    assert mf > 0.02 and cf > 2 * mf                                          # P(loss | previous loss) far above the mean loss rate
    cc, mc = cond(flat)
    assert cc < 3 * mc + 0.1 or mc < 0.01


def test_codewords_of_one_burst_see_the_fade_at_their_own_time():
    from sounder.channel_emu import Emulator
    ch = Channel(10.0, Emulator(226_400.0, 5.0, 9, None))
    s = ch.snr34(np.linspace(0, 0.5, 6))
    assert s.max() - s.min() > 3.0                                           # the SNR changes within half a second at 5 Hz Doppler


# ------------------------------------------------------------------ the link
class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def frames(n, size=241):
    return [ax25.i_frame(PEER, ME, i % 8, 0, bytes([i + 1]) * size) for i in range(n)]


def test_aggregated_window_arrives_in_order_and_is_reported_acknowledged():
    clk = Clock()
    a, b = radiolink.radio_pair(snr_db=28.0, fd_hz=0, mode=10, rate=0, clock=clk)
    fr = frames(7)
    for f in fr:
        a.send(f, HOP_B)
    clk.t = 0.0099
    assert b.poll() == [] and not a.results                                # 10 ms preparation: nothing started yet
    clk.t = 1.0
    got = b.poll()
    assert [f for f, _ in got] == fr
    assert all(m["mode"] == 10 and m["rate"] == 0 and m["sinr_db"] > 20 for _, m in got)
    assert a.stats["data_bursts"] == 1 and a.stats["ack_bursts"] == 1
    r = a.results[0]
    assert r.status == "acked" and r.retries == 0 and r.delivered == 7 and r.snr34_db == pytest.approx(28.0, abs=4)
    assert b.last_rx()["seq"] == r.seq


def test_frames_are_delivered_after_the_exchange_plus_receive_latency():
    clk = Clock()
    a, b = radiolink.radio_pair(snr_db=40.0, fd_hz=0, mode=10, rate=0, clock=clk, lossless=True)
    fr = frames(7)
    for f in fr:
        a.send(f, HOP_B)
    burst = airtime.burst_s(pack.n_user_for([257] * 7), 10, 0)
    clk.t = 0.01 + burst + 0.049
    assert b.poll() == []
    clk.t = 0.01 + burst + 0.051
    assert len(b.poll()) == 7


def test_unaggregated_link_sends_one_burst_per_frame_without_radio_ack():
    clk = Clock()
    a, b = radiolink.radio_pair(snr_db=40.0, fd_hz=0, mode=10, rate=0, clock=clk, aggregate=False)
    for f in frames(4):
        a.send(f, HOP_B)
    clk.t = 10.0
    assert len(b.poll()) == 4 and a.stats["data_bursts"] == 4 and a.stats["ack_bursts"] == 0


def test_lossy_channel_retries_and_keeps_most_frames():
    clk = Clock()
    opt = [o for o in olla.design_options() if (o.mode, o.rate) == (6, 0)][0]
    c, _ = per_tables.fit_params(6, 0)
    snr = c + 1.5 - 10 * math.log10(olla.REF_BW / opt.symbol_rate)                                                     # codeword PER about 0.05
    a, b = radiolink.radio_pair(snr_db=snr, fd_hz=0, mode=6, rate=0, clock=clk, seed=5)
    n = 0
    for k in range(60):
        for f in frames(7):
            a.send(f, HOP_B)
        clk.t += 3.0
        n += len(b.poll())
    clk.t += 20
    n += len(b.poll())
    assert a.stats["retries"] > 0 and a.stats["cw_lost"] > 0
    assert n >= 0.97 * 420
    assert all(r.status in ("acked", "gave_up") for r in a.results)


def test_all_retries_exhausted_is_reported():
    clk = Clock()
    a, b = radiolink.radio_pair(snr_db=-30.0, fd_hz=0, mode=10, rate=0, clock=clk)
    for f in frames(7):
        a.send(f, HOP_B)
    clk.t = 30.0
    assert b.poll() == []
    r = a.results[0]
    assert r.status == "gave_up" and r.retries == 3 and r.delivered == 0 and r.lost_frames == 7
    assert a.stats["gave_up"] == 1


def test_result_callback_and_set_mode_and_broadcast_group():
    clk, seen = Clock(), []
    a, b = radiolink.radio_pair(snr_db=40.0, fd_hz=0, clock=clk, on_result=seen.append)
    assert a.set_mode(10, 1) and (a.mode, a.rate) == (10, 1)
    a.send(ax25.ui("APRS", ME, b"!pos"), "APRS")
    for f in frames(3):
        a.send(f, HOP_B)
    clk.t = 20.0
    got = b.poll()
    assert len(got) == 4 and len(seen) == 2                                  # broadcast and link traffic are separate bursts
    assert {r.key for r in seen} == {"*broadcast", "OE3BBB"}
    bc = next(r for r in seen if r.key == "*broadcast")
    assert bc.status == "sent"
    assert a.set_mode(None, None) and a.agg.rates.force is None


def test_two_directions_share_the_channel_in_time_order():
    clk = Clock()
    a, b = radiolink.radio_pair(snr_db=40.0, fd_hz=0, mode=10, rate=0, clock=clk, lossless=True)
    for f in frames(7):
        a.send(f, HOP_B)
    clk.t = 0.2
    b.send(ax25.s_frame(ME, PEER, "RR", 7), HOP_A)
    clk.t = 5.0
    assert len(b.poll()) == 7 and len(a.poll()) == 1
    ra, rb = a.results[0], b.results[0]
    assert rb.t_start >= ra.t_end - 1e-9                                      # half duplex: B's exchange starts after A's


def test_two_servers_over_the_radio_link_aggregate_a_window_and_report_sethardware():
    """KISS clients on both servers: a window of 7 frames written back to back is one burst; SETHARDWARE mode and QUERY_RX work on the link."""
    from tnc import kiss, server
    from tests.test_tnc_server import Client, wait_for
    la, lb = radiolink.radio_pair(snr_db=40.0, fd_hz=0, mode=10, rate=0, lossless=True)
    sa, sb = server.TncServer(la, port=0, poll_s=0.002).start(), server.TncServer(lb, port=0, poll_s=0.002).start()
    try:
        ca, cb = Client(sa.port), Client(sb.port)
        time.sleep(0.1)
        fr = frames(7)
        for f in fr:
            ca.send(f)
        got = cb.recv(7, timeout=5)
        assert [g.data for g in got] == fr
        assert la.stats["data_bursts"] == 1 and la.stats["ack_bursts"] == 1
        cb.send(bytes([server.QUERY_RX]), cmd=kiss.CMD_SETHARDWARE)
        (r,) = cb.recv(1)
        assert r.data[:2] == bytes([server.QUERY_RX | 0x80, server.OK]) and r.data[3] == 10                # mode 10 (64-QAM 5/6)
        ca.send(bytes([server.SET_MODE, server.AUTO, server.AUTO]), cmd=kiss.CMD_SETHARDWARE)
        ca.recv(1)
        assert wait_for(lambda: la.agg.rates.force is None)
    finally:
        sa.stop()
        sb.stop()


def test_radio_link_min_ack_delay_lengthens_the_exchange_by_delay_minus_half_ta():
    def span(delay):
        clk = Clock()
        a, b = radiolink.radio_pair(snr_db=40.0, fd_hz=0, mode=10, rate=0, clock=clk, lossless=True, min_ack_delay_s=delay)
        for f in frames(7):
            a.send(f, HOP_B)
        clk.t = 10.0
        b.poll()
        return a.results[0].t_end - a.results[0].t_start
    assert span(0.045) - span(0.0) == pytest.approx(0.045 - airtime.TA_S / 2)

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Probe fallback of the ARDOP session (task 0052 item 5): after PROBE_AFTER failed exchanges of a DATA item the session sends header-only probes about once a second and
repeats only when one is answered; link lost after `link_lost_s` without an answer or 16 exchanges of the item. Virtual clock, two sessions on a radio_pair."""
import argparse
import os

from tests.test_session_0049 import Pair
from tnc import ardop_host
from tnc.session import CONNECT_WAIT_S, LINK_LOST_S, MAX_TRANSMISSIONS, PROBE_AFTER, PROBE_INTERVAL_S


def kill(p, snr=-10.0):
    for l in (p.a, p.b):
        l.env.ch.snr_db = snr


def pair(**kw):
    p = Pair(lossless=False, snr_db=30.0, **kw)
    p.connect()
    return p


def test_defaults_are_documented_values():
    assert (PROBE_AFTER, PROBE_INTERVAL_S, LINK_LOST_S, MAX_TRANSMISSIONS) == (3, 1.0, 20.0, 16)
    p = Pair()
    assert (p.sa.probe_after, p.sa.link_lost_s, p.sa.arq_timeout) == (3, 20.0, 120)


def test_probes_start_after_n_failed_exchanges_and_only_probes_follow():
    p = pair()
    kill(p)
    ex0 = p.a.stats["exchanges"]
    p.sa.write(b"x" * 3000)
    assert p.until(lambda: p.sa.stats["probes"] >= 1, limit=5000)
    assert p.a.stats["exchanges"] - ex0 == 3                      # three full-burst exchanges (each with its radio retries), then the first probe
    assert p.sa.conn.probing and p.sa.state == "ISS"
    ex1, data1 = p.a.stats["exchanges"], p.a.stats["cw_sent"]
    assert p.until(lambda: p.sa.stats["probes"] >= 5, limit=5000)
    assert p.a.stats["cw_sent"] == data1                          # no payload codeword on the air while paused
    assert p.a.stats["exchanges"] - ex1 <= 5 and p.sa.buffer_bytes() == 3000


def test_probe_interval_is_about_a_second():
    p = pair()
    kill(p)
    p.sa.write(b"x" * 3000)
    assert p.until(lambda: p.sa.stats["probes"] >= 2, limit=5000)
    t1 = p.vc.t
    assert p.until(lambda: p.sa.stats["probes"] >= 7, limit=5000)
    assert 0.9 <= (p.vc.t - t1) / 5 <= 1.2


def test_item_repeats_only_when_a_probe_is_answered_and_the_stream_continues():
    p = pair()
    data = os.urandom(30_000)
    kill(p)
    p.sa.write(data)
    assert p.until(lambda: p.sa.stats["probes"] >= 3, limit=8000)
    assert p.sa.stats["resumes"] == 0 and bytes(p.rx["b"]) == b""
    kill(p, 30.0)                                                 # the channel is back
    assert p.until(lambda: len(p.rx["b"]) == len(data), limit=20000)
    assert bytes(p.rx["b"]) == data and p.sa.stats["resumes"] >= 1 and p.sa.stats["lost"] == 0
    assert not p.sa.conn.probing and p.sa.state in ("ISS", "IRS")
    assert not any(e.startswith("PING") for e in p.ev["b"])        # the partner's probes are not PING events for the host


def test_link_lost_after_link_lost_s_without_an_answer():
    p = pair()
    p.sa.link_lost_s = 6.0
    kill(p)
    p.sa.write(b"y" * 3000)
    assert p.until(lambda: p.sa.stats["probes"] >= 1, limit=5000)
    t_probe = p.vc.t
    assert p.until(lambda: "DISCONNECTED" in p.ev["a"], limit=20000)
    assert "STATUS LINK LOST (no acknowledgement)" in p.ev["a"] and p.sa.stats["lost"] == 1 and p.sa.buffer_bytes() == 0
    assert 5.0 <= p.vc.t - t_probe <= 8.0 and 4 <= p.sa.stats["probes"] <= 8


def test_recovery_after_short_outages_of_1_5_and_15_s():
    for dur in (1.0, 5.0, 15.0):
        p = pair()
        data = os.urandom(20_000)
        p.sa.write(data)
        t_out = p.vc.t + 0.05
        for l in (p.a, p.b):
            l.env.ch.snr_fn = lambda t, a=t_out, b=t_out + dur: __import__("numpy").where((t >= a) & (t < b), -10.0, 30.0)
        assert p.until(lambda: len(p.rx["b"]) == len(data), limit=40000), dur
        assert bytes(p.rx["b"]) == data and "DISCONNECTED" not in p.ev["a"], dur


def test_sixteen_exchange_cap_when_probes_are_answered_but_data_never_gets_through():
    p = pair()
    kill(p, 6.0)                                                  # header-only bursts still decode, 64-QAM 5/6 payload never does
    p.sa.write(b"z" * 3000)
    assert p.until(lambda: "DISCONNECTED" in p.ev["a"], limit=60000)
    assert p.sa.stats["lost"] == 1 and p.sa.stats["resumes"] == MAX_TRANSMISSIONS - PROBE_AFTER      # 3 full-burst exchanges + 13 repeats = 16
    assert p.sa.stats["probes_answered"] == p.sa.stats["resumes"]


def test_probe_after_zero_is_the_old_behaviour():
    p = pair()
    p.sa.probe_after = 0
    kill(p)
    t0 = p.vc.t
    p.sa.write(b"y" * 3000)
    assert p.until(lambda: "DISCONNECTED" in p.ev["a"], limit=20000)
    assert p.sa.stats["probes"] == 0 and p.vc.t - t0 < 15


def test_the_settings_reach_the_session_from_the_flags():
    ap = argparse.ArgumentParser()
    ardop_host.add_arguments(ap)
    a = ap.parse_args([])
    assert (a.link_lost_s, a.probe_after) == (20.0, 3)
    a = ap.parse_args(["--link-lost-s", "7.5", "--probe-after", "4"])
    p = Pair()
    svc = ardop_host.ArdopService(p.a, port=0, link_lost_s=a.link_lost_s, probe_after=a.probe_after)
    svc._new_session()
    assert (svc.sess.link_lost_s, svc.sess.probe_after, svc.sess.arq_timeout) == (7.5, 4, 120)


def test_connect_wait_default_and_setting_reach_the_session():
    assert CONNECT_WAIT_S == 1.5
    ap = argparse.ArgumentParser()
    ardop_host.add_arguments(ap)
    assert ap.parse_args([]).connect_wait_s == 1.5
    a = ap.parse_args(["--connect-wait-s", "2.5"])
    p = Pair()
    assert p.sa.connect_wait_s == 1.5
    svc = ardop_host.ArdopService(p.a, port=0, connect_wait_s=a.connect_wait_s)
    svc._new_session()
    assert svc.sess.connect_wait_s == 2.5


def _unanswered_connect_time(wait, count=4):
    p = Pair()
    p.sa.connect_wait_s = wait
    p.sb.listen = False                        # the radio ACKs the request, nobody answers it
    t0 = p.vc.t
    p.sa.arqcall("OE3BBB", count)
    assert p.until(lambda: "DISCONNECTED" in p.ev["a"], limit=5000)
    assert "STATUS CONNECT TO OE3BBB FAILED!" in p.ev["a"]
    return p.vc.t - t0


def test_unanswered_connect_takes_count_times_the_wait():
    t15, t4 = _unanswered_connect_time(1.5), _unanswered_connect_time(4.0)
    assert 4 * 1.5 <= t15 <= 4 * 1.5 + 1.0
    assert 4 * 4.0 <= t4 <= 4 * 4.0 + 1.0


def test_request_without_radio_ack_still_fails_fast():
    p = Pair(lossless=False, snr_db=-10.0)     # the radio gives up: no ACK, the attempt ends at once (no connect_wait_s)
    p.sa.connect_wait_s = 100.0
    t0 = p.vc.t
    p.sa.arqcall("OE3BBB", 2)
    assert p.until(lambda: "DISCONNECTED" in p.ev["a"], limit=20000)
    assert "STATUS CONNECT TO OE3BBB FAILED!" in p.ev["a"]
    assert p.vc.t - t0 < 60.0

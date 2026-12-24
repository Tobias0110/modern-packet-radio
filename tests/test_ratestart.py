# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""tnc/ratestart.py and its hooks (task 0048 item 6): option off = today bit-identical, first-contact variants, probe burst and ACK rule,
unreachable, age rule, passive refresh, profiles, variability detector, SETHARDWARE 0x0D-0x10."""
import hashlib
import json
import random
import socket
import time

import pytest

from tnc import airtime, ax25, kiss, radiolink, server
from tnc.aggregator import BASE, Aggregator, RateBook, TxFrame
from tnc.radio_ack import RxAssembly, run_exchange
from tnc.radiolink import Channel, ChannelEnv
from tnc.ratestart import PROFILE_IDS, PROFILES, RateStart, VariabilityDetector, header_to_snr34, make_policy, profile_label

KEY = "PEER"
AGE = dict(t_valid_s=10.0, growth_db=1.0, ping_air_s=0.3)       # the placeholders of docs/native-interface.md 6a, set explicitly
GOLDEN = "efa4cbc24e3bbc42"       # sha256 prefix of the scenario below, recorded with the code before task 0048 item 6 (= legacy); recomputed in task 0088
#                                   (exact tails and ACK in tnc.airtime change the times; 94ac5a09f6bdbb65 before): the three switched-off variants still agree
GOLDEN_DEFAULTS = "c6e9726c1bceb0aa"   # task 0088 recomputed (b319dedd4d903d77 before, the same timing change); task 0051: recorded DELIBERATELY with the new defaults (first contact b2, expiry cost, profile auto: alpha 0.15, T_valid 300 s); it
                                       # differs from GOLDEN because the rate controller changed for every user (owner decisions of 2026-11-03)


def scenario(snr, fd, seed, **kw):
    t = [0.0]
    a, b = radiolink.radio_pair(snr_db=snr, fd_hz=fd, seed=seed, clock=lambda: t[0], **kw)
    for i, n in enumerate([100, 241, 241, 600, 241, 100, 1500, 241] * 3):
        t[0] = i * 2.5 + (30.0 if i % 5 == 4 else 0.0)
        a.send(ax25.i_frame("OE3BBB-1", "OE3AAA-1", i % 8, 0, bytes([i % 250]) * n), "OE3BBB")      # hop = b's full call (task 0093 A; the bursts are the bytes of before)
        a.poll()
        b.poll()
    t[0] += 100.0
    a.poll()
    got = b.poll()
    st = dict(a.stats)
    st.pop("unreachable", None)
    return {"stats": st, "res": [(r.status, r.transmissions, None if r.snr34_db is None else round(r.snr34_db, 6), round(r.t_end, 6), r.delivered)
                                 for r in a.results], "n_rx": len(got)}


def digest(**kw):
    out = {f"{s}_{f}_{d}": scenario(s, f, d, **kw) for s, f, d in ((22.0, 0, 1), (22.0, 5.0, 3), (12.0, 13.4, 4))}
    return hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest()[:16]


def test_option_off_is_bit_identical_to_the_behaviour_before_task_0048():
    assert digest(rate_start="legacy") == GOLDEN                                    # recorded before the change
    assert digest(rate_start=None) == GOLDEN
    assert digest(rate_start=dict(first_contact="a", expiry="none", profile=None)) == GOLDEN      # a policy that is switched off changes nothing


def test_new_defaults_digest_and_default_policy():
    assert digest() == GOLDEN_DEFAULTS and digest() != GOLDEN
    a, b = radiolink.radio_pair(snr_db=20.0, fd_hz=0)
    for s in (a, b):                                                                # the default applies wherever a RadioLink is made
        pol = s.agg.rates.policy
        assert (pol.first_contact, pol.expiry, pol.local, pol.detect) == ("b2", "cost", "fixed", True) and s.profile == "auto"
    c, _ = radiolink.radio_pair(snr_db=20.0, fd_hz=0, rate_start="legacy")
    assert c.agg.rates.policy is None and c.profile == "legacy"


def test_first_contact_probe_is_a_no_op_in_a_forced_mode():
    book = RateBook(force=(4, 0), policy=make_policy("auto"))
    assert book.first_cap("X") is None and book.wants_ping("X", 0.0, 5.0) is False and not book.needs_feedback("X", 0.0)
    free = RateBook(policy=make_policy("auto"))
    assert free.wants_ping("X", 0.0, 5.0) is True                                   # automatic: a long first burst is probed
    a, b = radiolink.radio_pair(snr_db=20.0, fd_hz=0, mode=4, rate=0)
    a.send(ax25.i_frame("OE3BBB-1", "OE3AAA-1", 0, 0, bytes(1500)), "OE3BBB")
    time.sleep(0.05)
    a.poll()
    assert not any(r.probe for r in a.results)


def test_profile_names_codes_and_make_policy():
    assert [make_policy(p) is None for p in ("auto", "fixed", "mobile", "legacy")] == [False, False, False, True]
    assert make_policy("legacy", first_contact="b2").first_contact == "b2"
    assert (make_policy("fixed").detect, make_policy("auto").detect) == (False, True) and make_policy("mobile").local == "mobile"
    assert PROFILE_IDS == {"fixed": 0, "mobile": 1, "auto": 2, "legacy": 0xFF}
    assert [profile_label(make_policy(p)) for p in ("auto", "fixed", "mobile", "legacy")] == ["auto", "fixed", "mobile", "legacy"]
    a, _ = radiolink.radio_pair(snr_db=20.0, fd_hz=0)
    for name in ("fixed", "mobile", "legacy", "auto"):
        assert a.set_profile(name) and a.profile == name
    assert not a.set_profile("bogus") and a.profile == "auto"
    assert a.set_profile("fixed") and a.agg.rates.policy.detect is False and a.agg.rates.policy.first_contact == "b2"


def env(snr, seed=1, **kw):
    return ChannelEnv(Channel(snr), random.Random(seed), **kw)


def agg(**pol):
    return Aggregator(rates=RateBook(policy=RateStart(**pol)), ack_policy="all")


def add(ag, n, t=0.0, size=272):
    for i in range(n):
        ag.add_tx(TxFrame(bytes([i + 1]) * size, KEY, t))


def test_b_first_burst_is_one_codeword_then_the_caps_apply():
    ag = agg(first_contact="b")
    add(ag, 5)
    b = ag.build(0.0)
    assert len(b.frames) == 1 and len(b.codewords) == 1 and not b.probe and b.opt == BASE and b.ack_requested
    out = run_exchange(b, 0.0, env(25.0, lossless=True), ag.rates)
    assert out.result.status == "acked" and ag.rates.has_est(KEY)
    b2 = ag.build(out.t_end)
    assert len(b2.frames) == 4 and b2.opt.info_rate > BASE.info_rate               # the estimate allows a faster mode, no cap any more
    a_ = Aggregator(rates=RateBook(), ack_policy="all")
    add(a_, 5)
    assert len(a_.build(0.0).frames) == 5                                           # (a) today: all frames in the first burst


def test_b2_probe_burst_is_acknowledged_without_codeword_0_and_gives_the_first_estimate():
    ag = agg(first_contact="b2")
    add(ag, 3)
    p = ag.build(0.0)
    assert p.probe and p.codewords == [] and p.frames == [] and p.air_s == pytest.approx(airtime.ACK_S) and len(ag) == 3      # frames stay queued
    assert not RxAssembly([]).ack_wanted(0) and RxAssembly([]).ack_wanted(0, probe=True)                                      # the ACK rule
    out = run_exchange(p, 0.0, env(25.0, lossless=True), ag.rates)
    r = out.result
    assert r.status == "acked" and r.probe and r.transmissions == 1 and out.ack_bursts == 1 and out.air_s == pytest.approx(2 * airtime.ACK_S)
    assert out.t_end - 0.0 == pytest.approx(airtime.ACK_S + airtime.TA_S + airtime.ACK_S, abs=1e-9)   # header-only probe + TA + ACK (task 0088: 92.2 ms; "about 90 ms" before)
    est = ag.rates.olla[KEY].est
    assert abs(est - 25.0) < 8.0 and r.snr34_db == pytest.approx(est)                  # header SINR mapped to snr34 (noise 1.2 dB)
    d = ag.build(out.t_end)
    assert not d.probe and len(d.frames) == 3 and d.opt.info_rate > BASE.info_rate     # the ping is used once, then data goes in the higher mode


def test_header_to_snr34_mapping():
    assert header_to_snr34(20.0) == pytest.approx(20.0 - 6.8, abs=0.05)
    assert header_to_snr34(20.0, bias_db=2.0) == pytest.approx(20.0 - 8.8, abs=0.05)


def test_short_burst_is_its_own_probe_with_b2():
    ag = agg(first_contact="b2", overrides=dict(first_air_s=1.0))                  # air time of one frame in the base mode is below 1 s
    add(ag, 1)
    b = ag.build(0.0)
    assert not b.probe and b.ack_requested


def test_unreachable_after_three_unanswered_pings_fails_the_queue_and_drops_the_estimate():
    ag = agg(first_contact="b2")
    add(ag, 2)
    ag.rates.olla.clear()
    p = ag.build(0.0)
    out = run_exchange(p, 0.0, env(-30.0), ag.rates)
    r = out.result
    assert r.status == "unreachable" and r.reason == "unreachable" and r.transmissions == 3 and r.probe and r.snr34_db is None
    assert out.t_end == pytest.approx(3 * (airtime.ACK_S + airtime.ACK_TIMEOUT_S), abs=1e-6)            # about 0.3 s
    gone = ag.fail_queue(KEY, 0.0)
    assert len(gone) == 2 and len(ag) == 0
    add(ag, 1, t=1.0)                                                                # unreach flag: the next message pings again, even a short one
    assert ag.build(1.0).probe
    out = run_exchange(ag.build(1.0), 1.0, env(25.0, lossless=True), ag.rates)
    assert out.result.status == "acked" and not ag.rates.policy._hop(KEY).unreach and ag.rates.has_est(KEY)


def test_radio_link_fails_queued_frames_fast_when_the_partner_is_unreachable():
    t = [0.0]
    a, b = radiolink.radio_pair(snr_db=-30.0, fd_hz=0, clock=lambda: t[0], rate_start=dict(first_contact="b2"))
    a.send(ax25.i_frame("OE3BBB-1", "OE3AAA-1", 0, 0, bytes(500)), "OE3BBB-1")
    t[0] = 2.0
    a.poll()
    assert a.stats["unreachable"] == 1 and a.results[0].status == "unreachable" and len(a.results[0].failed_frames) == 1 and a.failed
    assert a.stats["air_s"] < 0.2 and b.poll() == []                                 # three header-only bursts instead of a full burst and its retries


def test_c_first_estimate_from_a_heard_burst_with_margin():
    for m in (0.0, 2.0, 4.0):
        ag = agg(first_contact="c", c_margin_db=m)
        ag.rates.heard(KEY, 5.0, 26.8)                                               # header Es/N0 26.8 dB = snr34 20 dB
        assert ag.rates.olla[KEY].est == pytest.approx(20.0 - m, abs=0.05)
    add(ag, 2, t=6.0)
    b = ag.build(6.0)
    assert b.opt.info_rate > BASE.info_rate and len(b.frames) == 2 and not b.probe
    ag2 = agg(first_contact="a")                                                     # variants that do not use it ignore the heard burst
    ag2.rates.heard(KEY, 5.0, 26.8)
    assert ag2.rates.olla[KEY].est is None


def test_d_is_c_when_heard_else_the_probe():
    ag = agg(first_contact="d")
    add(ag, 2)
    assert ag.build(0.0).probe
    ag.rates.heard(KEY, 1.0, 26.8)
    assert not ag.build(1.0).probe


def test_age_cost_rule_ping_only_when_stale_and_long_else_the_message_is_its_own_probe():
    ag = agg(expiry="cost", profile="mobile", **AGE)                                    # T_valid 10 s, 0.3 s threshold, 1 dB per doubling
    ag.rates.update(KEY, True, (True,), snr34_db=25.0, now=0.0)
    add(ag, 7, t=5.0, size=1000)
    b = ag.build(5.0)
    assert not b.probe and b.air_s > 0.3 and ag.rates.policy.extra_margin(KEY, 5.0) == 0.0     # fresh: no ping, no margin
    ag = agg(expiry="cost", profile="mobile", **AGE)
    ag.rates.update(KEY, True, (True,), snr34_db=25.0, now=0.0)
    add(ag, 7, t=50.0, size=1000)
    assert ag.build(50.0).probe                                                      # stale and long: ping first
    assert ag.rates.policy.extra_margin(KEY, 50.0) == pytest.approx(__import__("math").log2(5.0))     # +1 dB per doubling beyond T_valid
    ag = agg(expiry="cost", profile="mobile", **AGE)
    ag.rates.update(KEY, True, (True,), snr34_db=25.0, now=0.0)
    add(ag, 1, t=50.0)
    b = ag.build(50.0)
    assert not b.probe and b.ack_requested                                           # stale but short: no ping, the ACK is requested (own probe)
    pol = RateStart(expiry="cost", profile="mobile", **AGE)
    assert pol.extra_margin(KEY, 100.0) == 0.0 and PROFILES["mobile"].max_extra_db == 6.0       # unknown age: no estimate to distrust
    pol.note_report(KEY, 0.0, 20.0)
    assert pol.extra_margin(KEY, 1e9) == PROFILES["mobile"].max_extra_db                # capped


def test_margin_growth_lowers_the_chosen_mode_and_a_ping_refreshes_the_age():
    ag = agg(expiry="cost", profile="mobile", t_valid_s=10.0, growth_db=1.0, ping_air_s=1e9)      # growth only
    ag.rates.update(KEY, True, (True,), snr34_db=22.0, now=0.0)
    fresh = ag.rates.choose(KEY, 5.0)
    old = ag.rates.choose(KEY, 1000.0)
    assert old.info_rate < fresh.info_rate
    ag = agg(expiry="cost", profile="mobile", **AGE)
    ag.rates.update(KEY, True, (True,), snr34_db=22.0, now=0.0)
    add(ag, 7, t=60.0, size=1000)
    out = run_exchange(ag.build(60.0), 60.0, env(22.0, lossless=True), ag.rates)
    assert out.result.probe and ag.rates.policy.age(KEY, out.t_end) < 0.2
    assert not ag.build(out.t_end).probe


def test_always_pings_every_long_burst_once():
    ag = agg(expiry="always", profile="mobile", ping_air_s=0.3)
    ag.rates.update(KEY, True, (True,), snr34_db=25.0, now=0.0)
    add(ag, 7, t=1.0, size=1000)
    p = ag.build(1.0)
    assert p.probe
    out = run_exchange(p, 1.0, env(25.0, lossless=True), ag.rates)
    assert not ag.build(out.t_end).probe                                              # the answered ping is that burst's


def test_passive_refresh_from_heard_bursts():
    ag = agg(expiry="cost", profile="mobile", passive="age")
    ag.rates.update(KEY, True, (True,), snr34_db=25.0, now=0.0)
    ag.rates.heard(KEY, 100.0, 40.0)                                                 # age refreshed, estimate untouched
    assert ag.rates.policy.age(KEY, 105.0) == 5.0 and ag.rates.olla[KEY].est == pytest.approx(25.0)
    ag = agg(expiry="cost", profile="mobile", passive="blend")
    ag.rates.update(KEY, True, (True,), snr34_db=25.0, now=0.0)
    ag.rates.heard(KEY, 100.0, 6.8 + 15.0)
    assert ag.rates.olla[KEY].est == pytest.approx(20.0, abs=0.05)                              # (25 + 15) / 2


def test_variability_detector():
    d = VariabilityDetector()
    for i in range(12):
        d.add(i * 2.0, 20.0 + (0.5 if i % 2 else -0.5))                              # static link, 1 dB report noise
    assert not d.mobile
    d = VariabilityDetector()
    for i in range(12):
        d.add(i * 2.0, 20.0 + (6.0 if i % 2 else -6.0))
    assert d.mobile
    d = VariabilityDetector()
    for i in range(30):
        d.add(i * 0.01, 20.0 + (6.0 if i % 2 else -6.0))                              # reports within 0.25 s of each other say nothing
    assert not d.mobile
    d = VariabilityDetector()
    for i in range(12):
        d.add(i * 300.0, 20.0 + (6.0 if i % 2 else -6.0))                             # gaps beyond a minute mix regimes: no verdict
    assert not d.mobile
    d = VariabilityDetector()
    assert not d.mobile and not VariabilityDetector(min_n=4).mobile


def test_effective_profile_either_end_mobile_detector_and_peer_override():
    pol = RateStart(expiry="cost", profile="fixed")
    assert pol.effective(KEY) == "fixed" and pol.params(KEY).t_valid_s == PROFILES["fixed"].t_valid_s == 300.0
    for i in range(12):
        pol.note_report(KEY, i * 2.0, 20.0 + (7.0 if i % 2 else -7.0))
    assert pol.effective(KEY) == "mobile" and pol.params(KEY).t_valid_s == 30.0          # the measured variability makes the link mobile
    assert pol.effective("OTHER") == "fixed"                                             # per link
    pol.set_peer(KEY, "fixed")
    assert pol.effective(KEY) == "fixed"                                                 # an explicit per-peer setting wins
    pol.set_peer(KEY, None)
    pol.set_peer("OTHER", "mobile")
    assert pol.effective("OTHER") == "mobile" and pol.effective(KEY) == "mobile"
    pol2 = RateStart(expiry="cost", profile="mobile")
    pol2.set_peer(KEY, "fixed")
    assert pol2.effective("X") == "mobile" and pol2.effective(KEY) == "fixed"
    assert RateStart().effective(KEY) is None and RateStart().params(KEY).alpha == 0.5          # no profile: today's constants
    assert RateStart(t_valid_s=33.0, profile="fixed").params(KEY).t_valid_s == 33.0
    with pytest.raises(ValueError):
        RateStart(profile="walking")
    with pytest.raises(ValueError):
        RateStart(first_contact="z")


def test_profile_sets_the_controller_parameters_and_probe_every():
    ag = agg(expiry="cost", profile="fixed")
    ag.rates.update(KEY, True, (True,), snr34_db=20.0, now=0.0)
    ag.rates.choose(KEY, 1.0)
    o = ag.rates.olla[KEY]
    assert (o.alpha, o.lost_to_base) == (PROFILES["fixed"].alpha, PROFILES["fixed"].lost_to_base)
    ag.rates.policy.set_local("mobile")
    ag.rates.choose(KEY, 1.0)
    assert (o.alpha, o.lost_to_base) == (PROFILES["mobile"].alpha, PROFILES["mobile"].lost_to_base)
    assert ag.rates.policy.probe_every(KEY, 8) == PROFILES["mobile"].probe_every
    assert RateStart().probe_every(KEY, 8) == 8


# ---------------------------------------------------------------- SETHARDWARE 0x0D .. 0x10
class Client:
    def __init__(self, port):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=3)
        self.dec = kiss.Decoder()

    def hw(self, *d):
        self.s.sendall(kiss.encode(bytes(d), 0, 6))
        end = time.time() + 3
        while time.time() < end:
            self.s.settimeout(0.1)
            try:
                for f in self.dec.feed(self.s.recv(4096)):
                    assert f.cmd == 6 and f.data[0] == d[0] | 0x80
                    return f.data[1:]
            except socket.timeout:
                pass
        raise AssertionError("no reply")


@pytest.fixture
def radio_srv():
    s = server.TncServer(radiolink.radio_pair(snr_db=20.0, fd_hz=0)[0], port=0, poll_s=0.002).start()
    yield s
    s.stop()


def test_sethardware_profile_round_trip_and_peer_override(radio_srv):
    assert (server.SET_PROFILE, server.GET_PROFILE, server.SET_PEER_PROFILE, server.GET_PEER_PROFILE) == (0x0D, 0x0E, 0x0F, 0x10)
    c = Client(radio_srv.port)
    assert c.hw(server.GET_PROFILE) == bytes([0, 2])                                     # default since task 0051: auto
    assert c.hw(server.SET_PROFILE, 1) == bytes([0]) and c.hw(server.GET_PROFILE) == bytes([0, 1])
    assert radio_srv.link.agg.rates.policy.effective("OE3BBB") == "mobile" and radio_srv.link.profile == "mobile"
    assert c.hw(server.SET_PROFILE, 0) == bytes([0]) and radio_srv.link.agg.rates.policy.params("OE3BBB").t_valid_s == 300.0
    assert c.hw(server.SET_PROFILE, 3) == bytes([1]) and c.hw(server.SET_PROFILE) == bytes([1]) and c.hw(server.SET_PROFILE, 0, 0) == bytes([1])
    assert c.hw(server.SET_PEER_PROFILE, 1, *b"OE3BBB") == bytes([0])        # task 0093 A: the peer key is the full call (was "OE3BBB-1" = base OE3BBB)
    assert c.hw(server.GET_PEER_PROFILE, *b"OE3BBB") == bytes([0, 1, 1, 0xFF, 0xFF])        # mobile, override, no estimate yet
    assert c.hw(server.GET_PEER_PROFILE, *b"OE3CCC") == bytes([0, 0, 0, 0xFF, 0xFF])        # local fixed
    assert c.hw(server.SET_PEER_PROFILE, 0xFF, *b"OE3BBB") == bytes([0]) and c.hw(server.GET_PEER_PROFILE, *b"OE3BBB")[1] == 0
    assert c.hw(server.SET_PEER_PROFILE, 1) == bytes([1]) and c.hw(server.SET_PEER_PROFILE, 7, *b"X") == bytes([1])
    assert c.hw(server.SET_PEER_PROFILE, 2, *b"OE3BBB") == bytes([1])                         # auto is a station profile, not a per-peer override
    assert c.hw(server.GET_PEER_PROFILE) == bytes([1])
    assert c.hw(server.SET_PROFILE, 2) == bytes([0]) and c.hw(server.GET_PROFILE) == bytes([0, 2]) and radio_srv.link.agg.rates.policy.detect
    assert c.hw(server.SET_PROFILE, 0) == bytes([0]) and not radio_srv.link.agg.rates.policy.detect        # fixed: the detector is off
    assert c.hw(server.SET_PROFILE, 0xFF) == bytes([0]) and c.hw(server.GET_PROFILE) == bytes([0, 0xFF]) and radio_srv.link.agg.rates.policy is None   # legacy


def test_sethardware_profile_on_a_link_without_rate_book(tmp_path):
    from tnc import links
    s = server.TncServer(links.LoopbackLink(), port=0, poll_s=0.002).start()
    try:
        c = Client(s.port)
        assert c.hw(server.SET_PROFILE, 1) == bytes([0]) and c.hw(server.GET_PROFILE) == bytes([0, 1])     # stored, nothing to apply it to
        assert c.hw(server.SET_PEER_PROFILE, 1, *b"OE3BBB") == bytes([1]) and c.hw(server.GET_PEER_PROFILE, *b"OE3BBB") == bytes([1])
    finally:
        s.stop()


def test_server_command_line_options_build_the_policy(monkeypatch):
    built = {}
    monkeypatch.setattr(server, "TncServer", lambda link, *a, **k: built.setdefault("link", link) and type("S", (), {"start": lambda s: s, "stop": lambda s: None, "port": 0, "pty_path": None})())
    monkeypatch.setattr(server.threading, "Event", lambda: type("E", (), {"wait": lambda s: (_ for _ in ()).throw(KeyboardInterrupt)})())
    for argv, want in (([], ("b2", "cost", "fixed", True)), (["--profile", "fixed"], ("b2", "cost", "fixed", False)), (["--profile", "mobile"], ("b2", "cost", "mobile", False)),
                       (["--first-contact", "a"], ("a", "cost", "fixed", True)), (["--profile", "legacy"], None)):
        built.clear()
        server.main(["--backend", "radio", "--port", "0", *argv])
        pol = built["link"].agg.rates.policy
        assert (pol if pol is None else (pol.first_contact, pol.expiry, pol.local, pol.detect)) == want, argv
    with pytest.raises(SystemExit):
        server.main(["--profile", "walking"])
    with pytest.raises(SystemExit):
        server.main(["--first-contact", "z"])


def test_radio_link_probe_then_data_and_heard_burst_start():
    t = [0.0]
    a, b = radiolink.radio_pair(snr_db=28.0, fd_hz=0, clock=lambda: t[0], rate_start=dict(first_contact="b2"))      # task 0093 A: radio_pair keys each side by the other's full call
    fr = [ax25.i_frame("OE3BBB-1", "OE3AAA-1", i, 0, bytes([i + 1]) * 240) for i in range(5)]
    for f in fr:
        a.send(f, "OE3BBB")
    t[0] = 5.0
    got = b.poll()
    assert [f for f, _ in got] == fr
    assert [r.probe for r in a.results] == [True, False] and a.results[0].status == "acked" and a.stats["unreachable"] == 0
    assert got[0][1]["mode"] > 0 or got[0][1]["rate"] < 2                                  # the data burst was not sent in the base mode (QPSK 1/2 at 7.075 k)
    # variant c: the partner (b) heard a's burst, so b's first burst to a already uses the estimate
    t2 = [0.0]
    c, d = radiolink.radio_pair(snr_db=28.0, fd_hz=0, clock=lambda: t2[0], rate_start=dict(first_contact="c"))
    c.send(ax25.i_frame("OE3BBB-1", "OE3AAA-1", 0, 0, bytes(200)), "OE3BBB")
    t2[0] = 5.0
    c.poll()
    assert d.agg.rates.has_est("OE3AAA") and c.agg.rates.has_est("OE3BBB")      # b from the heard burst (keyed by the sender's full call), a from the ACK
    d.send(ax25.i_frame("OE3AAA-1", "OE3BBB-1", 0, 0, bytes(2000)), "OE3AAA")
    t2[0] = 10.0
    d.poll()
    assert d.results[0].snr34_db is not None and d.results[0].status == "acked"


# ---------------------------------------------------------------- per-rate header bias (task 0051 item 5a, option)
def test_header_bias_scalar_is_unchanged_and_tuple_validated():
    from modem import olla
    from tnc.ratestart import header_estimate
    o = olla.Olla()
    assert header_estimate(20.0, o, 2.0) == header_to_snr34(20.0, 2.0)
    assert header_estimate(20.0, o, 0.0) == header_to_snr34(20.0)
    with pytest.raises(ValueError):
        RateStart(hdr_bias_db=(1.0, 2.0))
    assert RateStart(hdr_bias_db=[0.1, 0.2, 0.3]).hdr_bias_db == (0.1, 0.2, 0.3) and RateStart(hdr_bias_db=0.5).report_bias() == 0.5
    assert RateStart(hdr_bias_db=(0.1, 0.2, 0.3)).report_bias() == 0.0


def test_header_bias_per_rate_is_applied_with_the_rate_that_starts():
    import numpy as np
    from modem import olla
    from tnc.ratestart import FIELD_HDR_BIAS_DB, header_estimate
    o = olla.Olla()
    lifted = 0
    for h in np.arange(5.0, 35.0, 0.1):
        x0 = header_to_snr34(h)
        x = header_estimate(h, o, FIELD_HDR_BIAS_DB)
        assert abs(x - x0) < 1e-9 or abs(x - x0 - 0.7) < 1e-9             # only the field values, never anything else
        o.est = x
        pick = o.choose()
        o.est = x0
        plain = o.choose()
        assert pick.info_rate >= plain.info_rate - 1e-9                    # the bias never makes the start slower
        if abs(x - x0 - 0.7) < 1e-9:
            assert pick.rate in (0, 1)                                    # lifted only when a fast-rate option starts
            lifted += pick.info_rate > plain.info_rate + 1e-9
        else:
            assert pick.rate == 2 or pick.info_rate == plain.info_rate
    assert lifted > 0                                                      # and somewhere the lift is what makes the faster option usable
    # a header 0.5 dB short of a 14.15 k option: lifted over by the field bias, not by a slow-rate-only bias
    t = [p for p in o.options if p.rate == 1][3]
    h = t.threshold_db + o.margin - 10 * np.log10(olla.REF_BW / t.symbol_rate) + 6.8 - 0.5
    o.est = header_estimate(h, o, FIELD_HDR_BIAS_DB)
    assert o.usable(t) and not o.usable(t, header_to_snr34(h))
    o.est = header_estimate(h, o, (0.0, 0.0, -0.7))                         # bias only at the base rate index: no help for the fast options
    assert not o.usable(t)


def test_header_bias_zero_tuple_equals_scalar_zero_through_the_ratebook():
    from tnc.ratestart import RateStart as RS
    out = []
    for bias in (0.0, (0.0, 0.0, 0.0)):
        ag = agg(first_contact="b2")
        ag.rates.policy.hdr_bias_db = bias
        add(ag, 3)
        p = ag.build(0.0)
        run_exchange(p, 0.0, env(25.0, lossless=True), ag.rates)
        out.append(ag.rates.olla[KEY].est)
    assert out[0] == pytest.approx(out[1])

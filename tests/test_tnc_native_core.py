# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Native messages in the TNC core (task 0048): kind-1 items in the aggregator, per-message results from the radio ACK, two stations via radio_pair
with a virtual clock and scripted losses (no sleeps, fully deterministic)."""
import random

import pytest

from tnc import airtime, ax25, pack, radiolink
from tnc.aggregator import BCAST, Aggregator, hop_hash

FR = ax25.i_frame("OE3BBB-1", "OE3AAA", 1, 2, b"ax25 payload")


class VClock:
    t = 0.0

    def __call__(self):
        return self.t


class Env(radiolink.ChannelEnv):
    """Scripted losses for run_exchange: `cw` = function(attempt_no, n) -> list of bool (default all ok)."""

    def __init__(self, cw=None, ack=True, snr=20.0):
        super().__init__(radiolink.Channel(30.0), random.Random(1), lossless=True)
        self.cw, self.ack, self.snr, self.attempt = cw, ack, snr, 0

    def cw_ok(self, opt, n, t, d):
        self.attempt += 1
        return [True] * n if self.cw is None else list(self.cw(self.attempt, n))

    def ack_ok(self, t, hdr_ok):
        return hdr_ok and self.ack

    def report(self, t):
        return self.snr


@pytest.fixture
def pair():
    vc = VClock()
    a, b = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=vc, mode=10, rate=0)
    return vc, a, b


def run(vc, a, b, t=1000.0):
    vc.t = t
    a.poll()
    return b.poll()


class Rec:
    def __init__(self):
        self.r = []

    def __call__(self, res):
        self.r.append(res)


def test_native_item_costs_nothing_beyond_the_two_byte_item_header():
    agg = Aggregator()
    tf = agg.add_native(b"x" * 100, "OE3BBB", 0.0)
    b = agg.build(0.0)
    assert tf.kind == pack.KIND_NATIVE and tf.key == "OE3BBB" and b.dest_hash == hop_hash("OE3BBB")
    assert b.n_user == 2 + 2 + 100                                                      # offset field + item header + payload: as for AX.25
    assert b.codewords[0][2:4] == bytes([0x20, 100])                                    # kind 1 in the top 3 bits, length 100
    assert b.ack_requested and b.air_s > 0


def test_broadcast_group_is_unacknowledged_and_never_mixed_with_a_station():
    agg = Aggregator()
    agg.add_native(b"a" * 50, "", 0.0)
    agg.add_native(b"b" * 50, "OE3BBB", 0.1)
    b1 = agg.build(1.0)
    assert b1.key == BCAST and b1.bcast and not b1.ack_requested and b1.dest_hash == 0xFFFF and b1.opt.mode == 0
    b2 = agg.build(1.0)
    assert b2.key == "OE3BBB" and b2.ack_requested


def test_aggregation_flags_no_aggregate_and_unreliable_apart():
    agg = Aggregator()
    for kw in ({}, {}, {"no_aggregate": True}, {}, {"reliable": False}, {"reliable": False}):
        agg.add_native(b"m" * 40, "OE3BBB", 0.0, **kw)
    sizes = []
    while (b := agg.build(1.0)) is not None:
        sizes.append((len(b.frames), b.ack_requested))
    assert sizes == [(2, True), (1, True), (1, True), (2, False)]                       # order kept, no_aggregate alone, unreliable apart
    assert agg.queued_bytes() == 0


def test_delivered_and_the_receiver_gets_source_snr_and_mode(pair):
    vc, a, b = pair
    rec = Rec()
    a.send_native("OE3BBB", b"hello native", done=rec)
    got = run(vc, a, b)
    assert [(d, m["kind"], m["source"], m["dest_hash"], m["mode"]) for d, m in got] == [(b"hello native", 1, "OE3AAA", hop_hash("OE3BBB"), 10)]
    (r,) = rec.r
    assert (r.status, r.retries, r.mode, r.rate) == ("delivered", 0, 10, 0) and r.snr34_db is not None and r.air_s > 0


def test_mixed_ax25_and_native_share_one_burst_and_are_told_apart(pair):
    vc, a, b = pair
    rec = Rec()
    a.send(FR, "OE3BBB")                                   # next hop = b's call (task 0093: OE3BBB-1 would be another station, another burst)
    a.send_native("OE3BBB", b"native one", done=rec)
    a.send(FR, "OE3BBB")
    a.send_native("OE3BBB", b"native two" * 50, done=rec)
    got = run(vc, a, b)
    assert [(m["kind"], d) for d, m in got] == [(0, FR), (1, b"native one"), (0, FR), (1, b"native two" * 50)]
    assert a.stats["data_bursts"] == 1 and a.stats["exchanges"] == 1 and [r.status for r in rec.r] == ["delivered"] * 2


def test_unreliable_is_sent_once_without_ack(pair):
    vc, a, b = pair
    rec = Rec()
    a.send_native("OE3BBB", b"fire and forget", reliable=False, done=rec)
    got = run(vc, a, b)
    assert [d for d, _ in got] == [b"fire and forget"] and a.stats["ack_bursts"] == 0
    assert rec.r[0].status == "sent" and rec.r[0].retries == 0 and rec.r[0].snr34_db is None


def test_broadcast_message_base_mode_no_ack_and_flag_on_receive(pair):
    vc, a, b = pair
    rec = Rec()
    a.send_native("", b"CQ CQ", done=rec)
    got = run(vc, a, b)
    (d, m), = got
    assert d == b"CQ CQ" and m["dest_hash"] == 0xFFFF and m["mode"] == 0 and a.stats["ack_bursts"] == 0 and rec.r[0].status == "sent"


def test_partial_delivery_by_codeword_gives_per_message_results(pair):
    vc, a, b = pair
    m1, m2 = b"1" * 300, b"2" * 800
    assert pack.item_codewords([300, 800]) == [(0, 0), (0, 2)]                  # m1 lies in codeword 0 only, m2 starts there and runs to codeword 2
    rec1, rec2 = Rec(), Rec()
    a.env = Env(cw=lambda k, n: [k == 1 and j == 0 for j in range(n)])         # first transmission: codeword 0 arrives, the others never
    a.send_native("OE3BBB", m1, done=rec1, max_retries=3)
    a.send_native("OE3BBB", m2, done=rec2, max_retries=3)
    got = run(vc, a, b)
    # the exchange gave up after 3 retries (4 transmissions); m1 lies wholly in the acknowledged codeword 0, m2 touches lost ones
    assert rec1.r[0].status == "delivered" and rec1.r[0].retries == 3 and rec2.r[0].status == "failed" and rec2.r[0].retries == 3
    assert [d for d, _ in got] == [m1]                                        # the receiver delivers the same: items wholly in good codewords


def test_retry_budget_requeues_a_failed_message_at_the_front(pair):
    vc, a, b = pair
    rec = Rec()
    a.env = Env(cw=lambda k, n: [k > 8] * n)                                  # transmissions 1..8 lost, the 9th arrives
    a.send_native("OE3BBB", b"x" * 400, done=rec, max_retries=8)             # 1 + 8 transmissions: burst 1 (4) + burst 2 (4) fail, 3rd burst would exceed
    a.send_native("OE3BBB", b"y" * 400, done=rec, max_retries=8)
    run(vc, a, b)
    assert [(r.status, r.retries) for r in rec.r] == [("delivered", 8)] * 2 and a.env.attempt == 9     # bursts of 4 + 4 + 1 transmissions (the budget is 1 + 8); both ride together each time


def test_failed_when_the_budget_is_used_up(pair):
    vc, a, b = pair
    rec = Rec()
    a.env = Env(cw=lambda k, n: [False] * n)
    a.send_native("OE3BBB", b"x" * 400, done=rec, max_retries=5)             # 6 transmissions: one burst of 4, one requeue of 2
    got = run(vc, a, b)
    assert [r.status for r in rec.r] == ["failed"] and rec.r[0].retries == 5 and a.env.attempt == 6 and got == []


def test_max_retries_zero_means_one_transmission(pair):
    vc, a, b = pair
    rec = Rec()
    a.env = Env(cw=lambda k, n: [False] * n)
    a.send_native("OE3BBB", b"x" * 100, done=rec, max_retries=0)
    run(vc, a, b)
    assert rec.r[0].status == "failed" and rec.r[0].retries == 0 and a.env.attempt == 1


def test_requeue_keeps_the_order_at_the_front(pair):
    vc, a, b = pair
    rec = Rec()
    order = []
    a.env = Env(cw=lambda k, n: [k > 4] * n)                                 # the whole first burst (4 transmissions) is lost
    for i, mx in enumerate((6, 6)):
        a.send_native("OE3BBB", bytes([i]) * 2000, no_aggregate=True, done=lambda r, i=i: order.append((i, r.status)), max_retries=mx)
    got = run(vc, a, b)
    assert order == [(0, "delivered"), (1, "delivered")] and [d[0] for d, _ in got] == [0, 1]       # 0 failed once, went back to the FRONT


def test_cancel_only_while_queued(pair):
    vc, a, b = pair
    rec = Rec()
    h1 = a.send_native("OE3BBB", b"one" * 100, no_aggregate=True, done=rec)
    h2 = a.send_native("OE3BBB", b"two" * 100, no_aggregate=True, done=rec)
    assert a.queued_bytes() == 600 and a.cancel(h2) is True and a.queued_bytes() == 300
    assert a.cancel(h2) is False
    got = run(vc, a, b)
    assert [d for d, _ in got] == [b"one" * 100] and len(rec.r) == 1
    assert a.cancel(h1) is False                                              # already sent


def test_deadline_expires_a_queued_message(pair):
    vc, a, b = pair
    rec = Rec()
    a.send_native("OE3BBB", b"a" * 7000, no_aggregate=True, done=lambda r: rec.r.append(("big", r)))
    a.send_native("OE3BBB", b"b" * 100, deadline_s=0.05, done=lambda r: rec.r.append(("late", r)))     # waits behind a 0.6 s burst
    a.send_native("OE3BBB", b"c" * 100, deadline_s=0.0, done=lambda r: rec.r.append(("none", r)))
    got = run(vc, a, b)
    st = {k: r.status for k, r in rec.r}
    assert st == {"big": "delivered", "late": "expired", "none": "delivered"} and [d[:1] for d, _ in got] == [b"a", b"c"]
    assert [r.t_end for k, r in rec.r if k == "late"] == [pytest.approx(0.05)]


def test_too_long_is_refused_by_the_core(pair):
    _, a, _ = pair
    with pytest.raises(ValueError):
        a.send_native("OE3BBB", b"x" * 7903)
    with pytest.raises(ValueError):
        a.send_native("OE3BBB", b"")


def test_two_stations_both_directions_and_peer_info(pair):
    vc, a, b = pair
    ra, rb = Rec(), Rec()
    a.send_native("OE3BBB", b"a to b", done=ra)
    b.send_native("OE3AAA", b"b to a", done=rb)
    vc.t = 100.0
    ga, gb = a.poll(), b.poll()
    assert [d for d, _ in gb] == [b"a to b"] and [d for d, _ in ga] == [b"b to a"] and ra.r[0].status == rb.r[0].status == "delivered"
    mode, rate, est, last, t = a.peer_info("OE3BBB")
    assert (mode, rate) == (10, 0) and est is None and last is not None and 0 < t < 100        # fixed mode: no rate controller state
    assert a.peer_info("OE3ZZZ") is None and a.peer_info("OE3BBB-7") is None     # task 0093: another SSID is another station
    assert a.callsign == "OE3AAA" and b.last_rx()["source"] == "OE3AAA"


def test_air_time_of_the_exchange_matches_the_model(pair):
    vc, a, b = pair
    rec = Rec()
    a.send_native("OE3BBB", b"z" * 4096, done=rec)
    run(vc, a, b)
    n = pack.n_user_for([4096])
    r = rec.r[0]
    assert r.air_s == pytest.approx(airtime.burst_s(n, 10, 0) + airtime.ACK_S)


def test_auto_mode_learns_the_estimate_from_native_bursts():
    vc = VClock()
    a, b = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=vc)
    a.send_native("OE3BBB", b"x" * 100)
    vc.t = 10
    a.poll()
    mode, rate, est, last, t = a.peer_info("OE3BBB")
    assert est is not None and mode > 0 and a.agg.rates.needs_feedback("OE3BBB") is False


def test_item_codewords_agrees_with_unpack_for_every_single_codeword_loss():
    rng = random.Random(5)
    for _ in range(40):
        lens = [rng.choice([1, 40, 300, 495, 496, 700, 1500]) for _ in range(rng.randint(1, 6))]
        items = [(rng.choice([0, 1]), bytes([i + 1]) * n) for i, n in enumerate(lens)]
        cws = pack.pack(items)
        spans = pack.item_codewords(lens)
        for lost in range(len(cws)):
            got = pack.unpack([None if j == lost else c for j, c in enumerate(cws)])
            want = [it for it, (a, b) in zip(items, spans) if not a <= lost <= b]
            assert got == want


def test_native_message_to_an_unreachable_station_fails_fast_with_reason_unreachable():
    t, got = [0.0], []
    a, b = radiolink.radio_pair(snr_db=-30.0, fd_hz=0, clock=lambda: t[0], rate_start=dict(first_contact="b2"))
    a.send_native("OE3BBB", bytes(2000), done=got.append)
    t[0] = 2.0
    a.poll()
    assert [(r.status, r.reason) for r in got] == [("failed", "unreachable")] and a.stats["unreachable"] == 1


def test_radio_pair_knows_the_partner_for_heard_bursts():
    a, b = radiolink.radio_pair(fd_hz=0, calls=("OE3AAA-1", "OE3BBB"))
    assert a.peer_key == "OE3BBB" and b.peer_key == "OE3AAA-1"          # the full call (task 0093)


def test_native_profile_setting_and_unreachable_reason_code():
    from tnc import native_wire as W
    from tnc.native import NativeService
    a, _ = radiolink.radio_pair(fd_hz=0)
    svc = NativeService(a)
    assert svc._setting(W.K_PROFILE) == (W.S_OK, bytes([2]))                       # default since task 0051: auto
    assert svc._setting(W.K_PROFILE, bytes([1])) == (W.S_OK, bytes([1])) and a.profile == "mobile"
    assert svc._setting(W.K_PROFILE, bytes([7]))[0] == W.S_BAD_ARGS and a.profile == "mobile"
    assert svc._setting(W.K_PROFILE, bytes([W.PROFILE_LEGACY])) == (W.S_OK, bytes([0xFF])) and a.profile == "legacy"
    assert W.R_UNREACHABLE == 6

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""tnc/radio_ack.py (task 0040 item 2): burst ACK with codeword bitmap, retries, every loss case, timing from the end of the burst."""
import pytest

from tnc import airtime, ax25, pack
from tnc.aggregator import Aggregator, RateBook
from tnc.radio_ack import ACKED, GAVE_UP, SENT, RxAssembly, TxExchange, run_exchange

ME = "OE3AAA-1"


def frames_of(items):
    """Items -> frames; every item must be of kind 0."""
    assert all(k == pack.KIND_AX25 for k, _ in items)
    return [f for _, f in items]


class Script:
    """Scripted losses: per transmission the header result, the codeword results, and per ACK slot the ACK result."""

    def __init__(self, hdr=(), cw=(), ack=(), snr=17.0):
        self.hdr, self.cw, self.ack, self.snr = list(hdr), list(cw), list(ack), snr
        self.calls = []

    def hdr_ok(self, opt, t, d):
        self.calls.append(("hdr", t, d))
        return self.hdr.pop(0) if self.hdr else True

    def cw_ok(self, opt, n, t, d):
        r = self.cw.pop(0) if self.cw else [True] * n
        assert len(r) == n, f"burst carries {n} codewords, script has {len(r)}"
        return list(r)

    def ack_ok(self, t, hdr_ok):
        r = self.ack.pop(0) if self.ack else True
        self.calls.append(("ack", t, hdr_ok and r))
        return hdr_ok and r

    def report(self, t):
        return self.snr


def make_burst(n_frames=7, policy="aggregated"):
    ag = Aggregator(rates=RateBook(force=(10, 0)), ack_policy=policy)
    frames = [ax25.i_frame("OE3BBB-1", ME, i % 8, 0, bytes([i + 1]) * 241) for i in range(n_frames)]     # 257-byte frames
    for f in frames:
        ag.add(f, "OE3BBB-1", 0.0)
    return ag.build(0.0), frames


def test_all_good_one_data_burst_one_ack():
    b, frames = make_burst()
    assert len(b.codewords) == 4 and b.ack_requested
    o = run_exchange(b, 1.0, Script())
    r = o.result
    assert (r.status, r.retries, r.transmissions, r.delivered, r.lost_frames) == (ACKED, 0, 1, 7, 0)
    assert frames_of(o.frames) == frames and o.bursts == 1 and o.ack_bursts == 1
    assert o.t_deliver == pytest.approx(1.0 + b.air_s)
    assert o.t_end == pytest.approx(1.0 + b.air_s + airtime.TA_S + airtime.ACK_S)
    assert r.snr34_db == 17.0 and r.seq == b.seq and r.n_codewords == 4


def test_one_codeword_lost_only_that_codeword_is_repeated_at_once():
    b, frames = make_burst()
    sc = Script(cw=[[True, False, True, True]])
    o = run_exchange(b, 0.0, sc)
    assert o.result.status == ACKED and o.result.retries == 1 and o.bursts == 2 and o.ack_bursts == 2
    assert o.attempts[1][2] == 1                                              # the repeat carries a single codeword
    assert o.attempts[1][1] - o.attempts[1][0] < b.air_s
    assert o.attempts[1][0] == pytest.approx(o.attempts[0][1] + airtime.TA_S + airtime.ACK_S)    # at once after the ACK, no back-off
    assert frames_of(o.frames) == frames                                                 # delivered in order when the burst is complete
    assert o.t_deliver == pytest.approx(o.attempts[1][1])


def test_two_failed_codewords_two_retries_and_bitmap_indexing_of_the_repeat():
    b, frames = make_burst()
    sc = Script(cw=[[False, True, False, True], [True, False], [True]])
    o = run_exchange(b, 0.0, sc)
    assert o.result.status == ACKED and o.result.retries == 2
    assert [a[2] for a in o.attempts] == [4, 2, 1]
    assert frames_of(o.frames) == frames


def test_header_lost_whole_burst_repeated_after_timeout_counted_from_the_end_of_the_burst():
    b, frames = make_burst()
    sc = Script(hdr=[False, True])
    o = run_exchange(b, 2.0, sc)
    a0, a1 = o.attempts
    assert not a0[3] and a1[3]
    assert a1[2] == 4                                                         # the whole burst again
    assert a1[0] == pytest.approx(a0[1] + airtime.ACK_TIMEOUT_S)               # timeout from the END of the burst, not from its start
    assert airtime.ACK_TIMEOUT_S == pytest.approx(airtime.TA_S + airtime.ACK_S + 0.005) and airtime.ACK_TIMEOUT_S < 0.06
    assert o.result.status == ACKED and o.result.retries == 1 and frames_of(o.frames) == frames
    assert o.ack_bursts == 1                                                  # no ACK was sent for the lost header


def test_ack_lost_same_codewords_repeated_receiver_already_complete():
    b, frames = make_burst()
    sc = Script(ack=[False, True])
    o = run_exchange(b, 0.0, sc)
    a0, a1 = o.attempts
    assert a1[2] == 4 and a1[0] == pytest.approx(a0[1] + airtime.ACK_TIMEOUT_S)
    assert o.result.status == ACKED and o.result.retries == 1
    assert o.t_deliver == pytest.approx(a0[1])                                # the receiver had everything after the first attempt
    assert frames_of(o.frames) == frames


def test_ack_lost_after_partial_reception_repeats_the_last_set():
    b, _ = make_burst()
    sc = Script(cw=[[True, False, True, True], [True]], ack=[True, False, True])
    # attempt 1: cw 1 lost, ACK arrives -> repeat {1}; attempt 2: cw ok but its ACK is lost -> sender repeats {1} again; attempt 3 acked
    sc.cw = [[True, False, True, True], [True], [True]]
    o = run_exchange(b, 0.0, sc)
    assert [a[2] for a in o.attempts] == [4, 1, 1]
    assert o.result.status == ACKED and o.result.retries == 2


def test_all_retries_exhausted_gives_up_with_partial_delivery():
    b, frames = make_burst()
    sc = Script(cw=[[True, False, True, True]] + [[False]] * 3)
    o = run_exchange(b, 0.0, sc)
    r = o.result
    assert r.status == GAVE_UP and r.transmissions == 4 and r.retries == 3 and o.bursts == 4
    assert 0 < r.delivered < 7 and r.delivered + r.lost_frames == 7
    assert all(f in frames for f in frames_of(o.frames)) and frames_of(o.frames) == [f for f in frames if f in frames_of(o.frames)]      # order kept
    # the codeword that never arrived costs exactly the frames that touch it
    assert frames_of(o.frames) == frames_of(pack.unpack([c if i != 1 else None for i, c in enumerate(b.codewords)]))


def test_header_never_decoded_gives_up_and_delivers_nothing():
    b, _ = make_burst()
    o = run_exchange(b, 0.0, Script(hdr=[False] * 4))
    assert o.result.status == GAVE_UP and frames_of(o.frames) == [] and o.ack_bursts == 0 and o.result.transmissions == 4
    assert o.result.snr34_db is None


def test_retry_max_is_a_parameter_and_three_by_default():
    b, _ = make_burst()
    o = run_exchange(b, 0.0, Script(hdr=[False] * 10), retry_max=1)
    assert o.result.transmissions == 2 and o.result.status == GAVE_UP
    o = run_exchange(b, 0.0, Script(hdr=[False] * 10))
    assert o.result.transmissions == 4


def test_single_frame_burst_has_no_ack_and_no_retry():
    b, frames = make_burst(1)
    assert not b.ack_requested
    o = run_exchange(b, 0.0, Script(cw=[[False]]))
    assert o.result.status == SENT and o.ack_bursts == 0 and o.bursts == 1 and frames_of(o.frames) == []
    assert o.t_end == pytest.approx(b.air_s + airtime.TA_S / 2)
    o = run_exchange(b, 0.0, Script())
    assert frames_of(o.frames) == frames


def test_rate_feedback_goes_to_the_rate_book_per_hop():
    b, _ = make_burst()
    seen = []

    class Rates:
        def update(self, key, ack, cw_ok, snr):
            seen.append((key, ack, list(cw_ok), snr))
    run_exchange(b, 0.0, Script(cw=[[True, False, True, True]], ack=[True, False, True], snr=21.5), Rates())
    assert seen[0] == ("OE3BBB-1", True, [True, False, True, True], 21.5)       # task 0093 A: the rate book key is the full call of the hop
    assert seen[1] == ("OE3BBB-1", False, [], None)                              # ACK lost: no per-codeword result, no SNR
    assert seen[2][1] is True


def test_no_listen_before_talk_inside_the_exchange():
    """The exchange gives the channel no gap: the retry follows the ACK after the turn-around only (ADR 0020 update)."""
    b, _ = make_burst()
    o = run_exchange(b, 0.0, Script(cw=[[False, False, False, False]] * 3))
    for (s0, e0, _, _), (s1, _, _, _) in zip(o.attempts, o.attempts[1:]):
        assert s1 - e0 == pytest.approx(airtime.TA_S + airtime.ACK_S)


# ------------------------------------------------------------------ state machines on their own
def test_tx_exchange_state_machine():
    ex = TxExchange(4, True, retry_max=3)
    assert ex.next_codewords() == [0, 1, 2, 3]
    assert ex.on_ack(0b0101) is None and ex.pending == [1, 3]
    assert ex.next_codewords() == [1, 3]
    assert ex.on_ack(0b01) is None and ex.pending == [3]                      # bit j of the repeat = j-th codeword sent in it
    assert ex.on_timeout() is None
    assert ex.next_codewords() == [3]
    assert ex.on_timeout() == GAVE_UP
    assert ex.transmissions == 3 and ex.attempts == 4
    ex = TxExchange(2, True)
    ex.next_codewords()
    assert ex.on_ack(0b11) == ACKED


def test_rx_assembly_infers_which_codewords_a_repeat_carries():
    b, _ = make_burst()
    rx = RxAssembly(b.sizes)
    assert rx.infer_indices(b.sizes) == [0, 1, 2, 3]
    bm = rx.on_attempt([0, 1, 2, 3], [True, False, True, False], b.codewords)
    assert bm == 0b0101 and rx.missing == [1, 3]
    sub = [b.sizes[1], b.sizes[3]]
    assert rx.infer_indices(sub) == [1, 3]
    assert rx.infer_indices([b.sizes[2]]) is None
    bm = rx.on_attempt([1, 3], [True, False], [b.codewords[1], b.codewords[3]])    # repeat: only the first of the two arrives
    assert bm == 0b01 and rx.missing == [3]
    # the ACK was lost: the sender repeats {1, 3} although only {3} is missing here; the payload length tells which one it is
    assert rx.infer_indices(sub) == [1, 3] and rx.infer_indices([b.sizes[3]]) == [3]
    assert not rx.complete
    rx.on_attempt([3], [True], [b.codewords[3]])
    assert rx.complete and len(frames_of(rx.frames())) == 7


def test_receiver_answers_from_the_ack_flag_of_codeword_zero():
    # single-frame burst with the probe flag: codeword 0 lost -> the receiver cannot read the flag and does not answer; the sender repeats it
    b, frames = make_burst(1, policy="all")
    assert b.ack_requested and pack.ack_requested(b.codewords[0])
    sc = Script(cw=[[False]])
    o = run_exchange(b, 0.0, sc)
    assert o.ack_bursts == 1 and o.result.status == ACKED and o.result.retries == 1 and o.attempts[1][2] == 1
    first_ack = [c for c in sc.calls if c[0] == "ack"][0]
    assert first_ack[2] is False                                              # no ACK for the lost single-codeword burst
    assert o.attempts[1][0] == pytest.approx(o.attempts[0][1] + airtime.ACK_TIMEOUT_S)
    # several codewords, codeword 0 lost: the receiver answers (burst of more than one codeword) and only codeword 0 is repeated
    b, frames = make_burst(7)
    o = run_exchange(b, 0.0, Script(cw=[[False, True, True, True]]))
    assert o.attempts[1][2] == 1 and o.result.retries == 1 and o.attempts[1][0] == pytest.approx(o.attempts[0][1] + airtime.TA_S + airtime.ACK_S)
    # every repeat is answered, flag or not
    o = run_exchange(b, 0.0, Script(cw=[[False, True, True, True], [True]]))
    assert o.ack_bursts == 2 and o.result.status == ACKED


def test_min_ack_delay_default_is_the_old_timing_and_a_delay_adds_delay_minus_half_ta():
    b, _ = make_burst()
    o0 = run_exchange(b, 1.0, Script())
    assert o0.t_end == pytest.approx(run_exchange(b, 1.0, Script(), min_ack_delay_s=0.0).t_end)
    assert o0.t_end == pytest.approx(1.0 + b.air_s + airtime.TA_S + airtime.ACK_S)               # unchanged: no goodput change by default
    o = run_exchange(b, 1.0, Script(), min_ack_delay_s=0.045)
    assert o.t_end - o0.t_end == pytest.approx(0.045 - airtime.TA_S / 2)
    assert run_exchange(b, 1.0, Script(), min_ack_delay_s=airtime.TA_S / 2).t_end == pytest.approx(o0.t_end)       # already inside the 90 ms
    # lost header: the time-out is extended by the same extra wait
    sc = Script(hdr=[False, True])
    a0, a1 = run_exchange(b, 2.0, sc, min_ack_delay_s=0.045).attempts
    assert a1[0] == pytest.approx(a0[1] + airtime.ACK_TIMEOUT_S + 0.045 - airtime.TA_S / 2)

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""pmft wire protocol (task 0041): round trips, malformed input never raises, bounded sizes."""
import hashlib
import random

import pytest

from apps.filexfer import protocol as P
from tnc import ax25


def offer(**kw):
    d = dict(tid=0x12345678, size=1000, stored=1000, block=256, mtime=1700000000, flags=0, crc32=0xDEADBEEF, sha256=hashlib.sha256(b"x").digest(),
             name="hello.txt", call="OE3TEC")
    d.update(kw)
    return P.Offer(**d)


def test_offer_round_trip():
    o = offer(name="grüße ü.bin")
    t, m = P.decode(P.encode_offer(o))
    assert t == P.OFFER and m == o and m.nblocks == 4


def test_offer_deflate_flag_and_sizes():
    o = offer(flags=P.FLAG_DEFLATE, stored=300)
    t, m = P.decode(P.encode_offer(o))
    assert m.deflate and m.nblocks == 2
    assert P.decode(P.encode_offer(offer(stored=999))) is None          # not deflated: stored must equal size
    assert P.decode(P.encode_offer(offer(size=0, stored=0))) is None
    assert P.decode(P.encode_offer(offer(block=P.NATIVE_MAX_BLOCK + 1))) is None
    assert P.decode(P.encode_offer(offer(block=P.MIN_BLOCK - 1))) is None
    assert P.decode(P.encode_offer(offer(flags=2))) is None             # unknown flag


def test_data_round_trip_and_size_limit():
    pl = bytes(range(256))
    t, m = P.decode(P.encode_data(7, 99, pl, poll=True, poll_id=5))
    assert (t, m.tid, m.seq, m.flags, m.poll, m.payload) == (P.DATA, 7, 99, P.F_POLL, 5, pl)
    assert P.decode(P.encode_data(7, 1, b"x" * (P.NATIVE_MAX_BLOCK + 1))) is None
    assert P.decode(P.encode_data(7, 1, b"x" * P.MAX_BLOCK)) is not None


def test_frame_fits_the_largest_tnc_frame_with_max_block():
    f = ax25.ui("OE3AAA-15", "OE3BBB-15", P.encode_data(1, 2, b"x" * P.MAX_BLOCK), pid=P.PID)
    assert len(f) == P.FRAME_MAX == 7902
    from tnc import limits
    assert P.FRAME_MAX == limits.ABSOLUTE_MAX_FRAME and P.MAX_BLOCK == 7875
    assert P.AX25_BLOCK == 256
    # header fields do not overflow at the largest block: block is 16 bits, seq 32 bits, the REPORT window is 1600 blocks of any size
    assert P.MAX_BLOCK < 1 << 16
    o = offer(block=P.MAX_BLOCK)
    assert P.decode(P.encode_offer(o)) == (P.OFFER, o)
    assert P.decode(P.encode_data(7, 0xFFFFFFFF, b"x" * P.MAX_BLOCK))[1].seq == 0xFFFFFFFF


def test_report_round_trip():
    r = P.Report(1, cum=10, flags=P.R_DONE_OK, ack_poll=3, sinr=120, mode=4, rate=1, received=frozenset({12, 13, 40}))
    t, m = P.decode(P.encode_report(r))
    assert t == P.REPORT and m == r
    t, m = P.decode(P.encode_accept(r))
    assert t == P.ACCEPT and m.received == r.received
    t, m = P.decode(P.encode_report(P.Report(2, 5)))
    assert m.received == frozenset() and m.mode == P.UNKNOWN


def test_report_bitmap_is_bounded():
    r = P.Report(1, cum=0, received=frozenset(range(1, 5000)))
    t, m = P.decode(P.encode_report(r))
    assert max(m.received) < P.MAX_BITS and len(P.encode_report(r)) < 330 - 16


def test_small_messages():
    assert P.decode(P.encode_reject(3, P.USER, "no thanks"))[1] == P.Reject(3, P.USER, "no thanks")
    assert P.decode(P.encode_abort(3, P.TIMEOUT))[1] == P.Abort(3, P.TIMEOUT)
    assert P.decode(P.encode_poll(3, 9))[1] == P.Poll(3, 9)


@pytest.mark.parametrize("n", range(0, 70))
def test_truncated_messages_do_not_crash(n):
    for msg in (P.encode_offer(offer()), P.encode_report(P.Report(1, 3, received=frozenset({5, 9}))), P.encode_data(1, 2, b"abc", True, 1),
                P.encode_reject(1, 1, "x"), P.encode_abort(1, 1), P.encode_poll(1, 1)):
        P.decode(msg[:n])           # must not raise


def test_fuzz_never_raises_and_results_are_bounded():
    rng = random.Random(5)
    seeds = [P.encode_offer(offer()), P.encode_report(P.Report(1, 3, received=frozenset({5, 9}))), P.encode_data(1, 2, b"abc", True, 1)]
    ok = 0
    for i in range(20000):
        if i % 2:
            b = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 400)))
            b = bytes([P.VERSION << 4 | rng.randrange(0, 16)]) + b
        else:
            b = bytearray(rng.choice(seeds))
            for _ in range(rng.randrange(1, 4)):
                b[rng.randrange(len(b))] = rng.randrange(256)
            b = bytes(b)
        r = P.decode(b)
        if r:
            ok += 1
            t, m = r
            if t == P.OFFER:
                assert m.nblocks <= P.MAX_BLOCKS and len(m.name.encode()) <= P.MAX_NAME
            if t in (P.REPORT, P.ACCEPT):
                assert len(m.received) <= P.MAX_BITS
    assert ok > 100


def test_wrong_version_and_empty():
    assert P.decode(b"") is None and P.decode(b"\x00") is None
    assert P.decode(bytes([0x20 | P.DATA]) + b"x" * 20) is None
    assert P.decode(bytes([P.VERSION << 4 | 15]) + b"x" * 20) is None


def test_cli_profiles():
    from apps.filexfer import __main__ as cli
    p = cli.argparse.Namespace
    assert cli._block_cfg(p(block=None, profile="max-rate")) == dict(block=256, max_rate=True)
    assert cli._block_cfg(p(block=None, profile="ax25")) == dict(block=256, max_rate=False)
    assert cli._block_cfg(p(block=1000, profile="max-rate")) == dict(block=1000)

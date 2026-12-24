# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""tnc/pack.py (task 0040): packing and unpacking with the 2-byte first-frame offset at the start of every codeword."""
import random

import pytest

from tnc import airtime, pack


def ax(frames):
    """AX.25 frames -> items of kind 0 (tnc.pack)."""
    return [(pack.KIND_AX25, f) for f in frames]


def frames_of(items):
    """Items -> frames; every item must be of kind 0."""
    assert all(k == pack.KIND_AX25 for k, _ in items)
    return [f for _, f in items]


def _frames(rng, k, lens=None):
    lens = lens or [rng.choice([1, 2, 15, 100, 272, 330, rng.randint(1, 400)]) for _ in range(k)]
    return [bytes(rng.randrange(1, 256) for _ in range(n)) for n in lens]


def _spans(frames, sizes):
    """Independent computation: indices of the codewords every frame (prefix included) touches."""
    bounds = [0]
    for s in sizes:
        bounds.append(bounds[-1] + s - pack.OFFSET_BYTES)
    pos, out = 0, []
    for f in frames:
        a, b = pos, pos + 2 + len(f)
        pos = b
        out.append([i for i in range(len(sizes)) if bounds[i] < b and bounds[i + 1] > a])
    return out


def test_single_small_frame_is_one_codeword_with_offset_zero():
    cws = pack.pack(ax([b"abc"]))
    assert cws == [b"\x00\x00" + b"\x00\x03abc"]
    assert frames_of(pack.unpack(cws)) == [b"abc"]


def test_sizes_follow_frame_v1_split_and_overhead_is_two_bytes_per_codeword():
    frames = [bytes([i]) * 272 for i in range(7)]
    cws = pack.pack(ax(frames))
    n_user = sum(len(c) for c in cws)
    assert [len(c) for c in cws] == airtime.codeword_user_sizes(n_user)
    assert len(cws) == 4
    assert n_user == 7 * 274 + 2 * 4                                  # 0.5 % of 1918 + 8
    assert pack.n_user_for([272] * 7) == n_user


def test_offset_fields_may_add_a_codeword():
    n = pack.n_user_for([494])                                        # 496 stream bytes: with the offset 498 > 496 -> two codewords
    assert len(airtime.codeword_user_sizes(n)) == 2
    cws = pack.pack(ax([bytes(494)]))
    assert len(cws) == 2 and frames_of(pack.unpack(cws)) == [bytes(494)]


def test_offset_values():
    frames = [bytes([1]) * 300, bytes([2]) * 300, bytes([3]) * 10]
    cws = pack.pack(ax(frames))
    offs = [int.from_bytes(c[:2], "big") for c in cws]
    assert offs[0] == 0
    first_len = len(cws[0]) - 2
    assert offs[1] == 604 - first_len                                  # codeword 1 begins inside frame 2; frame 3 starts at stream byte 604
    # a codeword that holds only the middle of a long frame has no start
    cws = pack.pack(ax([bytes(1200)]))
    assert [int.from_bytes(c[:2], "big") for c in cws] == [0, pack.NO_START, pack.NO_START]


def test_round_trip_and_prefix_straddling_a_codeword_boundary():
    rng = random.Random(3)
    for _ in range(200):
        frames = _frames(rng, rng.randint(1, 9))
        assert frames_of(pack.unpack(pack.pack(ax(frames)))) == frames
    # make the 2-byte prefix of the second frame straddle: first frame fills the codeword up to one byte short of its end
    sizes = airtime.codeword_user_sizes(pack.n_user_for([493, 20]))
    first = sizes[0] - 2 - 2 - 1                                       # leaves 1 byte for the next prefix in codeword 0
    frames = [bytes([5]) * first, bytes([6]) * 400]
    cws = pack.pack(ax(frames))
    assert frames_of(pack.unpack(cws)) == frames
    assert frames_of(pack.unpack([cws[0]] + [None] * (len(cws) - 1))) == [frames[0]]        # the frame with the split prefix needs both codewords
    assert frames_of(pack.unpack([None] + cws[1:])) == []


def test_one_codeword_lost_delivers_the_frames_wholly_in_good_codewords():
    frames = [bytes([i + 1]) * 272 for i in range(7)]
    cws = pack.pack(ax(frames))
    spans = _spans(frames, [len(c) for c in cws])
    for lost in range(len(cws)):
        got = frames_of(pack.unpack([None if i == lost else c for i, c in enumerate(cws)]))
        want = [f for f, sp in zip(frames, spans) if lost not in sp]
        assert got == want and 0 < len(got) < 7


def test_every_loss_pattern_matches_the_independent_span_rule():
    rng = random.Random(11)
    for _ in range(600):
        frames = _frames(rng, rng.randint(1, 9))
        cws = pack.pack(ax(frames))
        ok = [rng.random() < 0.7 for _ in cws]
        got = frames_of(pack.unpack([c if o else None for c, o in zip(cws, ok)]))
        want = [f for f, sp in zip(frames, _spans(frames, [len(c) for c in cws])) if all(ok[i] for i in sp)]
        assert got == want


def test_all_codewords_lost_and_garbage_do_not_raise():
    cws = pack.pack(ax([b"x" * 600]))
    assert frames_of(pack.unpack([None] * len(cws))) == []
    assert frames_of(pack.unpack([])) == []
    rng = random.Random(5)
    for _ in range(300):
        garbage = [bytes(rng.randrange(256) for _ in range(rng.randint(0, 60))) if rng.random() < 0.8 else None for _ in range(rng.randint(1, 5))]
        frames_of(pack.unpack(garbage))                                           # must not raise


def test_pack_rejects_empty_frames_and_too_many_codewords():
    with pytest.raises(ValueError):
        pack.pack(ax([b""]))
    with pytest.raises(ValueError):
        pack.pack(ax([bytes(1000)] * 9))                                   # more than 16 codewords


def test_ack_requested_flag_in_codeword_zero_does_not_disturb_the_frames():
    frames = [bytes([i + 1]) * 272 for i in range(7)]
    plain, flagged = pack.pack(ax(frames)), pack.pack(ax(frames), ack=True)
    assert not pack.ack_requested(plain[0]) and pack.ack_requested(flagged[0])
    assert not any(pack.ack_requested(c) for c in flagged[1:])
    assert frames_of(pack.unpack(flagged)) == frames == frames_of(pack.unpack(plain))
    assert [len(c) for c in plain] == [len(c) for c in flagged]
    assert frames_of(pack.unpack([None] + flagged[1:])) == frames_of(pack.unpack([None] + plain[1:]))
    assert not pack.ack_requested(None)
    assert pack.NO_START == 0x7FFF and frames_of(pack.unpack(pack.pack(ax([bytes(1200)]), ack=True))) == [bytes(1200)]


# ------------------------------------------------------------ kind marker (task 0048)
def _pack_before_the_marker(frames):
    """Independent copy of the stream layout before task 0048 (plain 2-byte length, offset rule unchanged): kind 0 must equal it."""
    n_user = pack.n_user_for([len(f) for f in frames])
    stream = b"".join(len(f).to_bytes(2, "big") + f for f in frames)
    starts = [sum(2 + len(g) for g in frames[:i]) for i in range(len(frames))]
    out, pos = [], 0
    for s in airtime.codeword_user_sizes(n_user):
        take = s - 2
        first = next((st - pos for st in starts if pos <= st < pos + take), pack.NO_START)
        out.append(first.to_bytes(2, "big") + stream[pos:pos + take])
        pos += take
    return out


def test_kind_zero_is_byte_identical_to_the_format_before_the_marker():
    rng = random.Random(17)
    for _ in range(300):
        frames = _frames(rng, rng.randint(1, 9))
        assert pack.pack(ax(frames)) == _pack_before_the_marker(frames)
    big = [bytes(7902)]
    assert pack.pack(ax(big)) == _pack_before_the_marker(big)


def test_header_layout():
    assert pack.header(0, 7902) == (7902).to_bytes(2, "big")
    assert pack.header(1, 3) == b"\x20\x03" and pack.header(2, 0x1FFF) == b"\x5f\xff" and pack.header(7, 1) == b"\xe0\x01"
    cws = pack.pack([(pack.KIND_NATIVE, b"abc")])
    assert cws == [b"\x00\x00" + b"\x20\x03abc"]
    for kind, n in ((8, 1), (-1, 1), (0, 0), (0, 8192)):
        with pytest.raises(ValueError):
            pack.header(kind, n)


def test_mixed_kinds_share_a_burst_and_are_separated_on_receive():
    rng = random.Random(23)
    for _ in range(300):
        items = [(rng.choice([0, 0, 1, 2, 5]), f) for f in _frames(rng, rng.randint(1, 9))]
        cws = pack.pack(items)
        assert pack.unpack(cws) == items
        ok = [rng.random() < 0.7 for _ in cws]                         # partial delivery by codeword is unchanged by the kinds
        got = pack.unpack([c if o else None for c, o in zip(cws, ok)])
        frames = [f for _, f in items]
        want = [it for it, sp in zip(items, _spans(frames, [len(c) for c in cws])) if all(ok[i] for i in sp)]
        assert got == want


def test_kind_survives_a_header_that_straddles_codewords():
    for n0 in range(300, 496):                                          # first item that leaves exactly one header byte in codeword 0
        items = [(pack.KIND_NATIVE, bytes([5]) * n0), (pack.KIND_SESSION, bytes([6]) * 400)]
        cws = pack.pack(items)
        if len(cws[0]) - 2 - (2 + n0) == 1:
            break
    else:
        raise AssertionError("no straddling layout found")
    assert pack.unpack(cws) == items
    assert pack.unpack([cws[0]] + [None] * (len(cws) - 1)) == items[:1]


def test_reserved_kinds_are_returned_with_their_kind_so_the_tnc_can_drop_them():
    items = [(0, b"ax25"), (6, b"future"), (1, b"native")]
    assert pack.unpack(pack.pack(items)) == items


def test_cpp_vectors_match_the_code():
    import json
    from pathlib import Path
    doc = json.loads((Path(__file__).resolve().parent.parent / "sim" / "vectors" / "pack" / "vectors.json").read_text())
    assert len(doc["cases"]) >= 10
    for c in doc["cases"]:
        items = [(k, bytes.fromhex(h)) for k, h in c["items"]]
        cws = pack.pack(items, ack=c["ack"])
        assert [x.hex() for x in cws] == c["codewords"], c["name"]
        for lo in c["losses"]:
            got = pack.unpack([x if o else None for x, o in zip(cws, lo["ok"])])
            assert [[k, f.hex()] for k, f in got] == lo["delivered"], c["name"]

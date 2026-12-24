# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Session item vectors (task 0049): the committed file equals what the code makes, items round-trip through the pack layer, bad items are rejected, and the old pack
vectors are untouched by the kind-2 additions (byte-identical regeneration)."""
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "sim"))

import pack_vectors  # noqa: E402
import session_vectors  # noqa: E402
from tnc import pack  # noqa: E402
from tnc import session_wire as W  # noqa: E402


def test_committed_vectors_match_the_code():
    doc = json.loads((REPO / "sim" / "vectors" / "session" / "vectors.json").read_text())
    assert doc == json.loads(json.dumps(session_vectors.build()))


def test_every_item_round_trips_through_parse_and_the_pack_layer():
    for name, it in session_vectors.items():
        t, sid, f = W.parse(it)
        assert W.NAMES[t] and (sid is None) == (t == W.ID), name
        got = pack.unpack(pack.pack([(pack.KIND_SESSION, it)]))
        assert got == [(pack.KIND_SESSION, it)], name


def test_one_burst_with_many_items_and_a_lost_codeword_delivers_the_whole_ones():
    its = [(pack.KIND_SESSION, it) for _, it in list(session_vectors.items())[:11]]
    cws = pack.pack(its, ack=True)
    assert pack.unpack(cws) == its
    if len(cws) > 1:
        assert set(pack.unpack([None] + cws[1:])) <= set(its)


@pytest.mark.parametrize("bad", [b"\x05", b"\x09\x01\x00", b"\x02\x00", b"\x02\x01\x00", b"\x05\x01\x00\x00", b"\x04\x01\x00\x01"])
def test_malformed_items_are_rejected(bad):
    with pytest.raises(ValueError):
        W.parse(bad)


def test_old_pack_vectors_are_byte_identical(tmp_path, monkeypatch):
    before = (REPO / "sim" / "vectors" / "pack" / "vectors.json").read_text()
    monkeypatch.setattr(pack_vectors, "OUT", tmp_path)
    pack_vectors.main()
    assert (tmp_path / "vectors.json").read_text() == before


def test_the_documented_item_sizes():
    assert [len(W.connect_req(1)), len(W.connect_ack(1)), len(W.connect_reject(1)), len(W.disconnect(1, 0)), len(W.data(1, 0, b"x"))] == [2, 2, 3, 5, 5]


def test_the_old_four_byte_connect_request_is_rejected():
    with pytest.raises(ValueError):
        W.parse(b"\x01\x01\x00\x00")

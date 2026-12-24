# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0072 item 4b: the protocol inventory (docs/protocol-inventory.json) covers every key, message field, header field, SETHARDWARE sub-command
and session item type of the code, has one source of truth per quantity and valid echoes. A new key or field without an entry fails here: the
author has to write the quantity and thereby look for a twin (docs/protocol-change-checklist.md)."""
import dataclasses
import json
from collections import Counter, defaultdict
from pathlib import Path

import pytest

from sounder import frame_v1
from tnc import native_wire, server, session_wire

INVENTORY = json.loads((Path(__file__).resolve().parent.parent / "docs" / "protocol-inventory.json").read_text())
ENTRIES = INVENTORY["entries"]
BY_ID = {e["id"]: e for e in ENTRIES}
# native dataclass -> message name used in the entry names
NATIVE_MESSAGES = {native_wire.Send: "SEND", native_wire.Hello: "HELLO_REPLY", native_wire.RxMessage: "RX_MESSAGE",
                   native_wire.TxResult: "TX_RESULT", native_wire.Limits: "LIMITS"}


def names(protocol):
    return {e["name"] for e in ENTRIES if e["protocol"] == protocol}


def covered(protocol, prefix):
    """an entry 'prefix' or 'prefix.<field>' exists in the protocol"""
    return any(n == prefix or n.startswith(prefix + ".") for n in names(protocol))


def test_entry_ids_are_unique_and_consistent():
    assert len(BY_ID) == len(ENTRIES)
    for e in ENTRIES:
        assert e["id"] == f"{e['protocol']}:{e['name']}"
        for key in ("quantity", "direction", "unit", "range", "width_bits", "source_of_truth"):
            assert key in e, (e["id"], key)
        assert e["width_bits"] is None or e["width_bits"] > 0, e["id"]
        assert e["quantity"] == e["quantity"].lower() and " " not in e["quantity"], e["id"]


def test_every_native_settings_key_has_an_entry():
    keys = [n for n in dir(native_wire) if n.startswith("K_") and not n.endswith("_VERSION") and isinstance(getattr(native_wire, n), int)]
    assert len(keys) >= 10
    missing = [k for k in keys if not covered("native", k)]
    assert not missing, f"native settings keys without an inventory entry: {missing}"


def test_every_native_message_field_has_an_entry():
    missing = [f"{msg}.{f.name}" for cls, msg in NATIVE_MESSAGES.items() for f in dataclasses.fields(cls) if f"{msg}.{f.name}" not in names("native")]
    assert not missing, f"native message fields without an inventory entry: {missing}"


def test_every_frame_v1_header_field_has_an_entry():
    missing = [f.name for f in dataclasses.fields(frame_v1.Header) if f"Header.{f.name}" not in names("frame_v1")]
    assert not missing, f"frame v1 header fields without an inventory entry: {missing}"


def test_every_sethardware_subcommand_has_an_entry():
    subs = [n for n in dir(server) if (n.startswith(("SET_", "GET_", "QUERY_")) or n == "HELLO") and isinstance(getattr(server, n), int)
            and getattr(server, n) < 0x80]
    assert len(subs) == 21
    missing = [s for s in subs if not covered("kiss_sethardware", s)]
    assert not missing, f"SETHARDWARE sub-commands without an inventory entry: {missing}"


def test_every_session_item_type_has_an_entry():
    missing = [n for n in session_wire.NAMES.values() if not covered("session", n)]
    assert not missing, f"session item types without an inventory entry: {missing}"


def test_every_entry_is_a_source_or_an_echo_and_not_both():
    for e in ENTRIES:
        if e["source_of_truth"]:
            assert "echo_of" not in e, e["id"]
        else:
            assert e.get("echo_of") and e.get("echo_reason"), f"{e['id']}: an echo needs echo_of and a reason"


def test_no_quantity_has_two_sources_of_truth():
    srcs = defaultdict(list)
    for e in ENTRIES:
        if e["source_of_truth"]:
            srcs[e["quantity"]].append(e["id"])
    twins = {q: ids for q, ids in srcs.items() if len(ids) > 1}
    assert not twins, f"quantities with more than one source_of_truth: {twins}"


def test_every_quantity_has_a_source_of_truth():
    quantities = {e["quantity"] for e in ENTRIES}
    sources = {e["quantity"] for e in ENTRIES if e["source_of_truth"]}
    assert quantities == sources, f"quantities without a source_of_truth: {sorted(quantities - sources)}"


def test_every_echo_names_an_existing_entry_of_the_same_quantity():
    for e in ENTRIES:
        if not e["source_of_truth"]:
            t = BY_ID.get(e["echo_of"])
            assert t is not None, f"{e['id']}: echo_of {e['echo_of']} does not exist"
            assert t["quantity"] == e["quantity"], f"{e['id']}: quantity {e['quantity']} differs from its target {t['quantity']}"
            assert t["source_of_truth"], f"{e['id']}: echo_of {e['echo_of']} must name the source, not another echo"


def test_also_sets_names_existing_entries():
    for e in ENTRIES:
        for t in e.get("also_sets", []):
            assert t in BY_ID, f"{e['id']}: also_sets {t} does not exist"


def test_the_decode_model_key_is_28_bytes_without_a_floor():
    bits = sum(e["width_bits"] for e in ENTRIES if e["name"].startswith("K_DECODE_MODEL."))
    assert bits == 28 * 8
    assert not any("floor" in e["name"] or "floor" in e["quantity"] for e in ENTRIES)


def test_the_doc_string_documents_the_layout():
    assert "source_of_truth" in INVENTORY["doc"] and "echo_of" in INVENTORY["doc"]
    assert Counter(e["protocol"] for e in ENTRIES)["native"] > 50


def test_connect_req_carries_no_ssid_field():
    # task 0094: the SSIDs are the burst's address (byte 19 and the hash), the item is `type`, `sid`
    assert not [e["id"] for e in ENTRIES if e["id"].startswith("session:CONNECT_REQ.") and "ssid" in e["id"]]
    assert session_wire.parse(session_wire.connect_req(7)) == (session_wire.CONNECT_REQ, 7, {})

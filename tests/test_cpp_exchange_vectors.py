# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0093 D: the vector file of the C++ ACK decision (tools/gen_cpp_exchange_vectors.py) is the generator output, covers every rule branch, and
the stated bounds (review package 0093 section D) are those of the hardware profiles."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import gen_cpp_exchange_vectors as G  # noqa: E402


@pytest.fixture(scope="module")
def built():
    return G.build()


def test_committed_file_is_the_generator_output(built):
    assert G.OUT.read_bytes() == json.dumps(built, separators=(",", ":")).encode() + b"\n"


def test_every_status_of_the_rules_is_covered_with_both_answers(built):
    assert set(built["branches"]) == set(G.STATUS_RULE)
    answers = {s for s in built["branches"] if s.startswith("ANSWER")}
    assert answers and set(built["branches"]) - answers
    ssid = [c for c in built["single"] if bytes.fromhex(c["candidate"]["header_hex"])[19] not in (0,)]
    assert any(c["status"].startswith("ANSWER") for c in ssid) and any(not c["status"].startswith("ANSWER") for c in ssid)


def test_divergences_from_run_exchange_are_only_the_two_reported_causes(built):
    assert built["divergences"] == sum(built["divergence_causes"].values()) == 4
    assert all(c.startswith(("no ACK slot", "run_exchange answers every repeat")) for c in built["divergence_causes"])


def test_stated_bounds_of_the_product_profile():
    """Task 0094 C: the late bound is per burst (HwProfile.ack_timeout_for of the product profile), the expiry 4 x (longest burst + its bound).
    No value that depends on k or m is pinned: they are read from the profile, so a margin change needs only a regeneration."""
    assert G.PRODUCT_PROFILE == "pi4_hat150"
    hw = G.hwprofile.PRESETS[G.PRODUCT_PROFILE]
    b = G.bounds()
    p = b["profiles"][G.PRODUCT_PROFILE]["min_ack_delay"]["0.0"]
    head, kb, slow = p["late_ack_bound"]
    m = hw.ack_margin_total_s
    assert head["late_ack_bound_s"] == pytest.approx(0.0532124 + m, abs=1e-6)          # TA + ACK + m: no decode term
    assert head["late_ack_bound_192k"] == round((0.0532124 + m) * 192000)
    assert (kb["mode"], kb["rate"], kb["n_user"]) == (9, 0, 1000)
    assert (slow["mode"], slow["rate"], slow["n_user"]) == (0, 2, 7936)
    for e in (kb, slow):
        t = hw.ack_timeout_for(G.burst_of(e["mode"], e["rate"], e["n_user"]))
        assert e["late_ack_bound_s"] == pytest.approx(t, abs=1e-9) and e["late_ack_bound_192k"] == round(t * 192000)
    assert head["late_ack_bound_s"] < kb["late_ack_bound_s"] < slow["late_ack_bound_s"]
    assert p["answer_expiry_s"] == pytest.approx(4 * (b["longest_burst_s"] + slow["late_ack_bound_s"]), abs=1e-6)
    assert b["longest_burst_s"] == pytest.approx(9.7078, abs=1e-4)


def test_decode_model_is_read_from_the_profile(monkeypatch):
    """k and m (and the coefficients) come from the profile at generation time, not from copies in the generator."""
    from dataclasses import replace
    hw = G.hwprofile.PRESETS[G.PRODUCT_PROFILE]
    d = G.decode_model(hw)
    assert d["margin"] == round(hw.ack_margin_total_s * G.DEVICE_RATE) and d["k"] == hw.ack_ready_k
    assert d["c0"] == pytest.approx(hw.decode_c0_s * G.DEVICE_RATE, rel=1e-8) and d["streaming"] is False
    other = replace(hw, ack_ready_margin_s=0.0125, ack_ready_k=1.25)
    monkeypatch.setitem(G.hwprofile.PRESETS, G.PRODUCT_PROFILE, other)
    st = G.settings(["OE3BBB"])
    assert st["decode"]["margin"] == 2400 and st["decode"]["k"] == 1.25


def test_late_grid_and_decode_grid(built):
    """The 165 cells of the update 81 report: the receiver's own ACK start is inside the bound in every cell (45 of them above the old single
    number 53.21 ms); the decode grid is the 198 cells of the fit."""
    g = built["late_grid"]
    assert len(g) == 165
    assert all(r["own_start_s"] + r["ack_s"] < r["late_bound_s"] for r in g)          # the ACK ENDS inside the sender's time-out (task 0094 C)
    assert sum(r["own_start_s"] > 0.0532124 for r in g) >= 45
    prod = [r for r in built["decode_grid"] if r["profile"] == G.PRODUCT_PROFILE]
    assert len(prod) == 198 and {r["n_user"] for r in prod} == {512, 2048, 7936}
    assert all(abs(r["late_bound"] - r["late_bound_exact"]) <= 0.5 for r in built["decode_grid"])


REFUSAL_OF = {"NO_HEADER": "no_header", "NO_SSID_INVALID": "ssid_invalid", "NO_SOURCE_NOT_ASCII": "source_not_ascii",
              "NO_PAYLOAD_INVALID": "payload_invalid", "NO_PAYLOAD_OVER_CAPACITY": "payload_over_capacity"}


def test_python_receiver_refuses_what_the_vectors_say_the_cpp_refuses(built):
    """Task 0095 B: rx_v1.ack_refusal (the Python side of rule 2) gives, for every single case of the vector file (checked on both sides: the C++
    vector test reads the same file), exactly the cause of the committed status, and None where the committed status is a later rule; ack_for_burst
    counts the cause and returns None."""
    from analysis import rx_v1
    rx_v1.ACK_REFUSED.clear()
    n_refused = 0
    for c in built["single"]:
        raw = bytes.fromhex(c["candidate"]["header_hex"])
        h = G.F.Header.unpack(raw)
        if not c["candidate"]["crc_ok"] or h.type != G.F.TYPE_DATA:
            continue            # rules 1-2 before the address (crc, type) belong to the receiver's CRC check, not to ack_refusal
        want = REFUSAL_OF.get(c["status"])
        assert rx_v1.ack_refusal({"header": h}) == want, c["name"]
        if want:
            n_refused += 1
            assert rx_v1.ack_for_burst({"header": h, "cw_ok": []}) is None
    assert sum(rx_v1.ACK_REFUSED.values()) == n_refused


@pytest.mark.parametrize("name,status", [("mode 11 with a length", "NO_PAYLOAD_INVALID"), ("mode 14 with a length", "NO_PAYLOAD_INVALID"),
                                         ("mode 12 with a length", "NO_PAYLOAD_INVALID"), ("mode 11 with length 0", "NO_PAYLOAD_INVALID"),
                                         ("mode 6 with length 0", "NO_PAYLOAD_INVALID"), ("mode 6 with length 4", "NO_PAYLOAD_INVALID"),
                                         ("mode 6 with length 5 (the smallest payload, accepted)", "NO_FLAG_CLEAR"),
                                         ("mode 10 (the last valid) with a length", "ANSWER_FLAG"),
                                         ("mode 15 with a length is still header-only", "ANSWER_HEADER_ONLY")])
def test_invalid_payload_boundaries_are_in_the_vectors(built, name, status):
    assert {c["name"]: c["status"] for c in built["single"]}[name] == status


def test_header_only_burst_is_not_refused():
    """Mode id 15 with length 0 (the probe and the ACK burst form) is untouched; mode 11 .. 14 and length 0 .. 4 of a ladder mode are refused."""
    from analysis import rx_v1
    F = G.F
    assert rx_v1.ack_refusal({"header": F.Header(source="OE3AAA", dest="OE3BBB")}) is None
    for mode, length in [(m, 300) for m in (11, 12, 13, 14)] + [(6, n) for n in range(5)]:
        assert rx_v1.ack_refusal({"header": F.Header(source="OE3AAA", dest="OE3BBB", mode=mode, length=length)}) == "payload_invalid"
    assert rx_v1.ack_refusal({"header": F.Header(source="OE3AAA", dest="OE3BBB", mode=6, length=5)}) is None

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0097 D.1: the vector file of the C++ ExchangeSender (tools/gen_cpp_exchange_sender_vectors.py) is the generator output and covers the cases the
task lists: first transmission, header or ACK lost, repeats of subsets, retries to the limit, time-out, late ACK, probes, interleaved (noise) ACKs."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import gen_cpp_exchange_sender_vectors as G  # noqa: E402


@pytest.fixture(scope="module")
def built():
    return G.build()


def test_committed_file_is_the_generator_output(built):
    assert G.OUT.read_bytes() == json.dumps(built, separators=(",", ":")).encode() + b"\n"


def test_every_outcome_and_event_is_covered(built):
    assert set(built["statuses"]) >= {"ACKED", "SENT", "GAVE_UP_MISSING", "GAVE_UP_NO_ACK", "GAVE_UP_ACK_LATE", "UNREACHABLE_NO_ACK"}
    assert set(built["events"]) == {"ack", "timeout", "late_ack", "none"}
    assert any(len(s["steps"]) == 4 and s["final"]["status"] == "GAVE_UP_NO_ACK" for s in built["scenarios"])      # retries to the limit
    assert any(bin(st["codeword_mask"]).count("1") < len(s["job"]["codeword_bytes"]) for s in built["scenarios"] for st in s["steps"])   # a subset repeat
    assert any(st.get("noise") for s in built["scenarios"] for st in s["steps"])                                  # interleaved sources


def test_every_scenario_is_run_exchange_consistent(built):
    """The generator asserts, per transmission, that run_exchange's next-start offset equals bound + slack (time-out) or ACK end + TA/2 + slack (ACK)."""
    for s in built["scenarios"]:
        assert s["final"]["transmissions"] == len(s["steps"])
        assert (s["final"]["status"] == "SENT") == (s["steps"][-1]["event"] == "none")

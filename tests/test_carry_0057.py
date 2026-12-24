# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0057 item 4: opt-in options of the carried sample-clock offset (frozen = first burst of a link, drift = clock moves between bursts)."""
from analysis import streaming_rx_0054 as ST
from analysis import streaming_study_0054 as SS
from tests.test_streaming_rx_0054 import _rec

CK = (8, 16, 32)


def _payloads(y, cfg):
    ev, _ = ST.run(y, cfg, 65536)
    return [(b["seq"], b["pay_ok"], bytes(b["payload"])) for b in ST.bursts_of(ev)]


def test_frozen_carry_is_the_grow_schedule_and_stays_empty():
    y = _rec([("QPSK 1/2", 600), ("QPSK 1/2", 600)], esn0=12.0, sfo=30.0)
    c = {"frozen": True}
    assert _payloads(y, ST.StreamConfig(ckpts=CK, carry=c)) == _payloads(y, ST.StreamConfig(ckpts=CK))
    assert c.get("n", 0) == 0


def test_carry_updates_and_drift_shifts_the_history_once_per_burst():
    y = _rec([("QPSK 1/2", 600), ("QPSK 1/2", 600)], esn0=15.0, sfo=30.0)
    c = {}
    ST.run(y, ST.StreamConfig(ckpts=CK, carry=c), 65536)
    assert c["n"] == 2 and abs(c["eps"]) < 100.0
    d = {"eps": 30.0, "n": 1, "drift": 2.0}
    h = ST.F.Header(mode=0, rate=0, length=ST.F.payload_length(600))
    ST.PayloadTracker({"start_f": 3000.0, "start": 3000, "cfo_hz": 0.0}, h, ST.StreamConfig(ckpts=CK, carry=d))
    assert d["eps"] == 28.0
    d = {"drift": 2.0}   # no history yet: no shift
    ST.PayloadTracker({"start_f": 3000.0, "start": 3000, "cfo_hz": 0.0}, h, ST.StreamConfig(ckpts=CK, carry=d))
    assert "eps" not in d


def test_study_receiver_names():
    assert set(SS.CARRY_NAMES) <= set(SS.CONFIGS) and set(SS.DRIFT_PPM) <= set(SS.CARRY_NAMES)

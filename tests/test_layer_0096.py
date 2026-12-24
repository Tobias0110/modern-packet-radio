# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0096 B / C / D: the Python type modem_native.BurstTransceiver (step mode) and its use as the loop's station (sim/iqloop/layer.py).

(i)   a value Python must not send is a ValueError, raised before C++ is called (configuration, settings, burst, buffers);
(ii)  step 1 end to end: a data burst built by one object, fed to another: BURST_RECEIVED then ACK_SENT; the ACK's fields are those of `frame_v1.ack_for` and its
      samples are those of the same header-only burst built by the sender's TX path (bit-identical);
(iii) the three-station case of task 0093 on the layer: -2 sends to -1, only -1 answers (-3 hears it and does not);
(iv)  a full critical event ring is counted and reported by a sticky EVENTS_LOST record, never an abort or a block;
(v)   decision, timing: the ACK starts at max(burst end + max(TA/2, min delay), block end + decode latency).
Needs the release build (`python3 cpp/build.py release`, module cpp/build/native-release-vext/lib/modem_native*.so; $MODEM_NATIVE_DIR); skipped without it.
"""
import glob
import os

import numpy as np
import pytest

from sim.iqloop import layer as L
from sounder import frame_v1 as F
from tnc import callsign as cs

_DIR = os.environ.get("MODEM_NATIVE_DIR", L.DEFAULT_DIR)
pytestmark = pytest.mark.skipif(not glob.glob(os.path.join(_DIR, "modem_native*.so")), reason="modem_native not built (python3 cpp/build.py release)")

RATE = 150000


def _station(call_list, **kw):
    s = L.LayerServer(None, RATE, 1024, 10.0, **kw)
    calls = [(F.address_hash(c), cs.split(c)[0].encode("ascii"), cs.split(c)[1]) for c in call_list]
    s.configure(calls, 4500, 1000, 0, 150000 * 3600)
    return s


def _burst(tx, src, dst, user=b"\x80\x00hello world 0123456789", seq=7):
    base, code = cs.split(src)
    h = dict(type=F.TYPE_DATA, source=base, dest=F.address_hash(dst), seq=seq, sinr=255, src_ssid=code, mode=3, rate=0)
    iq, _, n_core = tx.tx_burst(h, user, True)
    return h, iq


def _feed(rx, iq, lead=30000, tail=60000):
    x = np.concatenate([np.zeros(lead, np.complex64), iq, np.zeros(tail, np.complex64)])
    ev = []
    for a in range(0, len(x) - 1023, 1024):
        ev += rx.rx_feed(x[a:a + 1024])
    return ev


def test_i_value_errors():
    N = L.native()
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="threads")             # "worker" exists since task 0097 C (tests/test_worker_0097.py)
    with pytest.raises(ValueError):
        N.BurstTransceiver(device_rate=44100)
    with pytest.raises(ValueError):
        N.BurstTransceiver(block=3)
    with pytest.raises(ValueError):
        N.BurstTransceiver(scan_ms=float("nan"))
    with pytest.raises(ValueError):
        N.BurstTransceiver(v3b=1)                      # an int is not a bool
    with pytest.raises(TypeError):
        N.BurstTransceiver(no_such_option=1)
    t = N.BurstTransceiver(mode="step")
    with pytest.raises(ValueError):
        t.set_local_calls((1, b"TOOLONGCALL", 0))
    with pytest.raises(ValueError):
        t.set_local_calls((1, b"OE3AAA", 42))          # SSID code above 41
    with pytest.raises(ValueError):
        t.set_local_calls((1, b"OE3AAA", 0), [(1, b"OE3BBB", 0)])      # the same hash twice
    with pytest.raises(ValueError):
        t.set_acks_enabled(1)
    with pytest.raises(ValueError):
        t.set_min_ack_delay(-1)
    with pytest.raises(ValueError):
        t.set_hardware_profile(10, 10, 0)              # answer_expiry zero
    with pytest.raises(ValueError):
        t.step_push_rx(np.zeros(8, np.float32))        # not complex64
    with pytest.raises(ValueError):
        t.step_push_rx(np.zeros((4, 2), np.complex64))
    with pytest.raises(ValueError):
        t.step_pull_tx(-1)
    with pytest.raises(ValueError):
        t.submit_burst(0, b"OE3AAA", 1, 0, 0, 0, 0, True, 11, 0, b"x", 0)           # mode above 10
    with pytest.raises(ValueError):
        t.submit_burst(0, b"OE3AAA", 1, 0, 0, 0, 0, True, 3, 0, b"", 0)             # payload without bytes
    with pytest.raises(ValueError):
        t.submit_burst(0, b"OE3AAA", 1, 0, 0, 0, 0, False, 0, 0, b"x", 0)           # bytes without payload
    with pytest.raises(ValueError):
        t.poll_events(0)


def test_ii_step1_end_to_end():
    a, b = _station(["OE3AAA"]), _station(["OE3BBB"])
    h, iq = _burst(a, "OE3AAA", "OE3BBB")
    ev = _feed(b, iq)
    got = [e for e in ev if e.header_ok and e.type == F.TYPE_DATA]
    assert len(got) == 1 and got[0].status == "PAYLOAD_DECODED" and got[0].user == b"\x80\x00hello world 0123456789"
    assert len(b.acks) == 1
    k = b.acks[0]
    want = F.ack_for(F.Header(source="OE3AAA", seq=7), [True], source="OE3BBB", sinr_db=None if not np.isfinite(got[0].sinr_pay_db) else got[0].sinr_pay_db)
    assert (k["dest"], k["seq"], k["bitmap"]) == (want.dest, want.seq, want.ack) and k["bitmap"] == F.ack_bitmap([True])
    # the ACK's samples are those of the same header-only burst built by a TX path (the Python reference is the 597 TX vectors of the C++ tests)
    ref, _, _ = a.tx_burst(dict(type=F.TYPE_ACK, source="OE3BBB", dest=k["dest"], seq=k["seq"], ack=k["bitmap"], sinr=k["sinr_code"], src_ssid=0), b"", False)
    assert len(ref) == len(k["iq"]) and np.array_equal(ref, k["iq"])
    assert k["start"] >= k["burst_end"] + 2250          # burst end + max(TA/2, min delay); TA 4500 samples, no minimum delay


def test_iii_three_stations():
    one, two, three = (_station([f"OE3TEC-{i}"]) for i in (1, 2, 3))
    _, iq = _burst(two, "OE3TEC-2", "OE3TEC-1", b"\x80\x00two for one")
    ev1, ev3 = _feed(one, iq), _feed(three, iq)
    assert [e.status for e in ev1 if e.header_ok] == ["PAYLOAD_DECODED"] and [e.status for e in ev3 if e.header_ok] == ["PAYLOAD_DECODED"]
    assert len(one.acks) == 1 and three.acks == []
    assert one.acks[0]["dest"] == F.address_hash("OE3TEC-2")
    c3 = three.t.counters()["ack_decisions"]
    assert c3["NO_NOT_ADDRESSED"] == 1 and sum(c3.values()) == 1


def test_iv_critical_ring_overflow_is_counted_not_fatal():
    t = L.native().BurstTransceiver(mode="step", event_critical_capacity=4)
    for i in range(10):
        t.set_acks_enabled(bool(i % 2))               # 10 SETTINGS_APPLIED events (critical), nobody polls
    first = t.poll_events(256)
    again = t.poll_events(256)
    kinds = [e[0] for e in first + again]
    assert kinds.count("settings") == 4
    lost = [e for e in first + again if e[0] == "lost"]
    assert len(lost) == 1 and lost[0][4] == 6          # (kind, producer, first, lost producer, count, last): six events lost
    c = t.counters()
    assert c["events_critical_lost_FACADE"] == 6
    t.set_acks_enabled(True)                          # the layer keeps working
    assert t.poll_events(256)[0][0] == "settings"


def test_v_ack_timing_follows_decode_latency():
    starts = []
    for lat in (0, 3000):
        a, b = _station(["OE3AAA"]), _station(["OE3BBB"])
        h, iq = _burst(a, "OE3AAA", "OE3BBB")
        b.t.step_set_decode_latency(lat)
        _feed(b, iq)
        starts.append(b.acks[0]["start"])
    assert starts[1] >= starts[0] and starts[1] - starts[0] <= 3000


# ------------------------------------------------------------------ the note's decision test through the layer (task 0096 D.2)
def _answer(rx, h_extra, user, probe=False, dst="OE3BBB", twice=False):
    """Feeds one burst to `rx` (built by a fresh sender) and returns (decision names that fired, number of ACKs)."""
    a = _station(["OE3AAA"])
    base, code = cs.split("OE3AAA")
    h = dict(type=F.TYPE_DATA, source=base, dest=F.address_hash(dst) if dst else F.BROADCAST, seq=h_extra.get("seq", 9), sinr=255, src_ssid=code,
             mode=3, rate=0)
    iq, _, _ = a.tx_burst(h, user, not probe)
    before = dict(rx.t.counters()["ack_decisions"])
    _feed(rx, iq)
    if twice:
        _feed(rx, iq)
    after = rx.t.counters()["ack_decisions"]
    return {k: after[k] - before[k] for k in after if after[k] != before[k]}, len(rx.acks)


def test_vi_decision_equals_rxassembly_ack_wanted_and_the_rules():
    from tnc.radio_ack import RxAssembly
    ra = RxAssembly([20])
    # (flag set | flag clear) x decoded codeword 0: the specification says the flag decides
    for flag in (True, False):
        cw0 = (b"\x80" if flag else b"\x00") + b"\x00" + b"hello world 0123456789"
        rx = _station(["OE3BBB"])
        names, n = _answer(rx, {}, cw0)
        assert (n == 1) == ra.ack_wanted(1, codeword0=cw0), (flag, names)
        assert list(names) == (["ANSWER_FLAG"] if flag else ["NO_FLAG_CLEAR"])
    # a probe (header-only data burst) is always answered when header-only answers are on (rule 4), refused when off
    rx = _station(["OE3BBB"])
    names, n = _answer(rx, {}, b"", probe=True)
    assert n == 1 and ra.ack_wanted(1, probe=True) and list(names) == ["ANSWER_HEADER_ONLY"]
    rx = _station(["OE3BBB"])
    rx.t.set_answer_header_only(False)
    names, n = _answer(rx, {}, b"", probe=True)
    assert n == 0 and list(names) == ["NO_HEADER_ONLY_REFUSED"]
    # rule 1: acks off; not addressed; broadcast; repeat of an answered burst
    cw0 = b"\x80\x00hello world 0123456789"
    rx = _station(["OE3BBB"])
    rx.t.set_acks_enabled(False)
    assert _answer(rx, {}, cw0) == ({"NO_ACKS_DISABLED": 1}, 0)
    rx = _station(["OE3CCC"])
    assert _answer(rx, {}, cw0, dst="OE3BBB") == ({"NO_NOT_ADDRESSED": 1}, 0)
    rx = _station(["OE3BBB"])
    assert _answer(rx, {}, cw0, dst=None) == ({"NO_BROADCAST": 1}, 0)
    rx = _station(["OE3BBB"])
    names, n = _answer(rx, {}, cw0, twice=True)
    assert names == {"ANSWER_FLAG": 1, "ANSWER_REPEAT": 1} and n == 2          # "the receiver acknowledges every repeat it sees"

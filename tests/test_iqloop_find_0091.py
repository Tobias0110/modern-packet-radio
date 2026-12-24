# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0091 H.1: `IqEnv._find` gives the burst's verdict from all events of the burst: a decoded event beats an earlier failed one (a duplicate
candidate that split one burst in two), a genuinely failed burst stays failed, a burst whose first event is decoded stops the feed where it always did."""
from types import SimpleNamespace

import numpy as np
import pytest

from sim.iqloop import chip as CH
from sim.iqloop.medium import IqEnv

DATA = 0


class _Stub:
    """A server that reports scripted events: {device sample at which the block ending there reports them: [events]}."""
    up = down = 1
    device_rate = 150000

    def __init__(self, block, scan_ms, script):
        self.block, self.scan_ms, self.script, self.pos = block, scan_ms, script, 0

    def rx_feed(self, x):
        a, self.pos = self.pos, self.pos + len(x)
        out = []
        for at, evs in self.script.items():
            if a < at <= self.pos:
                out += evs
        return out


def _ev(status, ok, start, done, typ=DATA):
    return SimpleNamespace(status=status, header_ok=ok, type=typ, start=start, done_dev=done)


class _W:
    def __init__(self):
        self.counts = {}

    def count(self, k, n=1):
        self.counts[k] = self.counts.get(k, 0) + n


def _run(block, scan_ms, script, first=100_000, end=103_000, limit=400_000):
    srv = _Stub(block, scan_ms, script)
    stn = SimpleNamespace(server=srv, stream=CH.RxStream(srv, 0.0, np.random.default_rng(1), chunk=block))
    env = object.__new__(IqEnv)
    env.w = _W()
    ev = env._find(stn, first, end, limit, lambda e: e.type == DATA)
    return ev, env.w.counts, stn.stream.fed


def test_split_burst_decoded_event_wins():
    """1024-sample blocks: the first candidate fails at once (2 blocks before the burst end), the second decodes the burst later."""
    bad = _ev("HEADER_FAILED", False, 99_500, 102_400)
    good = _ev("PAYLOAD_DECODED", True, 100_180, 106_496)
    ev, counts, fed = _run(1024, 10.0, {102_400: [bad], 106_496: [good]})
    assert ev is good and ev.done_dev == 106_496
    assert fed == 106_496                       # stops in the chunk of the winning event
    assert counts == {"events_failed_same_burst": 1}        # not "unattributed"


def test_genuinely_failed_burst_stays_failed_and_the_feed_stops_at_the_cutoff():
    bad = _ev("HEADER_FAILED", False, 100_000, 102_400)
    ev, counts, fed = _run(1024, 10.0, {102_400: [bad]})
    assert ev is bad and not ev.header_ok
    cutoff = 103_000 + int(2 * 0.010 * 150000) + 1024      # max(done, end) + 2 scan periods + one block
    assert cutoff <= fed < cutoff + 1024 and fed < 400_000
    assert counts == {"events_failed_same_burst": 1}


def test_no_event_feeds_to_the_limit():
    ev, counts, fed = _run(1024, 10.0, {})
    assert ev is None and fed == 400_000 and counts == {}


def test_first_event_decoded_stops_where_it_did_and_other_bursts_events_are_unattributed():
    other = _ev("PAYLOAD_DECODED", True, 10_000, 20_480)         # another burst's event inside the same call
    good = _ev("PAYLOAD_DECODED", True, 100_180, 105_000)
    ev, counts, fed = _run(4096, 10.0, {20_480: [other], 105_000: [good], 200_000: [_ev("PAYLOAD_DECODED", True, 100_100, 200_000)]})
    assert ev is good and fed == 106_496                           # the chunk end after 105_000 (block grid of 4096 from 0: 26 * 4096)
    assert counts == {"events_unattributed": 1}


def test_failed_and_decoded_in_one_chunk_4096():
    """The 4096 block merges the pair or reports both in one call: verdict decoded, feed stopped at that chunk, as before."""
    bad = _ev("HEADER_FAILED", False, 99_800, 106_000)
    good = _ev("PAYLOAD_DECODED", True, 100_180, 106_100)
    ev, counts, fed = _run(4096, 10.0, {106_100: [bad, good]})
    assert ev is good and fed == 106_496 and counts == {"events_failed_same_burst": 1}


def test_two_decoded_events_count_a_finding():
    a = _ev("PAYLOAD_DECODED", True, 100_180, 106_000)
    b = _ev("PAYLOAD_DECODED", True, 100_190, 106_001)
    ev, counts, fed = _run(4096, 10.0, {106_000: [a, b]})
    assert ev is a and counts == {"finding_burst_decoded_twice": 1}


@pytest.fixture(scope="module")
def real_pairs():
    """The real chain (LayerServer), scan 10 ms, 1024-sample blocks, AWGN 30 dB, 20 B mode-10 bursts at 16 block phases: a few of them are split in two
    candidates (the first fails at once, the second decodes). Returns (events per burst of the plain feed, verdicts of `_find` on the same stream)."""
    from sim.iqloop.layer import LayerServer
    p = CH.ChipParams()
    rng = np.random.default_rng(100)
    srv = LayerServer(None, p.device_rate, 1024, 10.0)
    st = CH.RxStream(srv, CH.noise_sigma2(30.0, p.device_rate), np.random.default_rng(101), chunk=1024)
    env = object.__new__(IqEnv)
    env.w = _W()
    stn = SimpleNamespace(server=srv, stream=st)
    out = []
    try:
        for i in range(16):
            h = dict(type=0, source="OE3AAA", dest=0x1234, seq=i, sinr=255, src_ssid=0, mode=10, rate=0)
            iq, _, _ = srv.tx_burst(h, bytes(rng.integers(0, 256, 20, dtype=np.uint8)), True)
            ct, cr = CH.StationClock.draw(rng, p), CH.StationClock.draw(rng, p)
            _, y = CH.apply_link(iq, None, ct, cr, 0.0, p, rng)
            base = ((st.fed + int(0.4 * p.device_rate)) // 1024 + 1) * 1024
            first = st.add(base + int(round(i / 40 * 1024)), y)
            end = first + len(y)
            ev = env._find(stn, first, end, end + int(0.5 * p.device_rate), lambda e: e.type == 0)
            st.feed_until(end + int(0.5 * p.device_rate))        # what else the chain says about this burst (drained so the next one starts clean)
            out.append((ev, i))
    finally:
        srv.close()
    return out, env.w.counts


def test_real_chain_split_burst_gives_one_decoded_verdict(real_pairs):
    out, counts = real_pairs
    assert all(ev is not None and ev.status == "PAYLOAD_DECODED" and ev.seq == i for ev, i in out)
    assert counts.get("events_failed_same_burst", 0) >= 1, "no split burst in this fixed-seed run: the test lost its case"
    assert counts.get("events_unattributed", 0) == 0
    assert counts.get("finding_burst_decoded_twice", 0) == 0

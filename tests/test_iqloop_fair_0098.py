# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0098 F: the C++ sender measured fairly. F.2: the receiver noise of the loop does not depend on how the stream is cut into feeds (counter-based, per absolute
sample); the default 'feed' mode (the published tables) is unchanged. F.1: a feed ends at the next TX event of the server (`next_tx_event`); the layer reports it."""
import numpy as np
import pytest

from sim.iqloop import chip as CH
from sim.iqloop import layer as LY


class _Stub:
    """Records the segments it is fed; next_tx_event as scripted."""
    up = down = 1
    device_rate = 150000
    block = 1024

    def __init__(self, event=1 << 62):
        self.segments, self.event = [], event

    def rx_feed(self, x):
        self.segments.append(np.array(x))
        return []

    def next_tx_event(self):
        return self.event


def _stream(key, **kw):
    return CH.RxStream(_Stub(), 0.01, np.random.default_rng(1), chunk=1024, noise_key=key, **kw)


def _fed(st, cuts):
    """Feeds the stream up to each position of cuts in turn; returns the concatenated samples the server got."""
    for n in cuts:
        st.feed_until(n)
    return np.concatenate(st.server.segments)


def test_noise_per_sample_does_not_depend_on_the_cuts():
    a = _fed(_stream(12345), [20000])
    b = _fed(_stream(12345), [1, 777, 1500, 5000, 5001, 12345, 20000])      # other targets: other segmentations of the same stream
    assert len(a) == len(b) == 20000
    assert np.array_equal(a, b)
    assert not np.array_equal(a, _fed(_stream(12346), [20000]))              # another key: another noise
    assert abs(np.mean(np.abs(a) ** 2) - 0.01) < 0.001                       # variance sigma2 per sample


def test_noise_per_sample_blocks_across_the_fixed_block_size():
    """Samples around a noise block boundary (4096) read the same in one piece and in two."""
    st = _stream(7)
    whole = st.noise(4000, 4200)
    part = np.concatenate([st.noise(4000, 4096), st.noise(4096, 4200)])
    assert np.array_equal(whole, part)
    assert np.array_equal(whole, _stream(7).noise(4000, 4200))


def test_noise_per_feed_default_is_unchanged():
    """Without a key the draws are the generator's, per segment: the sequence of the published tables."""
    st = CH.RxStream(_Stub(), 0.01, np.random.default_rng(5), chunk=1024)
    got = _fed(st, [1024])
    g = np.random.default_rng(5)
    exp = (g.standard_normal(1024) + 1j * g.standard_normal(1024)) * np.sqrt(0.005)
    assert np.allclose(got, exp.astype(np.complex64))


def test_feed_ends_at_the_next_tx_event():
    st = CH.RxStream(_Stub(event=1500), 0.0, np.random.default_rng(1), chunk=4096, split_at_tx_event=True)
    st.feed_until(4096)
    assert [len(s) for s in st.server.segments] == [1500, 2596]
    st2 = CH.RxStream(_Stub(event=1500), 0.0, np.random.default_rng(1), chunk=4096)      # off: one segment
    st2.feed_until(4096)
    assert [len(s) for s in st2.server.segments] == [4096]


@pytest.mark.skipif(not LY.available(), reason="modem_native not built")
def test_layer_next_tx_event_and_cut_does_not_change_the_layer():
    srv = LY.LayerServer(device_rate=150000, block=1024, scan_ms=10.0)
    assert srv.next_tx_event() >= 1 << 62                  # idle: none
    x = _fed(_stream(99), [30000])
    s1 = LY.LayerServer(device_rate=150000, block=1024, scan_ms=10.0)
    s2 = LY.LayerServer(device_rate=150000, block=1024, scan_ms=10.0)
    e1 = s1.rx_feed(x)
    e2 = []
    for a in range(0, len(x), 700):                        # another cut of the same samples
        e2 += s2.rx_feed(x[a:a + 700])
    assert [(e.status, e.start) for e in e1] == [(e.status, e.start) for e in e2]
    assert s1.t.device_counter() == s2.t.device_counter()

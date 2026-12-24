# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Harness checks of the two-modem IQ loop test (task 0086 item D.7). They must pass before any loop table is used.

(i)   pass-through: a 100 kB file arrives byte-identical at every mode of the ladder (slow: `pytest -m slow`; a 20 kB check runs by default);
(ii)  known-answer: identity chip and channel, the 11 modes x 3 rates: decoded header fields and user bytes equal the sent ones;
(iii) timing invariants: no event before its cause, the stream clock never runs backwards, each burst decoded once;
(iv)  ideal receiver: with ideal timing the measured goodput equals the link layer's exchange model (tnc.radiolink, model=True) of the same case;
(v)   a seeded run repeats exactly.
Needs the release build of the extension modem_native (`python3 cpp/build.py release`); skipped without it.
"""
import os

import numpy as np
import pytest

from modem import fec, parallel
from sim.iqloop import layer as L
from sim.iqloop import server as S
from sim.iqloop.run import run_transfer
from sounder import frame_v1 as F

pytestmark = pytest.mark.skipif(not L.available(), reason="modem_native not built (python3 cpp/build.py release)")

REAL_CASE = dict(scenario="ALPINE", esn0_db=25.0, policy="fixed", mode=3, rate=0, size=20_000, seed=5)
IDEAL = dict(timing="ideal", decode="zero", chip=dict(zero_offsets=True, rx_filter_delay_s=0.0))


def _passthrough(mode, size=100_000):
    r = run_transfer(dict(policy="fixed", mode=mode, rate=0, size=size, esn0_db=40.0, seed=3))
    return mode, r["ok"], r["sha_ok"], r["state"]


@pytest.mark.slow
def test_i_passthrough_100kB_every_mode():
    res = parallel.pmap(_passthrough, range(len(fec.MODES)))
    bad = [r for r in res if not (r[1] and r[2])]
    assert not bad, bad


def test_i_passthrough_20kB_corner_modes():
    for m in (0, 5, 10):
        _, ok, sha_ok, state = _passthrough(m, 20_000)
        assert ok and sha_ok, (m, state)


def test_ii_known_answer_11_modes_3_rates():
    rng = np.random.default_rng(7)
    sent, x, at = [], [], 0
    with L.LayerServer(None, 150000, 4096, 100.0) as tx, L.LayerServer(None, 150000, 4096, 100.0) as rx:
        gap = np.zeros(int(0.4 * tx.device_rate), np.complex64)
        for rate in range(3):
            for mode in range(len(fec.MODES)):
                n = int(rng.integers(50, 900))
                user = bytes(rng.integers(0, 256, n, dtype=np.uint8))
                seq = len(sent) * 997 & 0xFFFF
                h = dict(type=F.TYPE_DATA, source="OE3TEC", dest=int(rng.integers(0, 0x10000)), seq=seq, sinr=int(rng.integers(0, 255)), src_ssid=0,
                         mode=mode, rate=rate)
                iq, _, _ = tx.tx_burst(h, user)
                x += [gap, iq]
                sent.append((at + len(gap), h, user))
                at += len(gap) + len(iq)
        ack = dict(type=F.TYPE_ACK, source="OE3BBB", dest=0x1234, seq=4321, ack=0x5A5, sinr=77, src_ssid=0)
        iq, _, _ = tx.tx_burst(ack, b"", has_payload=False)
        x += [gap, iq, gap, gap]
        sent.append((at + len(gap), ack, None))
        ev = rx.rx_feed(np.concatenate(x) + 1e-4 * (rng.standard_normal(at + 3 * len(gap) + len(iq)) + 1j * rng.standard_normal(at + 3 * len(gap) + len(iq))))
        k = rx.up / rx.down
    assert len(ev) == len(sent), [e.status for e in ev]
    lag = np.array([e.start / k - first for (first, _, _), e in zip(sent, ev)])
    # the reported start lags the placed one by the TX proxy + RX adapter + filter delays: a constant (183 device samples = 1.22 ms at 150 kS/s)
    assert np.ptp(lag) < 4 and 0 <= lag.mean() < 0.005 * tx.device_rate, lag
    for (first, h, user), e in zip(sent, ev):
        assert e.header_ok and e.type == h["type"] and e.source == h["source"] and e.dest == h["dest"] and e.seq == h["seq"] and e.sinr == h["sinr"]
        if user is None:
            assert e.status == "HEADER_ONLY" and e.ack == h["ack"]
        else:
            assert e.status == "PAYLOAD_DECODED" and e.mode == h["mode"] and e.rate == h["rate"] and all(e.cw_ok) and e.user == user


@pytest.fixture(scope="module")
def real_run():
    """A real-timing transfer with chip offsets, multipath and noise (the default chip), small enough for the default test run."""
    return run_transfer(REAL_CASE)


def test_iii_timing_invariants(real_run):
    r = real_run
    assert r["ok"], r["state"]
    log = r["iq"]["log"]
    assert log
    t_prev = {}
    for c in log:     # the log is written per direction (a record is flushed at the next transmission of the same station)
        assert c["t"] >= t_prev.get(c["dir"], -1.0) - 1e-12, "link clock ran backwards"
        t_prev[c["dir"]] = c["t"]
        assert c["t_air"] >= c["t"] - 1e-12                                    # on air not before scheduled
        if c.get("t_end_rx") is not None:
            assert c["t_end_rx"] >= c["t_air"]                                   # received end after the start on air
            assert c["t_done"] >= c["t_end_rx"]                                  # decoded after its end arrived
            assert c["t_decoded"] >= c["t_done"]
        if c.get("t_ack_air") is not None:
            assert c["t_req"] >= c["t_decoded"] - 1e-12 or c["t_req"] >= c["t_end_rx"] - 1e-12
            assert c["t_ack_air"] >= c["t_req"] - 1e-12                          # ACK on air not before requested
            if c.get("t_ack_det") is not None:
                assert c["t_ack_det"] >= c["t_ack_end_obs"] - 1e-9                # ACK detected after its end at the sender
    k = F.FS / r["chip"]["device_rate"]
    for name, evs in r["iq"]["events"].items():
        done = [e[6] for e in evs]
        assert done == sorted(done), f"{name}: stream position of events ran backwards"
        for status, header_ok, typ, seq, start, end, done_dev in evs:
            assert end < 0 or end > start
            assert end < 0 or end / k <= done_dev + 1        # known only after its end arrived (core -> device samples)
        # a decoded burst is reported once (a failed header attempt at the same start may repeat: the chain searches again)
        starts = [e[4] for e in evs if e[1]]
        assert len(starts) == len(set(starts)), f"{name}: a burst was decoded twice"
        assert any(e[1] for e in evs)
    assert r["iq"]["counts"].get("finding_burst_decoded_twice", 0) == 0
    assert r["iq"]["conflicts"] == 0


def test_iv_ideal_receiver_matches_the_exchange_model():
    """Ideal timing (every time the model's, zero decode time, no chip offsets) at Es/N0 40 dB in AWGN: the decode outcome is real but loss-free, as
    the model's PER draw at that level; the goodput must then equal the model's exactly (tolerance 1e-9 relative: the only difference left would be
    a loss, which is a finding). Real-timing runs differ from the model on purpose (scan wait, look-ahead, decode time): that is the table."""
    for mode in (0, 10):
        case = dict(policy="fixed", mode=mode, size=20_000, esn0_db=40.0, seed=2)
        iq = run_transfer(dict(case, **IDEAL))
        mo = run_transfer(dict(case, model=True))
        assert iq["ok"] and mo["ok"]
        assert iq["iq"]["counts"].get("cw_lost", 0) == 0
        assert iq["goodput_kbps"] == pytest.approx(mo["goodput_kbps"], rel=1e-9)


def _summary(case):
    r = run_transfer(case)
    return r["goodput_kbps"], r["iq"]["counts"], r["iq"]["events"]


def test_v_seeded_runs_repeat(real_run):
    """Same process and two fresh processes (the file engine's transfer id, the noise, the channel and the clocks are all seeded)."""
    again = run_transfer(REAL_CASE)
    for k in ("seconds", "goodput_kbps", "link_a", "link_b"):
        assert again[k] == real_run[k], k
    assert again["iq"]["counts"] == real_run["iq"]["counts"]
    assert again["iq"]["events"] == real_run["iq"]["events"]
    assert again["iq"]["log"] == real_run["iq"]["log"]
    p1, p2 = parallel.pmap(_summary, [REAL_CASE, REAL_CASE], jobs=2)
    assert p1 == p2 == (real_run["goodput_kbps"], real_run["iq"]["counts"], real_run["iq"]["events"])


def test_status_names_follow_the_cpp_enum():
    """sim/iqloop/server.STATUS_NAMES is the DemodStatus enum of cpp/src/rx/demodulator.h in its order (the status of the layer's burst events; task 0089 A.3)."""
    import re
    text = open(os.path.join(S.REPO, "cpp", "src", "rx", "demodulator.h")).read()
    body = re.search(r"enum class DemodStatus : uint8_t \{(.*?)\};", text, re.S).group(1)
    names = tuple(re.findall(r"^\s*([A-Z_]+),?\s*(?://.*)?$", body, re.M))
    assert names == S.STATUS_NAMES

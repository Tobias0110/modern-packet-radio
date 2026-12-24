# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Hardware profile (task 0053 item 3): presets, JSON, selection by CLI / SETHARDWARE / native SET, QUERY_LIMITS report, no change for protocol."""
import json
import struct

import pytest

from tests.test_tnc_native import client
from tests.test_tnc_native_core import VClock
from tests.test_tnc_server import Client, hw
from tnc import airtime, hwprofile, limits, links, native_wire as W, radio_ack, radiolink, server
from tnc.native import NativeServer


def test_protocol_preset_equals_the_old_constants():
    p = hwprofile.PROTOCOL
    assert p.exchange_overhead_s == airtime.EXCHANGE_OVERHEAD_S == links.EXCHANGE_OVERHEAD_S
    assert p.ta_s == airtime.TA_S and p.ack_s == airtime.ACK_S and p.ack_margin_s == airtime.ACK_MARGIN_S
    assert p.ack_timeout_s == airtime.ACK_TIMEOUT_S
    assert p.min_ack_delay_s == limits.DEFAULT_MIN_ACK_DELAY_S == 0.0
    assert (p.prep_s, p.rx_latency_s) == (0.01, 0.05)
    for d in (0.0, 0.01, 0.045, 0.5):
        assert p.ack_delay_extra_s(d) == airtime.ack_delay_extra_s(d) == airtime.ack_delay_extra_s(d, p)
    assert hwprofile.load(None) is hwprofile.load("protocol") is hwprofile.PROTOCOL


def test_presets():
    assert hwprofile.PRESET_NAMES[:3] == ("protocol", "sdr-dev", "hackrf")                 # append only (task 0054 item 8)
    assert set(hwprofile.PRESET_NAMES) >= {"sdr-dev-stamped", "sdr-dev-burststart", "sdr-dev-stream"}
    s, h = hwprofile.load("sdr-dev"), hwprofile.load("hackrf")
    assert s.measured == ("prep_s",) and all(hasattr(s, f) for f in s.measured)           # only the LBT / build time is still a placeholder

    def strip(x):
        return {k: v for k, v in x.to_dict().items() if k not in ("name", "measured")}

    assert strip(s) == strip(hwprofile.load("sdr-dev-stream"))                              # alias
    assert h.min_ack_delay_s == limits.HACKRF_MIN_ACK_DELAY_S == 0.0595 and h.blind_s == 0.0495 < h.min_ack_delay_s
    with pytest.raises(ValueError):
        hwprofile.load("nonexistent-profile")


def test_json_round_trip_and_custom_file(tmp_path):
    for name in hwprofile.PRESET_NAMES:
        p = hwprofile.load(name)
        assert hwprofile.from_dict(json.loads(p.to_json()), name=name) == p
    f = tmp_path / "mychain.json"
    f.write_text(json.dumps({"ta_s": 0.3, "min_ack_delay_s": 0.1, "tx_latency_s": 0.18}))
    c = hwprofile.load(str(f))
    assert c.name == "mychain" and c.ta_s == 0.3 and c.tx_latency_s == 0.18 and c.ack_s == hwprofile.PROTOCOL.ack_s      # missing fields: protocol
    assert c.ack_timeout_s == pytest.approx(0.3 + hwprofile.PROTOCOL.ack_s + 0.005)
    for bad in ({"nonsense": 1}, {"ta_s": -1}, {"ta_s": 2.0}, {"ta_s": 0.001}, {"ack_s": "x"}):
        f.write_text(json.dumps(bad))
        with pytest.raises(ValueError):
            hwprofile.load(str(f))


def test_exchange_time_hook():
    p, h = hwprofile.PROTOCOL, hwprofile.HACKRF
    # task 0088 A.1, the one definition: exact burst + TA + ACK (14.20 + 39.01 ms), never the former 90 ms (header counted twice)
    ex = airtime.TA_S + airtime.ACK_S
    assert ex == pytest.approx(0.0532124, abs=1e-7) and airtime.ACK_S == pytest.approx(276 / 7075, rel=1e-15)
    assert p.exchange_overhead_s == ex and p.exchange_overhead_s - p.ta_s - p.ack_s == 0.0
    assert p.exchange_time_s(0.5) == pytest.approx(0.5 + ex, rel=1e-15)
    assert h.exchange_time_s(0.5) == pytest.approx(0.5 + ex + airtime.ack_delay_extra_s(0.0595), rel=1e-15)          # 52.4 ms extra (task 0047)
    assert p.goodput_kbps(250, 0.2) == pytest.approx(8 * 250 / (0.2 + ex) / 1e3, rel=1e-15)
    with pytest.raises(ValueError):
        hwprofile.from_dict({"exchange_overhead_s": 0.090})          # derived, not a setting


class _Env:
    def __init__(self, ack):
        self.ack = ack

    def hdr_ok(self, *a):
        return True

    def cw_ok(self, opt, n, t, d):
        return [True] * n

    def ack_ok(self, t, h):
        return self.ack

    def report(self, t):
        return 10.0


def test_hackrf_changes_ack_time_out_as_expected():
    extra = hwprofile.HACKRF.ack_delay_extra_s()
    assert extra == pytest.approx(0.0595 - airtime.TA_S / 2)
    for ack, base in ((True, airtime.TA_S + airtime.ACK_S), (False, airtime.ACK_TIMEOUT_S)):
        for name, want in (("protocol", base), ("hackrf", base + extra)):
            a, _ = radiolink.radio_pair(clock=lambda: 0.0, lossless=True, hw=name, mode=0, rate=0)
            a.send(b"y" * 50, "OE3BBB")
            burst = a.agg.build(0.0, until=0.0)
            burst.ack_requested = True
            out = radio_ack.run_exchange(burst, 0.0, _Env(ack), None, retry_max=0, min_ack_delay_s=a.min_ack_delay_s, hw=a.hw)
            assert out.t_end - out.attempts[0][1] == pytest.approx(want), (ack, name)


def test_default_hw_argument_changes_nothing():
    res = []
    for h in (None, "protocol"):
        a, _ = radiolink.radio_pair(snr_db=40.0, fd_hz=0, mode=0, rate=0, clock=lambda: 0.0, lossless=True, hw=h)
        a.send(b"x" * 100, "OE3BBB")
        a.medium.advance(10.0)
        res.append([(r.t_start, r.t_end) for r in a.results])
    assert res[0] == res[1] and res[0]


def test_medium_and_link_take_the_profile():
    a, b = radiolink.radio_pair(hw="hackrf")
    assert a.hw is b.hw is a.medium.hw is hwprofile.HACKRF and a.min_ack_delay_s == b.min_ack_delay_s == 0.0595
    a, b = radiolink.radio_pair()
    assert a.hw is hwprofile.PROTOCOL and a.medium.prep_s == 0.01 and a.medium.rx_latency_s == 0.05 and a.min_ack_delay_s == 0.0
    a.set_hw_profile("hackrf")
    assert b.hw is hwprofile.HACKRF and b.min_ack_delay_s == 0.0595 and b.env.hw is hwprofile.HACKRF
    a.set_min_ack_delay(0.02)                                                            # a later setting overrides the profile's value
    assert a.min_ack_delay_s == 0.02


def test_sethardware_selects_and_reports_the_profile():
    link = radiolink.radio_pair(clock=VClock())[0]
    s = server.TncServer(link, port=0, poll_s=0.002).start()
    try:
        c = Client(s.port)
        assert (server.SET_HW_PROFILE, server.GET_HW_PROFILE) == (0x13, 0x14)
        assert hw(c, server.GET_HW_PROFILE) == b"\0protocol"
        assert hw(c, server.SET_HW_PROFILE, *b"hackrf") == bytes([0])
        assert hw(c, server.GET_HW_PROFILE) == b"\0hackrf" and link.hw is hwprofile.HACKRF and link.min_ack_delay_s == 0.0595
        assert hw(c, server.GET_MIN_ACK_DELAY) == bytes([0, 0, 60])
        assert hw(c, server.SET_HW_PROFILE, *b"/etc/passwd") == bytes([1]) and hw(c, server.SET_HW_PROFILE, *b"nope") == bytes([1])
        assert link.hw is hwprofile.HACKRF
        assert hw(c, server.QUERY_LIMITS)[1:5] == (7936).to_bytes(2, "big") + (3000).to_bytes(2, "big")      # layout unchanged
    finally:
        s.stop()


def test_native_set_and_query_limits_report_the_profile():
    a, b = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=VClock(), mode=10, rate=0)
    srv = NativeServer(a, port=0, poll_s=0.002).start()
    try:
        with client(srv) as c:
            assert c.query_limits().hw_profile == "protocol" and c.get_hw_profile() == "protocol"
            assert c.set_hw_profile("hackrf") and c.get_hw_profile() == "hackrf"
            lim = c.query_limits()
            assert lim.hw_profile == "hackrf" and lim.min_ack_delay_ms == 60
            assert not c.set_hw_profile("nope") and not c.set_hw_profile("/etc/passwd") and c.get_hw_profile() == "hackrf"
    finally:
        srv.stop()


def test_limits_frame_layout():
    """Task 0073 (N1, N2): LIMITS without queue_limit; hw_profile (task 0053) is a plain field of the released version 1."""
    payload = W.pack_limits(W.Limits(7902, 7936, 3000, 45, 0, "hackrf"))[4:]
    assert payload[:struct.calcsize(">HHHHI")] == struct.pack(">HHHHI", 7902, 7936, 3000, 45, 0)
    assert W.unpack_limits(payload).hw_profile == "hackrf"
    with pytest.raises(W.ProtocolError):
        W.unpack_limits(struct.pack(">HHHHI", 7902, 7936, 3000, 0, 0))                    # the profile name is not optional any more


def test_cli_hw_profile(tmp_path, monkeypatch):
    seen = {}

    def fake_start(self, *a, **k):
        seen["link"] = self.link
        raise KeyboardInterrupt

    monkeypatch.setattr(server.TncServer, "start", fake_start)
    f = tmp_path / "c.json"
    f.write_text(json.dumps({"min_ack_delay_s": 0.2}))
    for arg, want_hw, want_delay in (("hackrf", "hackrf", 0.0595), (str(f), "c", 0.2), ("protocol", "protocol", 0.0)):
        seen.clear()
        try:
            server.main(["--backend", "radio", "--port", "0", "--hw-profile", arg])
        except KeyboardInterrupt:
            pass
        assert seen["link"].hw.name == want_hw and seen["link"].min_ack_delay_s == want_delay
    with pytest.raises(SystemExit):
        server.main(["--backend", "radio", "--hw-profile", "nope"])

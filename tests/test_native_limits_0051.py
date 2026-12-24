# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0051 item 1(c): the native message limit in automatic mode (2414 B with the defaults), QUERY_LIMITS after a mode change, the client
helper, STATUS SETTING_CHANGED, and the K_PROFILE codes (0 fixed, 1 mobile, 2 auto, 0xFF legacy)."""
import socket

from tests.test_tnc_native import wait_for
from tests.test_tnc_native_core import VClock
from tnc import kiss, radiolink, server
from tnc import native_wire as W
from tnc.native import NativeService
from tnc.native_client import NativeClient


def test_limit_in_automatic_mode_is_refused_too_long_and_follows_the_mode():
    vc = VClock()
    a, _ = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=vc)               # automatic mode, default burst limits
    ks = server.TncServer(a, port=0, poll_s=0.002, native=NativeService(a, port=0, poll_s=0.002)).start()
    try:
        with socket.create_connection(("127.0.0.1", ks.port), timeout=3) as sk, NativeClient.connect("127.0.0.1", ks.native.port, "t", timeout=3) as c:
            c.subscribe(1 << W.EV_SETTING_CHANGED)
            assert c.max_message_length() == c.query_limits().max_frame == 2414 == a.max_frame        # automatic: the slowest (base) mode fits
            too_long, fits = c.send_nowait("OE3BBB", b"x" * 2415), c.send_nowait("OE3BBB", b"y" * 2414)
            r = c.wait_result(too_long, 3)
            assert r.name == "refused" and r.reason == W.R_TOO_LONG
            assert wait_for(lambda: a.queued_bytes() == 2414)                                        # the one at the limit was accepted
            sk.sendall(kiss.encode(bytes([server.SET_MODE, 10, 0]), 0, kiss.CMD_SETHARDWARE))        # KISS side fixes 64-QAM 5/6 ...
            assert c.events.get(timeout=3)[:2] == (W.EV_SETTING_CHANGED, W.K_MODE)                   # ... the native client is told
            assert c.max_message_length() == a.max_frame == 7902                                      # the limit is queried again, not cached
            assert c.set_mode(None, None) and c.max_message_length() == 2414                         # back to automatic
            assert c.set_burst_bytes(2048) and c.max_message_length() == a.max_frame <= 2048 - 4
            vc.t = 10.0
            assert c.wait_result(fits, 3).name in ("delivered", "failed", "sent")
    finally:
        ks.stop()


def test_native_profile_codes():
    a, _ = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=VClock())
    srv = NativeService(a, port=0, poll_s=0.002)
    ks = server.TncServer(a, port=0, poll_s=0.002, native=srv).start()
    try:
        with NativeClient.connect("127.0.0.1", ks.native.port, "t", timeout=3) as c:
            assert W.PROFILES == ("fixed", "mobile", "auto") and W.PROFILE_LEGACY == 0xFF
            assert c.get(W.K_PROFILE) == (W.S_OK, bytes([2]))                                         # default: auto
            for code, name in ((0, "fixed"), (1, "mobile"), (0xFF, "legacy"), (2, "auto")):
                assert c.set(W.K_PROFILE, bytes([code]))[0] == W.S_OK and a.profile == name and c.get(W.K_PROFILE)[1] == bytes([code])
            assert c.set(W.K_PROFILE, bytes([3]))[0] == W.S_BAD_ARGS and c.get(W.K_PROFILE)[1] == bytes([2])
    finally:
        ks.stop()

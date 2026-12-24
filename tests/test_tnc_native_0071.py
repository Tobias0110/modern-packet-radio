# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0071 item 3: K_DECODE_MODEL, h3 presets through K_HW_PROFILE (task 0073: native protocol version 1; the 1-dev / 2-dev session logic is gone)."""
import pytest

from tests.test_tnc_native import client
from tests.test_tnc_native_core import VClock
from tnc import hwprofile, limits, native_wire as W, radiolink
from tnc.native import NativeServer

EXAMPLE_HEX = "0057e4000005b4f0000010cc00001bbc00003192000003e800002710"
MODEL = (0.00576, 3.74e-7, (4.3e-6, 7.1e-6, 12.69e-6), 1.0, 0.010)


@pytest.fixture
def srv():
    a, b = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=VClock(), mode=10, rate=0)
    s = NativeServer(a, port=0, poll_s=0.002).start()
    yield s
    s.stop()


def approx_model(got, want):
    assert got[0] == pytest.approx(want[0], abs=1e-9) and got[1] == pytest.approx(want[1], abs=1e-12)
    assert got[2] == pytest.approx(want[2], abs=1e-9) and got[3] == pytest.approx(want[3], abs=1e-3) and got[4] == pytest.approx(want[4], abs=1e-6)


def test_wire_codec_and_the_documented_example():
    assert (W.VERSION, W.K_DECODE_MODEL) == (1, 10) and not hasattr(W, "K_DECODE_MODEL_VERSION")
    v = W.pack_decode_model(*MODEL)
    assert len(v) == 28
    approx_model(W.unpack_decode_model(v), MODEL)
    # example of docs/native-protocol.md: c0 5.76 ms, c1 0.374 us, c2 4.30 / 7.10 / 12.69 us, k 1.0, m 10 ms (7 x u32, no floor field since task 0072)
    assert v.hex() == EXAMPLE_HEX
    assert W.pack_set(W.K_DECODE_MODEL, v).hex() == "0400001d" + "0a" + EXAMPLE_HEX                                  # docs/native-protocol.md section 6
    with pytest.raises(W.ProtocolError):
        W.unpack_decode_model(v[:-1])
    with pytest.raises(W.ProtocolError):
        W.pack_decode_model(0, 0, (0, 0), 0, 0)
    with pytest.raises(W.ProtocolError):
        W.unpack_decode_model(v + b"\0" * 4)                                                                 # the old 32-byte form is refused
    with pytest.raises(TypeError):
        W.pack_decode_model(0, 0, (0, 0, 0), 0, 0, 0.0)                                                   # no floor argument
    assert not hasattr(W, "FLOOR_DEFAULT")


def test_round_trip_range_and_hw_profile_presets(srv):
    link = srv.link
    with client(srv) as c:
        assert c.info.version == 1 and not hasattr(c.info, "server_version")
        approx_model(c.get_decode_model(), (0.0, 0.0, (0.0, 0.0, 0.0), 0.0, 0.005))              # protocol: no model, m = ack_margin_s
        assert c.set_decode_model(*MODEL[:5])
        approx_model(c.get_decode_model(), MODEL)
        h = link.hw
        assert h.name == "custom" and h.decode_c0_s == pytest.approx(0.00576) and h.ack_ready_margin_s == pytest.approx(0.010)
        assert not hasattr(h, "ack_floor_s") and h.ack_floor == pytest.approx(h.ta_s / 2)
        assert c.get_hw_profile() == "custom" and c.query_limits().hw_profile == "custom"
        assert c.set_decode_model(0.0, 0.0, (0, 0, 0), 4.0, 0.05)                                  # the upper limits of k and m
        approx_model(c.get_decode_model(), (0.0, 0.0, (0, 0, 0), 4.0, 0.05))
        keep = c.get_decode_model()
        for bad in ((0.0501, 0, (0, 0, 0), 1.0, 0.01), (0, 10.1e-6, (0, 0, 0), 1.0, 0.01), (0, 0, (101e-6, 0, 0), 1.0, 0.01), (0, 0, (0, 0, 0), 4.01, 0.01),
                    (0, 0, (0, 0, 0), 1.0, 0.0501)):
            assert not c.set_decode_model(*bad), bad
        with pytest.raises(TypeError):
            c.set_decode_model(0, 0, (0, 0, 0), 1.0, 0.01, 0.1)                                          # no floor argument
        assert c.get_decode_model() == keep                                                              # nothing changed
        assert c.set(W.K_DECODE_MODEL, b"\0" * 27)[0] == W.S_BAD_ARGS and c.set(W.K_DECODE_MODEL, b"\0" * 29)[0] == W.S_BAD_ARGS
        assert c.set(W.K_DECODE_MODEL, b"\0" * 32)[0] == W.S_BAD_ARGS                                  # the old 32-byte form (with floor)
        assert c.set(W.K_DECODE_MODEL, b"\xff" * 28)[0] == W.S_BAD_ARGS                                  # all fields out of range
        for name in ("h3_batch_neon", "h3_batch_scalar", "h3_streaming"):
            assert c.set_hw_profile(name) and c.get_hw_profile() == name and link.hw is hwprofile.PRESETS[name]
            got = c.get_decode_model()
            assert got[0] == pytest.approx(link.hw.decode_c0_s, abs=1e-9) and got[3] == 1.0 and got[4] == pytest.approx(0.010)
        assert c.set_hw_profile("h3_unknown_peer") and c.get_hw_profile() == "h3_unknown_peer" and c.get_decode_model()[3] == 1.5      # task 0073: k 1.5
        assert c.set_hw_profile("protocol") and c.get_decode_model()[0] == 0.0 and c.get_decode_model()[4] == pytest.approx(0.005)
        assert not c.set_hw_profile("custom") and not c.set_hw_profile("nope")
        assert c.set_min_ack_delay(0.045) and link.min_ack_delay_s == pytest.approx(0.045)               # still the extra floor
        assert c.set_decode_model(*MODEL[:5]) and link.min_ack_delay_s == pytest.approx(0.045)           # a model change keeps the ACK-delay setting
        assert c.query_limits().min_ack_delay_ms == 45


def test_the_decode_model_key_is_always_there_and_other_settings_still_work(srv):
    """Task 0073: no 1-dev session any more; key 10 answers on every session, the older settings are independent of it."""
    with client(srv) as c:
        assert c.get(W.K_DECODE_MODEL)[0] == W.S_OK and srv.link.hw is hwprofile.PROTOCOL
        assert c.set_min_ack_delay(0.045) and srv.link.min_ack_delay_s == pytest.approx(0.045)
        assert c.set_hw_profile("hackrf") and c.get_hw_profile() == "hackrf" and c.query_limits().min_ack_delay_ms == 60
        assert c.set_hw_profile("h3_batch_scalar") and srv.link.hw is hwprofile.H3_BATCH_SCALAR
        assert c.set_mode(10, 0) and c.get_mode() == (10, 0)


def test_limits_module_constants_match_the_task():
    assert limits.DECODE_C0_RANGE_S == (0.0, 0.05) and limits.DECODE_C1_RANGE_S == (0.0, 10e-6) and limits.DECODE_C2_RANGE_S == (0.0, 100e-6)
    assert limits.ACK_READY_K_RANGE == (0.0, 4.0) and limits.ACK_READY_MARGIN_RANGE_S == (0.0, 0.05)

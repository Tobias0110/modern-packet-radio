# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0071 items 1, 2, 4: HwProfile decode model, ACK as soon as ready in run_exchange, duplicates, consistency with the task-0069 simulation."""
import hashlib
from dataclasses import replace

import pytest

from analysis import ack_ready_check_0071 as C, ack_ready_sim_0069 as A, decode_model_0069 as D
from tests.test_tnc_radio_ack import Script, frames_of, make_burst
from tnc import airtime, hwprofile, limits, pack, radiolink
from tnc.radio_ack import ACKED, GAVE_UP, RxAssembly, run_exchange

NEON, SCALAR, STREAM, PROTO = hwprofile.H3_BATCH_NEON, hwprofile.H3_BATCH_SCALAR, hwprofile.H3_STREAMING, hwprofile.PROTOCOL


# ------------------------------------------------------------------ item 1: fields, presets, limits
def test_presets_are_registered_and_valid():
    assert hwprofile.PRESET_NAMES[:6] == ("protocol", "sdr-dev", "hackrf", "sdr-dev-stamped", "sdr-dev-burststart", "sdr-dev-stream")    # append only
    assert hwprofile.PRESET_NAMES[6:10] == ("h3_batch_neon", "h3_batch_scalar", "h3_streaming", "h3_unknown_peer")             # append only: the Pi presets follow (task 0080)
    assert hwprofile.PRESET_NAMES[10:] == ("pi4_batch_neon", "pi4_batch_scalar", "pi4_unknown_peer", "pi4_hat150") and hwprofile.UNKNOWN_PEER_PRESET == "pi4_unknown_peer"
    for n in hwprofile.PRESET_NAMES:
        hwprofile.load(n).validate()
    for p in (NEON, SCALAR, STREAM):
        assert (p.ack_ready_k, p.ack_ready_margin_s, p.ack_floor, p.min_ack_delay_s) == (1.0, 0.010, PROTO.ta_s / 2, 0.0)
        assert p.ta_s == PROTO.ta_s and p.exchange_overhead_s == PROTO.exchange_overhead_s and p.has_decode_model
    assert not PROTO.has_decode_model and PROTO.decode_c2_s_per_symbol == (0.0, 0.0, 0.0) and not hasattr(PROTO, "ack_floor_s") and PROTO.ack_ready_margin_s is None


@pytest.mark.parametrize("preset,variant,payload", [(C.HIST_NEON, "neon", "batch"), (C.HIST_SCALAR, "scalar", "batch"), (STREAM, "neon", "streaming")])
def test_preset_values_are_the_fits_of_the_decode_model(preset, variant, payload):
    """The numbers of the presets of tasks 0071-0075 (frozen as C.HIST_*; streaming still the preset) are decode_model_0069.fit_coeffs per symbol rate (c0 + the 4.04 ms chain of
    ack_ready_sim_0069). h3_batch_neon / h3_batch_scalar carry the pinned board fit since task 0076 item 7: tests/test_decode_model_0076.py."""
    fits = [D.fit_coeffs(variant, payload, (r,), False) for r in range(3)]
    assert preset.decode_c0_s == pytest.approx(fits[0]["c0"] + A.CHAIN_S, rel=2e-4)
    assert preset.decode_c1_s_per_bit == pytest.approx(fits[0]["c1"], rel=2e-4)
    assert list(preset.decode_c2_s_per_symbol) == pytest.approx([f["c2"] for f in fits], rel=2e-4)
    assert preset.decode_streaming == (payload == "streaming")


def test_report_numbers():
    """The 0069 report numbers (frozen HIST_*); the presets since task 0076 item 7: tests/test_decode_model_0076.py."""
    assert (C.HIST_NEON.decode_c0_s, C.HIST_NEON.decode_c1_s_per_bit) == pytest.approx((5.76e-3, 0.374e-6), abs=0.005e-3)
    assert [round(x * 1e6, 2) for x in C.HIST_NEON.decode_c2_s_per_symbol] == [4.30, 7.10, 12.69]
    assert (C.HIST_SCALAR.decode_c0_s, C.HIST_SCALAR.decode_c1_s_per_bit) == pytest.approx((6.03e-3, 1.426e-6), abs=0.005e-3)


@pytest.mark.parametrize("preset,variant", [(C.HIST_NEON, "neon"), (C.HIST_SCALAR, "scalar")])
def test_decode_ready_and_timeout_equal_the_sim_model(preset, variant):
    for mode, rate in ((0, 0), (6, 0), (10, 0), (10, 1), (10, 2)):
        for n in (250, 2048, A.cap_bytes(mode, rate)):
            b = C.fake_burst(mode, rate, n)
            assert preset.decode_ready_s(mode, rate, n) == pytest.approx(A.f_fit_s(mode, rate, n, variant), abs=2e-4)      # fit residual and rounding of the preset
            assert preset.ack_timeout_for(b) == pytest.approx(A.Policy("A", k=1.0, m=0.010, variant=variant).timeout_s(mode, rate, n), abs=5e-4)


def test_streaming_preset_counts_the_tail_codeword():
    w = D.work(10, 0, 7936)
    want = D.predict(D.fit_coeffs("neon", "streaming", (0,), False), 8 * w["tail_bytes"], w["tail_syms"]) + A.CHAIN_S
    assert STREAM.decode_ready_s(10, 0, 7936) == pytest.approx(want, abs=1e-5) and STREAM.decode_ready_s(10, 0, 7936) < 0.008
    assert STREAM.ack_timeout_for(C.fake_burst(10, 0, 7936)) == pytest.approx(PROTO.ta_s + PROTO.ack_s + 0.010 + max(0, 2 * want - PROTO.ta_s / 2), abs=1e-5)


def test_formula_of_the_task():
    """ack_timeout_for = TA + ACK + m + max(0, f (1 + k) - TA/2)."""
    p = replace(NEON, ack_ready_k=0.5, ack_ready_margin_s=0.020)
    b = C.fake_burst(10, 0, 7936)
    f = p.decode_ready_s(10, 0, 7936)
    assert p.ack_timeout_for(b) == pytest.approx(p.ta_s + p.ack_s + 0.020 + f * 1.5 - p.ta_s / 2, rel=1e-12)
    tiny = replace(p, decode_c0_s=0.001, decode_c1_s_per_bit=0.0, decode_c2_s_per_symbol=(0.0, 0.0, 0.0))     # f (1 + k) below TA/2: the floor wins
    assert tiny.ack_timeout_for(b) == pytest.approx(tiny.ta_s + tiny.ack_s + 0.020, rel=1e-12)
    assert replace(NEON, min_ack_delay_s=1.5).ack_timeout_for(b) == pytest.approx(NEON.ta_s + NEON.ack_s + 0.010 + 1.5 - NEON.ta_s / 2, rel=1e-12)   # min_ack_delay_s is an extra floor


def test_limits_and_validation():
    assert limits.check_decode_model(0.05, 10e-6, (100e-6,) * 3, 4.0, 0.05) == (0.05, 10e-6, (100e-6,) * 3, 4.0, 0.05)
    assert not hasattr(limits, "ACK_FLOOR_RANGE_S")
    good = (0.01, 1e-6, (1e-6,) * 3, 1.0, 0.01)
    for i, bad in ((0, 0.0501), (0, -1e-9), (1, 10.1e-6), (2, (101e-6, 0, 0)), (2, (0, 0)), (3, 4.01), (4, 0.0501), (0, True)):
        a = list(good)
        a[i] = bad
        with pytest.raises(ValueError):
            limits.check_decode_model(*a)
    with pytest.raises(TypeError):
        limits.check_decode_model(*good, 0.1)                                                            # no floor argument since task 0072
    for field, bad in (("decode_c0_s", 0.06), ("decode_c1_s_per_bit", 1e-4), ("decode_c2_s_per_symbol", (1e-3, 0, 0)), ("decode_c2_s_per_symbol", (0, 0)),
                       ("ack_ready_k", 5.0), ("ack_ready_margin_s", 0.06), ("decode_streaming", 1)):
        with pytest.raises(ValueError):
            hwprofile.from_dict({field: bad})
    p = hwprofile.from_dict({"decode_c2_s_per_symbol": [1e-6, 2e-6, 3e-6], })              # JSON gives lists
    assert p.decode_c2_s_per_symbol == (1e-6, 2e-6, 3e-6) and p.ack_floor == p.ta_s / 2
    with pytest.raises(ValueError, match="ack_floor_s"):                                                # removed in task 0072: an unknown name
        hwprofile.from_dict({"ack_floor_s": 0.02})
    for n in hwprofile.PRESET_NAMES:
        assert hwprofile.from_dict(__import__("json").loads(hwprofile.load(n).to_json()), name=n) == hwprofile.load(n)


# ------------------------------------------------------------------ PROTOCOL stays numerically identical
def test_protocol_formulas_unchanged_for_zero_coefficients():
    b = C.fake_burst(10, 0, 7936)
    for p in (PROTO, hwprofile.HACKRF, hwprofile.SDR_DEV):
        for d in (None, 0.0, 0.0071, 0.01, 0.045, 0.0595, 0.09, 0.5):
            dd = p.min_ack_delay_s if d is None else d
            old_extra = max(0.0, dd - p.ta_s / 2)
            assert p.ack_delay_extra_s(d) == old_extra == airtime.ack_delay_extra_s(dd, p)
            assert p.ack_timeout_for(b, min_ack_delay_s=d) == p.ack_timeout_s + old_extra and p.ack_timeout_for(None, min_ack_delay_s=d) == p.ack_timeout_s + old_extra
            assert p.exchange_time_s(0.5, d) == 0.5 + p.exchange_overhead_s + old_extra
    assert PROTO.ack_timeout_s == airtime.ACK_TIMEOUT_S == PROTO.ta_s + PROTO.ack_s + PROTO.ack_margin_s


# SHA-256 of the exchange results (t_end, t_deliver, air time, counts, status) of 6 loss scripts x 6 minimum ACK delays x 4 presets, computed with the code of
# commit 15b2cd6 (before task 0071): the new code must give the same bytes. Task 0088 changed the constants on purpose (ACK 39.049 -> 39.011 ms, the
# exact tails 8 / 7075 + 8 / payload rate in airtime.burst_s): the hash was recomputed then (3cf6cf84...c07a675 before); the run_exchange code is unchanged.
GOLDEN_SWEEP = "7d6516e9156f9904363cbdb197afadc8c7ff99eb696a8a30dd4e7adf77a8d8ff"
SCRIPTS = [dict(), dict(cw=[[True, False, True, True]]), dict(ack=[False]), dict(hdr=[False]), dict(cw=[[False, False, True, True], [True, False]], ack=[True, False]),
           dict(ack=[False] * 5)]


def test_run_exchange_is_bit_identical_to_before_for_the_old_presets():
    out = []
    for hw in ("protocol", "hackrf", "sdr-dev", "sdr-dev-stamped"):
        for d in (0.0, 0.01, 0.045, 0.0595, 0.09, 0.5):
            for sc in SCRIPTS:
                b, _ = make_burst()
                o = run_exchange(b, 1.0, Script(**sc), min_ack_delay_s=d, hw=hwprofile.load(hw))
                out.append((hw, d, o.t_end, o.t_deliver, o.air_s, o.bursts, o.ack_bursts, o.result.status))
    assert hashlib.sha256(repr(out).encode()).hexdigest() == GOLDEN_SWEEP


# ------------------------------------------------------------------ item 2: ACK slot at the ready time, late ACK = lost ACK, duplicates once
def test_ack_slot_moves_to_the_ready_time():
    b, _ = make_burst()                                                       # 4 codewords, 64-QAM 5/6, 28.3 ksym/s
    r = NEON.decode_ready_s(b.opt.mode, b.opt.rate, b.n_user)
    assert r > PROTO.ta_s / 2
    o = run_exchange(b, 0.0, Script(), hw=NEON, flag_rule=False)
    assert o.t_end == pytest.approx(b.air_s + r + PROTO.ta_s / 2 + PROTO.ack_s, rel=1e-12)       # d + a + TA/2 + ACK with a = r
    o = run_exchange(b, 0.0, Script(), hw=NEON, flag_rule=False, min_ack_delay_s=r + 0.020)      # min_ack_delay_s is a floor above r
    assert o.t_end == pytest.approx(b.air_s + r + 0.020 + PROTO.ta_s / 2 + PROTO.ack_s, rel=1e-12)
    o = run_exchange(b, 0.0, Script(), hw=NEON, flag_rule=False, min_ack_delay_s=r + 0.010)
    assert o.t_end == pytest.approx(b.air_s + r + 0.010 + PROTO.ta_s / 2 + PROTO.ack_s, rel=1e-12)
    o = run_exchange(b, 0.0, Script(), hw=replace(NEON, ack_ready_k=0.0), peer_hw=PROTO, flag_rule=False)    # a receiver without model: slot at TA/2 as before
    assert o.t_end == pytest.approx(b.air_s + PROTO.ta_s + PROTO.ack_s, rel=1e-12)


def test_goodput_formula_agrees_with_the_exchange():
    b, _ = make_burst()
    r = NEON.decode_ready_s(b.opt.mode, b.opt.rate, b.n_user)
    o = run_exchange(b, 0.0, Script(), hw=NEON, flag_rule=False)
    assert o.t_end + (NEON.exchange_overhead_s - NEON.ta_s - NEON.ack_s) == pytest.approx(NEON.exchange_time_s(b.air_s, ready_s=r), rel=1e-12)


def test_late_ack_is_a_lost_ack_and_the_duplicate_is_delivered_once():
    b, frames = make_burst()
    sender = replace(NEON, ack_ready_k=0.0, ack_ready_margin_s=0.005)         # the sender expects exactly the NEON time ...
    o = run_exchange(b, 0.0, Script(), hw=sender, peer_hw=SCALAR, flag_rule=False)      # ... but the receiver is a scalar build: every ACK is late
    r = o.result
    assert (r.status, r.transmissions, o.ack_bursts, o.late_acks, o.bursts) == (GAVE_UP, 4, 0, 4, 4)
    assert frames_of(o.frames) == frames and r.delivered == 7 and r.lost_frames == 0           # the receiver got the burst four times, delivers each frame once
    assert o.rx_cw == (0, 1, 2, 3)
    t_out = sender.ack_timeout_for(b)
    assert o.t_end == pytest.approx(4 * (b.air_s + t_out), rel=1e-12)           # the existing time-out path: burst + time-out per transmission


def test_one_late_ack_then_in_time():
    b, frames = make_burst()
    late = iter([0.200])
    ready = lambda r, mode, rate, n: next(late, r)                              # noqa: E731  first ACK 200 ms after the burst, then as modelled
    o = run_exchange(b, 0.0, Script(), hw=NEON, flag_rule=False, ready_fn=ready)
    assert (o.result.status, o.result.transmissions, o.late_acks, o.ack_bursts) == (ACKED, 2, 1, 1)
    assert frames_of(o.frames) == frames and o.result.delivered == 7


def test_duplicate_handling_of_the_assembly():
    b, frames = make_burst()
    rx = RxAssembly(b.sizes)
    ok = [True] * len(b.codewords)
    idx = list(range(len(b.codewords)))
    rx.on_attempt(idx, ok, b.codewords)
    first = rx.frames()
    rx.on_attempt(idx, ok, b.codewords)                                         # the repeat after a lost ACK
    assert rx.frames() == first and frames_of(first) == frames and rx.complete
    assert rx.infer_indices([b.sizes[i] for i in idx]) == idx                    # the repeat is recognised as the last attempt's set


def test_link_level_exchange_time_and_delivery():
    """Full link (lossless): frames arrive once, in order; exchange time of the protocol profile unchanged, of h3_batch_neon = burst + r + TA/2 + ACK."""
    from tests.test_tnc_radiolink import Clock, HOP_B, frames
    for name in ("protocol", "h3_batch_neon", "h3_batch_scalar"):
        clk = Clock()
        a, b = radiolink.radio_pair(snr_db=40.0, fd_hz=0, mode=10, rate=0, clock=clk, lossless=True, hw=name)
        fr = frames(7)
        for f in fr:
            a.send(f, HOP_B)
        clk.t = 5.0
        got = b.poll()
        assert [f for f, _ in got] == fr and len(a.results) == 1
        r = a.results[0]
        n_user = pack.n_user_for([257] * 7)
        burst = airtime.burst_s(n_user, 10, 0)
        hw = hwprofile.load(name)
        want = hw.ta_s + hw.ack_s if name == "protocol" else hw.decode_ready_s(10, 0, n_user) + hw.ta_s / 2 + hw.ack_s
        assert r.status == "acked" and r.retries == 0 and r.t_end - r.t_start == pytest.approx(burst + want, rel=1e-9)


def test_set_decode_model_on_the_link_and_the_per_peer_hook():
    a, b = radiolink.radio_pair(hw="hackrf")
    assert a.set_decode_model(0.006, 1e-6, (4e-6, 7e-6, 13e-6), 1.0, 0.010)
    h = a.hw
    assert h is b.hw is a.medium.hw is b.env.hw and h.name == "custom" and h.min_ack_delay_s == 0.0595 and h.decode_c0_s == 0.006 and h.ack_floor == h.ta_s / 2    # timing kept
    assert a.medium.hw_for_peer("anyone") is h
    assert not a.set_decode_model(0.06, 1e-6, (4e-6, 7e-6, 13e-6), 1.0, 0.010) and a.hw is h                # out of range: unchanged
    assert not a.set_decode_model(0.006, 1e-6, (4e-6, 7e-6, 13e-6), 1.0, 0.010, peer="OE3XXX")             # per-callsign table: not implemented yet
    assert a.set_decode_model(0.0, 0.0, (0.0, 0.0, 0.0), 0.0, 0.005) and not a.hw.has_decode_model


# ------------------------------------------------------------------ item 4: consistency with the 0069 simulation
CASES = [("64-QAM 5/6, 7936 B", 10, 0, 7936, "neon", 0.10, 1.0, 0.010, 0.007), ("64-QAM 5/6, 2048 B", 10, 0, 2048, "neon", 0.10, 1.0, 0.010, 0.007),
         ("64-QAM 5/6, 250 B", 10, 0, 250, "neon", 0.10, 0.25, 0.005, 0.0), ("QPSK 1/2, 7936 B", 0, 0, 7936, "neon", 0.10, 1.0, 0.010, 0.007),
         ("scalar, 7936 B", 10, 0, 7936, "scalar", 0.10, 1.0, 0.010, 0.007), ("spread 0.25", 10, 0, 7936, "neon", 0.25, 0.25, 0.005, 0.007)]


@pytest.mark.parametrize("case", CASES, ids=[c[0] for c in CASES])
def test_clean_channel_reproduces_the_simulation(case):
    _, mode, rate, n, variant, s, k, m, chip = case
    ours = C.clean_goodput(mode, rate, n, C.profile(variant, k, m), variant, s, 1, chip, 600, 11)
    ref = A.clean_goodput(mode, rate, n, A.Policy("A", k=k, m=m, variant=variant), s, 1, chip, 600, 11)
    assert ours["kbps_cons"] == pytest.approx(ref["kbps_cons"], abs=0.05) and ours["kbps_prot"] == pytest.approx(ref["kbps_prot"], abs=0.05)
    assert ours["spurious_per_ex"] == pytest.approx(ref["spurious_per_ex"], abs=1e-9)


def test_recommended_setting_gives_the_report_numbers():
    r = C.clean_goodput(10, 0, 7936, NEON, "neon", 0.10, 1, 0.007, 1000, 11)
    # task 0088: one exchange definition (the conservative column = the protocol column now); 90.36 before (header counted twice)
    assert r["kbps_cons"] == pytest.approx(95.46, abs=0.05) and r["kbps_prot"] == r["kbps_cons"] and r["spurious_per_ex"] == 0
    s = C.clean_goodput(10, 0, 7936, STREAM, "neon", 0.0, 0, 0.0, 10, 1, payload="streaming")       # streaming preset, no chip delay: the 103.31 of the report (S)
    assert s["kbps_cons"] == pytest.approx(110.06, abs=0.05)           # 103.31 before task 0088

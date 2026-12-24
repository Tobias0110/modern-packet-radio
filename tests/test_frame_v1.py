# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Frame v1 (ADR 0014 / 0015 / 0019): definition, generator, tx integration and the receiver on synthetic recordings."""
import json

import numpy as np
import pytest

from analysis import rx_v1, synth_v1
from modem import fec
from sounder import frame_v1 as F
from sounder import tx

DESIGN = {"QPSK 1/2": 4.6, "16-QAM 3/4": 13.7, "64-QAM 5/6": 20.8}  # ADR 0014 design thresholds, Es/N0 dB


def burst(seq, mode, rate, n=60, **hdr):
    return F.build_burst(F.Header(source="OE3TEC", seq=seq, **hdr), F.test_payload(seq, n), mode, rate)


def receive(bursts, esn0=None, **kw):
    y, starts = synth_v1.recording(bursts, esn0, **kw)
    return rx_v1.receive(y), starts


# ---------------------------------------------------------------- definition
def test_header_round_trip():
    h = F.Header(type=F.TYPE_ACK, source="OE3TEC", dest=F.callsign_hash("DL1ABC"), seq=0xBEEF, mode=10, rate=2,
                 length=8000, ack=0x1234, sinr=F.sinr_code(17.3), src_ssid=41)
    raw = h.pack()
    assert len(raw) == 22 and raw[0] == 0x11
    g = F.Header.unpack(raw)
    assert g.crc_ok and (g.type, g.version, g.source, g.dest, g.seq, g.mode, g.rate, g.length, g.ack, g.src_ssid) == (
        1, 1, "OE3TEC", h.dest, 0xBEEF, 10, 2, 8000, 0x1234, 41)
    assert raw[19] == 41 and g.source_call == "OE3TEC-Z" and g.address_ok      # byte 19 = src_ssid (task 0093), code 41 = Z
    assert raw[18] == 109 and g.sinr_db == pytest.approx(17.25)
    assert raw[13] == 0x2A  # symbol-rate index 2 in bits 4-5, ladder index 10 in bits 0-3
    assert not F.Header.unpack(raw[:5] + bytes([raw[5] ^ 1]) + raw[6:]).crc_ok
    assert F.callsign_hash("dl1abc ") == F.callsign_hash("DL1ABC") != F.callsign_hash("OE3TEC")


def test_sinr_encoding_round_trip():
    """SINR byte = round((dB + 10) x 4), 0 .. 254 = -10 .. +53.5 dB, 255 = no report."""
    assert F.sinr_code(None) == 255 and F.sinr_from_code(255) is None and F.sinr_code(float("nan")) == 255
    assert F.sinr_code(-10) == 0 and F.sinr_code(53.5) == 254 and F.sinr_code(0) == 40 and F.sinr_code(-3) == 28
    assert F.sinr_code(-10.1) == 0 and F.sinr_code(-30) == 0 and F.sinr_code(60) == 254 and F.sinr_code(1e9) == 254
    assert F.sinr_code(0.124) == 40 and F.sinr_code(0.125) == 41  # rounding to the nearest 0.25 dB, half up
    for db in np.arange(-10.0, 53.51, 0.25):
        assert F.sinr_from_code(F.sinr_code(db)) == db
    for db in (-9.9, -2.3, 0.1, 4.6, 17.3, 33.33, 53.4):
        assert abs(F.sinr_from_code(F.sinr_code(db)) - db) <= 0.125 + 1e-9
    for code in (0, 1, 39, 40, 100, 254, 255):  # through the header
        h = F.Header(sinr=code)
        assert F.Header.unpack(h.pack()).sinr == code
        assert F.Header.unpack(h.pack()).sinr_db == F.sinr_from_code(code)
    assert F.Header.unpack(F.Header(sinr=F.sinr_code(-7.6)).pack()).sinr_db == -7.5


def test_ack_bitmap_and_payload_crc_per_codeword():
    assert F.ack_bitmap([True, False, True]) == 0b101 and F.ack_bitmap([]) == 0 and F.ack_bitmap([False] * 16) == 0
    assert F.ack_bitmap([True] * 16) == 0xFFFF and F.bitmap_flags(0b101, 4) == [True, False, True, False]
    with pytest.raises(ValueError):
        F.ack_bitmap([True] * 17)
    # layout: CRC-32 per codeword, at most 500 bytes on the air per codeword, at most 16 codewords
    assert F.payload_length(250) == 254 and F.payload_length(496) == 500 and F.payload_length(497) == 505
    assert F.payload_length(1200) == 1212 and F.payload_length(7936) == 8000
    with pytest.raises(ValueError):
        F.payload_length(7937)
    for u in (1, 20, 250, 496, 497, 992, 993, 1200, 3000, 7936):
        L = F.payload_length(u)
        sizes = F.codeword_sizes(L)
        assert F.user_length(L) == u and sum(sizes) == L and max(sizes) <= 500 and min(sizes) > 4 and len(sizes) <= 16
        assert len(F.frame_payload(bytes(u))) == L
    # three codewords of a 1200 byte payload: corrupt codeword 1 only
    user = F.test_payload(9, 1200)
    sym = F.encode_payload(user, 9, "QPSK 1/2")
    lay = F.payload_layout(F.payload_length(1200), fec.mode(0))
    assert lay["bytes"] == [404, 404, 404] and len(sym) == lay["n_data"]
    bits = rx_v1.bytes_to_bits(F.frame_payload(user)) ^ F.scrambler_bits(9, 8 * 1212)
    u, ok = F.descramble(bits, 9)
    assert ok == [True] * 3 and u == user
    bad = bits.copy()
    bad[8 * 404 + 100] ^= 1
    u, ok = F.descramble(bad, 9)
    assert ok == [True, False, True] and F.ack_bitmap(ok) == 0b101 and u[:400] == user[:400] and u[800:] == user[800:]


def test_ack_helper_and_data_ack_zero():
    data = F.Header(source="OE1XYZ", dest="OE3TEC", seq=0x1234, mode=3, length=900)
    ack = F.ack_for(data, [True, False], "OE3TEC", sinr_db=-4.3)
    assert (ack.type, ack.source, ack.dest, ack.seq, ack.ack, ack.sinr_db) == (F.TYPE_ACK, "OE3TEC", F.callsign_hash("OE1XYZ"), 0x1234, 0b01, -4.25)
    assert ack.acked(2) == [True, False] and F.Header.unpack(ack.pack()).crc_ok
    assert F.ack_for(data, [], "OE3TEC").sinr == 255
    with pytest.raises(ValueError):  # bytes 16-17 of a data frame are 0
        F.build_burst(F.Header(source="OE3TEC", ack=3), F.test_payload(0, 20), 0, 7075)


def test_training_and_preamble_sidelobes():
    assert F.sidelobe_db(F.TRAINING) < -15 and len(F.TRAINING) >= 32
    assert np.allclose(np.abs(F.TRAINING), 1) and F.sidelobe_db(F.PREAMBLE) == pytest.approx(-27.8, abs=0.1)


def test_codeword_split_and_test_payload():
    assert F.codeword_sizes(500) == [500] and F.codeword_sizes(501) == [251, 250]
    assert F.BASE_SPS == 32 and F.BASE_RATE == 7075.0 and F.PAYLOAD_RATES == (28300.0, 14150.0, 7075.0)
    assert F.codeword_sizes(1200) == [400, 400, 400] and sum(F.codeword_sizes(1517)) == 1517
    assert F.test_payload(7, 33) == F.test_payload(7, 33) != F.test_payload(8, 33) and len(F.test_payload(7, 33)) == 33
    assert F.test_payload(7, 10) == F.test_payload(7, 33)[:10]


def test_burst_timing_and_durations():
    x, info = burst(3, "QPSK 1/2", 28300, 250)
    assert info["preamble_peak"] == 256 and info["header_peak"] == 256 + 64 * 32
    assert info["training_peak"] == info["header_peak"] + info["n_header"] * 32  # one base period (32 samples) after the last header symbol
    assert info["payload_peak"] == info["training_peak"] + F.TRAIN_LEN * 8
    assert len(x) == info["length"] and info["durations_ms"]["burst"] == pytest.approx(len(x) / 226.4)
    assert info["n_header"] == 196 and F.HEADER_SYMBOLS == 182
    ack, ia = F.build_burst(F.Header(type=F.TYPE_ACK, source="OE3TEC"))
    assert ia["training_peak"] is None and ia["durations_ms"]["symbols"] == pytest.approx(260 / 7.075)
    assert ia["header"]["mode"] == 15 and ia["header"]["length"] == 0
    assert abs(x[0]) < 0.01 * np.max(np.abs(x)) and abs(x[-1]) < 0.01 * np.max(np.abs(x))  # ramped ends


def test_equal_power_segments():
    x, info = burst(0, "16-QAM 1/2", 7080, 300)
    h = x[info["header_peak"]:info["training_peak"]]
    p = x[info["payload_peak"] + 200:info["length"] - 600]
    assert 10 * np.log10(np.mean(np.abs(h) ** 2) / np.mean(np.abs(p) ** 2)) == pytest.approx(0, abs=0.7)


# ---------------------------------------------------------------- receiver, noiseless
@pytest.mark.parametrize("rate", F.PAYLOAD_RATES)
def test_noiseless_all_modes(rate):
    bursts = [burst(i, md["id"], rate) for i, md in enumerate(fec.MODES)]
    y, _ = synth_v1.recording(bursts, None)
    got = rx_v1.receive(y)
    assert len(got) == 11 and all(b["hdr_ok"] and b["pay_ok"] and b["is_test"] for b in got)
    assert [b["header"].seq for b in got] == list(range(11))
    assert [fec.MODES[b["header"].mode]["name"] for b in got] == [m["name"] for m in fec.MODES]
    assert all(b["header"].rate == F.rate_index(rate) and b["bit_errors"] == 0 for b in got)


def test_multi_codeword_payload():
    x, info = burst(5, "16-QAM 2/3", 28300, 1200)
    assert info["codewords"] == [404, 404, 404]  # 1212 bytes with a CRC-32 per codeword
    got, _ = receive([(x, info)])
    assert len(got) == 1 and got[0]["pay_ok"] and got[0]["bit_errors"] == 0 and got[0]["cw_ok"] == [True] * 3
    assert got[0]["cw_bitmap"] == 0b111 and got[0]["header"].length == 1212 and got[0]["payload"] == F.test_payload(5, 1200)


def test_ack_round_trip_with_bitmap_and_sinr():
    """Data burst of 3 codewords received (per-codeword CRC), ACK built from the receiver record, sent and decoded."""
    x, info = burst(300, "QPSK 1/2", 14150, 1200)
    got, _ = receive([(x, info)], 14.0, seed=2)
    rec = got[0]
    assert rec["pay_ok"] and rec["cw_ok"] == [True] * 3
    rec = dict(rec, cw_ok=[True, False, True])             # pretend codeword 1 failed its CRC
    a = rx_v1.ack_for_burst(rec, "OE1XYZ")
    assert a.seq == 300 and a.ack == 0b101 and a.type == F.TYPE_ACK and a.dest == F.callsign_hash("OE3TEC")
    assert a.sinr_db is not None and abs(a.sinr_db - rec["sinr_pay_db"]) <= 0.125
    ackx = F.build_burst(a)
    back, _ = receive([ackx], 6.0, seed=5)
    h = back[0]["header"]
    assert back[0]["hdr_ok"] and (h.type, h.source, h.seq, h.ack, h.sinr) == (1, "OE1XYZ", 300, 0b101, a.sinr)
    assert h.acked(3) == [True, False, True]
    h2 = F.Header.unpack(F.ack_for(back[0]["header"], [], "OE3TEC", None).pack())
    assert h2.sinr == 255 and h2.sinr_db is None and h2.ack == 0 and h2.seq == 300
    # a receiver record without payload (ACK of a header-only burst): header SINR report
    assert rx_v1.ack_for_burst(dict(back[0]), "OE3TEC").sinr_db is not None and rx_v1.ack_for_burst(dict(back[0]), "OE3TEC").ack == 0


def test_ack_decode_and_header_fields():
    h = dict(type=F.TYPE_ACK, source="OE3TEC", dest="DL1ABC", seq=0xA55A, ack=0x00F3, sinr=F.sinr_code(21.5), src_ssid=2)
    ack = F.build_burst(h)
    data = burst(77, "64-QAM 3/4", 14150, 100, dest="OE1XYZ", sinr=F.sinr_code(9), src_ssid=1)
    got, _ = receive([ack, data, ack, data], 9.0)
    assert len(got) == 4 and all(b["hdr_ok"] for b in got)
    a, d = got[0]["header"], got[1]["header"]
    assert (a.type, a.source, a.dest, a.seq, a.ack, a.src_ssid, a.mode, a.has_payload) == (1, "OE3TEC", F.callsign_hash("DL1ABC"), 0xA55A, 0xF3, 2, 15, False)
    assert a.sinr_db == 21.5 and got[0]["pay_ok"] is None
    assert (d.type, d.dest, d.seq, d.ack, d.sinr_db, d.src_ssid, d.length) == (0, F.callsign_hash("OE1XYZ"), 77, 0, 9.0, 1, 104)
    assert got[1]["pay_ok"] is not None  # data burst after the ACK is decoded too (64-QAM at 9 dB is not expected to pass)


# ---------------------------------------------------------------- impairments
@pytest.mark.parametrize("cfo", [5000.0, -5000.0, 10000.0, -10000.0, -11500.0, 11500.0, 1500.0, 4500.0, -7500.0])
def test_carrier_offset(cfo):
    """CFO +-5 / +-10 / +-11.5 kHz and offsets half way between two hypotheses of the 3 kHz grid (1.5, 4.5, -7.5 kHz), 50 ppm."""
    bursts = [burst(i, "16-QAM 1/2", 14150, 80) for i in range(3)]
    got, starts = receive(bursts, 22.0, cfo_hz=cfo, sfo_ppm=50)
    assert len(got) == 3 and all(b["pay_ok"] for b in got)
    assert abs(np.median([b["cfo_hz"] for b in got]) - cfo) < 10


@pytest.mark.parametrize("cfo", [5000.0, -10000.0, -11500.0])
def test_carrier_offset_base_mode_low_snr(cfo):
    """Base mode (QPSK 1/2, 20 bytes at 7.075 k) and header-only ACK at 6 dB Es/N0 with CFO and 50 ppm: all found."""
    bursts = [burst(i, "QPSK 1/2", 7075, 20) for i in range(4)] + [F.build_burst(F.Header(type=F.TYPE_ACK, source="OE3TEC", seq=9 + i, ack=1)) for i in range(4)]
    got, _ = receive(bursts, 6.0, cfo_hz=cfo, sfo_ppm=-50, seed=8)
    assert len(got) == 8 and all(b["hdr_ok"] for b in got) and sum(1 for b in got if b["pay_ok"]) >= 3


def test_offset_recording_other_sample_rate():
    """Signal at +50 kHz in a 250 kS/s recording (RTL-SDR style), converted with the nominal offset."""
    bursts = [burst(i, "QPSK 3/4", 28300, 80) for i in range(3)]
    y, _ = synth_v1.recording(bursts, 12.0, fs_out=250e3, offset_hz=50e3, cfo_hz=1500, sfo_ppm=-30)
    z, _ = rx_v1.sync.to_baseband(y, 250e3, 50e3, F.PAYLOAD_RATES[0], 8)
    got = rx_v1.receive(z)
    assert len(got) == 3 and all(b["pay_ok"] for b in got)


def test_long_burst_sample_clock():
    """475 ms of QPSK at 50 ppm: the timing drifts by half a symbol without the sample-clock estimate."""
    x = burst(1, "QPSK 1/2", 28300, 600)
    for sfo in (50.0, -50.0):
        got, _ = receive([x], 8.0, sfo_ppm=sfo, seed=4)
        assert len(got) == 1 and got[0]["pay_ok"] and got[0]["pay"]["sfo_ppm"] == pytest.approx(sfo, abs=12)


def test_two_path_channel():
    paths = [(0.0, 1.0), (3.0, 0.5 * np.exp(1j))]
    bursts = [burst(i, mode, 28300, 100) for i, mode in enumerate(["QPSK 1/2", "16-QAM 3/4", "QPSK 2/3", "16-QAM 1/2"])]
    got, _ = receive(bursts, 22.0, paths=paths, cfo_hz=2000, sfo_ppm=30)
    assert len(got) == 4 and all(b["pay_ok"] for b in got)


def test_no_burst_in_noise():
    rng = np.random.default_rng(3)
    y = (rng.standard_normal(600_000) + 1j * rng.standard_normal(600_000)) / np.sqrt(2)
    assert rx_v1.receive(y) == []


# ---------------------------------------------------------------- statistics
@pytest.mark.parametrize("mode", ["QPSK 1/2", "16-QAM 3/4", "64-QAM 5/6"])
def test_per_near_zero_3db_above_design(mode):
    n = 40
    bursts = [burst(i, mode, 28300, 100) for i in range(n)]
    got, _ = receive(bursts, DESIGN[mode] + 3.0, cfo_hz=1000, sfo_ppm=20, seed=11)
    ok = sum(1 for b in got if b["pay_ok"] and b["is_test"])
    assert len(got) >= n - 1 and ok >= n - 1, (len(got), ok)


# ---------------------------------------------------------------- tx / recording
def test_tx_dry_run_v1_and_rx_cli(tmp_path):
    base = tmp_path / "v1"
    tx.main(["--mode", "packets", "--frame", "v1", "--payload-mode", "16-QAM 3/4", "--payload-rate", "28300",
             "--payload-bytes", "120", "--frames", "6", "--callsign", "OE3TEC", "--start-counter", "40", "--out", str(base)])
    meta = json.loads(base.with_suffix(".sigmf-meta").read_text())["global"]
    v1 = meta["sounder:frame_v1"]
    assert meta["core:sample_rate"] == 226400 and v1["payload_mode"] == "16-QAM 3/4" and v1["callsign"] == "OE3TEC"
    assert "sounder:frame" not in meta and v1["burst"]["length"] > 0
    x = np.fromfile(base.with_suffix(".cf32"), np.complex64)
    pad = np.zeros(4000, np.complex64)
    np.r_[pad, x, pad].tofile(base.with_suffix(".cf32"))
    out = tmp_path / "res"
    summary = rx_v1.main([str(base.with_suffix(".cf32")), "--out", str(out)])
    assert summary["header_ok"] == 6 and summary["payload_ok"] == 6 and summary["per"] == 0.0
    assert summary["seq_first"] == 40 and summary["seq_last"] == 45 and summary["sources"] == ["OE3TEC"]
    assert (out / "bursts.csv").exists() and json.loads((out / "summary.json").read_text())["bit_errors"] == 0


def test_tx_v1_ack_and_refusals(tmp_path):
    base = tmp_path / "ack"
    tx.main(["--mode", "packets", "--frame", "v1", "--ack", "--frames", "3", "--out", str(base)])
    assert json.loads(base.with_suffix(".sigmf-meta").read_text())["global"]["sounder:frame_v1"]["ack"] is True
    with pytest.raises(SystemExit):
        tx.parse_args(["--frame", "v1", "--mode", "sounder"])
    with pytest.raises(SystemExit):
        tx.parse_args(["--frame", "v1", "--mode", "packets", "--payload-mode", "8-PSK 1/2"])
    assert tx.parse_args([]).frame == "v0"

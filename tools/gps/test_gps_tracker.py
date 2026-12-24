# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Tests for gps_tracker.py. Run:  python3 -m pytest -v test_gps_tracker.py"""

import json
import socket
import struct
import time

import pytest

import gps_tracker as g


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def make_pvt_payload(lat=48.2082, lon=16.3738, fix=3, sv=12):
    return struct.pack(
        g.PVT_FMT,
        123456000, 2026, 10, 18, 14, 30, 5, 0x07, 25, -500_000,
        fix, 0x01, 0, sv,
        int(lon * 1e7), int(lat * 1e7), 200_000, 171_000, 1500, 2500,
        100, -200, 50, 223, 9_000_000,
        300, 1_500_000, 120, 0,
        0, 0, 0,
    )


# ----------------------------------------------------------------------------
# protocol unit tests
# ----------------------------------------------------------------------------
def test_pvt_length():
    assert g.PVT_LEN == 92


def test_checksum_known_vector():
    # UBX-MON-VER poll, documented frame: B5 62 0A 04 00 00 0E 34
    assert g.ubx_frame(0x0A, 0x04) == bytes.fromhex("b5620a0400000e34")


def test_valset_layout():
    frame = g.build_valset(g.CFG_BAUDRATE)
    assert frame[:6] == bytes([0xB5, 0x62, 0x06, 0x8A, 12, 0])
    payload = frame[6:-2]
    assert payload[:4] == bytes([0, g.LAYER_RAM, 0, 0])
    assert struct.unpack("<II", payload[4:]) == (0x40520001, 460800)


def test_value_sizes():
    assert g.cfg_value_size(0x1031001F) == 1  # L
    assert g.cfg_value_size(0x20910007) == 1  # U1
    assert g.cfg_value_size(0x20110021) == 1  # E1
    assert g.cfg_value_size(0x30210001) == 2  # U2
    assert g.cfg_value_size(0x40520001) == 4  # U4


def test_rest_config_matches_ucf():
    """Every item of the exported .ucf must be present (baud + rest)."""
    expected = {
        0x1031001F: 1, 0x10310020: 1, 0x10310021: 0, 0x10310022: 0, 0x10310025: 0,
        0x30210001: 40, 0x30210002: 1, 0x20910007: 1, 0x40520001: 460800,
        0x10740002: 0, 0x10730002: 0, 0x20110021: 4,
    }
    got = {k: v for _n, k, v in g.CFG_BAUDRATE + g.CFG_REST}
    assert got == expected


def test_parser_resync_and_split():
    pvt = g.ubx_frame(g.CLS_NAV, g.ID_NAV_PVT, make_pvt_payload())
    stream = b"$GNGGA,junk*00\r\n" + b"\xb5" + pvt + b"\x00\xff" + pvt
    p = g.UbxParser()
    msgs = []
    for i in range(0, len(stream), 7):  # feed in odd chunks
        msgs += p.feed(stream[i:i + 7])
    assert len(msgs) == 2
    assert all((c, i) == (g.CLS_NAV, g.ID_NAV_PVT) for c, i, _ in msgs)


def test_parser_rejects_bad_checksum():
    pvt = bytearray(g.ubx_frame(g.CLS_NAV, g.ID_NAV_PVT, make_pvt_payload()))
    pvt[20] ^= 0xFF
    p = g.UbxParser()
    assert p.feed(bytes(pvt)) == []
    assert p.checksum_errors >= 1


def test_decode_pvt():
    d = g.decode_pvt(make_pvt_payload())
    assert d["lat"] == pytest.approx(48.2082, abs=1e-6)
    assert d["lon"] == pytest.approx(16.3738, abs=1e-6)
    assert d["fix_type"] == 3 and d["fix_ok"] and d["num_sv"] == 12
    assert d["utc"].startswith("2026-10-18T14:30:04.9")  # 5 s - 0.5 ms
    assert d["gspeed_ms"] == pytest.approx(0.223)
    assert d["heading_deg"] == pytest.approx(90.0)
    assert d["pdop"] == pytest.approx(1.2)
    json.dumps(d)  # must be serialisable


# ----------------------------------------------------------------------------
# simulated module: only answers when the host baud rate matches its own
# ----------------------------------------------------------------------------
class FakeModule:
    def __init__(self, baud=9600, ack=True):
        self.baud = baud
        self.ack = ack
        self.rx = g.UbxParser()
        self.out = bytearray()
        self.valsets = []   # list of (baud_at_time, parsed key/values)
        self.opens = []     # baud rates the host opened the port with

    def handle(self, host_baud, data):
        if host_baud != self.baud:
            return  # garbage on the wire
        for cls, mid, payload in self.rx.feed(data):
            if (cls, mid) == (g.CLS_MON, g.ID_MON_VER):
                self.out += g.ubx_frame(g.CLS_MON, g.ID_MON_VER, b"SIM")
            elif (cls, mid) == (g.CLS_CFG, g.ID_CFG_VALSET):
                keys = []
                pos = 4
                while pos < len(payload):
                    key = struct.unpack_from("<I", payload, pos)[0]
                    size = g.cfg_value_size(key)
                    val = int.from_bytes(payload[pos + 4:pos + 4 + size], "little")
                    keys.append((key, val))
                    pos += 4 + size
                self.valsets.append((self.baud, keys))
                if self.ack:
                    self.out += g.ubx_frame(g.CLS_ACK, g.ID_ACK_ACK, bytes([cls, mid]))
                for key, val in keys:
                    if key == 0x40520001:
                        self.baud = val  # switches immediately


class FakeSerial:
    module = None

    def __init__(self, port, baudrate, timeout=0.05):
        self.baud = baudrate
        self.timeout = timeout
        FakeSerial.module.opens.append(baudrate)
        self.closed = False

    @property
    def in_waiting(self):
        return len(self.module.out) if self.baud == self.module.baud else 0

    def read(self, n):
        if self.baud == self.module.baud and self.module.out:
            data = bytes(self.module.out[:n])
            del self.module.out[:n]
            return data
        time.sleep(0.005)
        return b""

    def write(self, data):
        self.module.handle(self.baud, data)

    def flush(self):
        pass

    def reset_input_buffer(self):
        if self.baud == self.module.baud:
            self.module.out.clear()

    def close(self):
        self.closed = True


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(g, "PROBE_TIMEOUT", 0.05)
    monkeypatch.setattr(g, "ACK_TIMEOUT", 0.1)
    monkeypatch.setattr(g.serial, "Serial", FakeSerial)


def test_configure_from_9600(fast):
    FakeSerial.module = m = FakeModule(baud=9600)
    g.Gnss("fake").configure()
    # first VALSET: baud only, sent at 9600; second: rest, sent at 460800
    assert m.valsets[0] == (9600, [(0x40520001, 460800)])
    assert m.valsets[1][0] == 460800
    assert len(m.valsets[1][1]) == len(g.CFG_REST)
    # port was re-opened at the new rate
    assert m.opens[-1] == 460800 and 9600 in m.opens


def test_configure_when_already_460800(fast):
    FakeSerial.module = m = FakeModule(baud=460800)
    g.Gnss("fake").configure()
    assert len(m.valsets) == 1 and m.valsets[0][0] == 460800


def test_configure_no_module(fast):
    class Dead(FakeModule):
        def handle(self, *_):
            pass
    FakeSerial.module = Dead()
    with pytest.raises(RuntimeError):
        g.Gnss("fake").configure()


def test_configure_nak_or_no_ack(fast):
    FakeSerial.module = FakeModule(baud=460800, ack=False)
    with pytest.raises(RuntimeError):
        g.Gnss("fake").configure()


def test_stream_sends_json_udp(fast):
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    rx.settimeout(1)
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    FakeSerial.module = m = FakeModule(baud=460800)
    gnss = g.Gnss("fake")
    gnss.open(460800)
    for _ in range(3):
        m.out += g.ubx_frame(g.CLS_NAV, g.ID_NAV_PVT, make_pvt_payload())

    calls = {"n": 0}

    def should_stop():
        calls["n"] += 1
        return calls["n"] > 3

    with pytest.raises(g.Stop):
        g.stream(gnss, tx, rx.getsockname(), should_stop)

    packets = [json.loads(rx.recv(4096)) for _ in range(3)]
    assert all(p["type"] == "pvt" and p["num_sv"] == 12 for p in packets)

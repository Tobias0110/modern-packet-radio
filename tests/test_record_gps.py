# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis.record --gps-udp against the fake SoapySDR module and a local UDP sender (no radio, no tracker)."""
import json
import socket
import threading
import time

import pytest

from test_record import FakeRx, fake, run  # noqa: F401  (fixture)
from test_gps_log import pvt


def free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.fixture
def slow_reads(monkeypatch):
    orig = FakeRx.readStream

    def slow(self, *a, **k):
        time.sleep(0.004)
        return orig(self, *a, **k)
    monkeypatch.setattr(FakeRx, "readStream", slow)


def test_gps_udp_logged_and_in_metadata(fake, slow_reads, tmp_path):
    port = free_port()
    stop = threading.Event()

    def sender():
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        i = 0
        while not stop.is_set():
            if i % 10 != 5:  # a gap every 10 datagrams
                s.sendto(json.dumps(pvt(i, t0=time.time() - 0.04 * i)).encode(), ("127.0.0.1", port))
            i += 1
            time.sleep(0.01)
    th = threading.Thread(target=sender)
    th.start()
    try:
        base, g, cap = run(tmp_path, "--gps-udp", str(port))
    finally:
        stop.set()
        th.join()
    f = tmp_path / "rec.gps.jsonl"
    assert f.exists()
    info = g["sounder:gps"]
    assert info["file"] == "rec.gps.jsonl" and info["port"] == port
    assert info["fixes"] > 5 and info["gaps"] >= 1 and info["missing_datagrams"] >= 1
    assert info["offset_s"] is not None and abs(info["offset_s"]) < 0.5
    assert len(f.read_text().splitlines()) == info["datagrams"]
    assert g["sounder:gps_file"] is None  # the plain --gps path is separate


def test_gps_udp_without_tracker_still_records(fake, tmp_path, capsys):
    base, g, cap = run(tmp_path, "--gps-udp", str(free_port()))
    info = g["sounder:gps"]
    assert info["fixes"] == 0 and info["datagrams"] == 0 and "no datagrams" in info["warning"]
    assert base.with_suffix(".cf32").stat().st_size > 0
    assert "WARNING" in capsys.readouterr().err


def test_gps_path_only_still_works(fake, tmp_path):
    _, g, _ = run(tmp_path, "--gps", "track.gpx", "--no-gps")
    assert g["sounder:gps_file"] == "track.gpx" and "sounder:gps" not in g

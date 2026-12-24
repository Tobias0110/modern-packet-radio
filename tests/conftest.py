# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Safe defaults for every test (task 0022): no waiting for a GPS tracker, no use of the real UDP port 5005, never the owner's
station file (bench/station.local.json) and never the real site card. The bench cabling (bench.switch.UNCABLED) is a lab fact,
not code logic: tests see every switch path as cabled unless they set UNCABLED themselves."""
import socket

import pytest

from analysis import field_check, gps
from bench import switch


@pytest.fixture(autouse=True)
def _isolated_gps_and_card(monkeypatch, tmp_path_factory):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    d = tmp_path_factory.mktemp("isolated")
    monkeypatch.setattr(gps, "DEFAULT_PORT", port)
    monkeypatch.setattr(gps, "DATAGRAM_WAIT_S", 0.05)
    monkeypatch.setattr(gps, "FIX_WAIT_S", 0.05)
    monkeypatch.setattr(gps, "STATION_FILE", d / "no_station.json")
    monkeypatch.setattr(field_check, "CARD", d / "card.csv")
    monkeypatch.setattr(switch, "UNCABLED", {})


# Task 0092 T.3: serial groups for a parallel run (pytest -n N --dist loadgroup, pytest-xdist; used on the sim-box only). Tests that build into the same
# directory or share the docker image, or that use the session fixture asan_build (tests/test_cpp_module.py), run on one worker. The groups only
# attach a marker: selection, order and outcomes of a serial run are unchanged (without xdist the marker is ignored).
_XDIST_GROUPS = {
    "test_cpp_module.py::test_cpp_unit_tests_under_sanitizers": "cpp_asan",
    "test_cpp_module.py::test_test_framework_runner": "cpp_asan",
    "test_cpp_module.py::test_cpp_neon_build_under_qemu": "cpp_cross",           # cpp/build.py cross-test: cpp/build and the docker image
    "test_neon_qemu.py": "spike_build", "test_i2s_duplex.py": "spike_build", "test_spike_pyext.py": "spike_build",   # cpp-spike/build/ and the docker image
    "test_spike_tx_adapter.py": "spike_build", "test_nano_helpers.py": "spike_build",
    "test_loopback_0075.py": "cpp_release",      # builds release into cpp/build-loop0075 when missing
    "test_i2s_file.py": "cpp_release", "test_demod_port_0075.py": "cpp_release", "test_iqloop_0086.py": "cpp_release",
    "test_exchange_accounting_0087.py": "cpp_release", "test_exchange_definition_0088.py": "cpp_release", "test_hat_0090.py": "cpp_release",
    "test_hat_0091_weak.py": "cpp_release",      # read the built modem_native / stageb_convert of the shared build directories
}


def pytest_configure(config):
    config.addinivalue_line("markers", "xdist_group(name): pytest-xdist --dist loadgroup runs the tests of one group on one worker")


def pytest_collection_modifyitems(config, items):
    for item in items:
        f = item.nodeid.split("/")[-1]
        for key, group in _XDIST_GROUPS.items():
            if f.startswith(key):
                item.add_marker(pytest.mark.xdist_group(group))
                break

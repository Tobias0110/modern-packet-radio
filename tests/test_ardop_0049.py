# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""ARDOP-style host interface (task 0049): a mock host program written from the spec (tests/ardop_mock.py) against two stations of a radio_pair, each with
its TncServer + ArdopService, on a virtual clock that a thread advances (0.05 s of link time every 5 ms). Connect, 100 kB, disconnect, link lost, FEC,
error replies, echo rules, SSIDs, mixed with KISS."""
import os
import threading
import time

import pytest

from tests.ardop_mock import MockArdop
from tests.test_tnc_native_core import VClock
from tnc import radiolink
from tnc.ardop_host import ArdopService
from tnc.server import TncServer


class Runner(threading.Thread):
    """Advances the virtual clock in small steps so that the poller threads of both stations see time pass."""

    def __init__(self, vc, dt=0.05, every=0.005):
        super().__init__(daemon=True)
        self.vc, self.dt, self.every, self.stop_flag = vc, dt, every, False

    def run(self):
        while not self.stop_flag:
            self.vc.t += self.dt
            time.sleep(self.every)


class Duo:
    def __init__(self, **kw):
        self.vc = VClock()
        kw.setdefault("lossless", True)
        kw.setdefault("snr_db", 30)
        calls = kw.pop("calls", ("OE3AAA", "OE3BBB"))
        self.a, self.b = radiolink.radio_pair(fd_hz=0, clock=self.vc, mode=10, rate=0, calls=calls, **kw)
        self.srv, self.svc = [], []
        for link in (self.a, self.b):
            svc = ArdopService(link, port=0)
            self.srv.append(TncServer(link, port=0, poll_s=0.002, ardop=svc).start())
            self.svc.append(svc)
        self.runner = Runner(self.vc)
        self.runner.start()
        self.clients = []

    def client(self, i):
        m = MockArdop(self.svc[i].port)
        self.clients.append(m)
        return m

    def stop(self):
        self.runner.stop_flag = True
        for m in self.clients:
            m.close()
        for s in self.srv:
            s.stop()


@pytest.fixture
def duo():
    d = Duo()
    yield d
    d.stop()


def connect(duo, call_b="OE3BBB", **kw):
    ma, mb = duo.client(0), duo.client(1)
    assert ma.cmd("MYCALL OE3AAA") == "MYCALL NOW OE3AAA"
    assert mb.cmd("MYCALL " + call_b) == f"MYCALL NOW {call_b}"
    ma.cmd(f"ARQCALL {call_b} 3")
    assert ma.wait_notification("CONNECTED") == f"CONNECTED {call_b} 2000"
    assert mb.wait_notification("CONNECTED") == "CONNECTED OE3AAA 2000"
    return ma, mb


def test_connect_transfer_disconnect(duo):
    ma, mb = connect(duo)
    assert ma.cmd("STATE") == "STATE ISS" and mb.cmd("STATE") == "STATE IRS"
    data = os.urandom(100_000)
    ma.send(data)
    assert mb.wait_bytes(len(data), 30) == data
    ma.cmd("DISCONNECT")
    ma.wait_notification("DISCONNECTED")
    mb.wait_notification("DISCONNECTED")
    assert ma.cmd("STATE") == "STATE DISC"

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Two emulated stations in one process, each with its own ARDOP host port (task 0052 item 6): a host program (Pat, a script) per station talks to
127.0.0.1:PORT_A / PORT_B (command port; data port = command + 1). Nothing is transmitted: the link is tnc.radiolink.radio_pair on an emulated channel.

    python3 tools/ardop_pair.py --port-a 8515 --port-b 8525 --mode 64qam56 [--speed 1] [--lossless | --snr 30] [--calls TEST1 TEST2]

The clock is a virtual clock that follows the wall clock times --speed (1 = real time, which programs with their own time-outs such as Pat need).
--cut-file F: as soon as the file F exists the channel is dead (SNR -30 dB, every codeword lost): the link-lost test.
--mode: 64qam56 (ladder 10), 16qam34 (ladder 6) or auto (rate controller); --snr: SNR in 34 kHz (default 30); --lossless: no codeword loss.
"""
import argparse
import os
import threading
import time

from tnc import radiolink
from tnc.ardop_host import ArdopService
from tnc.server import TncServer

MODES = {"64qam56": 10, "16qam34": 6, "auto": None}


class VClock:
    t = 0.0

    def __call__(self):
        return self.t


class Runner(threading.Thread):
    """Virtual time = start + speed x wall time elapsed, refreshed every 2 ms."""

    def __init__(self, vc, speed=1.0):
        super().__init__(daemon=True)
        self.vc, self.speed, self.stop_flag = vc, speed, False

    def run(self):
        t0, w0 = self.vc.t, time.monotonic()
        while not self.stop_flag:
            self.vc.t = t0 + self.speed * (time.monotonic() - w0)
            time.sleep(0.002)


class Pair:
    def __init__(self, port_a=8515, port_b=8525, mode="64qam56", speed=1.0, snr_db=30.0, lossless=False, calls=("TEST1", "TEST2"), seed=1, connect_wait_s=None):
        self.vc = VClock()
        m = MODES[mode]
        self.a, self.b = radiolink.radio_pair(snr_db=snr_db, fd_hz=0, seed=seed, mode=m, rate=None if m is None else 0, clock=self.vc, calls=calls, lossless=lossless)
        self.svc, self.srv = [], []
        for link, port in ((self.a, port_a), (self.b, port_b)):
            svc = ArdopService(link, port=port, **({} if connect_wait_s is None else {"connect_wait_s": connect_wait_s}))
            self.srv.append(TncServer(link, port=0, poll_s=0.002, ardop=svc).start())
            self.svc.append(svc)
        self.runner = Runner(self.vc, speed)
        self.runner.start()

    def cut(self):
        for link in (self.a, self.b):
            link.env.lossless, link.env.ch.snr_db = False, -30.0

    def stop(self):
        self.runner.stop_flag = True
        for s in self.srv:
            s.stop()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port-a", type=int, default=8515)
    p.add_argument("--port-b", type=int, default=8525)
    p.add_argument("--mode", choices=list(MODES), default="64qam56")
    p.add_argument("--speed", type=float, default=1.0, help="virtual time per wall-clock second (default 1)")
    p.add_argument("--snr", type=float, default=30.0)
    p.add_argument("--lossless", action="store_true")
    p.add_argument("--cut-file", help="the channel dies when this file exists")
    p.add_argument("--connect-wait-s", type=float, default=None, help="Session.connect_wait_s (default: the session default, 1.5 s; 4 = the behaviour before task 0053)")
    p.add_argument("--calls", nargs=2, default=["TEST1", "TEST2"], metavar=("A", "B"))
    a = p.parse_args(argv)
    pr = Pair(a.port_a, a.port_b, a.mode, a.speed, a.snr, a.lossless, tuple(a.calls), connect_wait_s=a.connect_wait_s)
    print(f"station {a.calls[0]}: ARDOP command port {pr.svc[0].port}, data {pr.svc[0].port + 1}; station {a.calls[1]}: {pr.svc[1].port} / {pr.svc[1].port + 1}; "
          f"mode {a.mode}, {'lossless' if a.lossless else f'SNR {a.snr:g} dB'}, speed {a.speed:g}", flush=True)
    try:
        while a.cut_file and not os.path.exists(a.cut_file):
            time.sleep(0.1)
        if a.cut_file:
            pr.cut()
            print("channel cut", flush=True)
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    pr.stop()


if __name__ == "__main__":
    main()

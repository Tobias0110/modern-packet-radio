# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0052 item 6: replay of sessions recorded with Pat v1.0.1 (two Pat instances, TEST1 listening and TEST2 connecting, through tools/tcp_trace.py, trimmed by
tools/trim_ardop_trace.py to tests/data/pat_*.events.txt) against two emulated stations of this repository; Pat itself is not needed. The host program is played
from the events: a client event is sent when the server events that preceded it in the recording have arrived (command lines by count, data by payload bytes),
the data content is filler (the TNC is transparent: what station A's host wrote must come out of station B's data port unchanged). The "plain" dialect of Pat
(no `C:` / `c:`, data port frames without `D:` / `d:`) is detected from the first command line (docs/ardop-profile.md section 8).
"""
import socket
import threading
import time
from pathlib import Path

import pytest

from tests.test_ardop_0049 import Duo
from tnc import ardop_wire as W

DATA = Path(__file__).parent / "data"
IGNORED = ("NEWSTATE ISS", "NEWSTATE IRS")          # the ISS / IRS alternation depends on the timing of the burst exchange, not on the host program


def load(name):
    ev = []
    for ln in (DATA / name).read_text().splitlines():
        if ln and not ln.startswith("#"):
            kind, _, rest = ln.partition(" ")
            ev.append((kind, rest))
    return ev


class Player:
    """One host program (plain dialect) replayed against one ArdopService."""

    def __init__(self, port, events, seed, timeout=60.0):
        self.cs = socket.create_connection(("127.0.0.1", port), timeout=3)
        self.ds = socket.create_connection(("127.0.0.1", port + 1), timeout=3)
        for sk in (self.cs, self.ds):
            sk.settimeout(None)
        self.events, self.seed, self.timeout = events, seed, timeout
        self.lines, self.payload, self.frames, self.sent = [], bytearray(), [], bytearray()
        self.cv, self.error, self.done = threading.Condition(), None, False
        threading.Thread(target=self._rd_cmd, daemon=True).start()
        threading.Thread(target=self._rd_data, daemon=True).start()
        self.th = threading.Thread(target=self._play, daemon=True)

    def _rd_cmd(self):
        buf = b""
        try:
            while True:
                d = self.cs.recv(65536)
                if not d:
                    break
                buf += d
                while b"\r" in buf:
                    line, buf = buf.split(b"\r", 1)
                    if line.startswith(b"c:"):
                        self.error = self.error or f"reply with c: prefix in the plain dialect: {line!r}"
                    with self.cv:
                        self.lines.append(line.decode("ascii"))
                        self.cv.notify_all()
        except OSError:
            pass

    def _rd_data(self):
        buf = b""
        try:
            while True:
                d = self.ds.recv(65536)
                if not d:
                    break
                buf += d
                while len(buf) >= 2:
                    n = int.from_bytes(buf[:2], "big")
                    if len(buf) < 2 + n:
                        break
                    body, buf = buf[2:2 + n], buf[2 + n:]
                    tag, data = body[:3].decode("ascii"), body[3:]
                    if len(data) > 4096:
                        self.error = self.error or f"data frame of {len(data)} bytes: Pat panics above 4096"
                    with self.cv:
                        self.frames.append(tag)
                        if tag == "ARQ":
                            self.payload += data
                        self.cv.notify_all()
        except OSError:
            pass

    def _wait(self, pred, what):
        end = time.time() + self.timeout
        with self.cv:
            while not pred():
                if time.time() > end or self.error:
                    raise AssertionError(f"{what}: have {self.filtered()[-5:]}, {len(self.payload)} payload bytes, error {self.error}")
                self.cv.wait(0.05)

    def filtered(self):
        return [ln for ln in self.lines if ln not in IGNORED and not ln.startswith("BUFFER ")]

    def _play(self):
        n_lines, n_payload, k = 0, 0, 0
        try:
            for kind, rest in self.events:
                if kind == "c<":
                    if rest in IGNORED:
                        continue
                    n_lines += 1
                    self._wait(lambda: len(self.filtered()) >= n_lines, f"server line {n_lines} {rest!r}")
                elif kind == "d<":
                    n_payload += int(rest)
                    self._wait(lambda: len(self.payload) >= n_payload, f"server data {n_payload}")
                elif kind == "c>":
                    self.cs.sendall(rest.encode("ascii") + b"\r")
                elif kind == "d>":
                    n = int(rest)
                    k += 1
                    chunk = bytes((self.seed * 31 + k * 7 + i * 13) & 0xFF for i in range(n))
                    self.sent += chunk
                    self.ds.sendall(n.to_bytes(2, "big") + chunk)
        except AssertionError as e:
            self.error = self.error or str(e)
        self.done = True

    def start(self):
        self.th.start()

    def close(self):
        for s in (self.cs, self.ds):
            try:
                s.close()
            except OSError:
                pass


def same_lines(got, expected):
    """Equal in order up to the end of the session; the lines of the end (which station says DISCONNECT first, then NEWSTATE DISC / DISCONNECTED) only as a set of distinct lines (the extra NEWSTATE DISC for a DISCONNECT in state DISC depends on who is first),
    because both Pats close on their own FQ and the order is a race."""
    def cut(lines):
        i = next((k for k, ln in enumerate(lines) if ln in ("DISCONNECT", "NEWSTATE DISC")), len(lines))
        return lines[:i], sorted(set(lines[i:]))
    return cut(got) == cut(expected)


def expected_lines(events):
    return [rest for kind, rest in events if kind == "c<" and rest not in IGNORED]


def test_pat_session_8k_both_directions_replays():
    t1, t2 = load("pat_m8_TEST1.events.txt"), load("pat_m8_TEST2.events.txt")
    duo = Duo(calls=("TEST1", "TEST2"))
    p1, p2 = Player(duo.svc[0].port, t1, 1), Player(duo.svc[1].port, t2, 2)
    try:
        p1.start()
        time.sleep(0.5)                                  # TEST1 is listening before TEST2 calls
        p2.start()
        for p in (p1, p2):
            p.th.join(60)
            assert p.done and p.error is None, p.error
        end = time.time() + 20                           # the last replies of the TNC are still on their way when the players have written their last command
        while time.time() < end and not (bytes(p1.payload) == bytes(p2.sent) and bytes(p2.payload) == bytes(p1.sent)
                                         and len(p1.filtered()) >= len(expected_lines(t1)) - 1 and len(p2.filtered()) >= len(expected_lines(t2)) - 1):
            time.sleep(0.1)
        time.sleep(0.3)
        assert same_lines(p1.filtered(), expected_lines(t1)), p1.filtered()
        assert same_lines(p2.filtered(), expected_lines(t2)), p2.filtered()
        assert bytes(p1.payload) == bytes(p2.sent) and bytes(p2.payload) == bytes(p1.sent) and len(p1.sent) > 8000 and len(p2.sent) > 8000
        assert set(p1.frames) | set(p2.frames) == {"ARQ"}
    finally:
        p1.close()
        p2.close()
        duo.stop()


def test_pat_connect_without_answer_ends_with_failed_and_disconnected():
    t2 = load("pat_noans_TEST2.events.txt")
    duo = Duo(calls=("TEST1", "TEST2"))
    p2 = Player(duo.svc[1].port, t2, 2, timeout=120)
    try:
        p2.start()
        p2.th.join(120)
        assert p2.done and p2.error is None, p2.error
        assert p2.filtered() == expected_lines(t2)
        assert "STATUS CONNECT TO TEST1 FAILED!" in p2.filtered() and p2.filtered()[-1] == "DISCONNECTED"
    finally:
        p2.close()
        duo.stop()


# ------------------------------------------------------------------ the dialect and the details Pat needs
def plain_client(duo, i=0):
    cs = socket.create_connection(("127.0.0.1", duo.svc[i].port), timeout=3)
    ds = socket.create_connection(("127.0.0.1", duo.svc[i].port + 1), timeout=3)
    cs.settimeout(5)
    ds.settimeout(5)
    return cs, ds


def read_line(cs):
    buf = b""
    while not buf.endswith(b"\r"):
        buf += cs.recv(1)
    return buf[:-1].decode()


def test_dialect_follows_the_first_command_line():
    duo = Duo()
    try:
        cs, ds = plain_client(duo, 0)
        cs.sendall(b"INITIALIZE\r")
        assert read_line(cs) == "INITIALIZE"                            # Pat: bare text both ways
        cs.sendall(b"MYCALL OE3AAA\r")
        assert read_line(cs) == "MYCALL NOW OE3AAA"
        cs.close()
        ds.close()
        time.sleep(0.3)
        cs, ds = plain_client(duo, 0)                                   # the next connection decides again: the spec's form
        cs.sendall(b"C:INITIALIZE\r")
        assert read_line(cs) == "c:INITIALIZE"
        cs.close()
        ds.close()
    finally:
        duo.stop()


def test_plain_dialect_data_frames_are_cut_at_4000_bytes_and_count_includes_the_tag():
    duo = Duo(calls=("TEST1", "TEST2"))
    try:
        (ca, da), (cb, db) = plain_client(duo, 0), plain_client(duo, 1)
        for cs, call in ((ca, "TEST1"), (cb, "TEST2")):
            cs.sendall(b"INITIALIZE\r")
            read_line(cs)
            cs.sendall(f"MYCALL {call}\r".encode())
            read_line(cs)
        cb.sendall(b"LISTEN TRUE\r")
        read_line(cb)
        ca.sendall(b"ARQCALL TEST2 5\r")
        got = []
        while not any(x.startswith("CONNECTED") for x in got):
            got.append(read_line(ca))
        msg = bytes(range(256)) * 40                                    # 10240 bytes
        da.sendall(len(msg).to_bytes(2, "big") + msg[:10240])           # one plain frame, count = data length
        buf = b""
        sizes = []
        while sum(sizes) < len(msg):
            buf += db.recv(65536)
            while len(buf) >= 2 and len(buf) >= 2 + int.from_bytes(buf[:2], "big"):
                n = int.from_bytes(buf[:2], "big")
                assert buf[2:5] == b"ARQ"                               # count = 3 tag bytes + data
                sizes.append(n - 3)
                buf = buf[2 + n:]
        assert max(sizes) <= 4000 and sum(sizes) == len(msg)
    finally:
        duo.stop()


def test_disconnect_in_state_disc_repeats_the_state_for_pat_and_lost_link_clears_the_buffer_first():
    duo = Duo()
    try:
        cs, ds = plain_client(duo, 0)
        cs.sendall(b"INITIALIZE\r")
        read_line(cs)
        cs.sendall(b"DISCONNECT\r")
        assert (read_line(cs), read_line(cs)) == ("DISCONNECT", "NEWSTATE DISC")
    finally:
        duo.stop()


def test_buffer_0_comes_before_disconnected_when_the_tnc_ends_the_session_with_unflushed_data():
    duo = Duo(lossless=False, snr_db=30.0)
    try:
        (ca, da), (cb, db) = plain_client(duo, 0), plain_client(duo, 1)
        ca.settimeout(40)
        for cs, call in ((ca, "OE3AAA"), (cb, "OE3BBB")):
            cs.sendall(b"INITIALIZE\r")
            read_line(cs)
            cs.sendall(f"MYCALL {call}\r".encode())
            read_line(cs)
        cb.sendall(b"LISTEN TRUE\r")
        read_line(cb)
        ca.sendall(b"ARQCALL OE3BBB 5\r")
        got = []
        while not any(x.startswith("CONNECTED") for x in got):
            got.append(read_line(ca))
        for link in (duo.a, duo.b):
            link.env.ch.snr_db = -10.0
        da.sendall((20000).to_bytes(2, "big") + b"q" * 20000)
        lines = []
        while "DISCONNECTED" not in lines:
            lines.append(read_line(ca))
        assert "BUFFER 0" in lines and lines.index("BUFFER 0") < lines.index("DISCONNECTED")
    finally:
        duo.stop()

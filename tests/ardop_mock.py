# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""A mock ARDOP host program written from the public host interface spec (Rev 0.2, Appendix E "TCPIP interface" and section 7.0) for the tests of task 0049;
no ARDOP code was used. It knows only what the spec says: `C:` + text + CR on the command port, `c:` + text + CR back (replies and notifications mixed), data port
`D:` + 2-byte count + data, `d:` + 2-byte count + tag + data back.

    m = MockArdop(cmd_port)                  connects both ports (data = command + 1)
    m.cmd("MYCALL OE3AAA")                   sends `C:MYCALL OE3AAA<CR>`, returns the first reply line for that command ("MYCALL NOW OE3AAA" or "FAULT ...: MYCALL ...")
    m.send(b"...")                           `D:` frame(s); m.wait_notification("CONNECTED") -> the line; m.lines = every c: line so far; m.rx = bytes of `d:ARQ`
    m.frames = [(tag, data)]                 every d: frame
"""
import socket
import threading
import time

COUNT_INCLUDES_TAG = True      # the spec leaves open whether the count of a d: frame includes the 3 tag bytes (docs/ardop-profile.md section 1)


class MockArdop:
    def __init__(self, port, host="127.0.0.1", timeout=10.0):
        self.timeout = timeout
        self.cs = socket.create_connection((host, port), timeout=3)
        self.ds = socket.create_connection((host, port + 1), timeout=3)
        for s in (self.cs, self.ds):
            s.settimeout(None)
        self.lines, self.frames, self.rx, self.cv = [], [], bytearray(), threading.Condition()
        self._closed = False
        self._pos = 0
        threading.Thread(target=self._read_cmd, daemon=True).start()
        threading.Thread(target=self._read_data, daemon=True).start()

    # ------------------------------------------------------------ readers
    def _read_cmd(self):
        buf = b""
        try:
            while True:
                d = self.cs.recv(65536)
                if not d:
                    break
                buf += d
                while b"\r" in buf:
                    line, buf = buf.split(b"\r", 1)
                    assert line.startswith(b"c:"), line
                    with self.cv:
                        self.lines.append(line[2:].decode("ascii"))
                        self.cv.notify_all()
        except OSError:
            pass
        self._closed = True
        with self.cv:
            self.cv.notify_all()

    def _read_data(self):
        buf = b""
        try:
            while True:
                d = self.ds.recv(65536)
                if not d:
                    break
                buf += d
                while len(buf) >= 4:
                    assert buf[:2] == b"d:", buf[:8]
                    n = int.from_bytes(buf[2:4], "big")
                    if len(buf) < 4 + n:
                        break
                    body, buf = buf[4:4 + n], buf[4 + n:]
                    tag, data = body[:3].decode("ascii"), body[3:]
                    assert COUNT_INCLUDES_TAG
                    with self.cv:
                        self.frames.append((tag, data))
                        if tag == "ARQ":
                            self.rx += data
                        self.cv.notify_all()
        except OSError:
            pass

    # ------------------------------------------------------------ host side
    def raw(self, data):
        self.cs.sendall(data)

    def cmd(self, text, timeout=None, wait=True):
        """Send a command, return the reply (the first new line that starts with the command name or FAULT); notifications stay in `lines`."""
        with self.cv:
            start = len(self.lines)
        self.cs.sendall(b"C:" + text.encode("ascii") + b"\r")
        if not wait:
            return None
        name = text.split(" ")[0].upper()
        return self.wait_line(lambda ln: ln.split(" ")[0] in (name, "FAULT"), start, timeout)

    def send(self, data):
        for i in range(0, len(data), 65535):
            chunk = data[i:i + 65535]
            self.ds.sendall(b"D:" + len(chunk).to_bytes(2, "big") + chunk)

    def wait_line(self, pred, start=0, timeout=None):
        end = time.time() + (timeout or self.timeout)
        with self.cv:
            while True:
                for ln in self.lines[start:]:
                    if pred(ln):
                        return ln
                if time.time() > end:
                    raise TimeoutError(f"no matching line, got {self.lines[start:]}")
                self.cv.wait(0.05)

    def wait_notification(self, name, timeout=None):
        """First not yet consumed line that starts with `name` (consumed lines are skipped on the next call)."""
        end = time.time() + (timeout or self.timeout)
        with self.cv:
            while True:
                for i in range(self._pos, len(self.lines)):
                    if self.lines[i].split(" ")[0] == name:
                        self._pos = i + 1
                        return self.lines[i]
                if time.time() > end:
                    raise TimeoutError(f"no {name}, got {self.lines[self._pos:]}")
                self.cv.wait(0.05)

    def wait_bytes(self, n, timeout=None):
        end = time.time() + (timeout or self.timeout)
        with self.cv:
            while len(self.rx) < n:
                if time.time() > end:
                    raise TimeoutError(f"{len(self.rx)} of {n} bytes")
                self.cv.wait(0.05)
        return bytes(self.rx[:n])

    def wait_frame(self, tag, timeout=None):
        end = time.time() + (timeout or self.timeout)
        with self.cv:
            while True:
                for f in self.frames:
                    if f[0] == tag:
                        return f
                if time.time() > end:
                    raise TimeoutError(f"no {tag} frame, got {self.frames}")
                self.cv.wait(0.05)

    def close(self):
        for s in (self.cs, self.ds):
            try:
                s.shutdown(socket.SHUT_RDWR)             # the reader threads sit in recv: only a shutdown sends the FIN
                s.close()
            except OSError:
                pass

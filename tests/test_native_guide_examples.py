# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""The python examples of docs/native-client-guide.md run as written (task 0052 item 4).

Every fenced block marked `python` is extracted and run in its own interpreter (cwd = repository root) against an emulated pair of stations.
The station pair is the guide's own `emulator` block, started as a subprocess on a free port pair (MODEM_PORT = station A, MODEM_PORT + 1 =
station B); the examples read the port from MODEM_PORT, so they look natural in the document. Block tags after `python`:
  emulator  the station pair itself: started once, kept running, not run again as an example
  receive   a receiver that never ends: run against station B, a message is sent to it from station A, the output is checked, the process killed
Everything else must exit with status 0 (asserts inside the examples are part of the check). The emulator runs on the wall clock; the
examples are short (a few seconds each)."""
import os
import re
import socket
import subprocess
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUIDE = os.path.join(ROOT, "docs", "native-client-guide.md")
TIMEOUT = 90


def blocks():
    out, cur, tag, n = [], None, None, 0
    for line in open(GUIDE, encoding="utf-8"):
        m = re.match(r"^```(\w+)\s*(\w*)\s*$", line)
        if cur is None and m:
            if m.group(1) == "python":
                cur, tag = [], m.group(2)
            else:
                cur, tag = None, "skip"
            continue
        if line.startswith("```"):
            if cur is not None:
                n += 1
                out.append((f"{n}-{tag or 'example'}", tag, "".join(cur)))
            cur, tag = None, None
        elif cur is not None:
            cur.append(line)
    return out


BLOCKS = blocks()


def free_pair():
    for _ in range(50):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        p = s.getsockname()[1]
        s.close()
        if p < 65000:
            t = socket.socket()
            try:
                t.bind(("127.0.0.1", p + 1))
                return p
            except OSError:
                pass
            finally:
                t.close()
    raise RuntimeError("no free port pair")


def run(code, port, timeout=TIMEOUT):
    env = dict(os.environ, MODEM_PORT=str(port), PYTHONUNBUFFERED="1")
    return subprocess.run([sys.executable, "-"], input=code, text=True, capture_output=True, cwd=ROOT, env=env, timeout=timeout)


@pytest.fixture(scope="module")
def stations():
    code = next(c for _, tag, c in BLOCKS if tag == "emulator")
    port = free_pair()
    env = dict(os.environ, MODEM_PORT=str(port), PYTHONUNBUFFERED="1")
    p = subprocess.Popen([sys.executable, "-"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=ROOT, env=env)
    p.stdin.write(code)
    p.stdin.close()
    line = p.stdout.readline()                                   # waits for "ready" (imports numpy, builds the emulator)
    assert line.startswith("ready"), line + p.stdout.read()
    yield port
    p.kill()
    p.wait()


def test_the_guide_has_the_expected_examples():
    tags = [t for _, t, _ in BLOCKS]
    assert tags.count("emulator") == 1 and tags.count("receive") == 1
    assert len(BLOCKS) >= 9


@pytest.mark.parametrize("name,tag,code", [b for b in BLOCKS if b[1] not in ("emulator", "receive")], ids=[b[0] for b in BLOCKS if b[1] not in ("emulator", "receive")])
def test_example_runs(stations, name, tag, code):
    r = run(code, stations)
    assert r.returncode == 0, f"{name}\n--- stdout\n{r.stdout}\n--- stderr\n{r.stderr}"


def test_receive_example_gets_a_message_from_the_other_station(stations):
    code = next(c for _, tag, c in BLOCKS if tag == "receive")
    env = dict(os.environ, MODEM_PORT=str(stations + 1), PYTHONUNBUFFERED="1")
    p = subprocess.Popen([sys.executable, "-"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=ROOT, env=env)
    p.stdin.write(code)
    p.stdin.close()
    try:
        time.sleep(2.0)                                          # let it connect
        from tnc.native_client import NativeClient
        a = NativeClient.connect("127.0.0.1", stations, "sender", timeout=10)
        try:
            assert a.send("OE3BBB", b"guide test message", timeout=60).name == "delivered"
        finally:
            a.close()
        end, lines = time.time() + 30, []                        # earlier examples also sent messages to station B: look for ours
        while time.time() < end and p.poll() is None:
            line = p.stdout.readline()
            lines.append(line)
            if "guide test message" in line:
                break
        assert p.poll() is None, "the receiver must keep running"
        assert any("from OE3AAA" in x and "guide test message" in x for x in lines), lines
    finally:
        p.kill()
        p.wait()

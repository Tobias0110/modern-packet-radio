# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""pmft through real KISS TCP and the tnc.server loopback / emulator backends, the web UI, the CLI (task 0041)."""
import json
import os
import shutil
import socket
import threading
import time
import urllib.error
import urllib.request

import pytest

from apps.filexfer import __main__ as cli
from apps.filexfer import measure
from apps.filexfer.engine import Config
from apps.filexfer.station import KissTcp, LinkTransport, Station
from apps.filexfer.webui import WebUI
from tnc import kiss, links
from tnc.server import TncServer


def wait_for(cond, t=30.0):
    end = time.time() + t
    while time.time() < end and not cond():
        time.sleep(0.02)
    return cond()


@pytest.fixture
def loopback_stations(tmp_path):
    la, lb = links.LoopbackLink.pair()
    sa, sb = TncServer(la, port=0, poll_s=0.002).start(), TncServer(lb, port=0, poll_s=0.002).start()
    a = Station("OE3AAA", KissTcp("127.0.0.1", sa.port), str(tmp_path / "a"), Config(limit_s=60), tick_s=0.002).start()
    b = Station("OE3BBB", KissTcp("127.0.0.1", sb.port), str(tmp_path / "b"), Config(auto_accept={"OE3AAA"}), tick_s=0.002).start()
    yield a, b
    a.stop()
    b.stop()
    sa.stop()
    sb.stop()


def test_loopback_transfer_through_kiss_tcp(loopback_stations):
    a, b = loopback_stations
    data = measure.test_file(50_000, 3)
    job = a.node.send_bytes(data, "t.bin", "OE3BBB", False)
    assert wait_for(lambda: not job.active)
    assert job.state == "done", job.detail
    got = os.path.join(b.node.quarantine.root, "t.bin")
    assert open(got, "rb").read() == data
    assert wait_for(lambda: a.transport.hw_supported is True, 5)      # the TNC answers SETHARDWARE QUERY_RX


def test_kiss_client_keeps_working_after_garbage_and_reconnects(loopback_stations):
    a, b = loopback_stations
    a.transport.sock.sendall(b"\xc0\xdb\x00garbage\xc0" * 50)            # broken KISS escapes towards the server
    data = measure.test_file(3000, 1)
    job = a.node.send_bytes(data, "t.bin", "OE3BBB", False)
    assert wait_for(lambda: not job.active) and job.state == "done"


def test_plain_kiss_tnc_never_answers_hardware_queries(tmp_path):
    """A TNC that only knows data frames (Direwolf style): the client stops asking after three unanswered QUERY_RX."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    got = []

    def serve():
        c, _ = srv.accept()
        dec = kiss.Decoder()
        c.settimeout(0.2)
        end = time.time() + 5
        while time.time() < end:
            try:
                d = c.recv(1000)
            except socket.timeout:
                continue
            if not d:
                break
            got.extend(dec.feed(d))
    th = threading.Thread(target=serve, daemon=True)
    th.start()
    t = KissTcp("127.0.0.1", srv.getsockname()[1], hw_every_s=0.05)
    for _ in range(40):
        t.maintain(time.monotonic(), True)
        time.sleep(0.02)
    t.close()
    th.join(6)
    srv.close()
    assert t.hw_supported is False and t.hw_requests == 3 and t.rx_info() is None
    assert sum(1 for f in got if f.cmd == kiss.CMD_SETHARDWARE) == 3


def test_station_without_tnc_connection_reports_status(tmp_path):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    st = Station("OE3AAA", KissTcp("127.0.0.1", port), str(tmp_path), tick_s=0.005).start()
    try:
        assert "no connection" in st.snapshot()["tnc"]
    finally:
        st.stop()


def test_emulator_backend_transfer():
    r = measure.simulate(20_000, 5, backend="emulator", scale=20.0, snr_db=25.0, fd_hz=2.0)
    assert r["state"] == "done", r["detail"]
    assert r["received"], "file arrived intact"
    assert 0.5 < r["frac_ceiling"] <= 1.05
    assert r["frac_phy"] < 0.5


def test_loopback_backend_transfer():
    r = measure.simulate(30_000, 2, backend="loopback")
    assert r["state"] == "done" and r["received"]


# ------------------------------------------------------------------------------------------------------ web UI
@pytest.fixture
def web(tmp_path):
    la, lb = links.LoopbackLink.pair()
    a = Station("OE3AAA", LinkTransport(la), str(tmp_path / "a"), Config(limit_s=60), tick_s=0.002).start()
    b = Station("OE3BBB", LinkTransport(lb), str(tmp_path / "b"), Config(), tick_s=0.002).start()
    wa, wb = WebUI(a, port=0).start(), WebUI(b, port=0).start()
    yield a, b, wa, wb
    wa.stop()
    wb.stop()
    a.stop()
    b.stop()


def http(w, path, data=None, method=None, token=True, host=None, headers=None):
    h = dict(headers or {})
    if token:
        h["X-Pmft-Token"] = w.token
    if host:
        h["Host"] = host
    req = urllib.request.Request(f"http://127.0.0.1:{w.port}{path}", data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def test_web_page_and_state(web):
    a, b, wa, wb = web
    code, body, h = http(wa, "/")
    assert code == 200 and b"pmft" in body and wa.token.encode() in body and b"viewport" in body
    code, body, _ = http(wa, "/api/state")
    s = json.loads(body)
    assert s["call"] == "OE3AAA" and s["jobs"] == [] and s["limit_s"] == 60


def test_web_post_needs_token_and_right_host(web):
    a, b, wa, wb = web
    assert http(wa, "/api/abort", b"{}", "POST", token=False)[0] == 403
    assert http(wa, "/api/abort", b"{}", "POST", headers={"X-Pmft-Token": "wrong"}, token=False)[0] == 403
    assert http(wa, "/api/state", host="evil.example.com")[0] == 403          # DNS rebinding guard
    assert http(wa, "/api/abort", b'{"job": 99}', "POST")[0] == 200


def test_web_send_accept_and_download(web):
    a, b, wa, wb = web
    data = measure.test_file(8000, 1)
    code, body, _ = http(wa, "/api/send?dest=OE3BBB&name=hello.bin&deflate=off", data, "POST")
    assert code == 200 and json.loads(body)["ok"]
    assert wait_for(lambda: json.loads(http(wb, "/api/state")[1])["offers"], 5)      # b must accept
    offers = json.loads(http(wb, "/api/state")[1])["offers"]
    assert offers[0]["src"] == "OE3AAA" and offers[0]["name"] == "hello.bin"
    assert json.loads(http(wb, "/api/accept", json.dumps({"id": offers[0]["id"]}).encode(), "POST")[1])["ok"]
    assert wait_for(lambda: json.loads(http(wa, "/api/state")[1])["jobs"][0]["state"] == "done", 30)
    files = json.loads(http(wb, "/api/state")[1])["files"]
    assert [f["name"] for f in files] == ["hello.bin"]
    code, body, h = http(wb, "/files/hello.bin")
    assert code == 200 and body == data and "attachment" in h["Content-Disposition"] and h["Content-Type"] == "application/octet-stream"
    assert http(wb, "/files/..%2F..%2Fetc%2Fpasswd")[0] == 404
    assert http(wb, "/files/nothere")[0] == 404


def test_web_long_transfer_warning_and_decision(web):
    a, b, wa, wb = web
    b.node.cfg.auto_accept = frozenset({"OE3AAA"})
    a.node.cfg.assumed_bps = 1000.0               # a TNC at 1 kbit/s: 20 kB takes 160 s
    data = measure.test_file(20_000, 1)
    http(wa, "/api/send?dest=OE3BBB&name=big.bin&deflate=off", data, "POST")
    assert wait_for(lambda: json.loads(http(wa, "/api/state")[1])["jobs"][0]["state"] == "confirm", 10)
    j = json.loads(http(wa, "/api/state")[1])["jobs"][0]
    assert j["warn"]["estimate_s"] > 60 and j["frames"] == 0
    assert json.loads(http(wa, "/api/confirm", json.dumps({"job": j["id"], "go": False}).encode(), "POST")[1])["ok"]
    assert wait_for(lambda: json.loads(http(wa, "/api/state")[1])["jobs"][0]["state"] == "aborted", 5)


def test_web_hostile_names_are_not_html_and_send_errors(web):
    a, b, wa, wb = web
    http(wa, "/api/send?dest=OE3BBB&name=%3Cscript%3Ealert(1)%3C%2Fscript%3E.html&deflate=off", b"x" * 100, "POST")
    assert wait_for(lambda: json.loads(http(wb, "/api/state")[1])["offers"], 5)
    o = json.loads(http(wb, "/api/state")[1])["offers"][0]
    assert o["orig_name"].startswith("<script>")            # data, shown by textContent in the page, never inserted as HTML
    page = http(wb, "/")[1]
    assert b"<script>alert" not in page and b"innerHTML" not in page
    assert http(wa, "/api/send?dest=BAD!!&name=x", b"abc", "POST")[0] == 400
    assert http(wa, "/api/send?dest=OE3BBB&name=x", b"", "POST")[0] == 400
    assert http(wa, "/api/nothing", b"{}", "POST")[0] == 404
    assert http(wa, "/api/accept", b"not json", "POST")[0] == 400


def test_web_autoaccept_setting(web):
    a, b, wa, wb = web
    http(wb, "/api/autoaccept", json.dumps({"calls": "oe3aaa, OE1XYZ-5"}).encode(), "POST")
    assert sorted(b.node.cfg.auto_accept) == ["OE1XYZ-5", "OE3AAA"]


# ------------------------------------------------------------------------------------------------------ CLI
def test_cli_testfile_is_deterministic(tmp_path, capsys):
    p1, p2 = tmp_path / "a.bin", tmp_path / "b.bin"
    assert cli.main(["testfile", "100k", "--seed", "4", "--out", str(p1)]) == 0
    cli.main(["testfile", "100000", "--seed", "4", "--out", str(p2)])
    assert p1.read_bytes() == p2.read_bytes() and len(p1.read_bytes()) == 100000
    cli.main(["testfile", "1m", "--out", str(tmp_path / "c.bin")])
    assert (tmp_path / "c.bin").stat().st_size == 1_000_000
    assert measure.test_file(1000, 1) != measure.test_file(1000, 2)


def test_cli_measure_writes_run_log(tmp_path, capsys):
    out = tmp_path / "run"
    assert cli.main(["measure", "30000", "--out", str(out), "--loss", "0.05"]) == 0
    txt = (out / "summary.txt").read_text()
    assert "goodput" in txt and "30000 bytes" in txt and "single-frame ceiling" in txt
    rows = (out / "run.csv").read_text().splitlines()
    assert rows[0].startswith("t,what,cum") and len(rows) > 3
    assert (out / "events.jsonl").exists()


def test_cli_send_over_loopback_pair(tmp_path, capsys):
    la, lb = links.LoopbackLink.pair()
    sa, sb = TncServer(la, port=0, poll_s=0.002).start(), TncServer(lb, port=0, poll_s=0.002).start()
    b = Station("OE3BBB", KissTcp("127.0.0.1", sb.port), str(tmp_path / "b"), Config(auto_accept={"OE3AAA"}), tick_s=0.002).start()
    f = tmp_path / "send.txt"
    f.write_bytes(b"hello from the CLI\n" * 200)
    try:
        rc = cli.main(["send", str(f), "--to", "OE3BBB", "--call", "OE3AAA", "--kiss", f"127.0.0.1:{sa.port}", "--dir", str(tmp_path / "a"), "--yes"])
        assert rc == 0
        assert (tmp_path / "b" / "send.txt").read_bytes() == f.read_bytes()
    finally:
        b.stop()
        sa.stop()
        sb.stop()
    assert "done" in capsys.readouterr().out


@pytest.mark.skipif(shutil.which("direwolf") is None, reason="Direwolf not installed; see apps/filexfer/README.md for how to run it")
def test_direwolf_is_present():
    # A transfer through Direwolf needs an audio path between two instances (virtual sound cards); it is done by hand as described in
    # the README. Here we only record that the binary exists.
    assert shutil.which("direwolf")


# ---------------------------------------------------------------- max-rate profile (task 0044 item 3)
def test_kiss_tcp_asks_the_tnc_for_the_largest_frame(loopback_stations):
    a, b = loopback_stations
    assert a.transport.max_frame() == 7902 and a.transport.limits["max_burst_airtime_s"] == 3.0


def test_max_rate_profile_uses_the_largest_block_and_the_256_profile_stays(tmp_path):
    la, lb = links.LoopbackLink.pair()
    sa, sb = TncServer(la, port=0, poll_s=0.002).start(), TncServer(lb, port=0, poll_s=0.002).start()
    try:
        cfgs = (Config(limit_s=60, max_rate=True), Config(auto_accept={"OE3AAA"}))
        a = Station("OE3AAA", KissTcp("127.0.0.1", sa.port), str(tmp_path / "a"), cfgs[0], tick_s=0.002).start()
        b = Station("OE3BBB", KissTcp("127.0.0.1", sb.port), str(tmp_path / "b"), cfgs[1], tick_s=0.002).start()
        data = measure.test_file(60_000, 5)
        job = a.node.send_bytes(data, "t.bin", "OE3BBB", False)
        assert job.block == 7875 and wait_for(lambda: not job.active) and job.state == "done", job.detail
        assert open(os.path.join(b.node.quarantine.root, "t.bin"), "rb").read() == data
        sa.link.set_burst_limits(max_burst_bytes=2048)                          # the TNC accepts less: the next transfer follows
        job2 = a.node.send_bytes(data, "t2.bin", "OE3BBB", False)
        assert job2.block == 2036 - 27 and wait_for(lambda: not job2.active) and job2.state == "done", job2.detail
        a.node.cfg.max_rate = False                                            # AX.25 profile: 256 bytes
        assert a.node.send_bytes(data, "t3.bin", "OE3BBB", False).block == 256
        a.node.abort(a.node.snapshot()["jobs"][0]["id"])
    finally:
        a.stop()
        b.stop()
        sa.stop()
        sb.stop()


def test_max_rate_falls_back_to_256_for_a_tnc_that_does_not_answer(tmp_path):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(1)                                                                # accepts and never answers (plain KISS TNC)
    t = KissTcp("127.0.0.1", s.getsockname()[1])
    from apps.filexfer.engine import Node
    from apps.filexfer.store import Quarantine
    n = Node("OE3AAA", Quarantine(str(tmp_path / "q")), lambda f: None, config=Config(max_rate=True), tnc_max_frame=lambda: t.max_frame(wait_s=0.2))
    assert t.max_frame(wait_s=0.2) is None and n.block_size() == 256
    t.close()
    s.close()


def test_radio_backend_profiles_complete_and_max_rate_is_faster():
    ax = measure.simulate(120_000, backend="radio", mode=10, rate=0, snr_db=30.0, block=256)
    mr = measure.simulate(120_000, backend="radio", mode=10, rate=0, snr_db=30.0, max_rate=True)
    assert ax["state"] == mr["state"] == "done" and ax["received"] and mr["received"]
    assert ax["block"] == 256 and mr["block"] == 7875 and mr["max_frame"] == 7902
    assert mr["goodput_bps"] > ax["goodput_bps"] > 40_000
    slow = measure.simulate(20_000, backend="radio", mode=0, rate=2, snr_db=20.0, max_rate=True)       # QPSK 1/2 7.08k: 3 s air time binds
    assert slow["state"] == "done" and 2000 < slow["block"] < 2400 and slow["received"]

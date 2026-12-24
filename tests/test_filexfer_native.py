# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""pmft native profile (task 0050): file transfer as native messages. In process on radiolink with a virtual clock (nativesim: loss, resume, offer
refused, the modem's limit falling, a lost connection) and through two real native servers + clients on radio_pair (TCP, scaled clock), also with a
KISS client on the same core."""
import os
import socket
import time

import pytest

from analysis.native_goodput_0048 import snr_for_per
from apps.filexfer import nativesim
from apps.filexfer import protocol as P
from apps.filexfer.engine import Config
from apps.filexfer.measure import test_file as seeded_file
from apps.filexfer.station import NativeStation
from tnc import ax25, kiss, radiolink, server
from tnc import native_wire as W
from tnc.native import NativeService
from tnc.native_client import NativeClient

FR = ax25.i_frame("OE3BBB-1", "OE3AAA", 1, 2, b"ax25 payload")


def rx_files(node):
    d = node.quarantine.root
    return {n: open(os.path.join(d, n), "rb").read() for n in os.listdir(d) if not n.startswith(".")}


def pair(tmp_path, cfg_a=None, cfg_b=None, **kw):
    kw.setdefault("snr_db", 40.0)
    kw.setdefault("fd_hz", 0)
    kw.setdefault("mode", 10)
    return nativesim.native_pair(str(tmp_path), cfg_a or Config(max_rate=True, limit_s=1e9, auto_accept={"OE3AAA"}), cfg_b or Config(auto_accept={"OE3AAA"}), **kw)


def go(clk, a, b, job, max_s=3000):
    return nativesim.run_events([a, b], clk, lambda: not job.active, max_s)


# ------------------------------------------------------------------ in process (virtual clock)
def test_clean_transfer_blocks_are_the_whole_message_and_reach_the_table_rate(tmp_path):
    clk, a, b = pair(tmp_path)
    data = seeded_file(300_000, 1)
    job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    go(clk, a, b, job)
    assert job.state == "done", job.detail
    assert rx_files(b.node) == {"f.bin": data} and os.listdir(b.node.quarantine.partial_dir) == []
    assert job.block == a.link.max_frame - P.DATA_HEADER == 7891                     # no AX.25 header: 16 bytes more than the UI profile's 7875
    assert job.retx == 0 and job.rounds == 0                                         # no report rounds
    kbps = len(data) * 8 / (job.t_end - job.t_create) / 1e3
    assert kbps > 100                                                                # 64-QAM 5/6 at 28.3 ksym/s (table: 104.1 at 7936 B)
    assert b.link.stats["exchanges"] == 2                                            # ACCEPT and the final report: nothing else came back from the receiver
    assert b.node.counters["rx_pmft"] > 0 and job.frames_sent == job.nblocks == 39


def test_automatic_mode_block_is_the_burst_filling_size_below_the_2414_byte_limit(tmp_path):
    clk, a, b = pair(tmp_path, mode=None, snr_db=30.0)
    assert a.link.max_frame == 2414
    data = seeded_file(60_000, 2)
    job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    assert job.block == 1974 - P.DATA_HEADER == 1963                    # task 0052: 4 messages of 1974 B fill the 7936 B burst (3 x 2414 B left it 92 % full)
    assert a.link.max_frame - P.DATA_HEADER > job.block                  # and never above the limit
    go(clk, a, b, job)
    assert job.state == "done" and rx_files(b.node) == {"f.bin": data}


def test_block_option_and_ax25_profile_cap_the_block_below_the_limit(tmp_path):
    clk, a, b = pair(tmp_path, cfg_a=Config(max_rate=False, block=256, limit_s=1e9, auto_accept={"OE3AAA"}))
    data = seeded_file(5000, 2)
    job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    assert job.block == 256
    go(clk, a, b, job)
    assert job.state == "done" and rx_files(b.node) == {"f.bin": data}


def test_lossy_channel_failed_blocks_are_repeated_by_the_program(tmp_path):
    snr = snr_for_per(10, 0.10)
    cfg = Config(max_rate=True, limit_s=1e9, auto_accept={"OE3AAA"}, msg_retries=0)          # the modem does not retry: every lost block is reported failed
    clk, a, b = pair(tmp_path, cfg_a=cfg, snr_db=snr, seed=3)
    data = seeded_file(150_000, 5)
    job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    go(clk, a, b, job, 6000)
    assert job.state == "done", job.detail
    assert rx_files(b.node) == {"f.bin": data}
    assert job.retx > 0 and job.nat.failed_msgs == job.retx                          # every failed block was sent again, and nothing else


def test_lossy_channel_with_the_modems_own_retries(tmp_path):
    clk, a, b = pair(tmp_path, snr_db=snr_for_per(10, 0.10), seed=4)
    data = seeded_file(150_000, 6)
    job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    go(clk, a, b, job, 6000)
    assert job.state == "done" and rx_files(b.node) == {"f.bin": data}
    assert a.link.stats["retries"] > 0


def test_hash_mismatch_is_reported_as_failure(tmp_path):
    clk, a, b = pair(tmp_path)
    data = seeded_file(20_000, 1)
    job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    job.stored_bytes = b"\x00" + job.stored_bytes[1:]                                # what arrives is not what the offer's hashes describe (the end-to-end check is the program's)
    go(clk, a, b, job)
    assert job.state == "failed" and rx_files(b.node) == {}


def test_resume_after_link_lost(tmp_path):
    cfg = Config(max_rate=True, limit_s=1e9, auto_accept={"OE3AAA"}, native_lost_s=20.0)
    clk, a, b = pair(tmp_path, cfg_a=cfg, seed=2)
    data = seeded_file(400_000, 7)
    job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    nativesim.run_events([a, b], clk, lambda: job.confirmed_bytes > 150_000, 600)
    for s in (a, b):
        s.link.env.ch.snr_db = -30.0                                                # the link dies
    go(clk, a, b, job, 600)
    assert job.state == "failed" and "link lost" in job.detail
    assert 150_000 < job.confirmed_bytes < len(data)
    assert len(os.listdir(b.node.quarantine.partial_dir)) > 0                       # partial file kept
    for s in (a, b):
        s.link.env.ch.snr_db = 40.0
    for s in (a, b):                                                                # what the modem still had queued in the dead link is gone with the connection
        s.link.agg.queue.clear()
    job2 = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    go(clk, a, b, job2)
    assert job2.state == "done", job2.detail
    assert job2.resume_bytes >= 150_000 and job2.frames_sent < job2.nblocks         # only the missing blocks went again
    assert rx_files(b.node) == {"f.bin": data}


def test_offer_refused_by_the_user_and_accepted_later(tmp_path):
    clk, a, b = pair(tmp_path, cfg_b=Config())                                       # no auto-accept: the user decides
    data = seeded_file(30_000, 1)
    job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    nativesim.run_events([a, b], clk, lambda: bool(b.node.pending), 60)
    oid = next(iter(b.node.pending))
    assert b.node.reject(oid)
    go(clk, a, b, job, 60)
    assert job.state == "rejected" and a.link.stats["data_bursts"] == 1             # only the OFFER went out: no DATA to a refusing station
    assert rx_files(b.node) == {}
    job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    nativesim.run_events([a, b], clk, lambda: bool(b.node.pending), 60)
    assert b.node.accept(next(iter(b.node.pending)))
    go(clk, a, b, job)
    assert job.state == "done" and rx_files(b.node) == {"f.bin": data}


def test_offer_refused_by_the_cap(tmp_path):
    from apps.filexfer.store import Quarantine
    clk, a, b = pair(tmp_path)
    b.node.quarantine = Quarantine(str(tmp_path / "b"), cap_file=10_000)
    job = a.node.send_bytes(seeded_file(30_000, 1), "f.bin", "OE3BBB", False)
    go(clk, a, b, job, 60)
    assert job.state == "rejected" and a.link.stats["data_bursts"] == 1


def test_message_limit_falling_below_the_block_restarts_with_smaller_blocks(tmp_path):
    clk, a, b = pair(tmp_path)
    data = seeded_file(120_000, 8)
    job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    first = job.block
    nativesim.run_events([a, b], clk, lambda: job.confirmed_bytes > 20_000, 60)
    assert a.link.set_burst_limits(max_burst_airtime_s=0.3)                          # the air-time cap now allows fewer bytes per message
    assert a.link.max_frame < first + P.DATA_HEADER
    nativesim.run_events([a, b], clk, lambda: job.state == "restarted", 120)
    assert job.state == "restarted"
    job2 = max(a.node.jobs.values(), key=lambda j: j.id)
    assert job2 is not job and job2.block + P.DATA_HEADER <= a.link.max_frame < first
    go(clk, a, b, job2)
    assert job2.state == "done", job2.detail
    assert rx_files(b.node) == {"f.bin": data}


def test_connection_reset_sends_the_blocks_in_flight_again(tmp_path):
    clk, a, b = pair(tmp_path)
    data = seeded_file(150_000, 9)
    job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    nativesim.run_events([a, b], clk, lambda: job.confirmed_bytes > 30_000 and job.nat.inflight, 60)
    n = len(job.nat.inflight)
    assert n > 0
    a.node.on_link_reset()                                                          # the results of those blocks are lost with the connection
    assert not job.nat.inflight and len(job.nat.retry) >= n
    go(clk, a, b, job)
    assert job.state == "done" and rx_files(b.node) == {"f.bin": data}
    assert job.retx >= n


def test_the_native_decoder_accepts_the_full_block():
    assert P.NATIVE_MAX_BLOCK == 7891 == P.FRAME_MAX - P.DATA_HEADER
    assert P.decode(P.encode_data(1, 2, b"x" * P.NATIVE_MAX_BLOCK)) is not None


# ------------------------------------------------------------------ through TCP: native servers and clients on radio_pair
SCALE = 20.0


def scaled_clock():
    t0 = time.monotonic()
    return lambda: (time.monotonic() - t0) * SCALE


def wait_for(cond, t=60.0):
    end = time.time() + t
    while time.time() < end and not cond():
        time.sleep(0.01)
    return cond()


@pytest.fixture
def tcp_pair(tmp_path):
    made = []

    def build(snr=40.0, mode=10, kiss_too=False, cfg_a=None):
        clk = scaled_clock()
        a, b = radiolink.radio_pair(snr_db=snr, fd_hz=0, clock=clk, mode=mode, rate=0 if mode is not None else None, seed=5)
        if kiss_too:
            sa = server.TncServer(a, port=0, poll_s=0.002, native=NativeService(a, port=0, poll_s=0.002)).start()
            sb = server.TncServer(b, port=0, poll_s=0.002, native=NativeService(b, port=0, poll_s=0.002)).start()
            pa, pb = sa.native.port, sb.native.port
        else:
            from tnc.native import NativeServer
            sa, sb = NativeServer(a, port=0, poll_s=0.002).start(), NativeServer(b, port=0, poll_s=0.002).start()
            pa, pb = sa.port, sb.port
        ca = NativeStation("OE3AAA", "127.0.0.1", pa, str(tmp_path / "a"), cfg_a or Config(limit_s=1e9, max_rate=True), clk, tick_s=0.002).start()
        cb = NativeStation("OE3BBB", "127.0.0.1", pb, str(tmp_path / "b"), Config(auto_accept={"OE3AAA"}), clk, tick_s=0.002).start()
        made.append((ca, cb, sa, sb))
        return a, b, ca, cb, sa, sb

    yield build
    for ca, cb, sa, sb in made:
        ca.stop()
        cb.stop()
        sa.stop()
        sb.stop()


def test_tcp_transfer_between_two_native_servers(tcp_pair):
    a, b, ca, cb, sa, sb = tcp_pair()
    data = seeded_file(120_000, 3)
    job = ca.node.send_bytes(data, "t.bin", "OE3BBB", False)
    assert wait_for(lambda: not job.active)
    assert job.state == "done", job.detail
    assert open(os.path.join(cb.node.quarantine.root, "t.bin"), "rb").read() == data
    assert job.block == 7891 and a.stats["exchanges"] > 10
    assert sa.stats["results"] >= job.nblocks                                        # one TX_RESULT per block message replaced the REPORT rounds


def test_tcp_transfer_with_loss(tcp_pair):
    a, b, ca, cb, sa, sb = tcp_pair(snr=snr_for_per(10, 0.10), cfg_a=Config(limit_s=1e9, max_rate=True, msg_retries=0))
    data = seeded_file(100_000, 4)
    job = ca.node.send_bytes(data, "t.bin", "OE3BBB", False)
    assert wait_for(lambda: not job.active, 120)
    assert job.state == "done", job.detail
    assert open(os.path.join(cb.node.quarantine.root, "t.bin"), "rb").read() == data
    assert job.retx > 0


def test_tcp_limit_is_asked_again_after_a_setting_changed_event(tcp_pair):
    a, b, ca, cb, sa, sb = tcp_pair(mode=None)
    assert ca.out.max_message(fresh=True) == 2414
    c2 = NativeClient.connect("127.0.0.1", sa.port, "x", timeout=3) if False else None   # one client only: the station's own client sets the mode
    assert ca.client.set_mode(10, 0)
    assert ca.out.max_message(fresh=True) == 7902
    job = ca.node.send_bytes(seeded_file(20_000, 1), "t.bin", "OE3BBB", False)
    assert job.block == 7891
    assert wait_for(lambda: not job.active) and job.state == "done"


def test_mixed_with_a_kiss_client_on_the_same_core(tcp_pair):
    a, b, ca, cb, sa, sb = tcp_pair(kiss_too=True)
    data = seeded_file(80_000, 2)
    with socket.create_connection(("127.0.0.1", sa.port), timeout=3) as ka, socket.create_connection(("127.0.0.1", sb.port), timeout=3) as kb:
        job = ca.node.send_bytes(data, "t.bin", "OE3BBB", False)
        for _ in range(5):                                                            # KISS traffic to the same partner while the file moves
            ka.sendall(kiss.encode(FR, 0, kiss.CMD_DATA))
            time.sleep(0.05)
        assert wait_for(lambda: not job.active)
        dec, frames = kiss.Decoder(), []
        kb.settimeout(5)
        while len(frames) < 5:
            frames += dec.feed(kb.recv(4096))
    assert job.state == "done", job.detail
    assert open(os.path.join(cb.node.quarantine.root, "t.bin"), "rb").read() == data
    assert [f.data for f in frames] == [FR] * 5                                       # told apart on receive: kind 0 to KISS, kind 1 to the native client


def test_command_line_send_with_interface_native(tmp_path):
    from apps.filexfer import __main__ as cli
    from tnc.native import NativeServer
    a, b = radiolink.radio_pair(snr_db=40, fd_hz=0, mode=10, rate=0, seed=2)          # real time: 30 kB at 64-QAM 5/6 take about 3 s
    sa, sb = NativeServer(a, port=0, poll_s=0.002).start(), NativeServer(b, port=0, poll_s=0.002).start()
    rx = NativeStation("OE3BBB", "127.0.0.1", sb.port, str(tmp_path / "b"), Config(auto_accept={"OE3AAA"}), tick_s=0.002).start()
    try:
        data = seeded_file(30_000, 4)
        f = tmp_path / "x.bin"
        f.write_bytes(data)
        assert cli.main(["send", str(f), "--to", "OE3BBB", "--call", "OE3AAA", "--interface", "native", "--kiss", f"127.0.0.1:{sa.port}", "--dir", str(tmp_path / "a"),
                         "--yes", "--deflate", "off"]) == 0
        assert open(os.path.join(rx.node.quarantine.root, "x.bin"), "rb").read() == data
        with pytest.raises(SystemExit):                                               # no native port there
            cli.main(["send", str(f), "--to", "OE3BBB", "--call", "OE3AAA", "--interface", "native", "--kiss", "127.0.0.1:1", "--yes"])
    finally:
        rx.stop()
        sa.stop()
        sb.stop()


def test_grid_cell_runs_both_interfaces_and_the_native_one_needs_no_rounds():
    from apps.filexfer.native_grid import run_one
    k, n = run_one(("kiss", 10, 40.0, 0.0, 100_000, 1)), run_one(("native", 10, 40.0, 0.0, 100_000, 1))
    assert k["verified"] and n["verified"] and k["rounds"] == 1 and n["rounds"] == 0
    assert n["block"] == 7891 and k["block"] == 7875
    assert n["goodput_kbps"] > k["goodput_kbps"] > 90
    assert n["goodput_table_conv_kbps"] < n["goodput_kbps"]

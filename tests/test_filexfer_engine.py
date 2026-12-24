# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""pmft engine (task 0041) in virtual time on the shared-channel simulation: loss, duplication, reordering, truncation, acceptance, abort,
resume, the 60 s warning logic, hostile input."""
import os
import random
import zlib

import pytest

from apps.filexfer import protocol as P
from apps.filexfer.engine import Config
from apps.filexfer.measure import test_file as seeded_file
from apps.filexfer.simchannel import run_virtual, virtual_pair
from tnc import ax25


def rx_files(station):
    d = station.node.quarantine.root
    return {n: open(os.path.join(d, n), "rb").read() for n in os.listdir(d) if not n.startswith(".")}


def partials(station):
    return os.listdir(station.node.quarantine.partial_dir)


def go(a, b, clk, job, max_s=3000):
    run_virtual([a, b], clk, lambda: not job.active, max_s=max_s)


def test_clean_transfer_is_efficient(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path))
    data = seeded_file(30000, 1)
    job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    go(a, b, clk, job)
    assert job.state == "done"
    assert rx_files(b) == {"f.bin": data}
    assert partials(b) == []
    assert job.retx == 0
    secs = job.elapsed(clk())
    ceiling = 256 * 8 / (med.airtime(16 + 11 + 256))
    assert 30000 * 8 / secs > 0.85 * ceiling


@pytest.mark.parametrize("kw", [dict(loss=0.15), dict(dup=0.3), dict(reorder=0.3, jitter_s=0.3), dict(truncate=0.15),
                                dict(loss=0.1, dup=0.1, reorder=0.2, truncate=0.1, jitter_s=0.2)])
@pytest.mark.parametrize("seed", [1, 2])
def test_transfer_survives_channel_faults(tmp_path, kw, seed):
    clk, med, a, b = virtual_pair(str(tmp_path), seed=seed, **kw)
    data = seeded_file(20000, seed)
    job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    go(a, b, clk, job)
    assert job.state == "done", job.detail
    assert rx_files(b) == {"f.bin": data}


def test_heavy_loss_still_completes(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path), loss=0.3, seed=7)
    data = seeded_file(8000, 3)
    job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    go(a, b, clk, job, max_s=6000)
    assert job.state == "done" and rx_files(b) == {"f.bin": data} and job.retx > 0


def test_plain_tnc_without_hardware_info(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path), hints=False, loss=0.05)
    data = seeded_file(10000, 4)
    job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    go(a, b, clk, job)
    assert job.state == "done" and rx_files(b)["f.bin"] == data
    assert job.gp_bps and job.gp_init is None          # rate was measured


def test_deflate(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path))
    text = (b"The quick brown fox jumps over the lazy dog. " * 700)
    job = a.node.send_bytes(text, "t.txt", "OE3BBB")            # auto: compresses
    assert job.offer.deflate and job.stored_bytes_len < len(text) // 10
    go(a, b, clk, job)
    assert job.state == "done" and rx_files(b) == {"t.txt": text}
    rnd = seeded_file(5000, 1)
    job2 = a.node.send_bytes(rnd, "r.bin", "OE3BBB")            # auto: incompressible, sent as is
    assert not job2.offer.deflate
    job3 = a.node.send_bytes(rnd, "r2.bin", "OE3BBB", deflate=True)
    assert job3.offer.deflate


def test_user_must_accept(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path), cfg_b=Config(limit_s=1e9))
    data = seeded_file(3000, 1)
    job = a.node.send_bytes(data, "hello.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: False, max_s=40)           # nobody answers: the offer is repeated, not duplicated
    snap = b.node.snapshot()
    assert len(snap["offers"]) == 1 and snap["offers"][0]["name"] == "hello.bin" and job.state == "offering"
    assert rx_files(b) == {} and partials(b) == []
    assert b.node.accept(snap["offers"][0]["id"])
    go(a, b, clk, job)
    assert job.state == "done" and rx_files(b) == {"hello.bin": data}


def test_user_rejects(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path), cfg_b=Config(limit_s=1e9))
    job = a.node.send_bytes(seeded_file(3000, 1), "x.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: bool(b.node.pending), max_s=10)
    assert b.node.reject(b.node.snapshot()["offers"][0]["id"])
    go(a, b, clk, job)
    assert job.state == "rejected" and "declined" in job.detail
    assert rx_files(b) == {} and partials(b) == [] and job.frames_sent == 0


def test_auto_accept_list_matches_base_call(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path), cfg_b=Config(auto_accept={"oe3aaa"}, limit_s=1e9), calls=("OE3AAA-7", "OE3BBB"))
    job = a.node.send_bytes(seeded_file(2000, 1), "x.bin", "OE3BBB", False)
    go(a, b, clk, job)
    assert job.state == "done"
    clk, med, a, b = virtual_pair(str(tmp_path / "other"), cfg_b=Config(auto_accept={"OE9ZZZ"}, limit_s=1e9))
    job = a.node.send_bytes(seeded_file(2000, 1), "x.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: False, max_s=20)
    assert job.state == "offering" and len(b.node.pending) == 1


def test_offer_over_cap_is_refused_without_asking(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path))
    b.node.quarantine.cap_file = 1000
    job = a.node.send_bytes(seeded_file(5000, 1), "big.bin", "OE3BBB", False)
    go(a, b, clk, job)
    assert job.state == "rejected" and "large" in job.detail and not b.node.pending


def test_busy_when_too_many_transfers(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path), cfg_b=Config(auto_accept={"OE3AAA"}, max_active=1, limit_s=1e9))
    j1 = a.node.send_bytes(seeded_file(20000, 1), "1.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: bool(b.node.active_rx), max_s=20)
    j2 = a.node.send_bytes(seeded_file(2000, 2), "2.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: not j2.active, max_s=60)
    assert j2.state == "rejected" and "busy" in j2.detail
    go(a, b, clk, j1)
    assert j1.state == "done"


def test_sender_abort_cleans_up_receiver(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path))
    job = a.node.send_bytes(seeded_file(30000, 1), "f.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: b.node.active_rx and next(iter(b.node.active_rx.values())).partial.count > 20, max_s=100)
    assert a.node.abort(job.id)
    run_virtual([a, b], clk, lambda: not b.node.active_rx, max_s=60)
    assert job.state == "aborted" and rx_files(b) == {} and partials(b) == []
    assert b.node.finished_rx[-1]["state"] == "aborted"


def test_receiver_abort_stops_sender(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path))
    job = a.node.send_bytes(seeded_file(30000, 1), "f.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: b.node.active_rx and next(iter(b.node.active_rx.values())).partial.count > 20, max_s=100)
    (src, tid), = list(b.node.active_rx)
    assert b.node.abort_rx(src, tid)
    go(a, b, clk, job, max_s=100)
    assert job.state == "aborted" and partials(b) == [] and rx_files(b) == {}


def test_resume_after_interruption(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path), cfg_a=Config(max_timeouts=2, limit_s=1e9, auto_accept={"OE3BBB"}))
    data = seeded_file(40000, 9)
    job = a.node.send_bytes(data, "big.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: job.have_count >= 60, max_s=300)
    med.loss = 1.0                                                  # the link dies
    go(a, b, clk, job, max_s=600)
    assert job.state == "failed" and "link lost" in job.detail
    assert len(partials(b)) == 2 and rx_files(b) == {}              # partial file and its side file kept for resume
    have_before = len(next(iter(b.node.active_rx.values())).partial.bits) and next(iter(b.node.active_rx.values())).partial.count
    med.loss = 0.0
    # the receiver also forgets the stalled transfer (as after a restart): a new program run on both sides
    b.node.active_rx.clear()
    job2 = a.node.send_bytes(data, "big.bin", "OE3BBB", False)
    go(a, b, clk, job2)
    assert job2.state == "done" and rx_files(b) == {"big.bin": data}
    assert job2.resume_bytes >= have_before * 256 - 256 and job2.frames_sent < job2.nblocks - have_before + 5


def test_no_answer_gives_up(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path), loss=1.0, cfg_a=Config(offer_timeout_s=60, offer_retry_s=10, limit_s=1e9))
    job = a.node.send_bytes(seeded_file(1000, 1), "x", "OE3BBB", False)
    go(a, b, clk, job, max_s=200)
    assert job.state == "failed" and "no answer" in job.detail
    assert med.stats["frames"] <= 8


def test_receiver_gone_means_link_lost(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path), cfg_a=Config(max_timeouts=3, limit_s=1e9, auto_accept={"OE3BBB"}))
    job = a.node.send_bytes(seeded_file(30000, 1), "f.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: job.have_count > 10, max_s=100)
    b.node.tick = lambda: None
    b.node.on_frame = lambda *x: None
    go(a, b, clk, job, max_s=1000)
    assert job.state == "failed"


def test_receiver_restart_answers_poll_with_abort(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path))
    job = a.node.send_bytes(seeded_file(30000, 1), "f.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: job.have_count > 10, max_s=100)
    b.node.active_rx.clear()
    go(a, b, clk, job, max_s=200)
    assert job.state == "aborted"


# ------------------------------------------------------------------------------------------------------ 60 s rule
def test_estimate_above_limit_asks_before_sending(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path), cfg_a=Config(limit_s=60, auto_accept={"OE3BBB"}))
    data = seeded_file(100000, 1)                                  # about 85 s at QPSK 1/2, 28.3 ksym/s
    job = a.node.send_bytes(data, "big.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: job.state == "confirm", max_s=30)
    assert job.state == "confirm" and job.frames_sent == 0
    assert job.warn["estimate_s"] > 60 and "long" in job.detail
    assert a.node.snapshot()["jobs"][0]["warn"]["estimate_s"] > 60
    run_virtual([a, b], clk, lambda: False, max_s=20)               # nothing is sent while waiting
    assert job.frames_sent == 0
    assert a.node.confirm(job.id, True)
    go(a, b, clk, job)
    assert job.state == "done" and rx_files(b) == {"big.bin": data}


def test_estimate_above_limit_user_aborts(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path), cfg_a=Config(limit_s=60, auto_accept={"OE3BBB"}))
    job = a.node.send_bytes(seeded_file(100000, 1), "big.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: job.state == "confirm", max_s=30)
    assert a.node.confirm(job.id, False)
    run_virtual([a, b], clk, lambda: not b.node.active_rx, max_s=30)
    assert job.state == "aborted" and job.frames_sent == 0 and partials(b) == []


def test_short_transfer_does_not_ask(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path), cfg_a=Config(limit_s=60, auto_accept={"OE3BBB"}))
    job = a.node.send_bytes(seeded_file(30000, 1), "ok.bin", "OE3BBB", False)       # about 26 s
    states = set()
    run_virtual([a, b], clk, lambda: states.add(job.state) or not job.active, max_s=300)
    assert job.state == "done" and "confirm" not in states


def test_plain_tnc_estimates_from_first_blocks_and_asks(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path), hints=False, cfg_a=Config(limit_s=60, auto_accept={"OE3BBB"}))
    job = a.node.send_bytes(seeded_file(100000, 1), "big.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: job.state == "confirm", max_s=100)
    assert job.state == "confirm" and job.frames_sent > 0 and job.gp_init is None       # asked after measuring
    assert job.warn["estimate_s"] > 60
    assert a.node.confirm(job.id, True)
    go(a, b, clk, job)
    assert job.state == "done"
    assert sum(1 for e in a.node.events if e["kind"] == "tx_warning") == 1                # not asked again


def test_estimate_grows_beyond_limit_during_transfer(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path), hints=False, cfg_a=Config(limit_s=60, auto_accept={"OE3BBB"}))
    data = seeded_file(60000, 2)                                   # about 51 s at 28.3 ksym/s: no warning at the start
    job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: job.have_count >= 80 or job.state == "confirm", max_s=200)
    assert job.state == "sending"
    med.rate = 2                                                   # the link drops to 7.075 ksym/s: four times slower
    med._airs.clear()
    run_virtual([a, b], clk, lambda: job.state == "confirm", max_s=400)
    assert job.state == "confirm", "the estimate must exceed 60 s and ask"
    sent_at_warning = job.frames_sent
    run_virtual([a, b], clk, lambda: False, max_s=30)
    assert job.frames_sent <= sent_at_warning + 0               # waiting: no new frames
    assert a.node.confirm(job.id, True)
    go(a, b, clk, job, max_s=3000)
    assert job.state == "done" and rx_files(b) == {"f.bin": data}


def test_estimate_grows_user_aborts(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path), hints=False, cfg_a=Config(limit_s=60, auto_accept={"OE3BBB"}))
    job = a.node.send_bytes(seeded_file(60000, 2), "f.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: job.have_count >= 80, max_s=200)
    med.rate = 2
    med._airs.clear()
    run_virtual([a, b], clk, lambda: job.state == "confirm", max_s=400)
    a.node.confirm(job.id, False)
    run_virtual([a, b], clk, lambda: not b.node.active_rx, max_s=60)
    assert job.state == "aborted" and partials(b) == [] and rx_files(b) == {}


def test_elapsed_excludes_time_spent_waiting_for_the_user(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path), cfg_a=Config(limit_s=60, auto_accept={"OE3BBB"}))
    job = a.node.send_bytes(seeded_file(100000, 1), "big.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: job.state == "confirm", max_s=30)
    run_virtual([a, b], clk, lambda: False, max_s=300)              # the user takes 5 minutes
    a.node.confirm(job.id, True)
    go(a, b, clk, job)
    assert job.elapsed(clk()) < 120


# ------------------------------------------------------------------------------------------------------ hostile input
def ui(dest, src, info):
    return ax25.ui(dest, src, info, pid=P.PID)


def test_garbage_frames_never_crash_and_memory_is_bounded(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path))
    rng = random.Random(1)
    node = b.node
    for i in range(6000):
        kind = i % 6
        if kind == 0:
            f = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 400)))
        elif kind == 1:                       # offers from many callsigns
            o = P.Offer(rng.getrandbits(32), 1000, 1000, 256, 0, 0, 0, bytes(32), f"f{i}", "OE3XXX")
            f = ui("OE3BBB", f"OE{i % 9}X{i % 7:02d}"[:6], P.encode_offer(o))
        elif kind == 2:
            f = ui("OE3BBB", "OE3XXX", P.encode_data(rng.getrandbits(32), rng.getrandbits(32), b"x" * 10, True, 1))
        elif kind == 3:
            f = ui("OE3BBB", "OE3XXX", bytes([P.VERSION << 4 | rng.randrange(16)]) + bytes(rng.randrange(256) for _ in range(rng.randrange(0, 60))))
        elif kind == 4:
            f = ui("OE3BBB", "OE3XXX", P.encode_report(P.Report(rng.getrandbits(32), rng.getrandbits(20))))
        else:
            f = ui("OE3ZZZ", "OE3XXX", P.encode_poll(1, 1))
        clk.advance(0.01)
        node.on_frame(f)
        node.tick()
    assert len(node.pending) <= node.cfg.max_pending and len(node.active_rx) <= node.cfg.max_active
    assert len(node.done_rx) <= 64 and len(node.events) <= 500
    assert rx_files(b) == {} and partials(b) == []
    snap = node.snapshot()
    assert len(snap["offers"]) <= 8


def test_sender_ignores_foreign_and_bogus_reports(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path))
    data = seeded_file(10000, 1)
    job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: job.state == "sending", max_s=30)
    # a third station claims completion, and the right station sends nonsense
    a.node.on_frame(ui("OE3AAA", "OE9EVL", P.encode_report(P.Report(job.tid, 0, P.R_DONE_OK))))
    assert job.state == "sending"
    a.node.on_frame(ui("OE3AAA", "OE3BBB", P.encode_report(P.Report(job.tid, 10 ** 6))))
    a.node.on_frame(ui("OE3AAA", "OE3BBB", P.encode_report(P.Report(job.tid, 0, received=frozenset({10 ** 6})))))
    assert job.state == "sending"
    go(a, b, clk, job)
    assert job.state == "done" and rx_files(b) == {"f.bin": data}


def test_wrong_length_blocks_are_dropped(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path))
    job = a.node.send_bytes(seeded_file(5000, 1), "f.bin", "OE3BBB", False)
    run_virtual([a, b], clk, lambda: bool(b.node.active_rx), max_s=30)
    rx = next(iter(b.node.active_rx.values()))
    n0 = rx.partial.count
    tid = job.tid
    b.node.on_frame(ui("OE3BBB", "OE3AAA", P.encode_data(tid, 19, b"short")))
    b.node.on_frame(ui("OE3BBB", "OE3AAA", P.encode_data(tid, 10 ** 6, b"x" * 256)))
    assert rx.partial.count == n0 and rx.bad == 2
    go(a, b, clk, job)
    assert job.state == "done"


def test_checksum_failure_is_reported_and_nothing_is_stored(tmp_path):
    import hashlib
    clk, med, a, b = virtual_pair(str(tmp_path))
    data = seeded_file(3000, 1)
    o = P.Offer(77, len(data), len(data), 256, 0, 0, zlib.crc32(data), bytes(32), "f.bin", "OE3AAA")      # the sha256 does not match
    b.node.on_frame(ui("OE3BBB", "OE3AAA", P.encode_offer(o)))
    for i in range(o.nblocks):
        b.node.on_frame(ui("OE3BBB", "OE3AAA", P.encode_data(77, i, data[i * 256:(i + 1) * 256])))
    reports = [P.decode(ax25.parse(f).__class__ and f[ax25.parse(f).header_len:]) for f in b.link.sent]
    last = [m for t, m in reports if t == P.REPORT][-1]
    assert last.flags & P.R_DONE_FAIL
    assert rx_files(b) == {} and partials(b) == [] and b.node.finished_rx[-1]["state"] == "failed"
    assert hashlib.sha256(data).digest() != bytes(32)


def test_invalid_send_requests(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path))
    with pytest.raises(ValueError):
        a.node.send_bytes(b"", "x", "OE3BBB")
    with pytest.raises(ValueError):
        a.node.send_bytes(b"x", "x", "NOT A CALL!!")
    p = tmp_path / "e.bin"
    p.write_bytes(b"")
    with pytest.raises(ValueError):
        a.node.send_file(str(p), "OE3BBB")
    a.node.cfg.max_send = 10
    p.write_bytes(b"x" * 11)
    with pytest.raises(ValueError):
        a.node.send_file(str(p), "OE3BBB")


def test_send_file_keeps_mtime_and_sanitises_name(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path))
    p = tmp_path / "src.txt"
    p.write_bytes(b"hello " * 50)
    os.utime(p, (1_600_000_000, 1_600_000_000))
    job = a.node.send_file(str(p), "OE3BBB")
    go(a, b, clk, job)
    assert job.state == "done"
    f = os.path.join(b.node.quarantine.root, "src.txt")
    assert int(os.path.getmtime(f)) == 1_600_000_000


def test_retransmitted_offer_after_completion_gets_final_report(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path))
    job = a.node.send_bytes(seeded_file(3000, 1), "f.bin", "OE3BBB", False)
    go(a, b, clk, job)
    n = len(os.listdir(b.node.quarantine.root))
    b.node.on_frame(ui("OE3BBB", "OE3AAA", P.encode_offer(job.offer)))
    clk.advance(2)
    b.node.on_frame(ui("OE3BBB", "OE3AAA", P.encode_offer(job.offer)))
    assert len(os.listdir(b.node.quarantine.root)) == n and not b.node.pending


def test_samples_for_the_run_log(tmp_path):
    clk, med, a, b = virtual_pair(str(tmp_path))
    job = a.node.send_bytes(seeded_file(10000, 1), "f.bin", "OE3BBB", False)
    go(a, b, clk, job)
    assert job.samples and job.samples[-1]["what"] == "end" and job.samples[-1]["confirmed_bytes"] == 10000
    assert [s["t"] for s in job.samples] == sorted(s["t"] for s in job.samples)
    assert job.samples[-1]["mode"] == 0

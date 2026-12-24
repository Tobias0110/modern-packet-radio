# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0097 C.4: the Python type modem_native.BurstTransceiver in WORKER mode.

(i)   configuration: mode / backend / placement / paths are checked before C++ is called (ValueError); the worker arguments of a step object are refused;
(ii)  call order, checked in the binding: a step-mode object refuses start() / stop(), a worker-mode object refuses step_* (RuntimeError);
(iii) the life cycle: start(), state(), a second start() refused, stop() idempotent, set_* / submit_burst refused after stop(), polling after stop() works;
(iv)  a burst received through the FILE back end in worker mode: BURST_RECEIVED with the sent user bytes and an ACK_SENT or a counted dropped ACK;
      wait_events(timeout) releases the GIL (another Python thread keeps running meanwhile) and wakes on an event;
(v)   an operating system that refuses a placement is a RuntimeError from start();
(vi)  the TX LO correction arguments (task 0097 E.4): tx_dc_i / tx_dc_q / tx_scale (task 0098 G: one fixed scale).
Needs the release build (`python3 cpp/build.py release`, $MODEM_NATIVE_DIR); skipped without it.
"""
import glob
import os
import threading
import time

import numpy as np
import pytest

from sim.iqloop import layer as L
from sounder import frame_v1 as F
from tnc import callsign as cs

_DIR = os.environ.get("MODEM_NATIVE_DIR", L.DEFAULT_DIR)
pytestmark = pytest.mark.skipif(not glob.glob(os.path.join(_DIR, "modem_native*.so")), reason="modem_native not built (python3 cpp/build.py release)")

RATE = 150000


def _calls(call_list):
    return [(F.address_hash(c), cs.split(c)[0].encode("ascii"), cs.split(c)[1]) for c in call_list]


def _configure(t, call_list=("OE3BBB",)):
    t.set_local_calls(_calls(call_list)[0])
    t.set_hardware_profile(2727, 7490, 400000, margin=1920)
    t.set_acks_enabled(True)
    t.set_answer_header_only(True)


def _wait(cond, timeout=60.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


def _sender_burst(user, seq=7, dst="OE3BBB"):
    """Samples of one data burst (device rate) built by a step-mode object."""
    N = L.native()
    a = N.BurstTransceiver(mode="step", device_rate=RATE)
    base, code = cs.split("OE3TEC")
    st, ident, n_core, n_dev = a.submit_burst(F.TYPE_DATA, base.encode("ascii"), F.address_hash(dst), seq, 0, 255, code, True, 3, 0, user, 0)
    assert st == "QUEUED"
    return np.frombuffer(a.step_pull_tx(n_dev), dtype=np.complex64)


def test_configuration_errors():
    N = L.native()
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="worker", backend="none")
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="worker", backend="alsa")
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="step", backend="file")
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="step", placement="none")            # a worker argument on a step object is not silently ignored
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="worker", placement="fast")
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="worker", placement={"gpu": None})
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="worker", placement={"rx": (3, "fifo", 0)})      # FIFO priority 1 .. 99
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="worker", placement={"rx": (3, "rr", 5)})
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="worker", placement={"rx": (9999, "other", 0)})
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="worker", rx_file="x" * 300)
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="worker", lock_memory=1)
    with pytest.raises(RuntimeError):
        N.BurstTransceiver(mode="worker", rx_file="/nonexistent-dir/none.cf32")  # the C++ error: SYSTEM_CALL_FAILED
    t = N.BurstTransceiver(mode="worker", placement="product")
    assert t.mode == "worker" and t.state() == "CREATED"


def test_hat_front_end_arguments_are_checked():
    """Task 0097 E.1: the HAT front end's keyword arguments (no device is touched: every case ends before or at the open of a path that does not exist)."""
    N = L.native()
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="step", hat=True, allow_tx=True, spi_dev="/dev/x")          # worker mode only
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="worker", hat=True, spi_dev="/dev/x")                       # allow_tx is required
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="worker", hat=True, allow_tx=True)                          # no SPI path
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="worker", hat=True, allow_tx=True, spi_dev="/dev/x", use_pa=True)   # use_pa needs the gpiochip
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="worker", hat=True, allow_tx=True, spi_dev="/dev/x", pa_fitted=True)   # pa_fitted differs from use_pa
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="worker", allow_tx=True)                                    # a HAT argument without hat=True
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="worker", hat=True, allow_tx=True, spi_dev="x" * 300)
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="worker", hat=1, allow_tx=True, spi_dev="/dev/x")           # a bool
    with pytest.raises(RuntimeError):                                                      # the C++ error: the SPI device cannot be opened
        N.BurstTransceiver(mode="worker", hat=True, allow_tx=True, spi_dev="/nonexistent-dir/spidev", driver_lead=1500, tail=750)
    t = N.BurstTransceiver(mode="worker")
    c = t.counters()
    assert c["front_end_executed"] == 0 and c["front_end_failed"] == 0 and c["front_end_driver_on"] == 0


def test_call_order_is_checked_in_the_binding():
    N = L.native()
    s = N.BurstTransceiver(mode="step", device_rate=RATE)
    assert s.mode == "step"
    with pytest.raises(RuntimeError):
        s.start()
    with pytest.raises(RuntimeError):
        s.stop()
    with pytest.raises(RuntimeError):
        s.drained()
    w = N.BurstTransceiver(mode="worker", device_rate=RATE)
    with pytest.raises(RuntimeError):
        w.step_push_rx(np.zeros(1024, np.complex64))
    with pytest.raises(RuntimeError):
        w.step_pull_tx(10)
    with pytest.raises(RuntimeError):
        w.step_skip_tx(10)
    with pytest.raises(RuntimeError):
        w.step_set_decode_latency(10)
    assert w.counters()["blocks"] == 0


def test_life_cycle():
    N = L.native()
    t = N.BurstTransceiver(mode="worker", device_rate=RATE, io_realtime=True)
    _configure(t)
    t.start()
    assert t.state() == "RUNNING"
    with pytest.raises(RuntimeError):
        t.start()                                                   # one start per object
    assert _wait(lambda: t.device_counter() > 20000)
    with pytest.raises(RuntimeError):
        t.front_end_log()                                           # written by the TX thread: not while it runs
    t.set_acks_enabled(False)                                       # operating state while running
    t.stop()
    assert t.state() == "STOPPED"
    c = t.counters()
    assert c["io_periods"] > 10 and c["rx_errors"] == 0 and c["tx_errors"] == 0
    counter = t.device_counter()
    time.sleep(0.05)
    assert t.device_counter() == counter                            # the stream stopped
    with pytest.raises(RuntimeError):
        t.set_acks_enabled(True)
    with pytest.raises(RuntimeError):
        t.submit_burst(F.TYPE_DATA, b"OE3TEC", 1, 1, 0, 255, 0, False, 0, 0, b"", counter + 1000)
    with pytest.raises(RuntimeError):
        t.start()
    t.stop()                                                        # idempotent
    kinds = [e[0] for e in t.poll_events()]
    assert kinds.count("settings") >= 3                             # the events of the calls are still there after stop()
    log = t.front_end_log()
    assert [a for a, _ in log] == ["TX_DRIVER_OFF"]                  # the safe state of the shutdown (no PA fitted), due at the counter of the stop
    assert log[0][1] >= 20000


def test_a_destroyed_running_object_is_stopped():
    N = L.native()
    t = N.BurstTransceiver(mode="worker", device_rate=RATE, io_realtime=True)
    t.start()
    assert _wait(lambda: t.device_counter() > 3000)
    del t                                                           # the destructor stops the threads (no hang, no crash)


def test_refused_placement_is_a_runtime_error():
    N = L.native()
    t = N.BurstTransceiver(mode="worker", device_rate=RATE, placement={"rx": (1023, "inherit", 0)})
    try:
        t.start()
    except RuntimeError as e:
        assert "rx" in str(e) and "SYSTEM_CALL_FAILED" in str(e)
        assert t.state() == "STOPPED"
        assert t.device_counter() == 0                              # the stream never started
    else:                                                           # a machine with 1024 cores
        t.stop()


def test_file_stream_burst_received_and_wait_events(tmp_path):
    N = L.native()
    user = b"\x80\x00hello worker mode 0123456789" * 3
    burst = _sender_burst(user)
    rng = np.random.default_rng(3)
    lead, tail = 90000, 150000
    x = (rng.standard_normal(lead + len(burst) + tail) + 1j * rng.standard_normal(lead + len(burst) + tail)).astype(np.complex64) * 0.005
    x[lead:lead + len(burst)] += burst
    f = tmp_path / "in.cf32"
    x.tofile(f)
    tx_file = tmp_path / "out.cf32"
    t = N.BurstTransceiver(mode="worker", device_rate=RATE, rx_file=str(f), tx_file=str(tx_file), v3b=False, dc_fit=False)
    _configure(t)
    t.poll_events()                                                 # the settings events
    ticks = []
    stop_ticker = threading.Event()

    def ticker():                                                   # runs only if wait_events releases the GIL
        while not stop_ticker.is_set():
            ticks.append(time.time())
            time.sleep(0.005)

    th = threading.Thread(target=ticker)
    th.start()
    t.start()
    got = []
    t0 = time.time()
    while time.time() - t0 < 120.0:
        if t.wait_events(0.2):
            got += t.poll_events()
        if t.drained():
            got += t.poll_events()
            break
    stop_ticker.set()
    th.join()
    t.stop()
    got += t.poll_events()
    assert len(ticks) > 20, "wait_events must release the GIL"
    bursts = [e for e in got if e[0] == "burst"]
    assert bursts, got
    assert user in [e[-1] for e in bursts]                          # the user bytes are the last field of the tuple
    c = t.counters()
    decided = c["ack_decisions"]["ANSWER_FLAG"]
    assert decided == 1
    assert c["acks_sent"] + c["acks_dropped_capacity"] + c["acks_dropped_busy"] == 1   # placed (moved late when the I/O thread was ahead of the decision: acks_moved_late), or counted dropped
    assert c["io_ended"] == 1 and c["rx_ring_available"] == 0
    assert tx_file.stat().st_size == c["io_periods"] * 1024 * 8


def test_tx_correction_arguments_and_effect(tmp_path):
    """Task 0097 E.4: tx_dc_i / tx_dc_q / tx_scale are validated here (ValueError); the worker adds the offset to every TX sample and the counters say so;
    step mode refuses the offset, scales every burst by the one fixed scale when it is set, and stays identical without them."""
    N = L.native()
    for kw in ({"tx_dc_i": 0.91}, {"tx_dc_q": -0.95}, {"tx_scale": -1.0}, {"tx_scale": 101.0}, {"tx_dc_i": float("nan")}):
        with pytest.raises(ValueError):
            N.BurstTransceiver(mode="worker", device_rate=RATE, **kw)
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="step", device_rate=RATE, tx_dc_i=0.1)      # the offset belongs to the worker's stream
    with pytest.raises(ValueError):
        N.BurstTransceiver(mode="worker", device_rate=RATE, tx_dc_i="0.1")
    # step mode: a scale multiplies the burst, no scale leaves it as it was
    user = bytes((i * 7 + 3) & 0xFF for i in range(100))
    base, code = cs.split("OE3TEC")

    def burst(**kw):
        t = N.BurstTransceiver(mode="step", device_rate=RATE, **kw)
        st, ident, n_core, n_dev = t.submit_burst(F.TYPE_DATA, base.encode("ascii"), F.address_hash("OE3BBB"), 5, 0, 255, code, True, 3, 0, user, 1000)
        assert st == "QUEUED"
        return np.frombuffer(t.step_pull_tx(1000 + n_dev), dtype=np.complex64), t.counters()
    plain, c0 = burst()
    scaled, c1 = burst(tx_scale=1.7)
    assert c0["tx_bursts_scaled"] == 0 and c1["tx_bursts_scaled"] == 1
    assert np.allclose(scaled, plain * 1.7, atol=1e-5)
    # worker mode: the idle stream is the offset
    tx = tmp_path / "tx.cf32"
    t = N.BurstTransceiver(mode="worker", device_rate=RATE, tx_file=str(tx), io_realtime=True, tx_dc_i=0.3, tx_dc_q=-0.2)
    t.start()
    assert _wait(lambda: t.device_counter() > 20000)
    t.stop()
    c = t.counters()
    x = np.fromfile(tx, dtype=np.complex64)
    assert len(x) >= 20000 and np.all(x == np.complex64(0.3 - 0.2j))
    assert c["io_tx_clipped"] == 0 and c["io_tx_max_component"] == pytest.approx(0.3, abs=1e-6)


def test_ack_behind_the_read_position_is_moved_late_not_dropped(tmp_path):
    """Task 0098 B: with a modelled playback latency (io_tx_lead) larger than the turn-around the ACK's planned start is behind the TX read position: it goes out
    at the earliest writable sample, counted in acks_moved_late, the event carries planned and actual start."""
    f = tmp_path / "rx.c64"
    tx_file = tmp_path / "tx.c64"
    user = b"\x80\x00late ack 0123456789" * 3          # the first byte carries the ACK flag
    burst = _sender_burst(user)
    rng = np.random.default_rng(3)
    lead, tail = 90000, 150000
    sig = (rng.standard_normal(lead + len(burst) + tail) + 1j * rng.standard_normal(lead + len(burst) + tail)).astype(np.complex64) * 0.005
    sig[lead:lead + len(burst)] += burst
    sig.tofile(f)
    N = L.native()
    t = N.BurstTransceiver(mode="worker", device_rate=RATE, rx_file=str(f), tx_file=str(tx_file), v3b=False, dc_fit=False, io_tx_lead=20000)
    _configure(t)
    t.poll_events()
    t.start()
    got = []
    t0 = time.time()
    while time.time() - t0 < 120.0:
        if t.wait_events(0.2):
            got += t.poll_events()
        if t.drained():
            got += t.poll_events()
            break
    t.stop()
    got += t.poll_events()
    c = t.counters()
    acks = [e for e in got if e[0] == "ack"]
    assert len(acks) == 1 and c["acks_sent"] == 1, (acks, c["acks_dropped_busy"], c["acks_dropped_capacity"])
    assert c["acks_moved_late"] == 1 and c["acks_dropped_capacity"] == 0
    start, planned, moved = acks[0][2], acks[0][-2], acks[0][-1]
    assert moved and start > planned

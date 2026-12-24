# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Runtime of a pmft station (task 0041): a transport to the TNC, the protocol Node and a worker thread.

Transports (all with .send_frame(ax25) / .poll() -> [(frame, meta)] / .rx_info() / .maintain(now) / .close()):
  KissTcp(host, port)   KISS over TCP: tnc.server (emulator / loopback / later the native module) or Direwolf (KISSPORT 8001).
                        SETHARDWARE QUERY_RX is asked every 2 s while a transfer is active; a TNC that never answers (a plain KISS
                        TNC) is detected after 3 unanswered requests and not asked again; the program then measures the rate itself.
  LinkTransport(link)   a tnc.links.ModemLink directly (virtual-time simulation, tests).
Windows and Linux: sockets and threads only.
"""
import threading
import time

from tnc import kiss
from tnc import native_wire as W
from tnc.native_client import NativeClient
from tnc.server import QUERY_LIMITS, QUERY_RX, sinr_code

from .engine import Config, Node
from .native import NativeNode
from .store import Quarantine


class LinkTransport:
    def __init__(self, link):
        self.link = link

    def send_frame(self, frame):
        from tnc import ax25
        self.link.send(frame, ax25.next_hop(frame) or "")

    def poll(self):
        return self.link.poll()

    def rx_info(self):
        m = self.link.last_rx()
        if not m:
            return None
        return {"sinr_code": sinr_code(m.get("sinr_db")), "sinr_db": m.get("sinr_db"), "mode": m.get("mode"), "rate": m.get("rate")}

    def max_frame(self):
        """Largest frame the link accepts (bytes) or None."""
        v = getattr(self.link, "max_frame", None)
        return int(v) if v else None

    def maintain(self, now, active):
        pass

    def close(self):
        pass

    status = "link"


class KissTcp:
    status = "connecting"

    def __init__(self, host="127.0.0.1", port=8001, hw_every_s=2.0, clock=time.monotonic):
        import socket
        self._socket = socket
        self.host, self.port, self.hw_every_s, self.clock = host, port, hw_every_s, clock
        self.lock = threading.Lock()
        self.inbox = []
        self.sock = None
        self.dec = kiss.Decoder()
        self.hw_info, self.hw_requests, self.hw_replies = None, 0, 0
        self.hw_supported = None                   # None unknown, True answered, False never answered
        self.limits = None                         # last SETHARDWARE QUERY_LIMITS answer: dict(max_burst_bytes, max_burst_airtime_s, max_frame)
        self._limits_event = threading.Event()
        self._next_hw = 0.0
        self._next_connect = 0.0
        self._stop = False
        self._connect()

    # ------------------------------------------------------------ connection
    def _connect(self):
        try:
            s = self._socket.create_connection((self.host, self.port), timeout=3)
            s.settimeout(None)
            s.setsockopt(self._socket.IPPROTO_TCP, self._socket.TCP_NODELAY, 1)
        except OSError:
            self.sock, self.status = None, "no connection to the TNC"
            return False
        self.sock, self.status = s, "connected"
        self.dec = kiss.Decoder()
        threading.Thread(target=self._reader, args=(s,), daemon=True).start()
        return True

    def _reader(self, s):
        while not self._stop:
            try:
                d = s.recv(4096)
            except OSError:
                break
            if not d:
                break
            for f in self.dec.feed(d):
                self._on_kiss(f)
        with self.lock:
            if self.sock is s:
                self.sock, self.status = None, "connection to the TNC lost"
        try:
            s.close()
        except OSError:
            pass

    def _on_kiss(self, f):
        if f.cmd == kiss.CMD_DATA and f.port == 0:
            with self.lock:
                if len(self.inbox) < 5000:
                    self.inbox.append((f.data, {}))
        elif f.cmd == kiss.CMD_SETHARDWARE and len(f.data) >= 2 and f.data[0] == (QUERY_LIMITS | 0x80):
            if f.data[1] == 0 and len(f.data) >= 8:
                with self.lock:
                    self.limits = dict(max_burst_bytes=int.from_bytes(f.data[2:4], "big"), max_burst_airtime_s=int.from_bytes(f.data[4:6], "big") / 1000.0,
                                       max_frame=int.from_bytes(f.data[6:8], "big"))
                self._limits_event.set()
        elif f.cmd == kiss.CMD_SETHARDWARE and len(f.data) >= 2 and f.data[0] == (QUERY_RX | 0x80):
            with self.lock:
                self.hw_replies += 1
                self.hw_supported = True
                if f.data[1] == 0 and len(f.data) >= 7:
                    code, mode, rate = f.data[2], f.data[3], f.data[4]
                    self.hw_info = {"sinr_code": code, "sinr_db": None if code == 255 else code / 4.0 - 10.0,
                                    "mode": mode if mode != 255 else None, "rate": rate if rate != 255 else None}

    # ------------------------------------------------------------ interface
    def send_frame(self, frame):
        with self.lock:
            s = self.sock
        if s is None:
            return
        try:
            s.sendall(kiss.encode(frame))
        except OSError:
            with self.lock:
                if self.sock is s:
                    self.sock, self.status = None, "connection to the TNC lost"

    def poll(self):
        with self.lock:
            out, self.inbox = self.inbox, []
        return out

    def rx_info(self):
        with self.lock:
            return dict(self.hw_info) if self.hw_info else None

    def max_frame(self, wait_s=2.0):
        """Largest frame the TNC accepts now (SETHARDWARE QUERY_LIMITS, asked on every call, waits at most `wait_s` s); None for a TNC
        that does not answer (plain KISS TNC, Direwolf) or when not connected."""
        with self.lock:
            s = self.sock
        if s is None:
            return None
        self._limits_event.clear()
        try:
            s.sendall(kiss.encode(bytes([QUERY_LIMITS]), 0, kiss.CMD_SETHARDWARE))
        except OSError:
            return None
        if not self._limits_event.wait(wait_s):
            return None
        with self.lock:
            return self.limits["max_frame"] if self.limits else None

    def maintain(self, now, active=True):
        if self.sock is None and now >= self._next_connect:
            self._next_connect = now + 3.0
            self._connect()
        if self.sock is not None and active and now >= self._next_hw and self.hw_supported is not False:
            self._next_hw = now + self.hw_every_s
            if self.hw_requests >= 3 and self.hw_replies == 0:
                self.hw_supported = False
                return
            self.hw_requests += 1
            try:
                self.sock.sendall(kiss.encode(bytes([QUERY_RX]), 0, kiss.CMD_SETHARDWARE))
            except OSError:
                pass

    def close(self):
        self._stop = True
        with self.lock:
            s, self.sock = self.sock, None
        if s:
            try:
                s.close()
            except OSError:
                pass


class Station:
    """Transport + Node + worker thread. `clock` is shared with the Node (a scaled clock lets the emulator run faster than real time)."""

    def __init__(self, call, transport, quarantine_dir, config=None, clock=time.monotonic, tick_s=0.005, quarantine=None, on_event=None):
        self.transport, self.clock, self.tick_s = transport, clock, tick_s
        q = quarantine or Quarantine(quarantine_dir)
        self.node = Node(call, q, transport.send_frame, clock, transport.rx_info, config or Config(), on_event,
                         tnc_max_frame=getattr(transport, "max_frame", None))
        self._stop = threading.Event()
        self._th = None

    def start(self):
        self._th = threading.Thread(target=self._run, daemon=True, name="pmft-station")
        self._th.start()
        return self

    def _run(self):
        while not self._stop.is_set():
            try:
                for f, meta in self.transport.poll():
                    self.node.on_frame(f, meta)
                self.node.tick()
                self.transport.maintain(self.clock(), self._busy())
            except Exception as e:                  # never let the worker die: log and go on
                self.node._ev("internal_error", error=repr(e))
            self._stop.wait(self.tick_s)

    def _busy(self):
        n = self.node
        return bool(n.active_rx) or any(j.active for j in n.jobs.values())

    def stop(self):
        self._stop.set()
        if self._th:
            self._th.join(timeout=2)
        self.transport.close()

    def snapshot(self):
        s = self.node.snapshot()
        s["tnc"] = getattr(self.transport, "status", "")
        s["tnc_hw"] = getattr(self.transport, "hw_supported", None)
        return s


class NativeOut:
    """What a NativeNode needs of the modem, over a `tnc.native_client.NativeClient` (docs/native-protocol.md)."""

    def __init__(self, client):
        self.c, self._max = client, None
        self.set_client(client)

    def set_client(self, client):
        self.c = client
        self._max = None
        client.subscribe(1 << W.EV_SETTING_CHANGED)

    def send(self, dest, data, priority=0, max_retries=3):
        try:
            return self.c.send_nowait(dest, data, reliable=True, priority=priority, max_retries=max_retries)
        except ConnectionError:
            return None

    def cancel(self, mid):
        try:
            self.c.cancel(mid)
        except ConnectionError:
            pass

    def max_message(self, fresh=False):
        """Longest message now (QUERY_LIMITS; `fresh`: ask the modem, else the value of the last question)."""
        if fresh or self._max is None:
            self._max = self.c.max_message_length()
        return self._max

    def fill_plan(self, dest, overhead, unknown=None):
        """(message_length, n_per_burst, burst_user_bytes) that fills a burst to `dest` (`NativeClient.fill_plan`: asks QUERY_LIMITS and QUERY_PEER now)."""
        return self.c.fill_plan(dest, overhead, unknown=unknown)

    def burst_bytes(self):
        return self.c.limits.max_burst_bytes

    def room(self):
        """Bytes that may still be queued before the server stops reading (BUFFER = what the modem holds, 4 x max_burst_bytes = its limit)."""
        return W.QUEUE_FACTOR * self.c.limits.max_burst_bytes - (self.c.buffer or 0)


class NativeStation:
    """Native client + NativeNode + worker thread: the counterpart of `Station` for `--interface native`. `host:port` is the modem's native port
    (`python -m tnc.server --backend radio --native-port 8002`). A lost connection is made again every 3 s; the blocks in flight are then sent again."""

    def __init__(self, call, host, port, quarantine_dir, config=None, clock=time.monotonic, tick_s=0.005, quarantine=None, on_event=None, token=None, connect=None):
        self.clock, self.tick_s, self.host, self.port, self.token = clock, tick_s, host, port, token
        self.status, self.hw_supported = "connecting", True
        self._connect = connect or (lambda: NativeClient.connect(self.host, self.port, "pmft", token=self.token))
        self.client = self._connect()
        self.out = NativeOut(self.client)
        self._rx, self._next_rx, self._next_try = None, 0.0, 0.0
        q = quarantine or Quarantine(quarantine_dir)
        self.node = NativeNode(call, q, self.out, clock, lambda: self._rx, config or Config(), on_event)
        self.transport = self
        self.status = "connected"
        self._stop = threading.Event()
        self._th = None

    def start(self):
        self._th = threading.Thread(target=self._run, daemon=True, name="pmft-native-station")
        self._th.start()
        return self

    def _run(self):
        while not self._stop.is_set():
            try:
                if self.client is None:
                    self._reconnect()
                else:
                    self._step()
            except ConnectionError:
                self._lost()
            except Exception as e:                  # never let the worker die: log and go on
                self.node._ev("internal_error", error=repr(e))
            self._stop.wait(self.tick_s)

    def _step(self):
        c, node = self.client, self.node
        while (m := c.recv(0)) is not None:
            node.on_message(m.source, m.data)
        if c._closed:
            raise ConnectionError("closed")
        for mid, r in c.results().items():
            node.on_result(mid, r)
        while not c.events.empty():
            ev = c.events.get_nowait()
            if ev[0] == W.EV_SETTING_CHANGED:
                self.out._max = None                # the limit follows the mode and the burst limits: asked again at the next use
        node.tick()
        now = self.clock()
        if now >= self._next_rx and self._busy():
            self._next_rx = now + 2.0
            try:
                r = c.query_rx()
            except TimeoutError:
                r = None
            if r:
                self._rx = {"sinr_code": sinr_code(r["snr_db"]), "sinr_db": r["snr_db"], "mode": r["mode"], "rate": r["rate"]}

    def _lost(self):
        self.status, self.client = "connection to the modem lost", None
        self.node.on_link_reset()

    def _reconnect(self):
        now = self.clock()
        if now < self._next_try:
            return
        self._next_try = now + 3.0
        try:
            self.client = self._connect()
        except (OSError, ConnectionError, TimeoutError, RuntimeError):
            return
        self.out.set_client(self.client)
        self.status = "connected"

    def _busy(self):
        n = self.node
        return bool(n.active_rx) or any(j.active for j in n.jobs.values())

    def stop(self):
        self._stop.set()
        if self._th:
            self._th.join(timeout=2)
        if self.client:
            self.client.close()

    def snapshot(self):
        s = self.node.snapshot()
        s["tnc"] = self.status
        s["tnc_hw"] = True
        return s

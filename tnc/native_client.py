# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Client library of the native message protocol (task 0048, docs/native-protocol.md). Standard library only (plus tnc.native_wire, which is too).

    c = NativeClient.connect("127.0.0.1", 8002, "myapp", token=None)     # HELLO exchanged; c.info = wire.Hello (version, local_calls, callsign), c.limits = wire.Limits (sent by the server right after HELLO_REPLY)
    r = c.send("OE3XYZ-1", b"hello", source="OE3TEC-B")   # SSIDs (task 0051): dest / source with -SSID (0-15 or A-Z); source = one of c.get_local_calls(), default the primary
    r = c.send("OE3XYZ", b"hello")                    # blocking: returns the wire.TxResult (r.name 'delivered', 'failed', ...)
    mid = c.send_nowait("OE3XYZ", data, reliable=True, priority=0, deadline_ms=0, no_aggregate=False)    # returns msg_id at once
    r = c.wait_result(mid, timeout=30)                # later; c.results() = results that arrived so far
    for m in c.messages(): ...                        # iterator of received wire.RxMessage (ends on close); c.recv(timeout) for one;
    c.on_message = fn                                 # or a callback (called from the reader thread instead of queueing)
    c.set_local_calls(["OE3TEC", "OE3TEC-1", "OE3CLB"]) / c.get_local_calls()     # primary first, up to 10 aux; also c.info.local_calls from HELLO_REPLY
    c.set_mode(mode, rate) / c.get_mode() / c.set_power(dbm) / c.set_burst_bytes(n) / c.set_burst_airtime(s) / c.set_min_ack_delay(s)
    c.set_decode_model(c0, c1, (c2_0, c2_1, c2_2), k, m) / c.get_decode_model()     decode model of the peer, ACK-ready rule (task 0071)
    c.fill_plan("OE3XYZ") -> (message_length, n_per_burst, burst_user_bytes) that fills a burst (tnc.fillplan)
    c.query_limits() / c.query_rx() / c.query_peer("OE3XYZ") / c.subscribe(mask) / c.events (queue of STATUS) / c.buffer (last BUFFER)

One reader thread does the socket; requests (settings, queries) are serialised and wait for their reply (`timeout`). Server ERROR frames
are collected in `c.errors`; a closed connection makes blocked calls raise `ConnectionError`.
"""
import queue
import socket
import threading
import time

from . import native_wire as W


class NativeError(RuntimeError):
    pass


class NativeClient:
    def __init__(self, sock, timeout=10.0):
        self.sock, self.timeout, self.info, self.limits = sock, timeout, None, None
        self.on_message = None
        self.buffer = None                                   # last BUFFER value (bytes queued in the modem)
        self.errors, self.events, self._rx = [], queue.Queue(), queue.Queue()
        self._results, self._ids, self._cv = {}, iter(range(1, 1 << 32)), threading.Condition()
        self._replies, self._req = {t: queue.Queue() for t in (W.SETTING, W.LIMITS, W.RX_INFO, W.PEER_INFO)}, threading.Lock()
        self._closed, self._send_lock = False, threading.Lock()
        self._hello = queue.Queue()
        self._thread = threading.Thread(target=self._read, daemon=True, name="native-client")

    @classmethod
    def connect(cls, host, port, name="client", token=None, timeout=10.0, version=W.VERSION):
        s = socket.create_connection((host, port), timeout=timeout)
        s.settimeout(None)
        c = cls(s, timeout)
        c._thread.start()
        c._write(W.pack_hello(name, token or "", version))
        try:
            kind, val = c._hello.get(timeout=timeout)
        except queue.Empty:
            c.close()
            raise NativeError("no HELLO reply") from None
        if kind == "error":
            c.close()
            raise NativeError(f"server refused: error {val[0]} {val[1]}")
        c.info = val
        try:
            p = c._replies[W.LIMITS].get(timeout=timeout)         # the server sends LIMITS right after HELLO_REPLY (N1)
        except queue.Empty:
            p = None
        if p is None:
            c.close()
            raise NativeError("no LIMITS after HELLO_REPLY")
        c.limits = W.unpack_limits(p)
        return c

    # ------------------------------------------------------------ socket
    def _write(self, data):
        with self._send_lock:
            try:
                self.sock.sendall(data)
            except OSError as e:
                raise ConnectionError(str(e)) from None

    def _read(self):
        rd = W.Reader()
        try:
            while True:
                d = self.sock.recv(65536)
                if not d:
                    break
                rd.feed(d)
                while (fr := rd.next()) is not None:
                    try:
                        self._on_frame(*fr)
                    except W.ProtocolError:
                        pass                                 # a malformed frame from the server is ignored
        except (OSError, W.ProtocolError):
            pass
        finally:
            with self._cv:
                self._closed = True
                self._cv.notify_all()
            self._rx.put(None)
            for q in self._replies.values():
                q.put(None)
            self._hello.put(("error", (0, "connection closed")))

    def _on_frame(self, t, p):
        if t == W.HELLO_REPLY:
            self._hello.put(("ok", W.unpack_hello_reply(p)))
        elif t == W.ERROR:
            e = W.unpack_error(p)
            self.errors.append(e)
            self._hello.put(("error", e))
        elif t == W.RX_MESSAGE:
            m = W.unpack_rx_message(p)
            if self.on_message:
                self.on_message(m)
            else:
                self._rx.put(m)
        elif t == W.TX_RESULT:
            r = W.unpack_tx_result(p)
            with self._cv:
                self._results[r.msg_id] = r
                self._cv.notify_all()
        elif t == W.BUFFER:
            self.buffer = W.unpack_buffer(p)
        elif t == W.STATUS:
            self.events.put(W.unpack_status(p))
        elif t in self._replies:
            self._replies[t].put(p)
        # unknown types: ignored (version rule)

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    # ------------------------------------------------------------ messages
    def send_nowait(self, dest, data, reliable=True, priority=0, deadline_ms=0, no_aggregate=False, max_retries=3, source=""):
        """Queue a message; returns its msg_id (the TX_RESULT with that id arrives later). `source`: the local callsign that sends it ('' = primary)."""
        mid = next(self._ids)
        self._write(W.pack_send(mid, dest, data, reliable, priority, deadline_ms, no_aggregate, max_retries, source))
        return mid

    def send(self, dest, data, reliable=True, priority=0, deadline_ms=0, no_aggregate=False, max_retries=3, timeout=None, source=""):
        """Send and wait for the TX_RESULT (blocking)."""
        return self.wait_result(self.send_nowait(dest, data, reliable, priority, deadline_ms, no_aggregate, max_retries, source), timeout)

    def cancel(self, msg_id):
        self._write(W.pack_cancel(msg_id))

    def wait_result(self, msg_id, timeout=None):
        end = None if timeout is None else time.monotonic() + timeout
        with self._cv:
            while msg_id not in self._results:
                if self._closed:
                    raise ConnectionError("connection closed")
                left = None if end is None else end - time.monotonic()
                if left is not None and left <= 0:
                    raise TimeoutError(f"no result for message {msg_id}")
                self._cv.wait(left)
            return self._results.pop(msg_id)

    def results(self):
        """Results that arrived and were not collected yet: {msg_id: TxResult} (emptied)."""
        with self._cv:
            r, self._results = self._results, {}
            return r

    def recv(self, timeout=None):
        """Next received message (wire.RxMessage); None on timeout or when the connection is closed."""
        try:
            return self._rx.get(timeout=timeout)
        except queue.Empty:
            return None

    def messages(self):
        while (m := self._rx.get()) is not None:
            yield m

    # ------------------------------------------------------------ settings and queries
    def _request(self, frame, t):
        with self._req:
            q = self._replies[t]
            while not q.empty():
                q.get_nowait()
            self._write(frame)
            try:
                p = q.get(timeout=self.timeout)
            except queue.Empty:
                raise TimeoutError("no reply") from None
            if p is None:
                raise ConnectionError("connection closed")
            return p

    def get(self, key):
        """-> (status, value bytes) of one setting (wire.K_*)."""
        k, st, val = W.unpack_setting(self._request(W.pack_get(key), W.SETTING))
        return st, val

    def set(self, key, value):
        """-> (status, current value bytes); status 0 ok, 1 bad arguments, 2 unsupported key."""
        k, st, val = W.unpack_setting(self._request(W.pack_set(key, value), W.SETTING))
        return st, val

    def set_mode(self, mode=None, rate=None):
        """mode: ladder index or None (automatic); rate: symbol-rate index 0/1/2 or None. True if accepted."""
        return self.set(W.K_MODE, bytes([W.AUTO if mode is None else mode, W.AUTO if rate is None else rate]))[0] == W.S_OK

    def get_mode(self):
        v = self.get(W.K_MODE)[1]
        return None if v[0] == W.AUTO else v[0], None if v[1] == W.AUTO else v[1]

    def set_local_calls(self, calls):
        """Primary + aux callsigns (task 0051; the first is the primary and its base the on-air source). True if accepted."""
        return self.set(W.K_LOCAL_CALLS, W.pack_calls(list(calls)))[0] == W.S_OK

    def get_local_calls(self):
        return W.unpack_calls(self.get(W.K_LOCAL_CALLS)[1])

    def set_power(self, dbm=None):
        return self.set(W.K_POWER, bytes([W.POWER_DEFAULT if dbm is None else dbm & 0xFF]))[0] == W.S_OK

    def set_burst_bytes(self, n):
        return self.set(W.K_BURST_BYTES, int(n).to_bytes(2, "big"))[0] == W.S_OK

    def set_burst_airtime(self, s):
        return self.set(W.K_BURST_AIRTIME, round(s * 1000).to_bytes(2, "big"))[0] == W.S_OK

    def set_min_ack_delay(self, s):
        return self.set(W.K_MIN_ACK_DELAY, round(s * 1000).to_bytes(2, "big"))[0] == W.S_OK

    def set_hw_profile(self, name):
        """Hardware timing profile (task 0053 item 3): a preset name ('protocol', 'sdr-dev', 'hackrf'); also sets the minimum ACK delay to the profile's."""
        return self.set(W.K_HW_PROFILE, name.encode("ascii"))[0] == W.S_OK

    def get_hw_profile(self):
        return self.get(W.K_HW_PROFILE)[1].decode("ascii", "replace")

    def set_decode_model(self, c0_s, c1_s_per_bit, c2_s_per_symbol, k=1.0, m_s=0.010):
        """Decode model of the peer for the ACK-ready rule (task 0071): c0 (s), c1 (s per information bit), c2 = three values (s
        per symbol at 28.3 / 14.15 / 7.08 ksym/s), the sender's relative margin k (0..4), absolute margin m (s, 0..0.05). Ranges as `tnc.limits`; True if accepted, False when out of range."""
        return self.set(W.K_DECODE_MODEL, W.pack_decode_model(c0_s, c1_s_per_bit, c2_s_per_symbol, k, m_s))[0] == W.S_OK

    def get_decode_model(self):
        """-> (c0_s, c1_s_per_bit, (c2 x 3), k, m_s); None if the link has no decode model."""
        st, v = self.get(W.K_DECODE_MODEL)
        return W.unpack_decode_model(v) if st == W.S_OK else None

    def query_limits(self):
        return W.unpack_limits(self._request(bytes([W.QUERY_LIMITS, 0, 0, 0]), W.LIMITS))

    def max_message_length(self):
        """Longest native message the TNC accepts NOW (bytes): re-queries LIMITS (the limit follows the mode and the burst limits, see
        docs/native-protocol.md; a longer message is refused with reason too-long). Call it again after a mode change (STATUS SETTING_CHANGED)."""
        return self.query_limits().max_frame

    def fill_plan(self, peer, overhead=0, unknown=None):
        """Message size that fills every burst to `peer` (task 0052; formula and worked example in `tnc.fillplan`): -> (message_length,
        n_per_burst, burst_user_bytes). Queue `n_per_burst` messages of `message_length` payload bytes (plus your own `overhead` header
        bytes each, which are NOT in `message_length`; an SSID costs no item bytes, task 0093) and the burst is full, instead of
        ending short by up to one message. Asks QUERY_LIMITS (max_frame, burst byte limit, burst air-time limit) and QUERY_PEER (mode and
        rate of the next burst to that station; a fixed mode if one is set; the base mode QPSK 1/2 at 7.075 ksym/s when the station is
        unknown, or `unknown` = (mode, rate) if you pass one: a streaming sender that expects the link to climb plans for its top mode). The result is valid until the mode, the burst limits or the peer's mode / rate change: call it again after a STATUS
        SETTING_CHANGED event and whenever a TX_RESULT reports another mode or rate than the one planned for (`subscribe`). Needs numpy
        and the `tnc` / `sounder` packages (the airtime model); the rest of this client is standard library only."""
        from . import fillplan                                # lazy: numpy through tnc.airtime
        lim, info = self.query_limits(), self.query_peer(peer)
        if info is not None:
            mode, rate = info["mode"], info["rate"]
        else:
            mode, rate = self.get_mode()
            dm, dr = unknown or (fillplan.BASE_MODE, fillplan.BASE_RATE)
            mode, rate = (dm if mode is None else mode), (dr if rate is None else rate)
        return fillplan.plan(lim.max_frame, lim.max_burst_bytes, lim.max_burst_airtime_ms / 1000.0, mode, rate, overhead)

    def query_rx(self):
        """dict(snr_db, mode, rate, seq, t) of the last received burst, None if nothing was received yet."""
        return W.unpack_rx_info(self._request(bytes([W.QUERY_RX, 0, 0, 0]), W.RX_INFO))

    def query_peer(self, call):
        """dict(mode, rate, snr_est_db, last_snr_db, age_s) for a station, None if nothing is known about it."""
        return W.unpack_peer_info(self._request(W.pack_query_peer(call), W.PEER_INFO))

    def subscribe(self, mask):
        """STATUS events wanted: bit mask over wire.EV_* codes (1 << EV_TX_END ...); 0 = none."""
        self._write(W.pack_subscribe(mask))

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Native message server (task 0048, ADR 0027, docs/native-interface.md; wire format and decisions: docs/native-protocol.md; native protocol version 1, the development versions 1-dev / 2-dev are retired, task 0073).

    svc = NativeService(link, port=8002); ...                    the protocol engine, runs on an asyncio loop (used by tnc.server.TncServer so
                                                                 that KISS and native clients share ONE poller and ONE worker thread)
    srv = NativeServer(link, port=8002).start(); ... srv.stop()   standalone: own loop thread and poller (python -m tnc.native --backend radio)

Exactly one client at a time; a second connection gets an ERROR frame (busy) and is closed. Binds 127.0.0.1; any other address needs a
token (`token`, checked against the one in HELLO, constant-time compare). The first frame must be HELLO. Unknown frame types are ignored; a
known frame with a short payload gets an ERROR frame and the connection stays (the framing is intact); an announced length above
`wire.MAX_INBOUND` closes the connection. TCP back-pressure: before a SEND is read the queued native bytes of the link are checked; above
4 x max_burst_bytes (QUEUE_FACTOR, stated in docs/native-protocol.md, not sent) the service stops reading the socket (no error) until the queue drains.

The link must offer the native interface (tnc.radiolink.RadioLink): send_native / cancel / queued_bytes / peer_info / now / callsign, plus
the ModemLink settings. All link calls run in the single worker thread; results come back from it through call_soon_threadsafe.
A client that disconnects has its still queued messages cancelled (nobody is left to read their results).
"""
import argparse
import asyncio
import hmac
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from . import callsign as cs
from . import hwprofile, limits
from . import native_wire as W
from .server import N_MODES, N_RATES

LOOPBACK = ("127.0.0.1", "::1", "localhost")
QUEUE_FACTOR = W.QUEUE_FACTOR                     # back-pressure threshold in max_burst_bytes


@dataclass
class _Pending:
    handle: object = None


class NativeService:
    def __init__(self, link, host="127.0.0.1", port=8002, token=None, executor=None, poll_s=0.01, hello_timeout_s=10.0):
        for attr in ("send_native", "cancel", "queued_bytes", "peer_info", "now"):
            if not hasattr(link, attr):
                raise TypeError(f"the native interface needs a link with {attr}() (tnc.radiolink.RadioLink)")
        if host not in LOOPBACK and not token:
            raise ValueError("a bind address other than 127.0.0.1 needs a token (--native-token)")
        self.link, self.host, self.port, self.token = link, host, port, (token or "").encode()
        self.poll_s, self.hello_timeout_s, self._exec = poll_s, hello_timeout_s, executor or ThreadPoolExecutor(1)
        self.stats = dict(clients=0, refused_clients=0, sends=0, rx_messages=0, rx_dropped=0, bad_frames=0, unknown_types=0, results=0,
                          rx_invalid_ssid=0, rx_filtered=0, rx_foreign=0)      # the last three are the link's counters (task 0051 / 0052 / 0093), refreshed by tick()
        self._w = None                            # writer of the current client
        self._hello, self._sub, self._pending, self._last_buf, self._srv, self._loop = False, 0, {}, None, None, None

    # ------------------------------------------------------------ lifecycle
    async def start(self):
        self._loop = asyncio.get_running_loop()
        self._srv = await asyncio.start_server(self._client, self.host, self.port)
        self.port = self._srv.sockets[0].getsockname()[1]
        if hasattr(self.link, "tx_listeners"):
            self.link.tx_listeners.append(lambda t0, t1: self._loop.call_soon_threadsafe(self._tx_event, t0, t1))

    def close(self):
        if self._srv:
            self._srv.close()
        if self._w:
            self._w.close()

    # ------------------------------------------------------------ helpers
    def _write(self, data):
        if self._w is not None:
            try:
                self._w.write(data)
            except Exception:
                pass

    def _info(self):
        k = self.link
        return W.Limits(min(0xFFFF, int(k.max_frame)), int(k.max_burst_bytes), round(k.max_burst_airtime_s * 1000), round(k.min_ack_delay_s * 1000),
                        k.queued_bytes(), hwprofile.preset_name(getattr(k, "hw", hwprofile.PROTOCOL)))

    def _call(self, fn, *a, **kw):
        return self._loop.run_in_executor(self._exec, lambda: fn(*a, **kw))

    # ------------------------------------------------------------ client connection
    async def _client(self, reader, writer):
        if self._w is not None:                                   # exactly one client
            self.stats["refused_clients"] += 1
            writer.write(W.pack_error(W.E_BUSY, "another client is connected"))
            writer.close()
            return
        self._w, self._hello, self._sub, self._pending, self._last_buf = writer, False, 0, {}, 0      # a client starts from an empty queue: BUFFER only on a change (not a spontaneous BUFFER 0 after HELLO)
        self.stats["clients"] += 1
        rd = W.Reader(W.MAX_INBOUND)
        try:
            while True:
                try:
                    fr = rd.next()
                except W.ProtocolError:
                    self._write(W.pack_error(W.E_TOO_LONG, "frame too long"))
                    break
                if fr is None:
                    try:
                        data = await asyncio.wait_for(reader.read(65536), None if self._hello else self.hello_timeout_s)
                    except asyncio.TimeoutError:
                        self._write(W.pack_error(W.E_HELLO_TIMEOUT, "no HELLO"))
                        break
                    if not data:
                        break
                    rd.feed(data)
                    continue
                if not await self._dispatch(*fr):
                    break
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            handles = [p.handle for p in self._pending.values() if p.handle is not None]
            self._w, self._hello, self._sub, self._pending = None, False, 0, {}
            try:
                writer.close()
                for h in handles:
                    await self._call(self.link.cancel, h)
            except (Exception, asyncio.CancelledError):
                pass

    async def _dispatch(self, t, p):
        """Handle one frame; False closes the connection."""
        if not self._hello:
            if t != W.HELLO:
                self._write(W.pack_error(W.E_NO_HELLO, "HELLO first"))
                return False
            return self._on_hello(p)
        try:
            if t == W.SEND:
                await self._on_send(W.unpack_send(p))
            elif t == W.CANCEL:
                await self._on_cancel(W.unpack_cancel(p))
            elif t == W.SET:
                await self._on_set(p)
            elif t == W.GET:
                await self._on_get(p)
            elif t == W.QUERY_LIMITS:
                self._write(W.pack_limits(await self._call(self._info)))
            elif t == W.QUERY_RX:
                self._write(await self._call(self._rx_info))
            elif t == W.QUERY_PEER:
                await self._on_peer(p)
            elif t == W.SUBSCRIBE:
                self._sub = W._take(p, ">B")[0][0]
            elif t != W.HELLO:
                self.stats["unknown_types"] += 1                  # ignored by the version rule
        except W.ProtocolError as e:
            self.stats["bad_frames"] += 1
            self._write(W.pack_error(W.E_BAD_FRAME, f"type 0x{t:02X}: {e}"))
        return True

    def _on_hello(self, p):
        try:
            ver, _name, token = W.unpack_hello(p)
        except W.ProtocolError:
            self._write(W.pack_error(W.E_BAD_FRAME, "bad HELLO"))
            return False
        if ver in W.DEV_WIRE_VERSIONS:                            # 2-dev (task 0071): retired, never released
            self._write(W.pack_error(W.E_VERSION, f"protocol version {ver}: development protocol, retired (server speaks {W.VERSION})"))
            return False
        if ver < 1:
            self._write(W.pack_error(W.E_VERSION, f"protocol version {ver} not supported (server speaks {W.VERSION})"))
            return False
        if self.token and not hmac.compare_digest(token, self.token):
            self._write(W.pack_error(W.E_AUTH, "wrong token"))
            return False
        self._hello = True
        self._write(W.pack_hello_reply(W.Hello(min(ver, W.VERSION), tuple(getattr(self.link, "local_calls", (self.link.callsign,))))))
        self._write(W.pack_limits(self._info()))                  # the snapshot of the limits follows HELLO_REPLY (N1); QUERY_LIMITS gets the same message
        return True

    # ------------------------------------------------------------ SEND / CANCEL / results
    def _result(self, mid, res, reason=0, **kw):
        self.stats["results"] += 1
        self._write(W.pack_tx_result(mid, res, reason, **kw))

    async def _on_send(self, m):
        self.stats["sends"] += 1
        refuse = lambda reason: self._result(m.msg_id, W.REFUSED, reason, t=self.link.now())      # noqa: E731
        if m.msg_id in self._pending:
            return refuse(W.R_DUPLICATE)
        if m.dest and not W.valid_call(m.dest):
            return refuse(W.R_BAD_DEST)
        if not m.data:
            return refuse(W.R_EMPTY)
        calls = self.link.local_calls
        try:
            source = cs.normalize(m.source) if m.source else calls[0]
        except ValueError:
            return refuse(W.R_BAD_SOURCE)
        if source not in calls:
            return refuse(W.R_BAD_SOURCE)
        if len(m.data) > await self._call(lambda: self.link.max_frame):       # an SSID costs no item bytes since task 0093 (header byte 19 / the hash)
            return refuse(W.R_TOO_LONG)
        while await self._call(self.link.queued_bytes) > QUEUE_FACTOR * self.link.max_burst_bytes:     # back-pressure: stop reading
            await asyncio.sleep(self.poll_s)
        if m.msg_id in self._pending or self._w is None:
            return None
        pend = self._pending[m.msg_id] = _Pending()

        def done(r):                                              # worker thread, inside the link's advance
            self._loop.call_soon_threadsafe(self._on_done, m.msg_id, r)

        try:
            h = await self._call(self.link.send_native, m.dest, m.data, reliable=m.reliable, no_aggregate=m.no_aggregate, urgent=m.priority > 0,
                                 deadline_s=m.deadline_ms / 1000.0, max_retries=m.max_retries, done=done, source=source)
        except ValueError:
            self._pending.pop(m.msg_id, None)
            return refuse(W.R_TOO_LONG)
        pend.handle = h
        return None

    def _on_done(self, mid, r):
        if self._pending.pop(mid, None) is None:
            return
        res = {"delivered": W.DELIVERED, "sent": W.SENT, "failed": W.FAILED, "expired": W.EXPIRED}[r.status]
        self._result(mid, res, W.R_UNREACHABLE if getattr(r, "reason", "") == "unreachable" else 0, retries=r.retries, snr=r.snr34_db, mode=W.AUTO if r.mode is None else r.mode,
                     rate=W.AUTO if r.rate is None else r.rate, air_s=r.air_s, t=r.t_end)

    async def _on_cancel(self, mid):
        p = self._pending.get(mid)
        if p is not None and p.handle is not None and await self._call(self.link.cancel, p.handle):
            self._pending.pop(mid, None)
            self._result(mid, W.CANCELLED, t=self.link.now())      # a message already in a burst is not cancelled; its result follows

    # ------------------------------------------------------------ settings and queries
    async def _on_get(self, p):
        key = W._take(p, ">B")[0][0]
        st, val = await self._call(self._setting, key)
        self._write(W.pack_setting(key, st, val))

    async def _on_set(self, p):
        (key,), val = W._take(p, ">B")
        st, new = await self._call(self._setting, key, val)
        self._write(W.pack_setting(key, st, new))

    def _setting(self, key, val=None):
        """GET (val None) or SET of one setting in the worker thread -> (status, current value bytes). Values as SETHARDWARE (tnc.server)."""
        k = self.link
        if val is not None:
            ok = False
            if key == W.K_MODE and len(val) == 2 and (val[0] == W.AUTO or val[0] < N_MODES) and (val[1] == W.AUTO or val[1] < N_RATES):
                ok = k.set_mode(None if val[0] == W.AUTO else val[0], None if val[1] == W.AUTO else val[1])
            elif key == W.K_POWER and len(val) == 1:
                ok = k.set_power(None if val[0] == W.POWER_DEFAULT else val[0] - 256 if val[0] > 127 else val[0])
            elif key == W.K_BURST_BYTES and len(val) == 2:
                ok = k.set_burst_limits(max_burst_bytes=int.from_bytes(val, "big"))
            elif key == W.K_BURST_AIRTIME and len(val) == 2:
                ok = k.set_burst_limits(max_burst_airtime_s=int.from_bytes(val, "big") / 1000.0)
            elif key == W.K_MIN_ACK_DELAY and len(val) == 2:
                ok = k.set_min_ack_delay(int.from_bytes(val, "big") / 1000.0)
            elif key == W.K_PROFILE and len(val) == 1 and (val[0] == W.PROFILE_LEGACY or val[0] < len(W.PROFILES)):
                ok = k.set_profile("legacy" if val[0] == W.PROFILE_LEGACY else W.PROFILES[val[0]])
            elif key == W.K_RX_FILTER and len(val) == 1 and val[0] in (0, 1) and hasattr(k, "set_rx_filter"):
                ok = k.set_rx_filter(bool(val[0]))
            elif key == W.K_HW_PROFILE and val and hasattr(k, "set_hw_profile"):         # preset names only: a remote client does not read files
                name = bytes(val).decode("ascii", "replace")
                ok = name in hwprofile.PRESETS and k.set_hw_profile(name)
            elif key == W.K_DECODE_MODEL and len(val) == 28 and hasattr(k, "set_decode_model"):
                try:
                    c0, c1, c2, kk, m = W.unpack_decode_model(val)
                    ok = k.set_decode_model(c0, c1, c2, kk, m)          # validated against tnc.limits (False when out of range)
                except W.ProtocolError:
                    ok = False
            elif key == W.K_LOCAL_CALLS:
                try:
                    calls = W.unpack_calls(val)
                except W.ProtocolError:
                    calls = ()
                ok = len(calls) <= W.MAX_LOCAL_CALLS and k.set_local_calls(calls)
            elif key not in (W.K_MODE, W.K_POWER, W.K_BURST_BYTES, W.K_BURST_AIRTIME, W.K_MIN_ACK_DELAY, W.K_PROFILE, W.K_RX_FILTER, W.K_HW_PROFILE) and not (
                    key == W.K_DECODE_MODEL and hasattr(k, "set_decode_model")):
                return W.S_UNSUPPORTED, b""
            if not ok:
                return W.S_BAD_ARGS, self._setting(key)[1]
        if key == W.K_MODE:
            return W.S_OK, bytes([W.AUTO if not isinstance(k.mode, int) else k.mode, W.AUTO if k.rate is None else k.rate])
        if key == W.K_POWER:
            return W.S_OK, bytes([W.POWER_DEFAULT if k.power_dbm is None else int(k.power_dbm) & 0xFF])
        if key == W.K_BURST_BYTES:
            return W.S_OK, int(k.max_burst_bytes).to_bytes(2, "big")
        if key == W.K_BURST_AIRTIME:
            return W.S_OK, round(k.max_burst_airtime_s * 1000).to_bytes(2, "big")
        if key == W.K_MIN_ACK_DELAY:
            return W.S_OK, round(k.min_ack_delay_s * 1000).to_bytes(2, "big")
        if key == W.K_PROFILE:
            p = getattr(k, "profile", None)
            return W.S_OK, bytes([W.PROFILES.index(p) if p in W.PROFILES else W.PROFILE_LEGACY])
        if key == W.K_LOCAL_CALLS:
            return W.S_OK, W.pack_calls(k.local_calls)
        if key == W.K_RX_FILTER and hasattr(k, "rx_filter"):
            return W.S_OK, bytes([bool(k.rx_filter)])
        if key == W.K_HW_PROFILE:
            return W.S_OK, hwprofile.preset_name(getattr(k, "hw", hwprofile.PROTOCOL)).encode("ascii", "replace")
        if key == W.K_DECODE_MODEL and hasattr(k, "set_decode_model"):
            h = getattr(k, "hw", hwprofile.PROTOCOL)
            return W.S_OK, W.pack_decode_model(h.decode_c0_s, h.decode_c1_s_per_bit, h.decode_c2_s_per_symbol, h.ack_ready_k, h.ack_margin_total_s)
        return W.S_UNSUPPORTED, b""

    def _rx_info(self):
        m = self.link.last_rx()
        if not m:
            return W.pack_rx_info(W.S_NO_DATA)
        return W.pack_rx_info(W.S_OK, m.get("sinr_db"), m["mode"] if isinstance(m.get("mode"), int) else W.AUTO,
                              m["rate"] if isinstance(m.get("rate"), int) else W.AUTO, m.get("seq") or 0, m.get("t") or 0.0)

    async def _on_peer(self, p):
        call, _ = W._unS(p)
        info = await self._call(self.link.peer_info, call.decode("ascii", "replace"))
        if info is None:
            self._write(W.pack_peer_info(W.S_NO_DATA))
            return
        mode, rate, est, last, t = info
        age = W.NO_AGE if t is None else min(W.NO_AGE - 1, max(0, round((self.link.now() - t) * 1000)))
        self._write(W.pack_peer_info(W.S_OK, mode, rate, est, last, age))

    # ------------------------------------------------------------ modem -> client
    def on_rx(self, data, meta):
        """A native message arrived (loop thread): RX_MESSAGE to the client, dropped when nobody is connected."""
        if not self._hello:
            self.stats["rx_dropped"] += 1
            return
        self.stats["rx_messages"] += 1
        self._write(W.pack_rx_message(meta.get("source", ""), data, meta.get("sinr_db"),
                                      meta["mode"] if isinstance(meta.get("mode"), int) else W.AUTO,
                                      meta["rate"] if isinstance(meta.get("rate"), int) else W.AUTO, meta.get("seq") or 0, meta.get("t"),
                                      meta.get("dest", ""), bool(meta.get("foreign")), meta.get("dest_hash") or 0))

    async def tick(self):
        """Called by the poller after every link.poll(): BUFFER when the queued bytes changed; the link's receive counters go to `stats`."""
        ls = getattr(self.link, "rx_counts", {})
        for k in ("rx_invalid_ssid", "rx_filtered", "rx_foreign"):
            self.stats[k] = ls.get(k, 0)
        if self._hello:
            q = await self._call(self.link.queued_bytes)
            if q != self._last_buf:
                self._last_buf = q
                self._write(W.pack_buffer(q))

    def _tx_event(self, t0, t1):
        for ev, t in ((W.EV_TX_START, t0), (W.EV_TX_END, t1)):
            if self._hello and self._sub >> ev & 1:
                self._write(W.pack_status(ev, 0, t))

    def notify_setting(self, key):
        """A setting was changed from elsewhere (KISS SETHARDWARE): STATUS event to a subscribed client (last SET wins)."""
        if self._hello and self._sub >> W.EV_SETTING_CHANGED & 1:
            self._write(W.pack_status(W.EV_SETTING_CHANGED, key, self.link.now()))


class NativeServer:
    """Standalone server: own asyncio loop thread and poller. (With KISS on the same link use TncServer(native=NativeService(...)).)"""

    def __init__(self, link, host="127.0.0.1", port=8002, token=None, poll_s=0.01):
        self.link, self.poll_s = link, poll_s
        self.svc = NativeService(link, host, port, token, poll_s=poll_s)
        self._ready, self._thread, self._loop, self._stopping = threading.Event(), None, None, False
        self.stats = self.svc.stats

    @property
    def port(self):
        return self.svc.port

    def start(self, timeout=10.0):
        self._thread = threading.Thread(target=lambda: asyncio.run(self._main()), daemon=True, name="native-server")
        self._thread.start()
        if not self._ready.wait(timeout):
            raise RuntimeError("native server did not start")
        return self

    async def _main(self):
        self._loop, self._stop = asyncio.get_running_loop(), asyncio.Event()
        await self.svc.start()
        poller = asyncio.ensure_future(self._poller())
        self._ready.set()
        await self._stop.wait()
        poller.cancel()
        self.svc.close()
        others = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        for t in others:
            t.cancel()
        await asyncio.gather(*others, return_exceptions=True)

    async def _poller(self):
        while True:
            try:
                got = await self.svc._call(self.link.poll)
            except Exception:                                    # a failing backend must not kill the server
                got = []
            for data, meta in got:
                if (meta or {}).get("kind") == 1:
                    self.svc.on_rx(data, meta)
                else:
                    self.svc.stats["rx_dropped"] += 1             # AX.25 / session items: no KISS client here
            await self.svc.tick()
            await asyncio.sleep(self.poll_s)

    def stop(self):
        if self._loop and not self._stopping:
            self._stopping = True
            self._loop.call_soon_threadsafe(self._stop.set)
            self._thread.join(5)
            self.svc._exec.shutdown(wait=False)
            self.link.close()


def add_arguments(p):
    p.add_argument("--native-port", type=int, default=None, metavar="PORT", help="enable the native message interface on this TCP port (default off; 8002 by convention)")
    p.add_argument("--native-host", default="127.0.0.1", help="bind address of the native interface (anything but 127.0.0.1 needs --native-token)")
    p.add_argument("--native-token", default=None, help="access token the native client must present in HELLO (every client can make the station transmit)")


def main(argv=None):
    from .server import make_link
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--backend", choices=["radio"], default="radio")
    p.add_argument("--max-burst-bytes", type=int, default=limits.DEFAULT_MAX_BURST_BYTES)
    p.add_argument("--max-burst-airtime", type=float, default=limits.DEFAULT_MAX_BURST_AIRTIME_S)
    add_arguments(p)
    a = p.parse_args(argv)
    link = make_link(a.backend)
    link.set_burst_limits(a.max_burst_bytes, a.max_burst_airtime)
    try:
        srv = NativeServer(link, a.native_host, a.native_port if a.native_port is not None else 8002, a.native_token).start()
    except ValueError as e:
        p.error(str(e))
    print(f"native server on {a.native_host}:{srv.port}, backend {a.backend}, callsign {link.callsign}", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    srv.stop()


if __name__ == "__main__":
    main()

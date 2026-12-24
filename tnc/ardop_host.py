# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""ARDOP-style host interface on the shared TNC core (task 0049, ADR 0027, docs/native-interface.md section 5, docs/ardop-profile.md).

Implemented from the public ARDOP host interface specification only (Rev 0.2, 2017-10-15, KN6KB / G8BPQ), no ARDOP code: the licence of the
implementations is unknown, none of their code was read or copied.

    svc = ArdopService(link, port=8515); ...         the engine on an asyncio loop (tnc.server.TncServer(link, ardop=svc) runs it beside KISS and native:
                                                     one poller, one worker thread; `--ardop-port` in tnc.server.main)

Command port `port` and data port `port + 1` (TCP, 127.0.0.1 only), one client at a time (a second command connection is closed at once; the data connection must come
from the same host program, after the command connection). Framing: tnc.ardop_wire (the TCP variant of the spec, no CRC, no RDY). Every command of the spec has a
reply: `c:NAME value` (query), `c:NAME NOW value` (set), `c:NAME` (action), `c:FAULT <description>: <command>` for a syntax error, a value out of range, a wrong
state or a command that has no meaning here; nothing is ever silently ignored. Notifications (`c:` lines): NEWSTATE, BUFFER, PENDING, CANCELPENDING, TARGET, CONNECTED,
DISCONNECTED, REJECTEDBUSY, PING, PINGACK, PINGREPLY, STATUS (not produced: BUSY, PTT, FREQUENCY, TUNE, REJECTEDBW). Received data: `d:` frames tagged ARQ, FEC, IDF (never ERR).
The reply of a command goes out BEFORE the notifications that the command caused (ARQCALL: echo, then NEWSTATE ISS).

The protocol logic is tnc.session.Session; this module parses, validates, answers and writes. All Session calls run in the link's worker thread (`_call`); the
notifications Session emits are collected there and written by the loop after the job (`_take`).
"""
import asyncio
import logging
import re
import socket
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from . import ardop_wire as W
from . import callsign as cs, pack
from . import session_wire as SW
from .radiolink import MAX_LOCAL_CALLS
from .session import CONNECT_WAIT_S, LINK_LOST_S, PROBE_AFTER, SessionError, Session

log = logging.getLogger("tnc.ardop")
VERSION_TEXT = "modern-packet-radio ARDOP host profile 0.1 (host interface spec Rev 0.2)"
PLAIN_CUT = 4000                                         # plain dialect: Pat reads a frame into a 4096-byte buffer and panics on a larger one (docs/ardop-profile.md section 8)
LOOPBACK = ("127.0.0.1", "::1", "localhost")
ARQBW_VALUES = tuple(f"{bw}{m}" for m in ("MAX", "FORCED") for bw in (200, 500, 1000, 2000))
FECMODES = ("8FSK.200.25", "4FSK.200.50S", "4FSK.200.50", "4PSK.200.100S", "4PSK.200.100", "8PSK.200.100", "16QAM.200.100", "16FSK.500.25S", "16FSK.500.25",
            "4FSK.500.100S", "4FSK.500.100", "4PSK.500.100", "8PSK.500.100", "16QAM.500.100", "4FSK.1000.100", "4PSK.1000.100", "8PSK.1000.100",
            "4PSK.1000.167", "8PSK.1000.167", "4FSK.2000.600S", "4FSK.2000.600", "4FSK.2000.100", "4PSK.2000.100", "8PSK.2000.100", "4PSK.2000.167", "8PSK.2000.167")
GRID_RE = re.compile(r"^[A-R]{2}[0-9]{2}(?:[A-X]{2}(?:[0-9]{2})?)?$")
# Settings that are stored and echoed only (no effect here, docs/ardop-profile.md): name -> (kind, default, bounds / values)
SIMPLE = {
    "AUTOBREAK": ("bool", True), "BUSYBLOCK": ("bool", False), "BUSYDET": ("int", 5, (0, 10)), "CMDTRACE": ("bool", False), "CWID": ("bool", False),
    "DEBUGLOG": ("bool", False), "DRIVELEVEL": ("int", 100, (0, 100)), "FECMODE": ("enum", "4PSK.500.100", FECMODES), "FECREPEATS": ("int", 0, (0, 5)),
    "LEADER": ("int", 240, (120, 2500), 20), "TRAILER": ("int", 0, (0, 200), 20), "SQUELCH": ("int", 5, (1, 10)), "SLOWCPU": ("bool", False),
    "TUNERANGE": ("enum", "100", ("0", "50", "100", "150", "200")), "RADIOCTRL": ("bool", False),
}
NOT_APPLICABLE = {                                     # name -> why (FAULT with the echoed command)
    "CAPTURE": "no sound card (the radio link is the modem core)", "CAPTUREDEVICES": "no sound card", "PLAYBACK": "no sound card",
    "PLAYBACKDEVICES": "no sound card", "CODEC": "no sound card", "DISPLAY": "no waterfall display", "SETUPMENU": "no setup menu",
    "RADIOANT": "no radio control", "RADIOCTRLBAUD": "no radio control", "RADIOCTRLDTR": "no radio control", "RADIOCTRLPORT": "no radio control",
    "RADIOCTRLRTS": "no radio control", "RADIOFILTERBW": "no radio control", "RADIOFREQ": "no radio control", "RADIOICOMADD": "no radio control",
    "RADIOISC": "no radio control", "RADIOMENU": "no radio control", "RADIOMODE": "no radio control", "RADIOMODEL": "no radio control",
    "RADIOMODELS": "no radio control", "RADIOPTT": "no radio control", "RADIOPTTDTR": "no radio control", "RADIOPTTRTS": "no radio control",
    "RADIOTUNER": "no radio control", "TWOTONETEST": "no audio output",
}


class Fault(Exception):
    pass


def _bool(arg):
    a = arg.upper()
    if a not in ("TRUE", "FALSE"):
        raise Fault("Syntax error")
    return a == "TRUE"


class ArdopService:
    def __init__(self, link, host="127.0.0.1", port=8515, executor=None, poll_s=0.01, link_lost_s=LINK_LOST_S, probe_after=PROBE_AFTER, connect_wait_s=CONNECT_WAIT_S):
        for attr in ("send_native", "ping", "take_pings", "cancel", "now", "set_local_calls"):
            if not hasattr(link, attr):
                raise TypeError(f"the ARDOP profile needs a link with {attr}() (tnc.radiolink.RadioLink)")
        if host not in LOOPBACK:
            raise ValueError("the ARDOP host interface listens on localhost only")
        self.link, self.host, self.port, self._exec, self.poll_s = link, host, port, executor or ThreadPoolExecutor(1), poll_s      # TncServer replaces it by its own single worker
        self.stats = dict(clients=0, refused_clients=0, commands=0, faults=0, data_frames=0, data_bytes=0, d_frames_out=0, rx_dropped=0, bad_data=0, rx_foreign=0)
        self.link_lost_s, self.probe_after = link_lost_s, probe_after            # session settings that the ARDOP spec has no command for (task 0052 item 5)
        self.connect_wait_s = connect_wait_s
        self.sess = None
        self.plain, self._first_cmd = False, True
        self._cw = self._dw = self._srv = self._dsrv = self._loop = None
        self._lines, self._frames, self._rx, self._dq = [], [], deque(), []
        self._closing = False
        self.cfg = {}
        self._reset_cfg()

    # ------------------------------------------------------------ lifecycle
    async def start(self):
        self._loop = asyncio.get_running_loop()
        for attempt in range(50):                                # port 0 (tests): an ephemeral command port whose successor is free
            self._srv = await asyncio.start_server(self._cmd_client, self.host, self.port)
            p = self._srv.sockets[0].getsockname()[1]
            try:
                self._dsrv = await asyncio.start_server(self._data_client, self.host, p + 1)
                break
            except OSError:
                self._srv.close()
                if self.port:
                    raise
        else:
            raise OSError("no free pair of ports")
        self.port = p

    def close(self):
        for s in (self._srv, self._dsrv):
            if s:
                s.close()
        for w in (self._cw, self._dw):
            if w:
                w.close()

    def _call(self, fn, *a):
        return self._loop.run_in_executor(self._exec, lambda: fn(*a))

    def _reset_cfg(self):
        self.cfg = {k: v[1] for k, v in SIMPLE.items()}

    # ------------------------------------------------------------ output (worker thread collects, loop writes)
    def _emit(self, line):
        self._lines.append(line)

    def _deliver(self, tag, data):
        self._frames.append((tag, bytes(data)))

    def _take(self):
        out, self._lines, self._frames = (self._lines, self._frames), [], []
        return out

    def _write_cmd(self, line):
        if self._cw is not None:
            try:
                self._cw.write(W.encode_reply(line, not self.plain))
            except Exception:
                pass

    def _flush(self, lines, frames):
        for ln in lines:
            self._write_cmd(ln)
        for tag, data in frames:
            cut = PLAIN_CUT if self.plain else 65000
            for i in range(0, len(data), cut):
                wire = W.encode_data(tag, data[i:i + cut], self.plain)
                self.stats["d_frames_out"] += 1
                if self._dw is not None:
                    try:
                        self._dw.write(wire)
                    except Exception:
                        pass
                else:
                    self._dq.append(wire)

    # ------------------------------------------------------------ connections
    @staticmethod
    def _nodelay(writer):
        s = writer.get_extra_info("socket")
        if s is not None:
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    async def _cmd_client(self, reader, writer):
        if self._cw is not None:
            self.stats["refused_clients"] += 1
            writer.close()
            return
        self._nodelay(writer)
        self._cw, self._closing, self.plain, self._first_cmd = writer, False, False, True
        self._lines, self._frames, self._rx, self._dq = [], [], deque(), []
        self._reset_cfg()
        await self._call(self._new_session)
        self.stats["clients"] += 1
        rd = W.LineReader()
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                for line in rd.feed(data):
                    await self._command(line)
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            try:
                await self._call(self._drop_session)
            except Exception:
                pass
            self._cw, self.sess = None, None
            for w in (writer, self._dw):
                if w:
                    w.close()

    async def _data_client(self, reader, writer):
        if self._cw is None or self._dw is not None:
            writer.close()
            return
        self._nodelay(writer)
        self._dw = writer
        for wire in self._dq:
            writer.write(wire)
        self._dq = []
        rd = W.DataReader()
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                rd.plain = self.plain
                for frame in rd.feed(data):
                    if frame is None:
                        self._write_cmd("FAULT Bad data frame length 0: D:")
                        continue
                    self.stats["data_frames"] += 1
                    self.stats["data_bytes"] += len(frame)
                    lines, frames = await self._call(self._host_data, frame)
                    self._flush(lines, frames)
                if rd.skipped:
                    self.stats["bad_data"] += rd.skipped
                    self._write_cmd(f"FAULT Bad data frame header, {rd.skipped} bytes skipped: D:")
                    rd.skipped = 0
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            if self._dw is writer:
                self._dw = None
            writer.close()

    # ------------------------------------------------------------ worker-thread jobs
    def _new_session(self):
        self.sess = Session(self.link, self._emit, self._deliver)
        self.sess.link_lost_s, self.sess.probe_after = self.link_lost_s, self.probe_after
        self.sess.connect_wait_s = self.connect_wait_s

    def _drop_session(self):
        if self.sess is not None:
            self.sess.abort()
            self.sess.fec_buf.clear()
        self.link.ping_policy = lambda: (True, True)
        self.sess = None
        self._take()

    def _host_data(self, data):
        try:
            self.sess.write(data)
        except SessionError as e:
            self._emit(f"FAULT {e}: D:")
            self.stats["faults"] += 1
        return self._take()

    def _work(self):
        s = self.sess
        if s is None:
            return [], []
        while self._rx:
            s.on_rx(*self._rx.popleft())
        s.tick()
        return self._take()

    # ------------------------------------------------------------ modem -> host (called by the poller on the loop)
    def on_rx(self, data, meta):
        """A kind-2 item or a broadcast native message arrived; dropped when no host program is connected."""
        if self.sess is None:
            self.stats["rx_dropped"] += 1
            return
        if meta.get("foreign") and meta.get("kind") == pack.KIND_SESSION:      # task 0052: receive filter off, another station's session item is NOT ours
            try:                                                           # (CONNECT_REQ / DATA / ... would otherwise reach the session: matching sid and source)
                monitor_only = SW.parse(data)[0] == SW.ID                  # only a station ID is passed on (MONITOR delivers it as IDF in DISC)
            except ValueError:
                monitor_only = False
            if not monitor_only:
                self.stats["rx_foreign"] += 1
                return
        self._rx.append((data, meta))

    async def tick(self):
        if self.sess is None:
            return
        lines, frames = await self._call(self._work)
        self._flush(lines, frames)
        if self._closing_done():
            self._closing = False
            if self._cw:
                self._cw.close()

    def _closing_done(self):
        return self._closing and (self.sess is None or self.sess.state == "DISC")

    # ------------------------------------------------------------ commands
    async def _command(self, line):
        if line is None:
            self.stats["faults"] += 1
            return self._write_cmd("FAULT Command line too long: ")
        try:
            parsed = W.parse_command(line)
        except UnicodeDecodeError:
            self.stats["faults"] += 1
            return self._write_cmd("FAULT Not 7 bit ASCII: command ignored")
        if parsed is None:
            return None
        if self._first_cmd:
            self._first_cmd, self.plain = False, W.is_plain(line)
        name, arg, text = parsed
        self.stats["commands"] += 1
        lines, frames = await self._call(self._run_command, name, arg, text)
        self._flush(lines, frames)
        return None

    def _run_command(self, name, arg, text):
        if self.cfg["CMDTRACE"]:
            log.info("C:%s", text)
        try:
            fn = getattr(self, "c_" + name, None)
            if fn is not None:
                reply = fn(arg)
            elif name in SIMPLE:
                reply = self._simple(name, arg)
            elif name in NOT_APPLICABLE:
                raise Fault(f"Not applicable ({NOT_APPLICABLE[name]})")
            else:
                raise Fault("Unknown command")
        except (Fault, SessionError, ValueError) as e:
            self.stats["faults"] += 1
            reply = f"FAULT {e}: {text}"
        if self.cfg["CMDTRACE"]:
            log.info("c:%s", reply)
        lines, frames = self._take()
        return [reply] + lines, frames

    def _simple(self, name, arg):
        kind, default, *rest = SIMPLE[name]
        if name == "RADIOCTRL" and arg and _bool(arg):
            raise Fault("Not applicable (no radio control)")
        if not arg:
            return f"{name} {self._fmt(self.cfg[name])}"
        if kind == "bool":
            v = _bool(arg)
        elif kind == "int":
            try:
                v = int(arg)
            except ValueError:
                raise Fault("Syntax error") from None
            lo, hi = rest[0]
            if not lo <= v <= hi:
                raise Fault(f"Value out of range {lo}-{hi}")
            if len(rest) > 1:
                v = min(hi, int(round(v / rest[1]) * rest[1]))
        else:
            v = arg.upper()
            if v not in rest[0]:
                raise Fault("Value not in the list")
        self.cfg[name] = v
        return f"{name} NOW {self._fmt(v)}"

    @staticmethod
    def _fmt(v):
        return ("TRUE" if v else "FALSE") if isinstance(v, bool) else str(v)

    def _need_disc(self):
        if self.sess.state != "DISC" or self.sess.conn is not None:
            raise Fault(f"Not from state {self.sess.state}")

    def _target_count(self, arg):
        parts = arg.upper().split()
        if len(parts) != 2:
            raise Fault("Syntax error (target callsign and repeat count 2-15)")
        if parts[0] == "CQ":
            raise Fault("CQ calls are not supported")
        try:
            base, code = cs.parse(parts[0])
            n = int(parts[1])
        except ValueError:
            raise Fault("Syntax error (target callsign and repeat count 2-15)") from None
        if not 2 <= n <= 15:
            raise Fault("Repeat count must be 2-15")
        return cs.format_call(base, code), n

    # -- calls and protocol
    def c_MYCALL(self, arg):
        calls = list(self.link.local_calls)
        if not arg:
            return f"MYCALL {calls[0]}"
        self._need_disc()
        call = arg.upper()
        if not cs.valid(call):
            raise Fault("Not a valid callsign (3-7 characters A-Z 0-9, optional -0..-15 or -A..-Z)")
        call = cs.normalize(call)
        if not self.link.set_local_calls([call] + [c for c in calls[1:] if c != call]):
            raise Fault("Callsign refused")
        return f"MYCALL NOW {call}"

    def c_MYAUX(self, arg):
        calls = list(self.link.local_calls)
        if not arg:
            return "MYAUX " + ",".join(calls[1:])
        self._need_disc()
        items = [x for x in arg.upper().replace(",", " ").split() if x]
        ok = len(items) <= MAX_LOCAL_CALLS - 1 and all(cs.valid(x) for x in items)
        aux = [cs.normalize(x) for x in items] if ok else []
        if ok and (len(set(aux)) != len(aux) or calls[0] in aux):
            ok = False
        if not ok:
            self.link.set_local_calls(calls[:1])               # "an illegal call sign clears the MYAUX list" (spec)
            raise Fault("Illegal MYAUX call sign, list cleared")
        self.link.set_local_calls(calls[:1] + aux)
        return "MYAUX NOW " + ",".join(aux)

    def c_LISTEN(self, arg):
        return self._attr("LISTEN", arg, "listen")

    def c_MONITOR(self, arg):
        return self._attr("MONITOR", arg, "monitor")

    def c_ENABLEPINGACK(self, arg):
        return self._attr("ENABLEPINGACK", arg, "ping_ack")

    def c_FECID(self, arg):
        return self._attr("FECID", arg, "fec_id")

    def _attr(self, name, arg, attr):
        if not arg:
            return f"{name} {self._fmt(getattr(self.sess, attr))}"
        v = _bool(arg)
        setattr(self.sess, attr, v)
        return f"{name} NOW {self._fmt(v)}"

    def c_PROTOCOLMODE(self, arg):
        if not arg:
            return f"PROTOCOLMODE {self.sess.proto}"
        v = arg.upper()
        if v not in ("ARQ", "FEC"):
            raise Fault("Syntax error")
        self._need_disc()
        self.sess.proto = v
        return f"PROTOCOLMODE NOW {v}"

    def c_ARQBW(self, arg):
        if not arg:
            return f"ARQBW {self.sess.bw_text}"
        v = arg.upper()
        if v not in ARQBW_VALUES:
            raise Fault("Value not in the list")
        if self.sess.conn is not None:
            raise Fault("Bandwidth cannot be changed while a connection is in process")
        self.sess.bw_text, self.sess.bw = v, "".join(ch for ch in v if ch.isdigit())
        return f"ARQBW NOW {v}"

    def c_ARQTIMEOUT(self, arg):
        if not arg:
            return f"ARQTIMEOUT {self.sess.arq_timeout}"
        try:
            v = int(arg)
        except ValueError:
            raise Fault("Syntax error") from None
        if not 30 <= v <= 600:
            raise Fault("Value out of range 30-600")
        self.sess.arq_timeout = v
        return f"ARQTIMEOUT NOW {v}"

    def c_GRIDSQUARE(self, arg):
        if not arg:
            return f"GRIDSQUARE {self.sess.grid}"
        v = arg.upper()
        if not GRID_RE.match(v) or len(v) not in (4, 6, 8):
            raise Fault("Improper grid square syntax")
        self.sess.grid = v
        return f"GRIDSQUARE NOW {v}"

    # -- actions
    def c_ARQCALL(self, arg):
        target, n = self._target_count(arg)
        self._need_disc()
        if self.sess.proto != "ARQ":
            raise Fault("Not in ARQ protocol mode")
        self.sess.arqcall(target, n)
        return f"ARQCALL {target} {n}"

    def c_PING(self, arg):
        target, n = self._target_count(arg)
        self._need_disc()
        self.sess.ping(target, n)
        return f"PING {target} {n}"

    def c_DISCONNECT(self, arg):
        if self.sess.state == "DISC":                 # spec: ignored. Pat v1.0.1 closes twice and waits (30 s, then ABORT) for DISCONNECTED or NEWSTATE DISC after
            self._emit("NEWSTATE DISC")               # the second DISCONNECT: the state (not an event) is repeated, no false DISCONNECTED
        else:
            self.sess.disconnect()
        return "DISCONNECT"

    def c_ABORT(self, arg):
        self.sess.abort()
        return "ABORT"

    def c_BREAK(self, arg):
        return "BREAK"

    def c_FECSEND(self, arg):
        if not arg:
            return f"FECSEND {self._fmt(self.sess.state == 'FECSend')}"
        v = _bool(arg)
        self.sess.fecsend(v)
        return f"FECSEND {self._fmt(v)}"

    def c_SENDID(self, arg):
        self.sess.send_id()
        return "SENDID"

    def c_BUFFER(self, arg):
        return f"BUFFER {self.sess.buffer_bytes()}"

    def c_PURGEBUFFER(self, arg):
        self.sess.purge()
        return "PURGEBUFFER"

    def c_RESTOREBUFFER(self, arg):
        self.sess.restore()
        return "RESTOREBUFFER"

    def c_RESTORBUFFER(self, arg):                            # the spelling of the DATATOSEND entry of the spec; echoed as sent
        self.c_RESTOREBUFFER(arg)
        return "RESTORBUFFER"

    def c_DATATOSEND(self, arg):
        if not arg:
            return f"DATATOSEND {self.sess.buffer_bytes()}"
        if arg != "0":
            raise Fault("Syntax error")
        self.sess.purge()
        return "DATATOSEND NOW 0"

    def c_INITIALIZE(self, arg):
        self.sess.purged = b""
        if self.sess.conn is None:
            self.sess.fec_buf.clear()
        return "INITIALIZE"

    def c_STATE(self, arg):
        return f"STATE {self.sess.state}"

    def c_VERSION(self, arg):
        return f"VERSION {VERSION_TEXT}"

    def c_CRCFAULT(self, arg):
        return "CRCFAULT"

    def c_CLOSE(self, arg):
        self.sess.disconnect()
        self._closing = True
        return "CLOSE"


def add_arguments(p):
    p.add_argument("--ardop-port", type=int, default=None, metavar="PORT",
                   help="enable the ARDOP-style host interface: command port PORT, data port PORT + 1, localhost (default off; 8515 in the spec's example)")
    p.add_argument("--link-lost-s", type=float, default=LINK_LOST_S, metavar="S",
                   help="ARQ link lost when no probe was answered for S seconds after the DATA exchanges failed (default 20; the ARDOP spec has no command for it, ARQTIMEOUT is the idle time-out)")
    p.add_argument("--connect-wait-s", type=float, default=CONNECT_WAIT_S, metavar="S",
                   help="after the radio ACK of a CONNECT_REQ wait S seconds for the CONNECT_ACK before the next ARQCALL attempt (default 1.5; an unanswered ARQCALL with count 10 takes about 10 x S)")
    p.add_argument("--probe-after", type=int, default=PROBE_AFTER, metavar="N",
                   help="failed DATA exchanges (full bursts, each with its radio retries) before the session sends header-only probes and repeats only on an answer (default 3; 0 = old behaviour: 16 radio transmissions as full bursts)")

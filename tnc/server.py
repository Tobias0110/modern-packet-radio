# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""KISS server (task 0037): TCP (default 127.0.0.1:8001) and optional pseudo-terminal, several clients, against a ModemLink.

    srv = TncServer(link, port=8001, pty=False); srv.start(); ... srv.stop()          (runs an asyncio loop in a thread)
    python -m tnc.server --backend loopback|emulator|samples [--port 8001] [--pty]

Data path. Client KISS data frame (port 0) -> parse AX.25 -> link.send(frame, next_hop(frame)) ('' if it is not AX.25: such frames
are still sent, counted in stats['non_ax25']). Frames longer than link.max_frame (what fits the burst limits, see tnc.limits) and data for ports other than 0 are dropped and counted.
Modem -> clients: link.poll() every `poll_s`, every received frame goes to ALL clients (TCP and pty) as a KISS data frame of port 0.
`taps` (list of callables) see every KISS frame in both directions with the time (recording to a pcap via tnc.synth.write_pcap).
All backend calls run in one worker thread (poll of the sample-file backend takes seconds).
Native interface (task 0048, tnc.native): `TncServer(link, native=NativeService(link, ...))` runs the native TCP server on the same loop, worker
thread and poller: received kind-1 items go to the native client (kind-0 items to the KISS clients), a SETHARDWARE SET is announced to a
subscribed native client (last SET wins). `--native-port` in `main` switches it on (needs `--backend radio`).

Commands (port nibble selects the settings; this TNC has `n_ports` = 1): 1 TXDELAY, 2 persistence, 3 slot time, 4 TXtail, 5 full
duplex, each with one parameter byte, stored per port as a ChannelAccess (see tnc.links for how the modem uses them) and passed to
link.configure(); 6 SETHARDWARE (below); 0xFF RETURN is ignored (a network server cannot leave KISS mode); unknown commands are
counted and ignored. Commands with a missing parameter byte are ignored.

SETHARDWARE (cmd 6) layout, data = sub-command byte, arguments. Reply (to the asking client only, same port, cmd 6): data =
(sub-command | 0x80), status, values. Status 0 ok, 1 bad arguments, 2 unsupported sub-command, 3 no data yet.
  0x00 HELLO                                   reply: version (2), number of ladder modes (11), number of symbol rates (3)
  0x01 SET_MODE   mode, rate                   mode = ladder index (modem.fec.MODES order) or 0xFF = automatic (rate controller);
                                               rate = symbol-rate index 0/1/2 = 28.3/14.15/7.075 ksym/s or 0xFF = automatic
  0x02 GET_MODE                                reply: mode, rate (0xFF = automatic)
  0x03 SET_POWER  dBm (int8)                   TX power at the antenna port in dBm; 0x7F = default (link decides)
  0x04 GET_POWER                               reply: dBm (int8), 0x7F = default
  0x05 QUERY_RX                                reply: SINR code (frame v1 report byte: round((dB + 10) x 4), 255 = none), mode, rate, burst
                                               sequence (2 bytes big endian) of the last received frame; status 3 if none yet
  0x06 SET_BURST_BYTES    n (uint16 big endian)  max_burst_bytes, 16 .. 7936 (user bytes per burst); outside: status 1
  0x07 GET_BURST_BYTES                           reply: n (uint16)
  0x08 SET_BURST_AIRTIME  ms (uint16)            max_burst_airtime_s in milliseconds, 200 .. 10000; outside: status 1
  0x09 GET_BURST_AIRTIME                         reply: ms (uint16)
  0x0A QUERY_LIMITS                              reply: max_burst_bytes (uint16), max_burst_airtime ms (uint16), maximum frame size in bytes
                                               (uint16: what a KISS data frame may carry now, link.max_frame), minimum 16 / 200 ms / 7936 / 10000
                                               not repeated (tnc.limits). Version 2 since task 0044.
  0x0B SET_MIN_ACK_DELAY  ms (uint16)            min_ack_delay_s in milliseconds, 0 .. 500 (task 0047: minimum time from the end of a received
                                               data burst to the start of our ACK; set it on both stations of a link); outside: status 1
  0x0C GET_MIN_ACK_DELAY                         reply: ms (uint16). Added without a version bump (an older server answers status 2).
  0x0D SET_PROFILE        p                      station profile (task 0048 item 6g, docs/native-interface.md 6b): 0 fixed, 1 mobile, 2 auto
                                               (fixed constants + the variability detector, the DEFAULT since task 0051), 0xFF legacy (the
                                               behaviour before task 0048: no policy, alpha 0.5, no ageing); bundles T_valid, margin growth,
                                               ping threshold, probe_every, lost_to_base, adaptation speed (tnc.ratestart); other value: status 1
  0x0E GET_PROFILE                               reply: p (0 / 1 / 2 / 0xFF)
  0x0F SET_PEER_PROFILE   p, callsign (ASCII)    per-peer override of the effective profile of the link to that station (0 / 1; 0xFF removes it; 2 is refused);
                                               status 1 for an empty callsign or a link without a rate book. Added without a version bump.
  0x10 GET_PEER_PROFILE   callsign (ASCII)       reply: effective profile (0 / 1 / 0xFF), source (0 local setting, 1 per-peer override, 2 measured
                                               variability of the reports), age of the rate estimate in seconds (uint16, 0xFFFF = none); status 1
                                               without a rate book
  0x11 SET_RX_FILTER      f                      receive filter (task 0052): 0 off = monitor (the DEFAULT: every decoded burst is delivered, AX.25 frames
                                               to the KISS clients whoever they are addressed to, native items of other stations to the native client
                                               with the foreign flag), 1 on (only bursts for a local callsign, an alias or broadcast); other value:
                                               status 1; a link without the filter: status 1. Added without a version bump.
  0x12 GET_RX_FILTER                             reply: f (0 / 1)
  0x13 SET_HW_PROFILE     name (ASCII)           hardware timing profile (task 0053 item 3, tnc/hwprofile.py): `protocol`, `sdr-dev`, `hackrf`, or since task 0071 `h3_batch_neon`,
                                               `h3_batch_scalar`, `h3_streaming`, `h3_unknown_peer`, since task 0080 `pi4_batch_neon`, `pi4_batch_scalar`, `pi4_unknown_peer`, `pi4_hat150` (the product, 2026-12-16; decode model of the peer for the ACK-ready rule)
                                               (a preset; files only via --hw-profile); also sets the minimum ACK delay to the profile's value
                                               (SET_MIN_ACK_DELAY afterwards overrides it); unknown name: status 1. Added without a version bump.
  0x14 GET_HW_PROFILE                            reply: name (ASCII, the rest of the data)
"""
import argparse
import asyncio
import os
import threading
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

from . import ax25, hwprofile, kiss, limits
from .links import ChannelAccess
from .ratestart import make_policy

(HELLO, SET_MODE, GET_MODE, SET_POWER, GET_POWER, QUERY_RX,
 SET_BURST_BYTES, GET_BURST_BYTES, SET_BURST_AIRTIME, GET_BURST_AIRTIME, QUERY_LIMITS, SET_MIN_ACK_DELAY, GET_MIN_ACK_DELAY,
 SET_PROFILE, GET_PROFILE, SET_PEER_PROFILE, GET_PEER_PROFILE, SET_RX_FILTER, GET_RX_FILTER, SET_HW_PROFILE, GET_HW_PROFILE) = range(21)
AUTO, POWER_DEFAULT = 0xFF, 0x7F
from .ratestart import PROFILE_IDS, PROFILE_NAMES          # 0 fixed, 1 mobile, 2 auto, 0xFF legacy (task 0051); a per-peer override: 0 / 1, 0xFF removes it
PEER_PROFILE_NAMES = {0: "fixed", 1: "mobile", AUTO: None}
N_MODES, N_RATES, VERSION = 11, 3, 2          # version 2: burst limits (task 0044)
OK, BAD_ARGS, UNSUPPORTED, NO_DATA = 0, 1, 2, 3
NATIVE_KEY = {SET_MODE: 1, SET_POWER: 2, SET_BURST_BYTES: 3, SET_BURST_AIRTIME: 4, SET_MIN_ACK_DELAY: 5, SET_RX_FILTER: 8, SET_HW_PROFILE: 9}     # SETHARDWARE SET -> tnc.native_wire.K_*


def sinr_code(db):
    """SINR report byte as sounder.frame_v1.sinr_code (duplicated: the server needs no modem imports)."""
    if db is None or db != db or db in (float("inf"), float("-inf")):
        return 255
    return max(0, min(254, int((db + 10.0) * 4.0 + 0.5)))


class TncServer:
    def __init__(self, link, host="127.0.0.1", port=8001, pty=False, poll_s=0.01, n_ports=1, max_frame=kiss.MAX_LEN, native=None, ardop=None):
        self.native, self.ardop = native, ardop
        self.link, self.host, self.port, self.use_pty, self.poll_s, self.n_ports, self.max_frame = link, host, port, pty, poll_s, n_ports, max_frame
        self.access = {p: ChannelAccess() for p in range(n_ports)}
        self.stats = dict(tx_frames=0, rx_frames=0, non_ax25=0, too_long=0, bad_port=0, unknown_cmd=0, short_cmd=0, returns=0,
                          clients=0, hw_requests=0, rx_other_kind=0)
        self.pty_path = None
        self._clients = {}              # id -> writer-like (write(bytes))
        self._ids = iter(range(1, 1 << 30))
        self._loop = self._srv = self._poll_task = None
        self._ready, self._thread = threading.Event(), None
        self._exec = ThreadPoolExecutor(1)
        self._pty_fds = None
        self._pty_dec = kiss.Decoder(max_frame)
        self._stopping = False
        self.taps = []                  # callables (time s, 'tx'|'rx', kiss.Frame): every KISS frame at the server (recording for kiss_analyze)

    # ------------------------------------------------------------ lifecycle
    def start(self, timeout=10.0):
        self._thread = threading.Thread(target=self._run, daemon=True, name="tnc-server")
        self._thread.start()
        if not self._ready.wait(timeout):
            raise RuntimeError("server did not start")
        return self

    def _run(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._main())

    async def _main(self):
        self._srv = await asyncio.start_server(self._client, self.host, self.port)
        self.port = self._srv.sockets[0].getsockname()[1]
        if self.native:
            self.native._exec = self._exec              # one worker thread for every link call
            await self.native.start()
        if self.ardop:
            self.ardop._exec = self._exec
            await self.ardop.start()
        if self.use_pty:
            self._open_pty()
        self._stop = asyncio.Event()
        self._poll_task = asyncio.ensure_future(self._poller())
        self._ready.set()
        await self._stop.wait()
        self._poll_task.cancel()
        self._srv.close()
        if self.native:
            self.native.close()
        if self.ardop:
            self.ardop.close()
        others = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        for t in others:
            t.cancel()
        await asyncio.gather(*others, return_exceptions=True)
        for w in list(self._clients.values()):
            if hasattr(w, "close"):
                w.close()
        if self._pty_fds:
            self._loop.remove_reader(self._pty_fds[0])
            for fd in self._pty_fds:
                os.close(fd)

    def stop(self):
        if self._loop and not self._stopping:
            self._stopping = True
            self._loop.call_soon_threadsafe(self._stop.set)
            self._thread.join(5)
            self._exec.shutdown(wait=False)
            self.link.close()

    # ------------------------------------------------------------ clients
    async def _client(self, reader, writer):
        cid = next(self._ids)
        self._clients[cid] = writer
        self.stats["clients"] += 1
        dec = kiss.Decoder(self.max_frame)
        try:
            while True:
                data = await reader.read(4096)
                if not data:
                    break
                for f in dec.feed(data):
                    await self._handle(f, lambda b, w=writer: w.write(b))
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            self._clients.pop(cid, None)
            writer.close()

    def _open_pty(self):
        import tty
        master, slave = os.openpty()
        tty.setraw(slave)
        os.set_blocking(master, False)
        self._pty_fds = (master, slave)             # the slave stays open here so that the master never sees a hang-up
        self.pty_path = os.ttyname(slave)
        self._pty_out = lambda b: self._pty_write(b)
        self._clients[0] = type("PtyWriter", (), {"write": lambda s, b: self._pty_write(b)})()
        self._loop.add_reader(master, self._pty_readable)

    def _pty_write(self, b):
        try:
            os.write(self._pty_fds[0], b)
        except (BlockingIOError, OSError):
            pass

    def _pty_readable(self):
        try:
            data = os.read(self._pty_fds[0], 4096)
        except (BlockingIOError, OSError):
            return
        for f in self._pty_dec.feed(data):
            asyncio.ensure_future(self._handle(f, self._pty_write))

    # ------------------------------------------------------------ commands
    def _tap(self, d, f):
        for t in self.taps:
            t(time.time(), d, f)

    async def _handle(self, f, reply):
        loop = asyncio.get_running_loop()
        self._tap("tx", f)
        if f.cmd == kiss.CMD_RETURN:
            self.stats["returns"] += 1
        elif f.cmd not in kiss.KNOWN_COMMANDS:
            self.stats["unknown_cmd"] += 1
        elif f.port >= self.n_ports:
            self.stats["bad_port"] += 1
        elif f.cmd == kiss.CMD_DATA:
            await self._data(f.data)
        elif f.cmd == kiss.CMD_SETHARDWARE:
            self.stats["hw_requests"] += 1
            r = await loop.run_in_executor(self._exec, self._hardware, f.data)
            if r is not None:
                reply(kiss.encode(r, f.port, kiss.CMD_SETHARDWARE))
                if self.native and r[1] == OK and (r[0] & 0x7F) in NATIVE_KEY:
                    self.native.notify_setting(NATIVE_KEY[r[0] & 0x7F])
        elif not f.data:
            self.stats["short_cmd"] += 1
        else:
            a, v = self.access[f.port], f.data[0]
            setattr(a, {1: "txdelay", 2: "persistence", 3: "slot_time", 4: "txtail"}.get(f.cmd, "full_duplex"), bool(v) if f.cmd == 5 else v)
            await loop.run_in_executor(self._exec, self.link.configure, a)

    async def _data(self, frame):
        loop = asyncio.get_running_loop()
        if len(frame) > getattr(self.link, "max_frame", self.max_frame):
            self.stats["too_long"] += 1
            return
        hop = ax25.next_hop(frame)
        if hop is None:
            self.stats["non_ax25"] += 1
            hop = ""
        self.stats["tx_frames"] += 1
        await loop.run_in_executor(self._exec, self.link.send, frame, hop)

    def _hardware(self, d):
        """Handle a SETHARDWARE frame in the worker thread; returns the reply data or None for an empty request."""
        if not d:
            return None
        sub, a = d[0], d[1:]
        ok = lambda *v: bytes([sub | 0x80, OK, *v])      # noqa: E731
        err = lambda code: bytes([sub | 0x80, code])      # noqa: E731
        if sub == HELLO:
            return ok(VERSION, N_MODES, N_RATES)
        if sub == SET_MODE:
            if len(a) != 2 or (a[0] != AUTO and a[0] >= N_MODES) or (a[1] != AUTO and a[1] >= N_RATES):
                return err(BAD_ARGS)
            return ok() if self.link.set_mode(None if a[0] == AUTO else a[0], None if a[1] == AUTO else a[1]) else err(BAD_ARGS)
        if sub == GET_MODE:
            m, r = self.link.mode, self.link.rate
            return ok(AUTO if m is None else (m if isinstance(m, int) else AUTO), AUTO if r is None else r)
        if sub == SET_POWER:
            if len(a) != 1:
                return err(BAD_ARGS)
            v = a[0] - 256 if a[0] > 127 else a[0]
            return ok() if self.link.set_power(None if a[0] == POWER_DEFAULT else v) else err(BAD_ARGS)
        if sub == GET_POWER:
            p = self.link.power_dbm
            return ok(POWER_DEFAULT if p is None else int(p) & 0xFF)
        if sub == QUERY_RX:
            m = self.link.last_rx()
            if not m:
                return err(NO_DATA)
            mode, rate = m.get("mode"), m.get("rate")
            seq = (m.get("seq") or 0) & 0xFFFF
            return ok(sinr_code(m.get("sinr_db")), mode if isinstance(mode, int) else AUTO, rate if isinstance(rate, int) else AUTO,
                      seq >> 8, seq & 0xFF)
        if sub in (SET_BURST_BYTES, SET_BURST_AIRTIME):
            if len(a) != 2:
                return err(BAD_ARGS)
            v = int.from_bytes(a, "big")
            kw = {"max_burst_bytes": v} if sub == SET_BURST_BYTES else {"max_burst_airtime_s": v / 1000.0}
            return ok() if self.link.set_burst_limits(**kw) else err(BAD_ARGS)
        if sub == GET_BURST_BYTES:
            return ok(*int(self.link.max_burst_bytes).to_bytes(2, "big"))
        if sub == GET_BURST_AIRTIME:
            return ok(*round(self.link.max_burst_airtime_s * 1000).to_bytes(2, "big"))
        if sub == SET_MIN_ACK_DELAY:
            if len(a) != 2:
                return err(BAD_ARGS)
            return ok() if self.link.set_min_ack_delay(int.from_bytes(a, "big") / 1000.0) else err(BAD_ARGS)
        if sub == GET_MIN_ACK_DELAY:
            return ok(*round(self.link.min_ack_delay_s * 1000).to_bytes(2, "big"))
        if sub == SET_PROFILE:
            if len(a) != 1 or a[0] not in PROFILE_NAMES:
                return err(BAD_ARGS)
            return ok() if self.link.set_profile(PROFILE_NAMES[a[0]]) else err(BAD_ARGS)
        if sub == GET_PROFILE:
            return ok(PROFILE_IDS.get(self.link.profile, AUTO))
        if sub == SET_PEER_PROFILE:
            if len(a) < 2 or a[0] not in PEER_PROFILE_NAMES:
                return err(BAD_ARGS)
            return ok() if self.link.set_peer_profile(bytes(a[1:]).decode("ascii", "replace"), PEER_PROFILE_NAMES[a[0]]) else err(BAD_ARGS)
        if sub == GET_PEER_PROFILE:
            info = self.link.peer_profile(bytes(a).decode("ascii", "replace")) if a else None
            if info is None:
                return err(BAD_ARGS)
            prof, src, age = info
            return ok(PROFILE_IDS.get(prof, AUTO), {"local": 0, "override": 1, "detector": 2}[src],
                      *(0xFFFF if age is None else min(0xFFFE, int(age))).to_bytes(2, "big"))
        if sub == SET_RX_FILTER:
            if len(a) != 1 or a[0] > 1 or not hasattr(self.link, "set_rx_filter"):
                return err(BAD_ARGS)
            return ok() if self.link.set_rx_filter(bool(a[0])) else err(BAD_ARGS)
        if sub == GET_RX_FILTER:
            return ok(int(bool(getattr(self.link, "rx_filter", False))))
        if sub == SET_HW_PROFILE:                     # preset names only (task 0053 item 3)
            name = bytes(a).decode("ascii", "replace")
            if not hasattr(self.link, "set_hw_profile"):
                return err(UNSUPPORTED)
            return ok() if name in hwprofile.PRESETS and self.link.set_hw_profile(name) else err(BAD_ARGS)
        if sub == GET_HW_PROFILE:
            return ok(*hwprofile.preset_name(getattr(self.link, "hw", hwprofile.PROTOCOL)).encode("ascii", "replace"))
        if sub == QUERY_LIMITS:
            return ok(*int(self.link.max_burst_bytes).to_bytes(2, "big"), *round(self.link.max_burst_airtime_s * 1000).to_bytes(2, "big"),
                      *min(0xFFFF, int(self.link.max_frame)).to_bytes(2, "big"))
        return err(UNSUPPORTED)

    # ------------------------------------------------------------ modem -> clients
    async def _poller(self):
        loop = asyncio.get_running_loop()
        while True:
            try:
                got = await loop.run_in_executor(self._exec, self.link.poll)
            except Exception:           # a failing backend must not kill the server
                got = []
            for frame, meta in got:
                kind = (meta or {}).get("kind", 0)
                if self.ardop and (kind == 2 or kind == 1 and (meta or {}).get("dest_hash") == 0xFFFF):      # session items and broadcast messages (FEC) go to the ARDOP client
                    self.ardop.on_rx(frame, meta)
                    if kind == 2 or not self.native:
                        continue
                if kind == 1 and self.native:             # native messages go to the native client
                    self.native.on_rx(frame, meta)
                    continue
                if kind != 0:                             # native / session items (tnc.pack kinds) are not for KISS clients
                    self.stats["rx_other_kind"] += 1
                    continue
                self.stats["rx_frames"] += 1
                self._tap("rx", kiss.Frame(0, 0, frame))
                wire = kiss.encode(frame, 0, kiss.CMD_DATA)
                for w in list(self._clients.values()):
                    try:
                        w.write(wire)
                    except Exception:
                        pass
            if self.native:
                await self.native.tick()
            if self.ardop:
                await self.ardop.tick()
            await asyncio.sleep(self.poll_s)


def links_radio():
    from . import radiolink
    return radiolink


def make_link(name, workdir=None):
    from . import links
    if name == "loopback":
        return links.LoopbackLink()
    if name == "emulator":
        return links.emulated_pair()[0]
    if name == "radio":                 # aggregation + radio ACK/retry on the measured-PER emulator (tnc.radiolink)
        return links_radio().radio_pair()[0]
    if name == "samples":
        import tempfile
        return links.SampleFileLink(workdir or tempfile.mkdtemp(prefix="tnc_samples_"))
    raise ValueError(name)


def native_args(p):
    from .native import add_arguments
    add_arguments(p)


HW_PROFILE_ENV = "MODEM_HW_PROFILE"


DEFAULT_FILE = "/etc/default/modem"      # the image configuration (image/raspi/files/etc/default/modem); nothing sources it, this module reads it


def read_default_file(path=None):
    """MODEM_HW_PROFILE from the image configuration file, parsed like a shell env file: the last `MODEM_HW_PROFILE=` line counts, comment lines are
    ignored, surrounding spaces and one pair of quotes are removed. None when the file is missing, unreadable or the value empty."""
    try:
        text = Path(DEFAULT_FILE if path is None else path).read_text()
    except OSError:
        return None
    value = None
    for ln in text.splitlines():
        ln = ln.strip()
        if ln.startswith(HW_PROFILE_ENV + "="):
            value = ln.split("=", 1)[1].strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
    return value or None


def resolve_hw_profile_source(arg, env=None, path=None):
    """(name, source): the `--hw-profile` argument, else the environment variable MODEM_HW_PROFILE, else the image configuration file
    /etc/default/modem (DEFAULT_FILE), else `protocol` (tasks 0072, 0095; an empty value counts as not set)."""
    env = os.environ if env is None else env
    if arg:
        return arg, "argument --hw-profile"
    if env.get(HW_PROFILE_ENV):
        return env[HW_PROFILE_ENV], f"environment {HW_PROFILE_ENV}"
    v = read_default_file(path)
    if v:
        return v, f"file {DEFAULT_FILE if path is None else path}"
    return "protocol", "built-in default"


def resolve_hw_profile(arg, env=None, path=None):
    """Hardware profile name or file to load: --hw-profile > environment MODEM_HW_PROFILE > /etc/default/modem > `protocol`."""
    return resolve_hw_profile_source(arg, env, path)[0]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--backend", choices=["loopback", "emulator", "radio", "samples"], default="loopback")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8001)
    p.add_argument("--pty", action="store_true", help="also open a pseudo-terminal (path printed)")
    p.add_argument("--workdir", help="sample files directory (backend samples)")
    p.add_argument("--max-burst-bytes", type=int, default=limits.DEFAULT_MAX_BURST_BYTES, metavar="N",
                   help=f"user setting: user bytes per burst, {limits.BYTES_RANGE[0]}..{limits.BYTES_RANGE[1]} (default %(default)s; also SETHARDWARE 0x06)")
    p.add_argument("--max-burst-airtime", type=float, default=limits.DEFAULT_MAX_BURST_AIRTIME_S, metavar="S",
                   help=f"user setting: air time per burst in s, {limits.AIRTIME_RANGE_S[0]}..{limits.AIRTIME_RANGE_S[1]} (default %(default)s, proposed; "
                        "also SETHARDWARE 0x08)")
    p.add_argument("--hw-profile", default=None, metavar="NAME|FILE",
                   help="hardware timing profile (task 0053 item 3, tnc/hwprofile.py): protocol (the constants of tnc.airtime; if --hw-profile is not given the "
                        "environment variable MODEM_HW_PROFILE is used, else the line MODEM_HW_PROFILE= of the file /etc/default/modem (the image configuration, "
                        "tasks 0072 / 0095), else protocol), sdr-dev, hackrf, pi4_hat150 (the product profile, the image default since 2026-12-16) / pi4_batch_neon (the Pi before the HAT) / pi4_batch_scalar / pi4_unknown_peer (Raspberry Pi 4), h3_batch_neon / h3_batch_scalar / h3_streaming / h3_unknown_peer (ACK as soon as ready, "
                        "decode model of the peer, task 0071), or the "
                        "JSON file of a custom profile; sets ACK slot, ACK time-out, retry / LBT / probe timing and the default minimum ACK delay (also SETHARDWARE 0x13)")
    p.add_argument("--min-ack-delay-ms", type=float, default=None, metavar="MS",
                   help=f"user setting: minimum time from the end of a received burst to the start of our ACK, 0..{limits.ACK_DELAY_RANGE_S[1] * 1000:g} ms "
                        f"(default: that of the hardware profile, 0 for protocol; {limits.HACKRF_MIN_ACK_DELAY_S * 1000:g} for a half-duplex HackRF partner; set on both stations; also SETHARDWARE 0x0B)")
    native_args(p)
    from .ardop_host import add_arguments as ardop_arguments
    ardop_arguments(p)
    p.add_argument("--profile", choices=["fixed", "mobile", "auto", "legacy"], default="auto",
                   help="station profile (task 0048 6b, task 0051): fixed / mobile bundle T_valid, margin growth, ping threshold, probe_every, lost_to_base, "
                        "adaptation speed; auto = fixed constants + variability detector; legacy = the behaviour before task 0048 "
                        "(first contact a, no expiry); also SETHARDWARE 0x0D (default %(default)s)")
    p.add_argument("--rx-filter", choices=["on", "off"], default="off",
                   help="receive filter (task 0052): off = monitor, every decoded burst is delivered (AX.25 to KISS, foreign native items flagged); "
                        "on = only bursts for a local call, an alias or broadcast; also SETHARDWARE 0x11 (default %(default)s; backend radio only)")
    p.add_argument("--first-contact", choices=["a", "b", "b2", "c", "d"], default=None,
                   help="rate start for a destination without estimate (task 0048 6): a first burst as large as the caps allow, b first burst one codeword, "
                        "b2 header-only probe, c first estimate from a heard burst, d c else b2 (default b2, a with --profile legacy; "
                        "no probe in a forced mode; backend radio only)")
    p.add_argument("--expiry", choices=["none", "always", "cost"], default=None,
                   help="age of the rate estimate (task 0048 6a): none no expiry, always ping before every long burst, cost ping only when stale and long "
                        "(default cost, none with --profile legacy)")
    a = p.parse_args(argv)
    try:
        limits.check_bytes(a.max_burst_bytes)
        limits.check_airtime(a.max_burst_airtime)
        hw = hwprofile.load(resolve_hw_profile(a.hw_profile))
        limits.check_ack_delay(hw.min_ack_delay_s if a.min_ack_delay_ms is None else a.min_ack_delay_ms / 1000.0)
    except (ValueError, OSError) as e:
        p.error(str(e))
    link = make_link(a.backend, a.workdir)
    if hw is not hwprofile.PROTOCOL:
        link.set_hw_profile(hw)
    if a.backend == "radio":
        link.agg.rates.policy = make_policy(a.profile, a.first_contact, a.expiry)       # task 0051: b2 / cost / auto unless given
    if hasattr(link, "set_rx_filter"):
        link.set_rx_filter(a.rx_filter == "on")
    link.set_burst_limits(a.max_burst_bytes, a.max_burst_airtime)
    if a.min_ack_delay_ms is not None:
        link.set_min_ack_delay(a.min_ack_delay_ms / 1000.0)
    native = None
    if a.native_port is not None:
        if a.backend != "radio":
            p.error("--native-port needs --backend radio")
        from .native import NativeService
        try:
            native = NativeService(link, a.native_host, a.native_port, a.native_token)
        except ValueError as e:
            p.error(str(e))
    ardop = None
    if a.ardop_port is not None:
        if a.backend != "radio":
            p.error("--ardop-port needs --backend radio")
        from .ardop_host import ArdopService
        try:
            ardop = ArdopService(link, port=a.ardop_port, link_lost_s=a.link_lost_s, probe_after=a.probe_after, connect_wait_s=a.connect_wait_s)
        except ValueError as e:
            p.error(str(e))
    srv = TncServer(link, a.host, a.port, a.pty, native=native, ardop=ardop).start()
    if ardop:
        print(f"ARDOP host interface on 127.0.0.1:{ardop.port} (command) / {ardop.port + 1} (data), callsign {link.local_calls[0]}", flush=True)
    if native:
        print(f"native server on {a.native_host}:{native.port}, callsign {link.callsign}", flush=True)
    print(f"KISS server on {a.host}:{srv.port}, backend {a.backend}, burst limits {link.max_burst_bytes} B / {link.max_burst_airtime_s:g} s, max frame {link.max_frame} B" + (f", pty {srv.pty_path}" if srv.pty_path else ""), flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    srv.stop()


if __name__ == "__main__":
    main()

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""pmft command line (task 0041).  python -m apps.filexfer <command> ...

  listen    run a station: listen for offers (asks on the terminal unless --web or --auto-accept), optional web page, optional --send
  send      send one file to a callsign, show progress, ask when the estimate exceeds the limit, exit when done
  measure   self-contained measurement on the simulated channel (virtual, emulator, loopback) or a live sender run (--kiss with --to)
  testfile  write the seeded test file (100k, 1m or a byte count)

Common: --call MYCALL  --kiss HOST:PORT (default 127.0.0.1:8001; Direwolf: KISSPORT 8001)  --dir QUARANTINE_FOLDER (default ./pmft-received)
"""
import argparse
import os
import sys
import time

from . import measure
from .engine import Config, fmt_bytes, fmt_s
from .store import MB, Quarantine
from .station import KissTcp, NativeStation, Station


def _common(p):
    p.add_argument("--call", required=False, help="own callsign with SSID, for example OE3TEC or OE3TEC-1")
    p.add_argument("--interface", choices=["kiss", "native"], default="kiss",
                   help="kiss (default): AX.25 UI frames through the KISS port; native: messages through the modem's native port (task 0050; blocks up to the modem's "
                        "message limit, the modem's per-block delivery result replaces the report rounds)")
    p.add_argument("--kiss", default=None, help="TCP endpoint of the TNC (host:port; default 127.0.0.1:8001, with --interface native the native port 127.0.0.1:8002)")
    p.add_argument("--native-token", default=None, help="access token of the native port (needed when it is not on 127.0.0.1)")
    p.add_argument("--dir", default="pmft-received", help="quarantine folder for received files")
    p.add_argument("--profile", choices=["max-rate", "ax25"], default="max-rate",
                   help="max-rate (default): block = the largest frame the TNC accepts (asked with SETHARDWARE QUERY_LIMITS) minus 27 bytes of headers, "
                        "256 if the TNC cannot tell; ax25: 256-byte blocks, the AX.25 default N1 (the contrast row)")
    p.add_argument("--block", type=int, default=None, help="payload bytes per frame (16..7875), overrides --profile")
    p.add_argument("--limit", type=float, default=60.0, help="warn when the estimated transfer time exceeds this many seconds")
    p.add_argument("--cap", type=float, default=5.0, help="largest file accepted, in MB (default 5)")
    p.add_argument("--auto-accept", default="", help="comma separated callsigns whose offers are accepted without asking")
    p.add_argument("--assume-rate", type=float, default=None, help="first rate estimate in bit/s for a TNC without SETHARDWARE (for example 1200)")
    p.add_argument("--round-max", type=int, default=64, help="most frames in a burst before waiting for a report (lower it for a TNC with a small buffer)")
    p.add_argument("--web", type=int, nargs="?", const=8080, default=None, metavar="PORT", help="start the web page (default port 8080)")
    p.add_argument("--web-host", default="127.0.0.1", help="address of the web page (0.0.0.0 for access from a phone on the network)")


def _block_cfg(a):
    """Config arguments of the block size: --block N fixes it, else the profile (max-rate asks the TNC, ax25 = 256)."""
    if a.block is not None:
        return dict(block=a.block)
    return dict(block=256, max_rate=a.profile == "max-rate")


def _station(a, on_event=None):
    if not a.call:
        sys.exit("--call is required (own callsign)")
    a.kiss = a.kiss or ("127.0.0.1:8002" if a.interface == "native" else "127.0.0.1:8001")
    host, _, port = a.kiss.rpartition(":")
    cfg = Config(**_block_cfg(a), limit_s=a.limit, auto_accept={c for c in a.auto_accept.split(",") if c.strip()}, assumed_bps=a.assume_rate,
                 round_max=a.round_max)
    q = Quarantine(a.dir, cap_file=int(a.cap * MB))
    if a.interface == "native":
        try:
            st = NativeStation(a.call, host or "127.0.0.1", int(port), a.dir, cfg, quarantine=q, on_event=on_event, token=a.native_token)
        except (OSError, RuntimeError) as e:
            sys.exit(f"no native port at {a.kiss}: {e}")
    else:
        st = Station(a.call, KissTcp(host or "127.0.0.1", int(port)), a.dir, cfg, quarantine=q, on_event=on_event)
    st.start()
    return st


def _web(a, st):
    if a.web is None:
        return None
    from .webui import WebUI
    w = WebUI(st, a.web_host, a.web).start()
    shown = "127.0.0.1" if a.web_host in ("0.0.0.0", "::") else a.web_host
    print(f"web page: http://{shown}:{w.port}/" + ("  (reachable from the network)" if a.web_host not in ("127.0.0.1", "localhost") else ""), flush=True)
    return w


def _ask(prompt):
    try:
        return input(prompt).strip().lower().startswith("y")
    except EOFError:
        return False


def _line(j):
    p = int(100 * j["progress"])
    rate = f"{j['goodput_bps'] / 1000:.2f} kbit/s" if j["goodput_bps"] else "-"
    return f"\r{j['state']:9s} {p:3d} %  {fmt_bytes(j['done_bytes'])}/{fmt_bytes(j['stored'])}  {rate}  elapsed {fmt_s(j['elapsed_s'])}  left {fmt_s(j['remaining_s'])}  repeated {j['retx']}   "


def _drive(st, jid, prompt_offers):
    """Print progress of job jid, answer the long-transfer question, handle offers on the terminal. Returns the final state."""
    node = st.node
    asked = False
    try:
        while True:
            snap = st.snapshot()
            if prompt_offers:
                for o in snap["offers"]:
                    print()
                    ok = _ask(f"{o['src']} offers \"{o['orig_name']}\" ({fmt_bytes(o['size'])}), save as \"{o['name']}\"? [y/N] ")
                    node.accept(o["id"]) if ok else node.reject(o["id"])
            j = next((x for x in snap["jobs"] if x["id"] == jid), None) if jid else None
            if j:
                sys.stdout.write(_line(j))
                sys.stdout.flush()
                if j["state"] == "confirm" and not asked:
                    w = j["warn"]
                    print(f"\nWARNING: long transfer, estimated {fmt_s(w['estimate_s'])} in total (limit {fmt_s(j['limit_s'])}), "
                          f"about {fmt_s(w['remaining_s'])} to go.")
                    node.confirm(jid, _ask("Continue? [y/N] "))
                if not (j["state"] in ("offering", "confirm", "sending")):
                    print()
                    print(f"{j['state']}: {j['detail']}")
                    return j["state"]
            elif jid is None and not prompt_offers:
                pass
            time.sleep(0.25)
    except KeyboardInterrupt:
        if jid:
            node.abort(jid)
            print("\naborted")
        return "aborted"


def cmd_send(a):
    st = _station(a)
    _web(a, st)
    try:
        hint = st.node.rate_hint()
        size = os.path.getsize(a.file)
        if hint:
            est = size * 8 / hint
            print(f"{a.file}: {fmt_bytes(size)}, estimated {fmt_s(est)} at {hint / 1000:.2f} kbit/s")
            if est > a.limit and not a.yes and not _ask(f"WARNING: the transfer will take more than {fmt_s(a.limit)}. Send anyway? [y/N] "):
                return 1
        else:
            print(f"{a.file}: {fmt_bytes(size)}; the rate is not known yet, it is measured on the first blocks and you are asked if the estimate exceeds {fmt_s(a.limit)}")
        job = st.node.send_file(a.file, a.to, {"auto": None, "on": True, "off": False}[a.deflate])
        if a.yes:
            st.node.cfg.limit_s = float("inf")
            job.confirm_ceiling = float("inf")
        return 0 if _drive(st, job.id, False) == "done" else 2
    finally:
        st.stop()


def cmd_listen(a):
    st = _station(a, on_event=lambda e: print(f"[{time.strftime('%H:%M:%S')}] {e['kind']} " + " ".join(f"{k}={v}" for k, v in e.items() if k not in ('kind', 't')))
                  if a.verbose else None)
    w = _web(a, st)
    print(f"listening as {st.node.call} on {a.interface} {a.kiss}; quarantine folder {os.path.abspath(a.dir)}; Ctrl+C to stop", flush=True)
    try:
        if a.send:
            job = st.node.send_file(a.send, a.to)
            _drive(st, job.id, a.web is None)
        else:
            _drive(st, None, a.web is None)
    except KeyboardInterrupt:
        pass
    finally:
        st.stop()
        if w:
            w.stop()
    return 0


def cmd_testfile(a):
    n = measure.SIZES.get(a.size.lower()) or int(a.size)
    path = a.out or measure.test_name(n, a.seed)
    with open(path, "wb") as f:
        f.write(measure.test_file(n, a.seed))
    print(path)
    return 0


def cmd_measure(a):
    n = measure.SIZES.get(a.size.lower()) or int(a.size)
    if a.kiss_live:
        return _measure_live(a, n)
    r = measure.simulate(n, a.seed, a.backend, a.mode, a.rate, a.loss, a.dup, a.reorder, a.truncate, block=256 if a.block is None else a.block, deflate=a.deflate,
                         snr_db=a.snr, scale=a.scale, max_rate=(a.block is None and a.profile == "max-rate"), fading_hz=a.fading,
                         burst_bytes=a.burst_bytes, burst_airtime=a.burst_airtime)
    out = a.out or os.path.join("apps", "filexfer", "results", time.strftime("%Y%m%d-%H%M%S") + f"-{a.backend}-{n}")
    measure.write_run(out, r)
    print(measure.summary_text(r))
    print("run log in", out)
    return 0 if r["state"] == "done" else 2


def _measure_live(a, n):
    events = []
    st = _station(a, on_event=events.append)
    try:
        st.node.cfg.limit_s = float("inf")
        t0 = time.time()
        job = st.node.send_bytes(measure.test_file(n, a.seed), measure.test_name(n, a.seed), a.to, a.deflate)
        job.confirm_ceiling = float("inf")
        _drive(st, job.id, False)
        li = st.node.snapshot()["jobs"][0]
        r = measure.result_of(job, time.time() - t0, None, li["mode"] if li["mode"] is not None else 0, li["rate"] if li["rate"] is not None else 0,
                              dict(backend="live KISS " + a.kiss))
        if li["mode"] is None:
            r["phy_bps"] = r["ceiling_bps"] = None
        out = a.out or os.path.join("apps", "filexfer", "results", time.strftime("%Y%m%d-%H%M%S") + f"-live-{n}")
        measure.write_run(out, r, events)
        print(measure.summary_text(r))
        print("run log in", out)
        return 0 if r["state"] == "done" else 2
    finally:
        st.stop()


def main(argv=None):
    p = argparse.ArgumentParser(prog="pmft", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("send")
    _common(s)
    s.add_argument("file")
    s.add_argument("--to", required=True, help="destination callsign")
    s.add_argument("--deflate", choices=["auto", "on", "off"], default="auto")
    s.add_argument("--yes", action="store_true", help="do not ask about transfers longer than the limit")
    s.set_defaults(fn=cmd_send)
    l = sub.add_parser("listen")
    _common(l)
    l.add_argument("--send", help="also send this file (needs --to)")
    l.add_argument("--to")
    l.add_argument("--verbose", action="store_true")
    l.set_defaults(fn=cmd_listen)
    t = sub.add_parser("testfile")
    t.add_argument("size", help="100k, 1m or a number of bytes")
    t.add_argument("--seed", type=int, default=1)
    t.add_argument("--out")
    t.set_defaults(fn=cmd_testfile)
    m = sub.add_parser("measure")
    _common(m)
    m.add_argument("size", nargs="?", default="100k")
    m.add_argument("--seed", type=int, default=1)
    m.add_argument("--backend", choices=["virtual", "radio", "native", "emulator", "loopback"], default="virtual",
                   help="virtual: one frame per burst (task 0041 model); radio: tnc.radiolink (aggregation, radio ACK, measured PER tables, --snr = SNR in 34 kHz, --fading Hz); native: the same through the native interface (task 0050); "
                        "emulator / loopback: through two tnc.server instances")
    m.add_argument("--kiss-live", action="store_true", help="live sender run on --kiss to --to instead of a simulation")
    m.add_argument("--to")
    m.add_argument("--mode", type=int, default=0, help="ladder index 0..10 (0 = QPSK 1/2)")
    m.add_argument("--rate", type=int, default=0, help="symbol-rate index 0/1/2 = 28.3/14.15/7.075 ksym/s")
    m.add_argument("--loss", type=float, default=0.0, help="frame loss probability (virtual backend)")
    m.add_argument("--dup", type=float, default=0.0)
    m.add_argument("--reorder", type=float, default=0.0)
    m.add_argument("--truncate", type=float, default=0.0)
    m.add_argument("--snr", type=float, default=20.0, help="emulator backend: Es/N0 in dB")
    m.add_argument("--scale", type=float, default=10.0, help="emulator backend: clock speed-up")
    m.add_argument("--fading", type=float, default=0.0, help="radio backend: Rayleigh Doppler in Hz (0 = static SNR)")
    m.add_argument("--burst-bytes", type=int, default=None, help="radio backend: max_burst_bytes of the TNC (default tnc.limits)")
    m.add_argument("--burst-airtime", type=float, default=None, help="radio backend: max_burst_airtime_s of the TNC (default tnc.limits)")
    m.add_argument("--deflate", action="store_true")
    m.add_argument("--out")
    m.set_defaults(fn=cmd_measure)
    a = p.parse_args(argv)
    if a.cmd == "listen" and a.send and not a.to:
        p.error("--send needs --to")
    if a.cmd == "measure" and a.kiss_live:
        a.deflate = False
        if not (a.to and a.call):
            p.error("--kiss-live needs --to and --call")
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())

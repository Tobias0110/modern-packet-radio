# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Recording TCP proxy (task 0052 item 6): listens on LISTEN_PORT (command) and LISTEN_PORT + 1 (data), forwards to TARGET_PORT (+ 1) on the same host and writes
every chunk with a time stamp as hex and ASCII to a trace file.

    python3 tools/tcp_trace.py --listen 8516 --target 8515 --out trace.txt [--host 127.0.0.1] [--max-bytes 64]

Line format: `<seconds since start> <role> <direction> <length> <hex> | <ascii>`; role `cmd` or `data`, direction `>` host program to target, `<` target to
host program. Long chunks are cut to --max-bytes in the file (the length column keeps the true size). Meant for localhost.
Data port: after each chunk the stream is cut into frames of the plain dialect (2-byte count + data from the host program; 2-byte count + 3-letter tag + data
from the TNC, the count includes the tag) and every complete frame gets a line `<time> frame <direction> <data bytes> <tag>` (what
tools/trim_ardop_trace.py uses; frames of the `D:` / `d:` dialect are not parsed). Meant for localhost.
"""
import argparse
import asyncio
import time


def ascii_of(b):
    return "".join("<CR>" if c == 13 else chr(c) if 32 <= c < 127 else "." for c in b)


def frames(buf, arrow):
    """Complete plain-dialect frames at the start of buf -> ([(data length, tag)], rest)."""
    out = []
    while len(buf) >= 2:
        n = int.from_bytes(buf[:2], "big")
        if len(buf) < 2 + n:
            break
        body = buf[2:2 + n]
        out.append((n - 3, body[:3].decode("ascii", "replace")) if arrow == "<" else (n, ""))
        buf = buf[2 + n:]
    return out, buf


async def pipe(r, w, log, role, arrow):
    pending = b""
    try:
        while True:
            d = await r.read(65536)
            if not d:
                break
            log(role, arrow, d)
            if role == "data":
                found, pending = frames(pending + d, arrow)
                for n, tag in found:
                    log("frame", arrow, n, tag)
            w.write(d)
            await w.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        try:
            w.close()
        except Exception:
            pass


async def run(a):
    t0 = time.monotonic()
    out = open(a.out, "w", buffering=1)

    def log(role, arrow, d, tag=None):
        if role == "frame":
            out.write(f"{time.monotonic() - t0:9.3f} frame {arrow} {d:6d} {tag}\n")
            return
        shown = d[:a.max_bytes]
        out.write(f"{time.monotonic() - t0:9.3f} {role:4s} {arrow} {len(d):6d} {shown.hex(' ')}{' ...' if len(d) > len(shown) else ''} | {ascii_of(shown)}\n")

    def handler(role, off):
        async def h(r, w):
            try:
                tr, tw = await asyncio.open_connection(a.host, a.target + off)
            except OSError as e:
                out.write(f"{time.monotonic() - t0:9.3f} {role:4s} ! cannot connect to target: {e}\n")
                w.close()
                return
            out.write(f"{time.monotonic() - t0:9.3f} {role:4s} ! connected\n")
            await asyncio.gather(pipe(r, tw, log, role, ">"), pipe(tr, w, log, role, "<"))
            out.write(f"{time.monotonic() - t0:9.3f} {role:4s} ! closed\n")
        return h

    s1 = await asyncio.start_server(handler("cmd", 0), a.host, a.listen)
    s2 = await asyncio.start_server(handler("data", 1), a.host, a.listen + 1)
    print(f"proxy {a.host}:{a.listen}/{a.listen + 1} -> {a.host}:{a.target}/{a.target + 1}, trace {a.out}", flush=True)
    async with s1, s2:
        await asyncio.gather(s1.serve_forever(), s2.serve_forever())


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--listen", type=int, required=True)
    p.add_argument("--target", type=int, required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--max-bytes", type=int, default=64)
    a = p.parse_args(argv)
    try:
        asyncio.run(run(a))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

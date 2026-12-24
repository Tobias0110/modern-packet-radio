# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""End-to-end goodput of the ARDOP-profile ARQ stream against native messages (task 0049 item 5; standing goodput rule).

    python3 -m analysis.ardop_goodput_0049 [--out DIR] [--jobs N] [--seeds N]

Path measured: host write -> tnc.session.Session (cut into DATA items of up to max_frame - 4 bytes, handed to the link, in-order delivery at the peer) ->
aggregator -> radio_pair; the TCP framing of tnc.ardop_host adds nothing on the air and is left out (it is tested in tests/test_ardop*.py). Virtual clock, no
real time: a single-threaded driver jumps from event to event (next exchange start, next delivery, connect timer), so the link never idles because of the
driver. Goodput = payload bytes x 8 / (time of the write until the radio ACK of the last DATA item ended, `Session.last_ack_t`); the time until the last byte
reached the peer's host is reported too. The comparison baseline is run in the same driver: the same number of bytes sent as native messages of 7902 B
(`send_native`, default flags, all queued at once) and measured to the last result, so the difference is the cost of the session layer alone (4 bytes per item
and the sequencing), not of the driver. Fixed 64-QAM 5/6 and 16-QAM 3/4 at 28.3 ksym/s (as tasks 0048 / 0050), channels: lossless, design threshold + 1 dB, the SNR
with 10 % codeword PER (measured PER tables, retries and partial bursts included). Conventions: "as emulated" (burst + turn-around + ACK, `tnc.airtime`) and "table
convention" (the data burst's header time, 36.75 ms, added per exchange: the burst + 90 ms of docs/tnc-design.md section 3, task 0051 item 3; no table is changed).
Also: the connect handshake (ARQCALL until CONNECTED on both sides) in a fixed mode and in automatic mode (first contact: header-only probe, base mode).
"""
import argparse
import json
import math
import time
from pathlib import Path

from modem import olla
from modem.parallel import add_jobs_argument, pmap
from tnc import airtime, limits, radiolink
from tnc.session import DATA_RETRIES, Session

from analysis.native_goodput_0048 import DOC_TABLE, snr_for_per

MODES = (("64-QAM 5/6", 10), ("16-QAM 3/4", 6))
SIZES = (256, 1024, 7898, 65536, 1048576)
CHUNK_NATIVE = 7902
SEEDS = {256: 600, 1024: 600, 7898: 300, 65536: 60, 1048576: 12}      # runs at 10 % codeword PER: small writes are one or two exchanges, their mean needs many draws


class VClock:
    t = 0.0

    def __call__(self):
        return self.t


class Rig:
    """Two stations with a Session each on one virtual clock, driven event by event."""

    def __init__(self, mode, snr, seed, auto=False, calls=("OE3AAA", "OE3BBB")):
        self.vc = VClock()
        self.a, self.b = radiolink.radio_pair(snr_db=snr or 40.0, fd_hz=0, seed=seed, lossless=snr is None, clock=self.vc, calls=calls,
                                              mode=None if auto else mode, rate=None if auto else 0)
        self.ev = {"a": [], "b": []}
        self.rx = {"a": 0, "b": 0}
        self.t_rx = {"a": 0.0, "b": 0.0}
        self.sa, self.sb = (Session(l, self._emit(k), self._deliver(k)) for l, k in ((self.a, "a"), (self.b, "b")))

    def _emit(self, k):
        return lambda line: self.ev[k].append((self.vc.t, line))

    def _deliver(self, k):
        def f(tag, data):
            if tag == "ARQ":
                self.rx[k] += len(data)
                self.t_rx[k] = self.vc.t
        return f

    def next_time(self):
        c = []
        for l in (self.a, self.b):
            q = l.agg.oldest_t()
            if q is not None:
                c.append(max(l.medium.busy_until, q + l.medium.prep_s))
            if l.inbox:
                c.append(l.inbox[0][0])
        for s in (self.sa, self.sb):
            if s.conn is not None and s.conn.deadline is not None:
                c.append(s.conn.deadline)
        return min(c) if c else self.vc.t + 0.5

    def step(self):
        self.vc.t = max(self.vc.t + 1e-6, self.next_time())
        for l, s in ((self.a, self.sa), (self.b, self.sb)):
            for d, m in l.poll():
                s.on_rx(d, m)
            s.tick()

    def until(self, cond, limit=2_000_000):
        for _ in range(limit):
            if cond():
                return True
            self.step()
        raise RuntimeError("did not finish")

    def connect(self):
        t_call = self.vc.t
        self.sa.arqcall("OE3BBB", 3)
        self.until(lambda: any("CONNECTED" in e for _, e in self.ev["a"]) and any("CONNECTED" in e for _, e in self.ev["b"]))
        tc = {k: next(t for t, e in self.ev[k] if e.startswith("CONNECTED")) for k in "ab"}
        self.until(lambda: self.a.idle() and self.b.idle() and self.sa.buffer_bytes() == 0)
        return {"caller_ms": 1000 * (tc["a"] - t_call), "called_ms": 1000 * (tc["b"] - t_call), "exchanges": self.a.stats["exchanges"] + self.b.stats["exchanges"]}


def cell(args):
    """One run -> dict. kind: 'session' (stream write(s) of `size` bytes) or 'native' (the same bytes as 7902 B messages); writes: 'one' or 'many' (size/256 writes of 256 B)."""
    kind, mode, size, snr, seed, writes, auto = args
    rig = Rig(mode, snr, seed, auto)
    data = bytes((i * 7 + 3) % 251 for i in range(size))
    hs = None
    if kind == "session":
        hs = rig.connect()
    else:
        rig.step()
    ex0 = rig.a.stats["exchanges"]
    air0 = rig.a.stats["air_s"]
    t0 = rig.vc.t
    if kind == "session":
        if writes == "one":
            rig.sa.write(data)
        else:
            for i in range(0, size, 256):
                rig.sa.write(data[i:i + 256])
        rig.until(lambda: rig.sa.conn is None or (rig.sa.buffer_bytes() == 0 and rig.rx["b"] == size))
        t_ack, t_rx, lost = rig.sa.last_ack_t, rig.t_rx["b"], rig.sa.stats["lost"] + (rig.rx["b"] != size)
    else:
        res = []
        chunk = CHUNK_NATIVE if writes == "one" else 256
        n = math.ceil(size / chunk)
        for i in range(n):
            rig.a.send_native("OE3BBB", data[i * chunk:(i + 1) * chunk], done=res.append, max_retries=DATA_RETRIES)
        rig.until(lambda: len(res) == n)
        t_ack = max(r.t_end for r in res)
        t_rx, lost = t_ack, sum(r.status != "delivered" for r in res)
    span = t_ack - t0
    n_ex = rig.a.stats["exchanges"] - ex0
    return {"kind": kind, "mode": mode, "size": size, "snr": snr, "seed": seed, "writes": writes, "auto": auto, "span_s": span, "rx_span_s": t_rx - t0,
            "kbps": size * 8 / span / 1e3, "kbps_table": size * 8 / (span + n_ex * airtime.HEADER_S) / 1e3, "exchanges": n_ex, "retries": rig.a.stats["retries"],
            "air_s": rig.a.stats["air_s"] - air0, "failed": lost, "handshake": hs}


def handshake_cell(args):
    mode, auto, snr, seed = args
    rig = Rig(mode, snr, seed, auto)
    h = rig.connect()
    return {"mode": mode, "auto": auto, "snr": snr, "seed": seed, **h}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=Path(__file__).parent / "results" / "ardop_0049")
    p.add_argument("--seeds-scale", type=float, default=1.0, help="multiplier of the number of runs per cell at 10 %% codeword PER (SEEDS: 600 / 600 / 300 / 60 / 12 for the sizes; 5 at design + 1 dB, 1 lossless)")
    add_jobs_argument(p)
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    chans = {name: {"lossless": None, "design+1dB": olla.DESIGN_DB[name] + 1.0, "10%cwPER": snr_for_per(mode, 0.10)} for name, mode in MODES}
    jobs = []
    for name, mode in MODES:
        for size in SIZES:
            for ch, snr in chans[name].items():
                for seed in range(1, 1 + (1 if snr is None else max(2, round(SEEDS[size] * a.seeds_scale)) if ch == "10%cwPER" else 5)):
                    jobs += [("session", mode, size, snr, seed, "one", False), ("native", mode, size, snr, seed, "one", False)]
        jobs += [("session", mode, 25600, None, 1, "many", False), ("native", mode, 25600, None, 1, "many", False)]
    jobs += [(k, 10, 65536, 28.0, 1, "one", True) for k in ("session", "native")] + [(k, 10, 1048576, 28.0, 1, "one", True) for k in ("session", "native")]
    t0 = time.time()
    out = pmap(cell, jobs, a.jobs)
    hs = pmap(handshake_cell, [(10, False, None, 1), (6, False, None, 1)] + [(None, True, 28.0, s) for s in range(1, 3)] + [(None, True, 15.0, s) for s in range(1, 3)], a.jobs)

    def pick(kind, mode, size, snr, writes="one", auto=False):
        return [x for x in out if (x["kind"], x["mode"], x["size"], x["snr"], x["writes"], x["auto"]) == (kind, mode, size, snr, writes, auto)]

    def avg(xs, key):
        return sum(x[key] for x in xs) / len(xs)

    rows = []
    for name, mode in MODES:
        for size in SIZES:
            for ch, snr in chans[name].items():
                s, n = pick("session", mode, size, snr), pick("native", mode, size, snr)
                row = {"mode": name, "channel": ch, "snr_db": snr, "write": size, "runs": len(s)}
                for k, xs in (("session", s), ("native", n)):
                    row[k] = {"kbps": avg(xs, "kbps"), "kbps_table": avg(xs, "kbps_table"), "span_s": avg(xs, "span_s"), "exchanges": avg(xs, "exchanges"),
                              "retries": sum(x["retries"] for x in xs), "failed": sum(x["failed"] for x in xs)}
                row["loss_pct"] = 100 * (1 - row["session"]["kbps"] / row["native"]["kbps"])
                row["doc_table_kbps"] = DOC_TABLE[name].get(7936 if size == 7898 else size)
                rows.append(row)
    many = [{"mode": name, "writes": "100 x 256 B", "session_kbps": pick("session", mode, 25600, None, "many")[0]["kbps"], "native_kbps": pick("native", mode, 25600, None, "many")[0]["kbps"],
             "session_exchanges": pick("session", mode, 25600, None, "many")[0]["exchanges"], "native_exchanges": pick("native", mode, 25600, None, "many")[0]["exchanges"]}
            for name, mode in MODES]
    auto = [{"write": size, "session_kbps": pick("session", 10, size, 28.0, "one", True)[0]["kbps"], "native_kbps": pick("native", 10, size, 28.0, "one", True)[0]["kbps"]}
            for size in (65536, 1048576)]
    res = {"what": "task 0049 item 5: ARQ stream of the ARDOP profile against native messages, fixed modes, virtual clock", "channels": chans, "rows": rows, "small_writes": many,
           "automatic_mode_28dB": auto, "handshake": hs, "seconds": time.time() - t0,
           "constants": {"header_s": airtime.HEADER_S, "data_item_header_bytes": 4, "max_frame_fixed_mode": limits.ABSOLUTE_MAX_FRAME}}
    (a.out / "results.json").write_text(json.dumps(res, indent=1))
    lines = ["| mode | channel | write | native as emulated | session as emulated | loss | native table conv. | session table conv. | doc table | retries (session) | failed |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['mode']} | {r['channel']} | {r['write']} B | {r['native']['kbps']:.1f} | {r['session']['kbps']:.1f} | {r['loss_pct']:+.2f} % | {r['native']['kbps_table']:.1f} | "
                     f"{r['session']['kbps_table']:.1f} | {r['doc_table_kbps'] if r['doc_table_kbps'] else ''} | {r['session']['retries']} | {r['session']['failed']} |")
    (a.out / "table.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    for x in many:
        print(x)
    for x in auto:
        print(x)
    for h in hs:
        print({k: (round(v, 1) if isinstance(v, float) else v) for k, v in h.items()})
    print(f"{time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()

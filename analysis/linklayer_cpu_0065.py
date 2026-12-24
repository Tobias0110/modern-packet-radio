# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0065 item 2: CPU time of the Python link layer (everything above the modem DSP) per exchange, measured on the PC.

Direct calls, single thread (time.thread_time_ns), no modem DSP, no channel emulation. Sender side: KISS decode (tnc.kiss.Decoder, 4096-byte
TCP chunks), server data path (ax25.next_hop), Aggregator.add / build (ax25.parse classify, pack.pack), ACK handling (radio_ack.TxExchange,
BurstResult, RateBook.update with the Olla, delivered flags). Receiver side: RxAssembly.on_attempt, pack.unpack, rx-side meta/inbox, KISS encode.
The radio ACK itself (bitmap) is built/parsed by the modem, here only the bitmap integer. Cross-check: run_exchange with a stub environment.
Use:  taskset -c 2 python3 analysis/linklayer_cpu_0065.py [--reps 300]
"""
import argparse, heapq, itertools, json, os, statistics, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tnc import ax25, kiss, pack
from tnc.aggregator import Aggregator, RateBook, hop_hash
from tnc.radio_ack import ACKED, BurstResult, RxAssembly, TxExchange, run_exchange

ME, PEER = "OE3TEC-1", "OE3BBB-1"
now = time.thread_time_ns


class Stub:
    snr = 17.0
    def hdr_ok(self, opt, t, d): return True
    def cw_ok(self, opt, n, t, d): return [True] * n
    def ack_ok(self, t, h): return h
    def report(self, t): return self.snr
    def report_hdr(self, t): return self.snr


def make_wire(n, size):
    frames = [ax25.i_frame(PEER, ME, i % 8, 0, bytes([i + 1]) * (size - 16)) for i in range(n)]
    assert all(len(f) == size for f in frames)
    return frames, b"".join(kiss.encode(f) for f in frames)


def sender(wire, auto_rates):
    t = {}
    c0 = now()
    dec = kiss.Decoder()
    agg = Aggregator(rates=RateBook(force=(10, 0)))
    frames = []
    for i in range(0, len(wire), 4096):
        frames += dec.feed(wire[i:i + 4096])
    c1 = now()
    for f in frames:
        hop = ax25.next_hop(f.data)
        agg.add(f.data, hop, 0.0)
    c2 = now()
    burst = agg.build(0.0, until=0.0)
    c3 = now()
    ex = TxExchange(len(burst.codewords), burst.ack_requested)
    ex.next_codewords()
    ex.on_ack((1 << len(burst.codewords)) - 1)
    flags = burst.delivered_flags(tuple(range(len(burst.codewords))))
    res = BurstResult(burst.seq, burst.key, len(burst.frames), len(burst.codewords), ex.status, ex.transmissions, 17.0, 0.0, 1.0, len(burst.frames), 0,
                      tuple(range(len(burst.codewords))), 1.0)
    auto_rates.update(burst.key, True, [True] * len(burst.codewords), 17.0)
    c4 = now()
    assert ex.status == ACKED and len(frames) >= len(burst.frames)
    return dict(kiss_decode=c1 - c0, ax25_add=c2 - c1, build_pack=c3 - c2, ack_side=c4 - c3, total=c4 - c0), burst


def receiver(burst, inbox, counter):
    c0 = now()
    rx = RxAssembly(burst.sizes)
    bm = rx.on_attempt(list(range(len(burst.codewords))), [True] * len(burst.codewords), burst.codewords)
    rx.ack_wanted(len(burst.codewords), burst.codewords[0])
    c1 = now()
    items = rx.frames()
    c2 = now()
    meta = {"sinr_db": 20.0, "mode": 10, "rate": 0, "seq": burst.seq, "dest_hash": hop_hash(burst.key), "source": ME, "t": 1.0}
    for kind, f in items:
        heapq.heappush(inbox, (1.0, next(counter), f, dict(meta, kind=kind)))
    out = []
    while inbox:
        _, _, f, m = heapq.heappop(inbox)
        out.append(kiss.encode(f, 0, kiss.CMD_DATA))
    c3 = now()
    assert len(items) == len(burst.frames) and bm == (1 << len(burst.codewords)) - 1
    return dict(assemble_ack=c1 - c0, unpack=c2 - c1, deliver_kiss_encode=c3 - c2, total=c3 - c0)


def stats(rows):
    keys = rows[0].keys()
    out = {}
    for k in keys:
        v = sorted(r[k] / 1e6 for r in rows)
        out[k] = dict(median_ms=round(statistics.median(v), 4), p90_ms=round(v[int(0.9 * (len(v) - 1))], 4), min_ms=round(v[0], 4))
    return out


def case(name, n, size, reps):
    frames, wire = make_wire(n, size)
    auto = RateBook()
    S, R = [], []
    inbox, counter = [], itertools.count()
    for i in range(reps + 20):
        s, burst = sender(wire, auto)
        r = receiver(burst, inbox, counter)
        if i >= 20:
            S.append(s), R.append(r)
    comb = [dict(total=a["total"] + b["total"]) for a, b in zip(S, R)]
    # cross-check: whole run_exchange (TxExchange + RxAssembly + rates, stub channel) on prebuilt bursts
    agg = Aggregator(rates=RateBook(force=(10, 0)))
    X = []
    for i in range(reps + 20):
        for f in frames[:len(burst.frames)]:
            agg.add(f, PEER, 0.0)
        b = agg.build(0.0, until=0.0)
        c0 = now(); run_exchange(b, 0.0, Stub()); c1 = now()
        if i >= 20:
            X.append(dict(total=c1 - c0))
    return dict(name=name, frames_in_burst=len(burst.frames), codewords=len(burst.codewords), user_bytes=burst.n_user, kiss_wire_bytes=len(wire),
                sender=stats(S), receiver=stats(R), exchange_total=stats(comb), run_exchange_crosscheck=stats(X))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=300)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "results", "linklayer_cpu_0065", "results.json"))
    a = ap.parse_args()
    res = dict(cpu=[l.split(":")[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")][0], affinity=sorted(os.sched_getaffinity(0)),
               cases=[case("burst_7936B_256Bframes", 30, 256, a.reps), case("single_256B_frame", 1, 256, a.reps)])
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    json.dump(res, open(a.out, "w"), indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()

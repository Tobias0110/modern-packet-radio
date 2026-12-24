# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""End-to-end goodput of native messages through the whole path (task 0048 item 7): client -> native server -> aggregator -> radio_pair.

    python3 -m analysis.native_goodput_0048 [--out DIR] [--jobs N] [--messages N] [--seeds N]

Goodput = delivered user bytes x 8 / (time of the first SEND (queued) to the last TX_RESULT), both on the emulator's virtual clock (nothing
runs in real time: a driver advances the clock to the start of the next exchange and waits until the server has refilled the queue, so the link
never idles and the TCP back-pressure of 4 x max_burst_bytes is in the loop). Every message is sent with no_aggregate (one burst and one
exchange per message: the convention of the tables), 64-QAM 5/6 and 16-QAM 3/4 at 28.3 ksym/s set through the client's SET, three channels:
lossless, static AWGN at the design threshold + 1 dB (where the rate controller would pick the mode) and at the SNR with 10 % codeword PER
(measured PER tables, `tnc.per_tables`, retries and re-queues included). Also: small messages with the default flags (aggregated by the TNC).
Task 0088 note: since the one exchange definition (exact burst + TA + ACK) `table_formula`, `airtime_model` and `emu_model` agree except for the pack overhead;
the column `kbps_table_convention` (header time added per exchange) reproduces the OLD burst + 90 ms figures ("header counted twice") and is kept as the history;
`table_doc` holds the old document table (burst + 90 ms), see analysis/results/accounting_fix_0088/report_A.md.
Reference values: the table of competition-vara-fm.md = user bytes x 8 / (`tnc.links.burst_airtime_s` + 90 ms) with the user bytes = the
burst's bytes; a message of S bytes needs S + 2 + 2 per codeword bytes in the burst (`tnc.pack`) and is compared at S. The emulator's exchange
is burst + TA + ACK = burst + 53.5 ms (`tnc.radio_ack`), the table's burst + 90 ms: the difference is exactly the data burst's header time
(`airtime.HEADER_S`, 36.7 ms; `airtime.TA_S` is what is left of the 90 ms after the header and the ACK), so the measured emulator goodput is
also given in the table's convention (header time added per exchange). The steps from the doc value to the measurement are separate columns:
pack overhead, the air-time model of `tnc.airtime` against `tnc.links.burst_airtime_s` (4.1 ms per burst), the rest (10 ms preparation once).
"""
import argparse
import json
import time
from pathlib import Path

from modem import olla
from modem.parallel import add_jobs_argument, pmap
from tnc import airtime, hwprofile, limits, links, pack, per_tables, radiolink
from tnc.native import NativeServer
from tnc.native_client import NativeClient

SIZES = (256, 512, 1024, 2048, 4096, 7902)
MODES = (("64-QAM 5/6", 10), ("16-QAM 3/4", 6))
DOC_TABLE = {"64-QAM 5/6": {256: 14.4, 512: 26.0, 1024: 43.4, 2048: 65.2, 4096: 87.2, 7936: 104.1},
             "16-QAM 3/4": {256: 13.4, 512: 22.9, 1024: 35.5, 2048: 49.0, 4096: 60.4, 7936: 68.1}}      # docs/competition-vara-fm.md


class VClock:
    t = 0.0

    def __call__(self):
        return self.t


def wait_for(cond, t=10.0):
    end = time.time() + t
    while time.time() < end and not cond():
        time.sleep(0.0005)
    return cond()


def next_start(link):
    q = link.agg.oldest_t()
    return None if q is None else max(link.medium.busy_until, q + link.medium.prep_s)


def cell(args):
    """One run: n messages of `size` bytes in `mode` at snr (None = lossless) -> dict."""
    mode, size, snr, n, seed, aggregate, *extra = args             # extra[0]: destination callsign (default OE3BBB; task 0051 uses OE3BBB-1: kind-3 items, 2 bytes more)
    dest = extra[0] if extra else "OE3BBB"
    vc = VClock()
    a, b = radiolink.radio_pair(snr_db=snr or 40.0, fd_hz=0, seed=seed, lossless=snr is None, clock=vc)
    srv = NativeServer(a, port=0, poll_s=0.001).start()
    try:
        with NativeClient.connect("127.0.0.1", srv.port, "goodput", timeout=10) as c:
            assert c.set_mode(mode, 0) and c.get_mode() == (mode, 0)
            ids = [c.send_nowait(dest, bytes([i % 251]) * size, no_aggregate=not aggregate) for i in range(n)]
            limit = 4 * a.max_burst_bytes
            if aggregate:                                       # everything queued at t = 0, one jump
                assert wait_for(lambda: a.queued_bytes() == n * (size + (2 if dest != "OE3BBB" else 0)))
                vc.t = 1e6
            else:                                               # step the virtual clock one exchange at a time, the server refills in between
                while srv.stats["results"] < n:
                    full = lambda: len(srv.svc._pending) + srv.stats["results"] == n or a.queued_bytes() > limit        # noqa: E731  (all in, or blocked)
                    assert wait_for(lambda: full() and next_start(a) is not None or srv.stats["results"] >= n)
                    if srv.stats["results"] >= n:
                        break
                    busy = a.medium.busy_until
                    vc.t = max(vc.t, next_start(a))
                    assert wait_for(lambda: a.medium.busy_until != busy)                          # the exchange of the oldest message ran
            res = [c.wait_result(i, 30) for i in ids]
    finally:
        srv.stop()
    ok = [r for r in res if r.name == "delivered"]
    span = max(r.t for r in res) - 0.0
    return {"mode": mode, "size": size, "snr": snr, "seed": seed, "aggregate": aggregate, "n": n, "delivered": len(ok), "failed": len(res) - len(ok),
            "retries": sum(r.retries for r in res), "span_s": span, "kbps": len(ok) * size * 8 / span / 1e3, "exchanges": a.stats["exchanges"]}


def snr_for_per(mode, target):
    """SNR in 34 kHz with the given codeword PER at 28.3 ksym/s (bisection on the measured table)."""
    o = {(x.mode, x.rate): x for x in olla.design_options()}[(mode, 0)]
    lo, hi = 5.0, 40.0
    for _ in range(40):
        mid = (lo + hi) / 2
        if per_tables.payload_per(mode, 0, per_tables.esn0_payload(mid, o.symbol_rate)) > target:
            lo = mid
        else:
            hi = mid
    return round(hi, 2)


HW = hwprofile.PROTOCOL            # --hw-profile (task 0053): exchange overhead / TA / ACK slot of the reference columns


def refs(name, mode, size):
    """Reference values for a message of `size` bytes (kbit/s): the doc table, the same formula with the burst the message really needs
    (pack overhead only), the same with the emulator's air-time model (`tnc.airtime.burst_s`, 2.3 ms ramp and pilot-inclusive header), the
    emulator's own exchange time (burst + TA + ACK)."""
    nu = pack.n_user_for([size])
    ab = airtime.burst_s(nu, mode, 0)

    def f(t):
        return size * 8 / t / 1e3

    return {"table_doc": DOC_TABLE[name][7936 if size == 7902 else size],
            "table_formula": f(links.burst_airtime_s(size, name, 0) + HW.exchange_overhead_s),
            "pack_overhead_only": f(links.burst_airtime_s(nu, name, 0) + HW.exchange_overhead_s),
            "airtime_model": f(ab + HW.exchange_overhead_s),
            "emu_model": f(ab + HW.ta_s + HW.ack_s),
            "n_user": nu}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=Path(__file__).parent / "results" / "native_goodput_0048")
    p.add_argument("--messages", type=int, default=40, help="messages per run (default %(default)s)")
    p.add_argument("--seeds", type=int, default=4, help="runs per noisy cell (default %(default)s)")
    add_jobs_argument(p)
    p.add_argument("--hw-profile", default="protocol", metavar="NAME|FILE", help="tnc.hwprofile preset or JSON file (default protocol = published numbers)")
    a = p.parse_args(argv)
    global HW
    HW = hwprofile.load(a.hw_profile)
    a.out.mkdir(parents=True, exist_ok=True)
    chans = {}
    for name, mode in MODES:
        chans[name] = {"lossless": None, "design+1dB": olla.DESIGN_DB[name] + 1.0, "10%cwPER": snr_for_per(mode, 0.10)}
    jobs = [(mode, s, snr, a.messages, seed, False) for name, mode in MODES for s in SIZES for ch, snr in chans[name].items()
            for seed in ([1] if snr is None else range(1, a.seeds + 1))]
    jobs += [(10, s, None, 28000 // s, 1, True) for s in (256, 512, 1024)]                                         # aggregated by the TNC
    t0 = time.time()
    out = pmap(cell, jobs, a.jobs)
    rows = []
    for name, mode in MODES:
        for s in SIZES:
            r = {"mode": name, "size": s, **refs(name, mode, s)}
            r["pack_overhead_pct"] = 100 * (r["n_user"] - s) / r["n_user"]
            for ch, snr in chans[name].items():
                runs = [x for x in out if x["mode"] == mode and x["size"] == s and x["snr"] == snr and not x["aggregate"]]
                r[ch] = {"snr_db": snr, "kbps": sum(x["kbps"] for x in runs) / len(runs), "runs": len(runs), "failed": sum(x["failed"] for x in runs),
                         "retries": sum(x["retries"] for x in runs), "messages": sum(x["n"] for x in runs)}
            lk = r["lossless"]["kbps"]
            r["lossless"]["kbps_table_convention"] = s * 8 / (s * 8 / lk / 1e3 + airtime.HEADER_S) / 1e3       # + the data burst's header time per exchange = the old burst + 90 ms (header counted twice)
            rows.append(r)
    agg = [x for x in out if x["aggregate"]]
    res = {"channels": chans, "messages_per_run": a.messages, "rows": rows, "aggregated_default_flags": agg, "seconds": time.time() - t0,
           "hw_profile": HW.name, "constants": {"ta_s": HW.ta_s, "ack_s": HW.ack_s, "header_s": airtime.HEADER_S, "exchange_overhead_s": HW.exchange_overhead_s}}
    (a.out / "results.json").write_text(json.dumps(res, indent=1))
    print("kbit/s: doc table | pack overhead only | + air-time model | measured lossless, table convention | delta vs doc | residual vs air-time model | "
          "measured as emulated (lossless) | design+1 dB | 10 % PER")
    for r in rows:
        m = r["lossless"]["kbps_table_convention"]
        print(f"{r['mode']} {r['size']} B | {r['table_doc']} | {r['pack_overhead_only']:.1f} | {r['airtime_model']:.1f} | {m:.1f} | {100 * (m / r['table_doc'] - 1):+.1f}% | "
              f"{100 * (m / r['airtime_model'] - 1):+.2f}% | {r['lossless']['kbps']:.1f} | {r['design+1dB']['kbps']:.1f} | {r['10%cwPER']['kbps']:.1f}")
    for x in agg:
        print("aggregated", x["size"], f"{x['kbps']:.1f} kbit/s", x["exchanges"], "exchanges")
    print(f"{time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Measurement mode of pmft (task 0041): seeded test files, self-contained runs on the simulated channel, run log, summary, plot.

  test_file(size, seed)                 deterministic incompressible bytes (generated on the fly, never committed)
  simulate(...)                         two stations in one process: backend "virtual" (virtual clock, fast), "emulator" (through two
                                        tnc.server.TncServer instances and the frame-level emulator, scaled real time) or "loopback"
                                        (TncServer loopback pair, no channel limits: protocol check only)
  write_run(outdir, result)             run.csv (one row per round), events.jsonl, summary.txt, plot.png (matplotlib only if installed)
  summary_text(result)                  the text of summary.txt

Goodput fractions: PHY = raw payload bit rate of the mode (symbol rate x bits/symbol x code rate x 16/17 pilots); ceiling = one
256 byte block per single-frame burst including the exchange time (exact burst + TA + ACK, task 0088; the former 90 ms counted the header twice) (what a sender without aggregation and without radio ACK
can reach at best). The rest is the protocol: report exchanges, repeated blocks, timeouts.
"""
import csv
import json
import os
import random
import shutil
import tempfile
import time
from types import SimpleNamespace

from . import linkrate
from .engine import Config, Node
from .simchannel import ShapedLink, SharedMedium, run_virtual, virtual_pair, virtual_radio_pair
from .store import Quarantine

SIZES = {"100k": 100_000, "1m": 1_000_000}


def test_file(size, seed=1):
    """Deterministic pseudo-random (incompressible) test file content."""
    return random.Random(f"pmft-test-{seed}").randbytes(int(size))


def test_name(size, seed=1):
    return f"pmft-test-{size}B-seed{seed}.bin"


def link_numbers(mode, rate, block):
    frame = 16 + 11 + block
    phy = linkrate.phy_rate_bps(mode, rate)
    air = linkrate.frame_airtime_s(frame, mode, rate)
    return dict(phy_bps=phy, ceiling_bps=block * 8 / air if air else None, frame_s=air, frame_bytes=frame)


def result_of(job, wall_s, medium, mode, rate, extra=None):
    now_t = job.t_end if job.t_end is not None else 0.0
    secs = job.elapsed(now_t)
    ln = link_numbers(mode, rate, job.block)
    gp = job.raw_size * 8 / secs if secs > 0 and job.state == "done" else None
    r = dict(state=job.state, detail=job.detail, size=job.raw_size, stored=job.stored_bytes_len, deflate=job.offer.deflate, block=job.block,
             seconds=secs, wall_s=wall_s, goodput_bps=gp, frames=job.frames_sent, retx=job.retx, rounds=job.rounds,
             timeouts_total=job.timeouts_total, mode=mode, rate=rate, **ln,
             channel=dict(medium.stats) if medium else {}, samples=job.samples)
    if gp and ln["phy_bps"] and medium:
        r["frac_phy"] = gp / ln["phy_bps"]
    if gp and ln["ceiling_bps"] and medium:
        r["frac_ceiling"] = gp / ln["ceiling_bps"]
    if medium and secs > 0:
        r["channel_busy"] = min(1.0, medium.stats["air_s"] / secs)
    r.update(extra or {})
    return r


def simulate(size=100_000, seed=1, backend="virtual", mode=0, rate=0, loss=0.0, dup=0.0, reorder=0.0, truncate=0.0, jitter_s=0.0, block=256,
             deflate=False, snr_db=20.0, fd_hz=5.0, scale=10.0, limit_s=1e9, workdir=None, data=None, max_s=7200.0, config=None, assumed_bps=None,
             max_rate=False, fading_hz=0.0, burst_bytes=None, burst_airtime=None, aggregate=True):
    """Run one transfer of a seeded test file from station A to station B. Returns the result dict (see result_of).
    backend "radio": tnc.radiolink (aggregation, radio ACK, measured PER; `snr_db` = SNR in 34 kHz, `fading_hz`, burst limits) on a virtual
    clock; `max_rate`: block = the largest frame the TNC accepts minus headers (else `block`)."""
    data = data if data is not None else test_file(size, seed)
    work = workdir or tempfile.mkdtemp(prefix="pmft_sim_")
    try:
        cfg = lambda: config or Config(block=block, limit_s=limit_s, auto_accept={"OE3AAA"}, assumed_bps=assumed_bps, max_rate=max_rate)   # noqa: E731
        t_wall = time.time()
        if backend == "virtual":
            clk, med, a, b = virtual_pair(work, cfg(), Config(block=block, limit_s=limit_s, auto_accept={"OE3AAA"}), hints=True,
                                          mode=mode, rate=rate, loss=loss, dup=dup, reorder=reorder, truncate=truncate, jitter_s=jitter_s, seed=seed)
            job = a.node.send_bytes(data, test_name(len(data), seed), "OE3BBB", deflate)
            run_virtual([a, b], clk, lambda: not job.active, max_s=max_s)
            res = result_of(job, time.time() - t_wall, med, mode, rate, dict(backend=backend, received=_received(work, data)))
            return res
        if backend == "radio":
            clk, med, a, b = virtual_radio_pair(work, cfg(), Config(block=block, limit_s=limit_s, auto_accept={"OE3AAA"}, max_rate=max_rate), snr_db=snr_db,
                                                fd_hz=fading_hz, mode=mode, rate=rate, seed=seed, burst_bytes=burst_bytes, burst_airtime=burst_airtime, aggregate=aggregate)
            job = a.node.send_bytes(data, test_name(len(data), seed), "OE3BBB", deflate)
            run_virtual([a, b], clk, lambda: not job.active, max_s=max_s)
            st = a.link.stats
            extra = dict(backend=backend, received=_received(work, data), snr34_db=snr_db, fading_hz=fading_hz, max_frame=a.link.max_frame,
                         max_burst_bytes=a.link.max_burst_bytes, max_burst_airtime_s=a.link.max_burst_airtime_s,
                         radio=dict(bursts=st["data_bursts"], ack_bursts=st["ack_bursts"], retries=st["retries"], gave_up=st["gave_up"],
                                    air_s=st["air_s"] + b.link.stats["air_s"]))
            return result_of(job, time.time() - t_wall, None, mode, rate, extra)
        if backend == "native":                      # task 0050: the same file through the native interface (apps.filexfer.nativesim)
            from . import nativesim
            ca = Config(block=block, limit_s=limit_s, auto_accept={"OE3AAA"}, max_rate=max_rate, assumed_bps=assumed_bps)
            kw = {k: v for k, v in (("max_burst_bytes", burst_bytes), ("max_burst_airtime_s", burst_airtime)) if v is not None}
            clk, a, b = nativesim.native_pair(work, config or ca, Config(auto_accept={"OE3AAA"}), snr_db=snr_db, fd_hz=fading_hz, mode=mode, rate=rate, seed=seed, **kw)
            job = a.node.send_bytes(data, test_name(len(data), seed), "OE3BBB", deflate)
            nativesim.run_events([a, b], clk, lambda: not job.active, max_s=max_s)
            st = a.link.stats
            extra = dict(backend=backend, received=_received(work, data), snr34_db=snr_db, fading_hz=fading_hz, max_frame=a.link.max_frame,
                         max_burst_bytes=a.link.max_burst_bytes, max_burst_airtime_s=a.link.max_burst_airtime_s,
                         radio=dict(bursts=st["data_bursts"], ack_bursts=st["ack_bursts"], retries=st["retries"], gave_up=st["gave_up"],
                                    air_s=st["air_s"] + b.link.stats["air_s"]))
            return result_of(job, time.time() - t_wall, None, mode, rate, extra)
        return _simulate_servers(data, seed, backend, mode, rate, loss, dup, reorder, truncate, jitter_s, snr_db, fd_hz, scale, work, cfg, deflate,
                                 max_s, t_wall)
    finally:
        if workdir is None:     # own temporary folder: removed (it piled up in /tmp, task 0047)
            shutil.rmtree(work, ignore_errors=True)


def _received(work, data):
    d = os.path.join(work, "b")
    try:
        return [n for n in os.listdir(d) if not n.startswith(".") and open(os.path.join(d, n), "rb").read() == data]
    except OSError:
        return []


def _simulate_servers(data, seed, backend, mode, rate, loss, dup, reorder, truncate, jitter_s, snr_db, fd_hz, scale, work, cfg, deflate, max_s, t_wall):
    from tnc import links
    from tnc.server import TncServer
    from .station import KissTcp, Station
    t0 = time.monotonic()
    if backend == "loopback":
        clock, med = time.monotonic, None
        pair = links.LoopbackLink.pair()
        hook = None
    elif backend == "emulator":
        from modem import fec
        clock = lambda: (time.monotonic() - t0) * scale    # noqa: E731
        med = SharedMedium(clock, mode, rate, loss, dup, reorder, truncate, jitter_s, seed=seed, sinr_db=snr_db)
        inner = links.emulated_pair(snr_db, fd_hz, None, seed, fec.MODES[mode]["name"], rate, clock, 1.0)
        pair = ShapedLink.pair(med, inner)
    else:
        raise ValueError(backend)
    servers = [TncServer(l, port=0, poll_s=0.002).start() for l in pair]
    stations = []
    try:
        for call, srv, sub in (("OE3AAA", servers[0], "a"), ("OE3BBB", servers[1], "b")):
            c = cfg() if call == "OE3AAA" else Config(block=cfg().block, limit_s=cfg().limit_s, auto_accept={"OE3AAA"})
            stations.append(Station(call, KissTcp("127.0.0.1", srv.port, clock=clock), os.path.join(work, sub), c, clock=clock, tick_s=0.001).start())
        sa, sb = stations
        job = sa.node.send_bytes(data, test_name(len(data), seed), "OE3BBB", deflate)
        end = time.monotonic() + max_s / (scale if backend == "emulator" else 1.0)
        while job.active and time.monotonic() < end:
            time.sleep(0.01)
        if job.active:
            sa.node.abort(job.id)
        return result_of(job, time.time() - t_wall, med, mode, rate, dict(backend=backend, scale=scale if backend == "emulator" else 1.0,
                                                                          received=_received(work, data)))
    finally:
        for s in stations:
            s.stop()
        for s in servers:
            s.stop()


# ---------------------------------------------------------------------------------------------------- output
def _kbit(x):
    return "n/a" if x is None else f"{x / 1000:.2f} kbit/s"


def summary_text(r):
    lines = [f"pmft measurement: {r.get('backend', 'live')}",
             f"result            {r['state']} ({r['detail']})",
             f"file              {r['size']} bytes" + (f", sent as {r['stored']} bytes (deflate)" if r["deflate"] else ""),
             f"time              {r['seconds']:.1f} s" + (f" (wall clock {r['wall_s']:.1f} s)" if r.get("wall_s") else ""),
             f"goodput           {_kbit(r['goodput_bps'])}"]
    if r.get("phy_bps"):
        lines.append(f"link rate (PHY)   {_kbit(r['phy_bps'])}" + (f"  -> goodput = {100 * r['frac_phy']:.1f} % of it" if "frac_phy" in r else ""))
    if r.get("ceiling_bps"):
        lines.append(f"single-frame ceiling {_kbit(r['ceiling_bps'])} ({r['block']} B per {r['frame_s'] * 1000:.0f} ms burst incl. TA + ACK exchange time)"
                     + (f"  -> goodput = {100 * r['frac_ceiling']:.1f} % of it" if "frac_ceiling" in r else ""))
    lines += [f"frames sent       {r['frames']} (repeated blocks {r['retx']}, {100 * r['retx'] / max(1, r['frames']):.1f} %), rounds {r['rounds']}"]
    if r.get("channel_busy") is not None:
        lines.append(f"channel busy      {100 * r['channel_busy']:.1f} % of the time (data and report frames; the rest is round gaps and timeouts)")
    if r.get("mode") is not None:
        lines.append(f"mode / rate       index {r['mode']} / symbol-rate index {r['rate']}")
    lines.append(f"block size        {r['block']} bytes")
    return "\n".join(lines) + "\n"


def write_run(outdir, r, events=()):
    os.makedirs(outdir, exist_ok=True)
    rows = r["samples"]
    cols = ["t", "what", "cum", "have", "confirmed_bytes", "frames", "retx", "rounds", "n_round", "goodput_bps", "mode", "rate", "sinr_db"]
    with open(os.path.join(outdir, "run.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        for row in rows:
            w.writerow({k: ("" if row.get(k) is None else (round(row[k], 3) if isinstance(row[k], float) else row[k])) for k in cols})
    with open(os.path.join(outdir, "events.jsonl"), "w") as f:
        for e in events:
            f.write(json.dumps(e) + "\n")
    with open(os.path.join(outdir, "summary.txt"), "w") as f:
        f.write(summary_text(r))
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return None
    fig, ax = plt.subplots(2, 1, figsize=(7, 5), sharex=True)
    t = [x["t"] for x in rows]
    ax[0].plot(t, [x["confirmed_bytes"] / 1000 for x in rows], "-o", ms=2)
    ax[0].set_ylabel("confirmed (kB)")
    ax[0].grid(alpha=.3)
    ax[1].plot(t, [(x["goodput_bps"] or 0) / 1000 for x in rows], label="goodput estimate")
    ax[1].plot(t, [x["retx"] for x in rows], label="repeated blocks")
    if r.get("ceiling_bps"):
        ax[1].axhline(r["ceiling_bps"] / 1000, color="gray", ls="--", label="single-frame ceiling")
    ax[1].set_ylabel("kbit/s  /  blocks")
    ax[1].set_xlabel("time (s)")
    ax[1].legend(fontsize=8)
    ax[1].grid(alpha=.3)
    fig.suptitle(f"pmft {r['size']} B: {r['state']}, {_kbit(r['goodput_bps'])}")
    p = os.path.join(outdir, "plot.png")
    fig.savefig(p, dpi=110)
    plt.close(fig)
    return p

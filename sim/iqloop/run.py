# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""One file transfer of the two-modem IQ loop (task 0086 item D): apps/filexfer NativeNode <-> tnc.radiolink (unchanged) <-> sim.iqloop IqEnv <->
two step-mode BurstTransceiver objects (sim.iqloop.layer). `run_transfer(case)` -> result dict; `model=True` runs the same transfer on the frame-level exchange model of
tnc.radiolink (ChannelEnv: PER tables of AWGN at the same Es/N0, no multipath) instead of the IQ medium.

case keys: scenario (AWGN / ALPINE / STRESS), esn0_db (Es/N0 of a 28.3 ksym/s payload at the receiver), policy ('auto': the link's rate controller,
the default of the native profile; 'fixed': `mode` / `rate`), size (bytes), seed, scan_ms, block, decode ('pi' / 'zero'), timing ('real' / 'ideal'),
hw (tnc.hwprofile preset of both stations), ack_margin_ms (task 0094 B: overrides `ack_ready_margin_s` of that profile, in ms; None = the profile's), chip (dict of chip.ChipParams fields), max_s (virtual seconds before giving up), ack_rule ('stream',
the default: the time-out in stream time, an ACK whose end reaches the sender's stream before the time-out counts and its detection only delays the
sender; 'host': the sender takes an ACK only if its own chain has decoded it by the time-out; the two readings of analysis/results/scan_wait_0081),
exchange ('python': tnc.radio_ack.run_exchange; 'cpp': the sender's side of the exchange runs in the sender's BurstTransceiver, task 0097 D.5), noise ('feed': per-feed draws, the published tables; 'per_sample': counter-based per absolute sample block, task 0098 F.2), feed_split (task 0098 F.1: feeds end at the server's next TX event), channel ('attempt': one sim/cmp.py draw per attempt, the default; 'varying' / 'varying_norm': one sounder.channel_emu realisation over the whole
transfer, Doppler fd_hz, task 0088 B.3; see medium.make_world), fd_hz.
"""
import hashlib
import os
import random
import shutil
import tempfile
import time
from dataclasses import asdict, replace

import numpy as np

from apps.filexfer import nativesim
from apps.filexfer.engine import Config
from apps.filexfer.measure import test_file
from modem import olla
from sounder import frame_v1 as F

from tnc import hwprofile

from . import medium, timing
from .chip import ChipParams
from .layer import LayerServer

DEFAULTS = dict(scenario="AWGN", esn0_db=30.0, policy="auto", mode=None, rate=0, size=100_000, seed=1, scan_ms=100.0, block=4096, decode="pi", timing="real",
                hw=hwprofile.PRODUCT_PRESET, ack_margin_ms=None, chip=None, max_s=900.0, binary=None, model=False, ack_rule="stream",
                channel="attempt", fd_hz=0.0, phantom_acks=False, max_burst_bytes=None, max_burst_airtime_s=None, exchange="python", noise="feed", feed_split=False)
CALLS = ("OE3AAA", "OE3BBB")


def snr34_of(esn0_db):
    """SNR in 34 kHz (olla convention) of the Es/N0 of a 28.3 ksym/s payload: the model's input for the same case."""
    return esn0_db - 10 * np.log10(olla.REF_BW / F.PAYLOAD_RATES[0])


def case_hw(c):
    """The HwProfile of a case: the preset `hw`, its `ack_ready_margin_s` replaced by `ack_margin_ms` when given (task 0094 B; the override travels in the
    case dict, so every worker process applies it itself)."""
    hw = hwprofile.load(c["hw"])
    return hw if c.get("ack_margin_ms") is None else replace(hw, ack_ready_margin_s=c["ack_margin_ms"] * 1e-3).validate()


def run_transfer(case):
    c = dict(DEFAULTS, **case)
    chip = ChipParams(**(c["chip"] or {}))
    work = tempfile.mkdtemp(prefix="iqloop_", dir=os.environ.get("IQLOOP_TMP"))
    world = None
    t_wall = time.time()
    try:
        radio_kw = dict(snr_db=snr34_of(c["esn0_db"]), fd_hz=0, seed=c["seed"], hw=case_hw(c))
        if c["policy"] == "fixed":
            radio_kw.update(mode=c["mode"], rate=c["rate"])
        for k in ("max_burst_bytes", "max_burst_airtime_s"):          # task 0089 B.4a: the burst cap of ADR 0016 (None: the link default)
            if c[k] is not None:
                radio_kw[k] = c[k]
        cfg_a = Config(max_rate=True, limit_s=1e9, auto_accept={CALLS[1]})
        cfg_b = Config(auto_accept={CALLS[0]}, limit_s=1e9)
        clk, a, b = nativesim.native_pair(work, cfg_a, cfg_b, calls=CALLS, **radio_kw)
        for i, st in enumerate((a, b)):      # the file engine draws its transfer id from an unseeded random.Random: seed it (repeatable runs)
            st.node.rng = random.Random(c["seed"] * 2 + i)
        if not c["model"]:
            mk = lambda: LayerServer(c["binary"], chip.device_rate, c["block"], c["scan_ms"])      # noqa: E731
            world = medium.make_world(mk, chip, c["scenario"], c["esn0_db"], timing.load(c["decode"]), c["seed"], c["timing"], CALLS, c["ack_rule"],
                                     c["channel"], c["fd_hz"], c["phantom_acks"], c["exchange"], c["noise"], c["feed_split"])
            medium.attach(world, a.link, b.link)
        data = test_file(c["size"], c["seed"])
        job = a.node.send_bytes(data, "f.bin", CALLS[1], False)
        nativesim.run_events([a, b], clk, lambda: not job.active, c["max_s"])
        for ln in (a.link, b.link):
            if hasattr(ln.env, "flush"):
                ln.env.flush()
        got = b.node.quarantine.root
        files = {n: open(os.path.join(got, n), "rb").read() for n in os.listdir(got) if not n.startswith(".")}
        ok = job.state == "done" and files.get("f.bin") == data
        secs = (job.t_end if job.t_end is not None else clk()) - job.t_create
        res = dict(case={k: v for k, v in c.items() if k not in ("binary",)}, chip=asdict(chip), state=job.state, detail=job.detail, ok=ok,
                   sha_ok=hashlib.sha256(files.get("f.bin", b"")).hexdigest() == hashlib.sha256(data).hexdigest(), seconds=secs, t_create=job.t_create,
                   confirmed_bytes=int(getattr(job, "confirmed_bytes", 0) or 0),
                   goodput_kbps=c["size"] * 8 / secs / 1e3 if ok and secs > 0 else 0.0, retx_blocks=job.retx,
                   link_a=dict(a.link.stats), link_b=dict(b.link.stats), wall_s=time.time() - t_wall,
                   model_bursts=_model_bursts(a.link, b.link) if world is None else None)
        if world is not None:
            res["iq"] = dict(counts=dict(world.counts), log=world.log, conflicts=world.a.stream.conflicts + world.b.stream.conflicts,
                             conflict_log={s.name: s.stream.conflict_log for s in (world.a, world.b)},
                             clocks={"A": asdict(world.a.clock), "B": asdict(world.b.clock)},
                             events={s.name: [(e.status, e.header_ok, e.type, e.seq, e.start, e.end, e.done_dev) for e in s.stream.events] for s in (world.a, world.b)},
                             modes=_modes(world.log))
        return res
    finally:
        if world is not None:
            for s in (world.a, world.b):
                s.server.close()
        shutil.rmtree(work, ignore_errors=True)


def _modes(log):
    """'mode/rate' -> data bursts sent (both directions) in an IQ run."""
    out = {}
    for r in log:
        if not r["probe"]:
            k = f"{r['mode']}/{r['rate']}"
            out[k] = out.get(k, 0) + 1
    return out


def _model_bursts(*links):
    """Bursts and retries of a model run (link stats of both stations), for the model column."""
    return {k: sum(ln.stats.get(k, 0) for ln in links) for k in ("data_bursts", "retries", "gave_up", "cw_lost")}

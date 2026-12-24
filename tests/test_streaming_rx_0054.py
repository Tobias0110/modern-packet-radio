# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0054 item 4: the Python streaming receiver model (analysis/streaming_rx_0054.py) against the batch receiver (small inputs, no Monte Carlo)."""
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from analysis import rx_v1, synth_v1  # noqa: E402
from analysis import streaming_rx_0054 as ST  # noqa: E402
from analysis.block_independence_0053 import load_cf32  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402

VEC = REPO / "sim" / "vectors" / "stages"
REF = ST.StreamConfig(ckpts=None)


def _rows(bursts):
    return [(int(round(b["start"])), b["hdr_ok"], b["header"].seq if b["header"] else None, b.get("pay_ok"), list(b.get("cw_ok") or []),
             bytes(b.get("payload") or b"")) for b in bursts]


def _rec(specs, esn0=25.0, sfo=20.0, seed=5):
    bursts = [F.build_burst(F.Header(source="OE3TEC", seq=10 + i), F.test_payload(10 + i, nb), m, 28300) for i, (m, nb) in enumerate(specs)]
    return synth_v1.recording(bursts, esn0, sfo_ppm=sfo, seed=seed)[0]


def test_reference_mode_is_the_batch_for_every_block_size():
    y = load_cf32(VEC / "burst_rx_d16qam56_300B_cfo-4k2_sfo35.cf32")
    ref = _rows(rx_v1.receive(y))
    assert ref[0][3] is True
    for blk in (65536, 4096, 997):
        ev, _ = ST.run(y, REF, blk)
        got = [(b["start"], b["hdr_ok"], b["seq"], b["pay_ok"], list(b["cw_ok"]), bytes(b["payload"])) for b in ST.bursts_of(ev)]
        assert len(got) == 1 and abs(got[0][0] - ref[0][0]) <= 1 and got[0][1:] == ref[0][1:], blk


def test_events_do_not_depend_on_the_block_size_causal_mode():
    y = load_cf32(VEC / "burst_rx_d64qam34_40B_14k_cfo1k5.cf32")
    base = ST.canonical(ST.run(y, ST.StreamConfig(), 65536)[0])
    for blk in (4096, 997, 61):
        assert ST.canonical(ST.run(y, ST.StreamConfig(), blk)[0]) == base, blk
    kinds = [e[0][1] for e in base]
    assert kinds[:2] == ["burst_found", "header"] and "codeword" in kinds and kinds[-1] == "burst_end"


def test_header_only_burst_and_noise():
    y = load_cf32(VEC / "burst_rx_ack_cfo3k.cf32")
    ev, _ = ST.run(y, ST.StreamConfig(), 997)
    assert [e["kind"] for e in ev] == ["burst_found", "header", "burst_end"]
    assert ev[1]["ok"] and ev[2]["pay_ok"] is None
    noise = load_cf32(REPO / "sim" / "vectors" / "search" / "noise_only.cf32")
    assert ST.run(noise, ST.StreamConfig(), 4096)[0] == []


def test_two_data_bursts_causal_equals_batch_and_streams_before_the_end():
    y = _rec([("16-QAM 3/4", 2048), ("QPSK 1/2", 600)])
    ref = _rows(rx_v1.receive(y))
    ev, rx = ST.run(y, ST.StreamConfig(ckpts=(64,)), 8192)
    got = ST.bursts_of(ev)
    assert [g["cw_ok"] for g in got] == [r[4] for r in ref] and all(all(g["cw_ok"]) for g in got)
    assert [g["payload"] for g in got] == [r[5] for r in ref]
    cw = [e for e in ev if e["kind"] == "codeword" and e["id"] == 0]
    end = next(e for e in ev if e["kind"] == "burst_end" and e["id"] == 0)
    assert len(cw) >= 4
    assert cw[0]["ready_at"] < end["end_index"] - 0.5 * (end["end_index"] - end["start"])   # first codeword long before the end of the burst
    assert all(e["latency_samples"] < 3000 for e in cw)                                 # about 192 symbols (12 pilots) + reach at 8 samples per symbol
    assert 0 <= end["latency_samples"] < 3000
    assert rx.peak_ring < 40000                                                          # retained history: search window, not the burst


def test_checkpoint_schedule_short_burst_is_whole_burst():
    h = F.Header(mode=0, rate=0, length=F.payload_length(40))
    rec = {"start_f": 3000.0, "start": 3000, "cfo_hz": 0.0}
    tr = ST.PayloadTracker(rec, h, ST.StreamConfig())
    assert len(tr.ckpts) == 1 and tr.ckpts[0] == len(tr.pil)                              # fewer pilots than the first checkpoint: batch estimates
    h = F.Header(mode=0, rate=0, length=F.payload_length(4096))
    tr = ST.PayloadTracker(rec, h, ST.StreamConfig(ckpts=(32, 64, 128, 256)))
    assert tr.ckpts == [32, 64, 128, 256] and list(tr.bounds) == [int(tr.pil[m - 1]) for m in tr.ckpts]
    assert ST.PayloadTracker(rec, h, ST.StreamConfig()).ckpts == [256]
    assert tr._param_index(0) == 0 and tr._param_index(int(tr.bounds[0]) + 1) == 0 and tr._param_index(int(tr.bounds[1]) + 1) == 1
    tr = ST.PayloadTracker(rec, h, ST.StreamConfig(ckpts=None))
    assert tr.ckpts == [len(tr.pil)]


def test_ring_trim_keeps_absolute_indices():
    r = ST.Ring()
    x = np.arange(300000) * (1 + 0j)
    r.append(x[:200000])
    r.append(x[200000:])
    r.trim(250003)
    assert r.lo == 250000 and r.end == 300000
    assert np.array_equal(r.get(250000, 250010), x[250000:250010])
    r.trim(299999)
    assert r.end == 300000 and np.array_equal(r.get(r.lo, r.end), x[r.lo:])

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Closed-loop link test over the emulated fading channel (task 0011 part 3): OLLA controller, ACKs on the air, goodput.

    python3 -m analysis.link_test --snr 25 --fd 13.4 --burst 2048 --protocol-s 120        hardware (Lime loopback)
    python3 -m analysis.link_test --fake --snr 25 --fd 5 --burst 2048 --protocol-s 60      software radio, no hardware
    python3 -m analysis.link_test --fake --snr 25,30 --fd 0.5,5,13.4 --burst 512,2048,4096 --compare-sim

One radio (sounder.emu_radio.LimeLoop: TX and RX streams of one Lime, both set up before activation, TX thread fed from a queue,
RX thread reading continuously; or FakeLoop in software) plays both stations. Per exchange: (1) modem.olla.Olla picks mode x symbol
rate; (2) a data burst of --burst user bytes (codewords of at most 500 bytes) is queued and goes through the channel emulator;
(3) the receiver side decodes the RX window with analysis.rx_v1 and builds the ACK (bitmap + SINR report, ack_for_burst);
(4) that ACK is transmitted as a header-only burst at 7.075 ksym/s through the same emulated channel and decoded again: only a
decoded ACK counts, a lost header (data or ACK) leaves the sender without feedback and it repeats the burst (same sequence number,
margin +1 dB, two lost in a row: base mode; the receiver delivers each codeword once). (5) the controller is updated from the
decoded ACK (bitmap, 0.25 dB-quantised report).

Time. Goodput is computed in protocol time: every exchange costs data burst + turnaround + ACK burst + turnaround + access gap with
the symbol times of the frame (preamble + header + training + payload, ACK = preamble + header at 7.075 k; turnaround and gap 5 ms
each, as sim/ratecontrol.py), because the Python host adds latencies a real modem would not have. The emulated channel follows
the same clock: each burst is placed at its protocol time (tag channel_n, Emulator.seek), so the fading seen by consecutive bursts
does not depend on the wall-clock delays (--wall-channel switches that off). Measured separately and reported: wall time per
exchange, TX-to-RX pipeline latency of the radio, decode time of the data and ACK windows, and the fixed overhead per exchange
(everything but the payload symbols) in protocol time and in wall time against the 45 ms assumed in ADR 0016 (85 ms with ADR 0019).
SNR convention: average-power SNR in 34 kHz (mean burst power over noise in 34 kHz, the TX of frame v1 has equal mean power in all
segments); the simulation is run with the same convention for --compare-sim (PAPR terms set to zero).

Outputs in analysis/results/link_test_<UTC>/: exchanges.csv, summary.json (per run), gain_*.npz (emulated gain with burst times).
"""
import argparse
import contextlib
import csv
import importlib
import json
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import numpy as np

from modem.olla import Olla, design_options, sim_options
from sounder import frame_v1 as V1
from sounder.channel_emu import Emulator, write_gain_log

from . import rx_v1

REPO = Path(__file__).resolve().parent.parent
FS = V1.FS
REF_BW = 34e3
TURN_S, GAP_S = 0.005, 0.005     # protocol constants of sim/ratecontrol.py
LEAD_S = 0.03                    # noise before the expected burst in a decode window
PIPE_MARGIN_S = 0.03             # added to the largest recent pipeline latency


@lru_cache(maxsize=None)
def ack_seconds():
    """Symbol time of a header-only ACK (preamble + header block at 7.075 ksym/s)."""
    return V1.build_burst(V1.Header(type=V1.TYPE_ACK), None, None, V1.BASE_RATE)[1]["durations_ms"]["symbols"] / 1e3


class Link:
    """Stop-and-wait link with selective-ARQ accounting over one radio (see the module docstring)."""

    def __init__(self, radio, ctrl, burst, rms_dbfs, emu=None, callsign="OE3TEC", protocol_clock=True, pipe_latency_s=0.0,
                 turn_s=TURN_S, gap_s=GAP_S, log=None):
        self.radio, self.ctrl, self.burst, self.rms, self.emu, self.cs = radio, ctrl, burst, rms_dbfs, emu, callsign
        self.clock, self.turn, self.gap, self.log = protocol_clock, turn_s, gap_s, log
        self.lat = [pipe_latency_s]          # measured pipeline latencies (s), recent ones decide the decode window
        self.t_proto = 0.0                   # protocol time, s
        self.seq, self.delivered, self.pending = 0, {}, None
        self.released = 0                    # RX samples before this index are gone (radio.release)
        self.rows = []

    # ---- one burst over the radio
    def _send_and_decode(self, x, kind, seq, t_start, accept):
        """Queue burst x (channel time t_start), wait for the RX window, decode; returns (record or None, info dict)."""
        r = self.radio
        tag = {"kind": kind, "seq": seq}
        tag["t_proto"] = t_start
        if self.emu is not None and self.clock:
            tag["channel_n"] = int(round(t_start * FS))
        c0 = r.tx(x, tag)
        lat = max(self.lat[-8:]) + PIPE_MARGIN_S
        info = {"decode_s": 0.0, "attempts": 0}
        floor = r.release_floor() if hasattr(r, "release_floor") else self.released  # two-station pair: per-receiver floor
        w0 = max(0, c0 - int(LEAD_S * FS), floor)  # the lead-in may reach into samples the last exchange released
        for extra in (0.0, 0.25):             # second attempt: a longer window (late or truncated burst)
            end = c0 + int((lat + len(x) / FS + 0.02 + extra) * FS)
            r.wait(end)
            y = r.rx(w0, end)
            t0 = time.perf_counter()
            got = rx_v1.receive(y)
            info["decode_s"] += time.perf_counter() - t0
            info["attempts"] += 1
            hit = [b for b in got if b["hdr_ok"] and accept(b["header"])]
            if hit and hit[0]["status"] != "truncated":
                rec = hit[0]
                lat_m = (w0 + rec["start_f"] - V1.RRC_SPAN * V1.BASE_SPS // 2 - c0) / FS
                info["latency_s"] = lat_m
                if hasattr(r, "found"):
                    r.found(w0 + rec["start_f"] - V1.RRC_SPAN * V1.BASE_SPS // 2)
                self.lat.append(max(lat_m, 0.0))
                r.release(end)
                self.released = end
                return rec, info
        r.release(end)
        self.released = end
        return None, info

    def exchange(self):
        c, B = self.ctrl, self.burst
        wall0 = time.perf_counter()
        opt = c.choose()
        if self.pending is None:
            self.pending = self.seq
            self.seq = (self.seq + 1) & 0xFFFF
        seq = self.pending
        hdr = V1.Header(source=self.cs, dest=V1.callsign_hash(self.cs), seq=seq)
        x, info = V1.build_burst(hdr, V1.test_payload(seq, B), opt.mode, opt.symbol_rate, self.rms)
        t_data = info["durations_ms"]["symbols"] / 1e3
        n_cw = len(info["codewords"])
        rec, di = self._send_and_decode(x, "data", seq, self.t_proto, lambda h: h.type == V1.TYPE_DATA and h.seq == seq and h.source == self.cs)
        row = {"seq": seq, "mode": opt.name, "mode_id": opt.mode, "rate": opt.symbol_rate, "n_cw": n_cw, "margin_db": c.margin,
               "est_snr34_db": c.est, "header_rx": rec is not None, "decode_data_s": di["decode_s"], "latency_s": di.get("latency_s"),
               "t_data_s": t_data, "t_payload_s": info["durations_ms"]["payload"] / 1e3, "t_proto_start_s": self.t_proto}
        cw_ok, new_bytes, ack_h, ack_rx, ack_info, t_ack = [False] * n_cw, 0, None, False, {"decode_s": 0.0}, ack_seconds()
        if rec is not None:
            cw_ok = list(rec.get("cw_ok", cw_ok))
            done = self.delivered.setdefault(seq, [False] * n_cw)
            for i, (ok, size) in enumerate(zip(cw_ok, info["codewords"])):
                if ok and not done[i]:
                    done[i] = True
                    new_bytes += size - V1.CRC_BYTES
            ack_h = rx_v1.ack_for_burst(rec, source=self.cs)
            xa, ia = V1.build_burst(ack_h, None, None, V1.BASE_RATE, self.rms)
            t_ack = ia["durations_ms"]["symbols"] / 1e3
            t_a0 = self.t_proto + t_data + self.turn
            arec, ack_info = self._send_and_decode(xa, "ack", seq, t_a0, lambda h: h.type == V1.TYPE_ACK and h.seq == seq and h.dest == V1.callsign_hash(self.cs))
            ack_rx = arec is not None
        if ack_rx:
            h = arec["header"]
            c.update(True, h.acked(n_cw), sinr_db=h.sinr_db, used=opt)
            self.pending = None
        else:
            c.update(False)
        dt = t_data + self.turn + t_ack + self.turn + self.gap
        self.t_proto += dt
        row |= {"cw_ok": sum(cw_ok), "cw_total": n_cw, "new_bytes": new_bytes, "ack_sent": ack_h is not None, "ack_rx": ack_rx,
                "sinr_report_db": arec["header"].sinr_db if ack_rx else None, "decode_ack_s": ack_info["decode_s"],
                "t_ack_s": t_ack, "t_exchange_s": dt, "overhead_proto_s": dt - row["t_payload_s"],
                "wall_s": time.perf_counter() - wall0}
        row["overhead_wall_s"] = row["wall_s"] - row["t_payload_s"]
        self.rows.append(row)
        if self.log:
            self.log(row)
        return row

    def run(self, protocol_s, max_exchanges=None, max_wall_s=None):
        w0 = time.perf_counter()
        while self.t_proto < protocol_s and (max_exchanges is None or len(self.rows) < max_exchanges):
            if max_wall_s and time.perf_counter() - w0 > max_wall_s:
                break
            self.exchange()
        return self.rows


def calibrate(link):
    """Pipeline latency of the radio: one header-only probe burst (not counted)."""
    x, _ = V1.build_burst(V1.Header(type=V1.TYPE_ACK, source=link.cs, seq=0xFFFF), None, None, V1.BASE_RATE, link.rms)
    saved = link.lat
    link.lat = [1.5]                                        # wide window for the first burst
    rec, info = link._send_and_decode(x, "probe", 0xFFFF, 0.0, lambda h: h.seq == 0xFFFF)
    link.lat = [info["latency_s"]] if rec is not None else saved
    return info.get("latency_s")


def summarize(rows, rate_label=None):
    """Goodput (protocol and wall time), codeword and burst statistics of a list of exchange rows."""
    if not rows:
        return {}
    tp, tw = sum(r["t_exchange_s"] for r in rows), sum(r["wall_s"] for r in rows)
    cw = sum(r["cw_total"] for r in rows)
    ok = sum(r["cw_ok"] for r in rows)
    col = lambda k: [r[k] for r in rows if r[k] is not None]   # noqa: E731
    ms = lambda v: float(np.mean(v) * 1e3) if len(v) else None  # noqa: E731
    return {"exchanges": len(rows), "protocol_s": tp, "wall_s": tw,
            "goodput_protocol_kbps": sum(r["new_bytes"] for r in rows) * 8 / tp / 1e3,
            "goodput_wall_kbps": sum(r["new_bytes"] for r in rows) * 8 / tw / 1e3,
            "codeword_per": 1 - ok / cw if cw else None,
            "header_loss": 1 - np.mean([r["header_rx"] for r in rows]),
            "ack_loss": 1 - np.mean([r["ack_rx"] for r in rows if r["ack_sent"]]) if any(r["ack_sent"] for r in rows) else None,
            "no_feedback_fraction": 1 - np.mean([r["ack_rx"] for r in rows]),
            "modes": dict(Counter(f"{r['mode']}" for r in rows).most_common()),
            "overhead_proto_ms": ms(col("overhead_proto_s")), "overhead_wall_ms": ms(col("overhead_wall_s")),
            "t_ack_ms": ms(col("t_ack_s")), "latency_ms": ms(col("latency_s")),
            "decode_data_ms": ms(col("decode_data_s")), "decode_ack_ms": ms([r["decode_ack_s"] for r in rows if r["ack_sent"]]),
            "wall_per_exchange_ms": ms(col("wall_s")), "turnaround_ms": 1e3 * TURN_S, "assumed_overhead_ms": 45.0}


@contextlib.contextmanager
def sim_module():
    """sim/ratecontrol.py imported (it reads its tables from the current directory) and the global state restored."""
    old = os.getcwd()
    os.chdir(REPO / "sim")
    sys.path.insert(0, str(REPO / "sim"))
    try:
        rc = importlib.import_module("ratecontrol")
    finally:
        os.chdir(old)
    papr, base = dict(rc.PAPR), rc.BASE_RS
    rc.PAPR.update({k: 0.0 for k in rc.PAPR})      # average-power SNR convention of the loopback
    rc.set_base(V1.BASE_RATE)
    try:
        yield rc
    finally:
        rc.PAPR.update(papr)
        rc.set_base(base)
        sys.path.remove(str(REPO / "sim"))


def sim_reference(snr34, fd, burst, seconds=300.0, seeds=(1, 2, 3)):
    """Goodput (kbps) and codeword PER of the OLLA controller of sim/ratecontrol.py at the same average SNR, 7.075 k base."""
    with sim_module() as rc:
        r = [rc.run(snr34, fd, burst, "olla", seconds, seed=s) for s in seeds]
    return {"goodput_kbps": float(np.mean([x["goodput_kbps"] for x in r])), "cw_per": float(np.mean([x["cw_per"] for x in r]))}


def make_radio(a, snr34, fd, seed):
    """(radio, emulator, rms dBFS) for one run."""
    emu = Emulator(FS, fd, seed, a.profile, limit=0.98) if fd > 0 else None     # fd 0: AWGN only
    if a.fake:
        from sounder.emu_radio import FakeLoop
        return FakeLoop(-20.0, snr34, emu, latency_s=a.fake_latency_ms / 1e3, seed=seed), emu, -20.0
    from analysis.fading_sweep import settings_fading
    from sounder.emu_radio import LimeLoop
    gain, level, got = settings_fading(snr34 + a.snr_offset_db + 10 * np.log10(REF_BW / V1.PAYLOAD_RATES[0]), V1.PAYLOAD_RATES[0], a.headroom)
    print(f"TX gain {gain}, level {level:.1f} dBFS (model Es/N0 {got:.1f} dB at 28.3 k)", flush=True)
    return LimeLoop(gain, level, a.rx_gain, emu), emu, level


def run_one(a, snr34, fd, burst, out):
    seed = a.seed + int(snr34 * 10) + int(fd * 100) + burst
    radio, emu, rms = make_radio(a, snr34, fd, seed)
    opts = sim_options() if a.thresholds == "sim" else design_options()
    ctrl = Olla(opts, base=min((o for o in opts if o.mode == 0), key=lambda o: o.symbol_rate), min_snr_db=a.min_snr)
    with radio:
        link = Link(radio, ctrl, burst, rms, emu, a.callsign, not a.wall_channel,
                    log=(lambda r: print(f"  {r['seq']:5d} {r['mode']:24s} cw {r['cw_ok']}/{r['cw_total']} ack {'ok' if r['ack_rx'] else '--'} "
                                         f"margin {r['margin_db']:+.2f}", flush=True)) if a.verbose else None)
        radio.start()
        lat = calibrate(link)
        rows = link.run(a.protocol_s, a.max_exchanges, a.max_wall)
        info = radio.info()
    tag = f"snr{snr34:g}_fd{fd:g}_b{burst}"
    if emu is not None:
        write_gain_log(out / f"gain_{tag}.npz", emu, snr34_db=snr34)
    s = summarize(rows) | {"snr34_db": snr34, "fd_hz": fd, "burst_bytes": burst, "pipeline_latency_probe_ms": None if lat is None else lat * 1e3,
                           "thresholds": a.thresholds, "controller": ctrl.state(), "radio": {k: v for k, v in info.items() if k != "tx"}}
    if a.compare_sim:
        ref = sim_reference(snr34, fd, burst)
        s["sim"] = ref | {"goodput_ratio": s["goodput_protocol_kbps"] / ref["goodput_kbps"] if ref["goodput_kbps"] else None}
    with open(out / f"exchanges_{tag}.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"snr {snr34:g} dB fd {fd:g} Hz burst {burst}: goodput {s['goodput_protocol_kbps']:.1f} kbps (wall {s['goodput_wall_kbps']:.2f}), "
          f"cw PER {s['codeword_per']:.3f}, no-feedback {s['no_feedback_fraction']:.3f}, overhead {s['overhead_proto_ms']:.0f} ms protocol / "
          f"{s['overhead_wall_ms']:.0f} ms wall" + (f", sim {s['sim']['goodput_kbps']:.1f} kbps" if "sim" in s else ""), flush=True)
    return s


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m analysis.link_test", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--snr", default="25", help="average-power SNR in 34 kHz, comma list")
    p.add_argument("--fd", default="5", help="Doppler, Hz, comma list (0: static)")
    p.add_argument("--burst", default="2048", help="user bytes per burst (512 / 2048 / 4096), comma list")
    p.add_argument("--protocol-s", type=float, default=120.0, help="protocol time per run")
    p.add_argument("--max-exchanges", type=int)
    p.add_argument("--max-wall", type=float, help="wall-clock limit per run, s")
    p.add_argument("--thresholds", choices=["design", "sim"], default="design")
    p.add_argument("--min-snr", type=float, help="stay in the base mode below this SNR estimate (ADR 0016: about 17 dB peak)")
    p.add_argument("--profile", choices=["ALPINE", "STRESS"])
    p.add_argument("--fake", action="store_true", help="software radio (synthetic channel + AWGN), no hardware")
    p.add_argument("--fake-latency-ms", type=float, default=40.0)
    p.add_argument("--wall-channel", action="store_true", help="channel time = TX stream time instead of the protocol clock")
    p.add_argument("--compare-sim", action="store_true", help="also run sim/ratecontrol.py OLLA at the same SNR / fd / burst")
    p.add_argument("--snr-offset-db", type=float, default=0.0, help="hardware: correction of the level model (from fading_sweep)")
    p.add_argument("--rx-gain", type=float, default=20.0)
    p.add_argument("--headroom", type=float, default=8.0)
    p.add_argument("--callsign", default="OE3TEC")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--rx-flag", action="append", default=[], metavar="NAME=VALUE",
                   help="receiver flag of analysis.rx_v1 (or EQ.NAME of analysis.rx_v1_eq) for before / after comparisons, e.g. EQ.PHASE_UNWRAP=False")
    p.add_argument("--verbose", action="store_true")
    p.add_argument("--out", type=Path)
    a = p.parse_args(argv)
    for kv in a.rx_flag:
        k, v = kv.split("=", 1)
        mod, name = (rx_v1.EQ, k[3:]) if k.startswith("EQ.") else (rx_v1, k)
        setattr(mod, name, type(getattr(mod, name))(json.loads(v.lower()) if v.lower() in ("true", "false") else v))
    out = a.out or REPO / "analysis" / "results" / f"link_test_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    out.mkdir(parents=True, exist_ok=True)
    results = []
    for snr in (float(v) for v in a.snr.split(",")):
        for fd in (float(v) for v in a.fd.split(",")):
            for b in (int(v) for v in a.burst.split(",")):
                results.append(run_one(a, snr, fd, b, out))
                (out / "summary.json").write_text(json.dumps(results, indent=1, default=float))
    print("results in", out)
    return results


if __name__ == "__main__":
    main()

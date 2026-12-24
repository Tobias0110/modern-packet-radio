# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Two-station loop (task 0038 item 3): conducted on the Wilkinson combiner bench (nothing radiates), and the on-air variant (task 0044 item 5).

    python3 -m analysis.two_station_loop --fake --turnaround --exchanges 10                 software pair, no hardware
    python3 -m analysis.two_station_loop --fake --loop --snr native,20 --protocol-s 20       software pair
    python3 -m analysis.two_station_loop --smoke --conducted                                 hardware, a few exchanges each way
    python3 -m analysis.two_station_loop --turnaround --exchanges 30 --conducted             hardware, both directions
    python3 -m analysis.two_station_loop --loop --snr native,30,20,12,6 --directions a2b,b2a --protocol-s 30 --max-wall 150 --conducted

Cabling (owner, fixed): Wilkinson common = HackRF TRX; output 1 -> 30 dB -> Lime TX; output 2 -> 30 dB -> Lime RX (bench/combiner_paths.json:
32.7 dB HackRF <-> Lime TX, 32.8 dB HackRF <-> Lime RX; the Lime hears its own TX through about 66 dB of on-board coupling). The bench
switch is not in this setup (sounder.two_station.LimeStation never imports it). Station A = Lime, station B = HackRF (half duplex).
Direction a2b: data Lime -> HackRF, ACK HackRF -> Lime. b2a: data HackRF -> Lime, ACK Lime -> HackRF.

--turnaround: a data burst (header + a short payload at the base mode) goes from the sender; the responder polls its RX stream (1 ms blocks),
decides that the burst has ended after 3 ms of quiet, decodes it (analysis.rx_v1) and sends the header-only ACK at once, without waiting
for its own stream. The gap is measured on the LIME RX stream, the one clock that sees both bursts: from the end of the first burst (a2b:
the Lime's own burst through the on-board coupling; b2a: the HackRF data burst) to the start of the second (a2b: the HackRF ACK; b2a: the
Lime's own ACK through the coupling). Edges at -6 dB of each burst's plateau. Parts, from host timestamps: detection hold (3 ms), decode,
API call to first write, stream switch (HackRF), and the rest (RX delivery of the responder + TX start of the ACK, not separable from
outside). b2a also counts how many of the ACKs the HackRF still catches after its own transmission (its RX restarts after the burst).

--loop: analysis.link_test.Link (OLLA, ACK bitmap + SINR report, repeat rules) on a StationPair, goodput in protocol time as there plus wall
time per exchange. --snr: target SNR in 34 kHz by digital noise on the received window (sounder.rx_impair; "native" = nothing added),
--dropout DURATION,PERIOD,DEPTH[,START]: gain profile on the received window in protocol time, --rules none,c: modem.olla dropout_rule.

On-air variant (task 0044 item 5, PREPARED, NOT RUN; analysis/two_station_onair.py has the gates): `--transmit` instead of `--conducted`
(exclusive with `--conducted` and `--fake`). Station A = Lime at home on the direct path (Lime TX -> Homemade1 -> antenna, no switch,
bench.switch never imported, direct-chain table bench/operating_point_direct.json), station B = HackRF (needs its 2 m band-pass filter).
StationPair is ONE-PC: both stations are objects in this process and the receiver's RX stream, clock and sample indices are read
directly (pair.tx waits on the receiver's stream, the gap and the ACK are timed on the Lime stream). The on-air variant is therefore the
case of both radios on one PC at one site with two antennas. A real field test (Lime at home, HackRF + laptop in the field) needs
a split: (1) a station server per PC (send(x), rx(a, b), now(), release(), the noise floor) behind a socket; (2) a shared time base
(GPS / NTP) for latency and the ACK timeout, since the turn-around is measured on one stream; (3) the controller on one side doing
Link with network round trips included in the 0.3-0.4 s turn-around. Not built.
Gates (all before any radio is opened): callsign in every header, both powers at most 0 dBm (default -10 dBm), 2 m data segment, owner flags
direct_antenna_path_confirmed and hackrf_onair_confirmed in bench/switch_config.local.json, typed confirmation of both stations (no
--yes), --session-max at most 600 s, listen-before-talk (always on, once at the start). Log: one line per run in logs/onair.jsonl plus a
heartbeat every 60 s; both radios are muted and closed on errors, Ctrl-C and SIGTERM.
    python3 -m analysis.two_station_loop --transmit --loop --snr native --directions a2b,b2a --protocol-s 30 --max-wall 150 \
        --session-max 600 --freq 144.925e6 --lime-dbm -10 --hackrf-dbm -10 --hackrf-amp --callsign OE3TEC --lbt-device rtlsdr

Safety (conducted): Lime TX at most -10 dBm, HackRF at most -10 dBm (VGA <= 30, AMP off by default), callsign OE3TEC in every header, each burst limited
to 5 s, one session at most --session-max s (default 600), TX gains at the minimum right after opening and again at the end.
Outputs in analysis/results/two_station_<UTC>/: summary.json, cells.csv (one row per loop cell), turnaround_*.csv, exchanges_*.csv (small).
"""
import argparse
import contextlib
import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from modem.olla import Olla, design_options
from sounder import common as C
from sounder import frame_v1 as V1
from sounder import lbt as LBT
from sounder import two_station as TS
from sounder.rx_impair import Dropouts, RxImpair

from . import link_test as LT
from . import rx_v1

DECODE_S = None          # tests: fixed decode time instead of the measured one (the fake spends it in virtual time; wall-clock speed of the PC must not decide a test)

REPO = Path(__file__).resolve().parent.parent
FS = V1.FS
HOLD_S = 0.003
DEFAULT_ONAIR_DBM = -10.0


def pct(v, q):
    v = sorted(v)
    return v[min(len(v) - 1, int(np.ceil(q * len(v))) - 1)] if v else None


def stats(v):
    v = [x for x in v if x is not None]
    return {"n": len(v), "median": float(np.median(v)), "p90": float(pct(v, 0.9)), "min": float(min(v)), "max": float(max(v))} if v else {"n": 0}


# ---------------------------------------------------------------------------------------------------------------- gap measurement
def segments(y, floor_var, sm_n=113, thr_db=12.0, min_s=0.015, merge_s=0.002):
    """Bursts in window y: list of dicts (sample indices of the window). run_start / run_end: where the smoothed power (0.5 ms) is 12 dB above
    the noise floor (the HackRF's carrier leakage with the TX on and no data is part of the run); start / end: the burst proper, edges at
    -10 dB of the run's 95th-percentile power; level: that power per sample."""
    p = np.abs(y) ** 2
    sm = np.convolve(p, np.ones(sm_n) / sm_n, "same")
    on = sm > floor_var * 10 ** (thr_db / 10)
    d = np.diff(np.r_[0, on.astype(int), 0])
    runs = [[s, e] for s, e in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1))]
    merged = []
    for s, e in runs:
        if merged and s - merged[-1][1] < merge_s * FS:
            merged[-1][1] = e
        else:
            merged.append([s, e])
    out = []
    for s, e in merged:
        if e - s < min_s * FS:
            continue
        level = float(np.percentile(sm[s:e], 95))
        idx = np.flatnonzero(sm[s:e] >= level / 10)
        out.append({"run_start": int(s), "run_end": int(e), "start": int(s + idx[0]), "end": int(s + idx[-1]), "level": level})
    return out


def gap_between(y, floor_var):
    """(gap_s, segments): from the end of the first burst to the start of the second burst proper (strong edges), None without two bursts.
    segments[1]['carrier_gap_s'] is the gap to the start of the second run (carrier on)."""
    seg = segments(y, floor_var)
    if len(seg) < 2:
        return None, seg
    seg[1]["carrier_gap_s"] = (seg[1]["run_start"] - seg[0]["end"]) / FS
    return (seg[1]["start"] - seg[0]["end"]) / FS, seg


# ---------------------------------------------------------------------------------------------------------------- turn-around
def await_burst(R, p, floor_var, timeout_s=4.0, step_s=0.001):
    """Poll R's RX stream from index p; (start, end, t_seen) of the first burst (end = last loud 1 ms block, seen after HOLD_S of quiet)."""
    thr, blk = 30 * floor_var, int(step_s * FS)
    p = max(p, R.rx_epoch)
    start, last, quiet = None, None, 0
    t_end = R.clock() + timeout_s
    while R.clock() < t_end:
        R.wait(p + blk)
        n = R.now()
        while p + blk <= n:
            y = R.rx(p, p + blk)
            if np.mean(np.abs(y) ** 2) > thr:
                if start is None:
                    start = p
                last, quiet = p + blk, 0
            elif start is not None:
                quiet += 1
                if quiet * step_s >= HOLD_S:
                    return start, last, R.clock()
            p += blk
    return None


def one_turnaround(pair, seq, nbytes, cs, idle_s, min_ack_delay_s=0.0):
    s, r = pair.route("data")
    S, R = pair.st[s], pair.st[r]
    hdr = V1.Header(source=cs, dest=V1.callsign_hash(cs), seq=seq)
    base = min((o for o in design_options() if o.mode == 0), key=lambda o: o.symbol_rate)
    x, info = V1.build_burst(hdr, V1.test_payload(seq, nbytes), base.mode, base.symbol_rate, pair.build_rms)
    pair.wait_ready = True                             # the data burst: both streams must be up
    c0 = pair.tx(x, {"kind": "data", "seq": seq, "t_proto": 0.0})
    data_log = pair.cur
    lime = pair.st["a"]
    lime_i0 = data_log["rx_index_call"] if r == "a" else data_log["sender_rx_index_call"]
    s_i0 = data_log["sender_rx_index_call"]
    det = await_burst(R, c0, pair.floor[r])
    row = {"seq": seq, "direction": f"{s}2{r}", "detected": det is not None}
    if det is None:
        return row
    start, end, t_seen = det
    w0 = max(0, start - int(LT.LEAD_S * FS), R.rx_epoch)
    y = R.rx(w0, end + int(0.01 * FS))
    t0 = time.perf_counter()
    got = rx_v1.receive(y)
    decode_s = time.perf_counter() - t0 if DECODE_S is None else DECODE_S
    hit = [b for b in got if b["hdr_ok"] and b["header"].seq == seq and b["header"].type == V1.TYPE_DATA]
    row["decoded"] = bool(hit)
    if not hit:
        return row
    ack_h = rx_v1.ack_for_burst(hit[0], source=cs)
    xa, _ = V1.build_burst(ack_h, None, None, V1.BASE_RATE, pair.build_rms)
    R.host_delay(decode_s)                             # the fake spends the decode time in virtual time
    hold = max(0.0, min_ack_delay_s - (R.clock() - t_seen + HOLD_S))      # ACK no earlier than min_ack_delay after the end of the burst (tnc.limits)
    if hold > 0:
        R.host_delay(hold) if R.virtual else time.sleep(hold)
    row["ack_hold_s"] = hold
    pair.wait_ready = False                            # the ACK goes out at once, whatever the sender's stream is doing
    pair.tx(xa, {"kind": "ack", "seq": seq, "t_proto": 0.0})
    ack_log = pair.cur
    pair.wait_ready = True
    row["decode_s"] = decode_s
    # wait until both bursts are over, then measure on the Lime stream
    total = (data_log["burst_s"] + ack_log["burst_s"] + 0.6)
    lime.wait(lime_i0 + int((total + 0.3) * FS))
    n_lime = lime.now()
    t_wait = time.perf_counter()
    while "t_first_write" not in ack_log and not R.virtual and time.perf_counter() - t_wait < 1.0:   # filled by the sender's thread
        time.sleep(0.005)
    ylime = lime.rx(max(lime_i0 - int(0.03 * FS), lime.rx_epoch), n_lime)
    gap, seg = gap_between(ylime, pair.floor["a"])
    lo_idx = max(lime_i0 - int(0.03 * FS), lime.rx_epoch)
    row |= {"gap_s": gap, "n_segments": len(seg), "seg_s": [(g["end"] - g["start"]) / FS for g in seg[:2]], "decode_s": decode_s,
            "seg_dbfs": [float(10 * np.log10(g["level"])) for g in seg[:2]],
            "carrier_gap_s": seg[1].get("carrier_gap_s") if len(seg) > 1 else None,
            "leak_before_burst_s": (seg[1]["start"] - seg[1]["run_start"]) / FS if len(seg) > 1 else None,
            "api_to_first_write_s": ack_log.get("t_first_write", ack_log["t_api"]) - ack_log["t_api"],
            "switch_s": (ack_log["t_tx_active"] - ack_log["t_cmd_taken"]) if "t_tx_active" in ack_log else None,
            "rx_stop_s": (ack_log["t_rx_stopped"] - ack_log["t_cmd_taken"]) if "t_rx_stopped" in ack_log else None}
    if gap is not None:
        row["rest_s"] = gap - HOLD_S - decode_s - (row["api_to_first_write_s"] or 0.0)
        # host clock of the Lime stream: when the first burst ended / the second began (the Lime delivers in chunks of a few ms)
        t_end1, t_start2 = lime.arrival_time(lo_idx + seg[0]["end"]), lime.arrival_time(lo_idx + seg[1]["start"])
        if t_start2 is not None and "t_tx_active" in ack_log:
            row["ack_after_activate_s"] = t_start2 - ack_log["t_tx_active"]        # HackRF as responder: stream active -> ACK on the Lime stream
        if t_end1 is not None and R.name == "hackrf":
            row["hackrf_rx_lag_s"] = R.arrival_time(end) - t_end1 if R.arrival_time(end) else None   # its delivery of the burst end vs the Lime's
        if t_end1 is not None and S.name == "hackrf" and "t_rx_started" in data_log:
            row["hackrf_tx_end_to_rx_start_s"] = data_log["t_rx_started"] - t_end1  # data burst end (Lime stream) -> HackRF RX stream active again
            row["ack_margin_s"] = t_start2 - data_log["t_rx_started"]               # ACK start minus HackRF RX start: < 0, the ACK began before it
    # did the sender still catch the ACK?
    Sst = S
    if not Sst.rx_ready():
        Sst.wait_rx_ready()
    Sst.host_delay(0.2) if Sst.virtual else time.sleep(0.05)
    nS = Sst.now()
    lo = max(s_i0 - int(0.03 * FS), Sst.rx_epoch)
    try:
        ys = Sst.rx(lo, nS)
        ok = [b for b in rx_v1.receive(ys) if b["hdr_ok"] and b["header"].type == V1.TYPE_ACK and b["header"].seq == seq]
        row["ack_caught"] = bool(ok)
    except ValueError:
        row["ack_caught"] = False
    row["sender_epoch_after_call_s"] = (Sst.rx_epoch - s_i0) / FS
    Sst.release(nS)
    R.release(R.now())
    lime.release(n_lime)
    R.host_delay(idle_s) if R.virtual else time.sleep(idle_s)
    return row


def run_turnaround(pair, direction, n, nbytes, cs, idle_s=0.3, log=print, deadline=None, min_ack_delay_s=0.0):
    pair.data_from = "a" if direction == "a2b" else "b"
    rows = []
    for k in range(n):
        if deadline is not None and time.time() > deadline:
            log("  session limit reached")
            break
        rows.append(one_turnaround(pair, k, nbytes, cs, idle_s, min_ack_delay_s))
        r = rows[-1]
        log(f"  {direction} {k:3d} gap {1e3 * r['gap_s']:7.1f} ms  decode {1e3 * r['decode_s']:5.1f}  caught {r.get('ack_caught')}" if r.get("gap_s") is not None
            else f"  {direction} {k:3d} no gap ({r})")
    ok = [r for r in rows if r.get("gap_s") is not None]
    summ = {"direction": direction, "exchanges": n, "measured": len(ok), "detected": sum(r["detected"] for r in rows),
            "decoded": sum(bool(r.get("decoded")) for r in rows), "ack_caught": sum(bool(r.get("ack_caught")) for r in rows),
            "gap_ms": {k: v * 1e3 if isinstance(v, float) else v for k, v in stats([r["gap_s"] for r in ok]).items()}}
    for k in ("decode_s", "api_to_first_write_s", "switch_s", "rx_stop_s", "rest_s", "carrier_gap_s", "leak_before_burst_s", "ack_after_activate_s",
              "hackrf_rx_lag_s", "hackrf_tx_end_to_rx_start_s", "ack_margin_s", "ack_hold_s"):
        summ[k[:-2] + "_ms"] = {a: b * 1e3 if isinstance(b, float) else b for a, b in stats([r.get(k) for r in ok]).items()}
    return rows, summ


# ---------------------------------------------------------------------------------------------------------------- closed loop
def run_cell(pair, direction, snr, dropout, rule, a, out, log=print):
    pair.data_from = "a" if direction == "a2b" else "b"
    pair.impair = RxImpair(None if snr == "native" else float(snr), Dropouts(**dropout) if dropout else None, seed=a.seed)
    pair.bursts.clear()
    opts = design_options()
    ctrl = Olla(opts, base=min((o for o in opts if o.mode == 0), key=lambda o: o.symbol_rate), dropout_rule=rule,
                hi=getattr(a, "margin_hi", 12.0), up=getattr(a, "margin_up", 0.3))      # margin ceiling / attack (task 0052 item 8; defaults = modem.olla)
    link = LT.Link(pair, ctrl, a.burst, pair.build_rms, None, a.callsign, True,
                   log=(lambda r: print(f"  {r['seq']:5d} {r['mode']:24s} cw {r['cw_ok']}/{r['cw_total']} ack {'ok' if r['ack_rx'] else '--'} "
                                        f"margin {r['margin_db']:+.2f}", flush=True)) if a.verbose else None)
    pair.wait_ready = True
    lat = LT.calibrate(link)
    pair.bursts.clear()
    rows = link.run(a.protocol_s, a.max_exchanges, max(1.0, min(a.max_wall, getattr(a, "deadline", float("inf")) - time.time())))
    tag = f"{direction}_snr{snr}_{'drop_' + rule if dropout else 'static'}"
    s = LT.summarize(rows) if rows else {}
    bursts = list(pair.bursts)
    imp = [b["impair"] for b in bursts if "impair" in b and b["impair"].get("eff_snr_db") is not None]
    dropped = [b for b in imp if b["gain_db"] < 0]
    s |= {"cell": tag, "direction": direction, "snr_target": snr, "dropout": dropout, "dropout_rule": rule if dropout else None,
          "burst_bytes": a.burst, "probe_latency_ms": None if lat is None else lat * 1e3, "controller": ctrl.state(),
          "exchange_per": float(np.mean([r["cw_ok"] < r["cw_total"] for r in rows])) if rows else None,
          "native_snr_db": stats([b["native_snr_db"] for b in imp]), "eff_snr_db": stats([b["eff_snr_db"] for b in imp if b["gain_db"] == 0]),
          "bursts_in_dropout": len(dropped), "burst_latency_ms": {k: {x: y * 1e3 if isinstance(y, float) else y for x, y in stats(
              [b["latency_s"] for b in bursts if b["kind"] == k and "latency_s" in b]).items()} for k in ("data", "ack")},
          "wait_receiver_ready_ms": {k: {x: y * 1e3 if isinstance(y, float) else y for x, y in stats(
              [b["wait_receiver_ready_s"] for b in bursts if b["receiver"] == k]).items()} for k in ("lime", "hackrf")}}
    if dropout and rows:
        ing = [r for r in rows if _in_drop(r["t_proto_start_s"], dropout)]
        outg = [r for r in rows if not _in_drop(r["t_proto_start_s"], dropout)]
        s["goodput_in_dropout_kbps"] = LT.summarize(ing)["goodput_protocol_kbps"] if ing else None
        s["goodput_outside_dropout_kbps"] = LT.summarize(outg)["goodput_protocol_kbps"] if outg else None
        s["exchanges_in_dropout"] = len(ing)
    with open(out / f"exchanges_{tag}.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    log(f"{tag}: {len(rows)} exchanges, goodput {s.get('goodput_protocol_kbps', 0):.1f} kbps protocol ({s.get('goodput_wall_kbps', 0):.2f} wall), "
        f"cw PER {s.get('codeword_per')}, no-feedback {s.get('no_feedback_fraction')}, wall/exchange {s.get('wall_per_exchange_ms', 0):.0f} ms, "
        f"eff SNR {s['eff_snr_db'].get('median')}")
    return s


def _in_drop(t, d):
    return t >= d["start_s"] and (t - d["start_s"]) % d["period_s"] < d["duration_s"]


# ---------------------------------------------------------------------------------------------------------------- set-up
def hw_settings(a):
    from bench import operating_point as OP
    from sounder import hackrf as HR
    if a.lime_dbm > -10.0 or a.hackrf_dbm > -10.0:
        raise SystemExit("conducted bench limit: both transmitters at most -10 dBm")
    lt = OP.load_table()
    # the table is referred to the antenna port of the "antenna" path: no switch here, so ask for the Lime level through its loss
    lime = OP.settings_for(a.lime_dbm - OP.path_loss_db(lt, "antenna"), lt, path="antenna")
    ht = HR.load_table()
    rows = [r for r in ht["rows"] if (a.hackrf_amp or not r["amp"]) and r["vga"] <= a.hackrf_max_vga]
    hrf = HR.settings_for(a.hackrf_dbm, table={**ht, "rows": rows})
    return lime, hrf


def build_fake(a):
    bus = TS.FakeBus()
    var = 10 ** (-12 / 10) * (FS / 34e3) / 10 ** (a.fake_native_snr / 10)
    lime = TS.FakeStation(bus, "lime", var, tx_delay_s=0.012, coupling_db=66.0, seed=1)
    hrf = TS.FakeStation(bus, "hackrf", var, tx_delay_s=a.fake_hackrf_tx_ms / 1e3, half_duplex=True, tail_s=a.fake_tail_ms / 1e3,
                         rx_restart_s=a.fake_restart_ms / 1e3, chunk_s=a.fake_chunk_ms / 1e3, seed=2)
    hrf.name = "hackrf"
    lime.name, hrf.name = "lime", "hackrf"
    return TS.StationPair(lime, hrf, build_rms=-12.0), {"fake": True}


def build_hw(a):
    lime_s, hrf_s = a.onair_settings if getattr(a, "onair_settings", None) else hw_settings(a)
    print(f"Lime TX gain {lime_s['gain']}, {lime_s['rms_dbfs']} dBFS ({lime_s['lime_dbm']:.1f} dBm at the port); HackRF TX VGA {hrf_s['vga']} "
          f"AMP {hrf_s['amp']}, {hrf_s['rms_dbfs']} dBFS ({hrf_s['antenna_dbm']} dBm)", flush=True)
    lna, vga = (float(v) for v in a.hackrf_rx.split("/"))
    lime = TS.LimeStation(lime_s["gain"], lime_s["rms_dbfs"], a.lime_rx_gain, freq=a.freq)
    hrf = None
    try:
        hrf = TS.HackRfStation(hrf_s["vga"], hrf_s["amp"], hrf_s["rms_dbfs"], {"LNA": lna, "VGA": vga, "AMP": 0.0},
                               rx_factor=a.hackrf_rx_factor, tx_interp=a.hackrf_tx_interp, freq=a.freq)
        lime.start()
        hrf.start()
    except BaseException:
        if hrf is not None:
            hrf.close()
        try:
            lime.mute()
        except Exception:  # noqa: BLE001
            pass
        lime.close()
        raise
    pair = TS.StationPair(lime, hrf, build_rms=lime_s["rms_dbfs"])
    return pair, {"lime_tx": lime_s | {"table_row": None}, "hackrf_tx": hrf_s | {"table_row": None}, "lime_rx_gain": a.lime_rx_gain,
                  "hackrf_rx": a.hackrf_rx, "hackrf_tx_interp": a.hackrf_tx_interp, "hackrf_rx_factor": a.hackrf_rx_factor}


def calibrate_floors(pair):
    pair.sigma2, pair.floor = {}, {}
    for k, st in pair.st.items():
        pair.sigma2[k], pair.floor[k] = TS.measure_noise(st, 1.0)
    return {k: {"sigma2_inband_dbfs": 10 * np.log10(v), "floor_fullband_dbfs": 10 * np.log10(pair.floor[k])} for k, v in pair.sigma2.items()}


def parse_dropout(s):
    if not s:
        return None
    v = [float(x) for x in s.split(",")]
    return {"duration_s": v[0], "period_s": v[1], "depth_db": v[2], "start_s": v[3] if len(v) > 3 else 10.0, "ramp_s": 0.0}


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m analysis.two_station_loop", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--fake", action="store_true", help="software pair, no hardware")
    p.add_argument("--conducted", action="store_true", help="hardware: both stations transmit into the cabled combiner bench")
    p.add_argument("--transmit", action="store_true", help="ON AIR (task 0044 item 5): both radios on this PC, direct path, all gates of "
                   "analysis.two_station_onair; exclusive with --conducted and --fake")
    p.add_argument("--path", choices=["direct"], default="direct", help="on air: Lime TX -> Homemade1 -> antenna (the only path)")
    p.add_argument("--freq", type=float, default=C.CENTER_FREQ, help="centre frequency, Hz (on air: 2 m data segment)")
    p.add_argument("--power-dbm", type=float, help="on air: power at the antenna port of both stations (default -10, at most 0); "
                   "--lime-dbm / --hackrf-dbm override one")
    p.add_argument("--log", type=Path, help="on-air run log (default logs/onair.jsonl)")
    g = p.add_argument_group("listen-before-talk (on air, always on)")
    g.add_argument("--lbt-seconds", type=float, default=45.0, help="30-60 s")
    g.add_argument("--lbt-device", choices=["rtlsdr", "hackrf", "manual"], default="rtlsdr")
    g.add_argument("--lbt-gain", type=float, default=49.6)
    g.add_argument("--lbt-max-threshold-dbm", type=float, default=LBT.DEFAULT_MAX_THRESHOLD_DBM)
    g.add_argument("--lbt-allow-uncalibrated", action="store_true")
    g.add_argument("--lbt-calibration", type=Path)
    g.add_argument("--lbt-manual-confirmed", metavar="TEXT")
    g.add_argument("--lbt-manual-wait", type=float, default=LBT.MANUAL_MIN_WAIT_S)
    p.add_argument("--smoke", action="store_true", help="hardware: noise floors, one burst each way, 3 exchanges each way")
    p.add_argument("--turnaround", action="store_true")
    p.add_argument("--loop", action="store_true")
    p.add_argument("--min-ack-delay-ms", type=float, default=0.0, help="responder holds its ACK until this long after the end of the data burst "
                   "(tnc.limits.min_ack_delay_s; 45 for a HackRF data sender, default 0 = ACK at once)")
    p.add_argument("--exchanges", type=int, default=30, help="turn-around exchanges per direction")
    p.add_argument("--directions", default="a2b,b2a")
    p.add_argument("--snr", default="native", help="target SNR in 34 kHz, comma list, 'native' = nothing added")
    p.add_argument("--dropout", help="DURATION,PERIOD,DEPTH[,START] seconds / dB in protocol time, e.g. 3,30,30")
    p.add_argument("--rules", default="none", help="modem.olla dropout_rule list (used with --dropout)")
    p.add_argument("--margin-hi", type=float, default=12.0, help="ceiling of the rate controller's margin in dB (modem.olla hi; default 12; the margin ceiling test of docs/field-day-plan.md uses 4)")
    p.add_argument("--margin-up", type=float, default=0.3, help="margin step per failed codeword in dB (modem.olla up; default 0.3)")
    p.add_argument("--burst", type=int, default=2048)
    p.add_argument("--payload-bytes", type=int, default=60, help="turn-around data burst")
    p.add_argument("--protocol-s", type=float, default=30.0)
    p.add_argument("--max-exchanges", type=int)
    p.add_argument("--max-wall", type=float, default=150.0, help="wall-clock limit per loop cell, s")
    p.add_argument("--session-max", type=float, default=600.0, help="wall-clock limit of the whole session, s")
    p.add_argument("--lime-dbm", type=float, help="conducted default -20, on air --power-dbm")
    p.add_argument("--hackrf-dbm", type=float, help="conducted default -35, on air --power-dbm")
    p.add_argument("--hackrf-max-vga", type=float, help="conducted default 30, on air 47 (table limit)")
    p.add_argument("--hackrf-amp", action="store_true", help="allow the HackRF TX amplifier (default off)")
    p.add_argument("--lime-rx-gain", type=float, default=50.0)
    p.add_argument("--hackrf-rx", default="32/20", help="LNA/VGA, AMP off")
    p.add_argument("--hackrf-tx-interp", type=int, default=13, help="HackRF TX device rate = this x 226.4 kS/s (13: the spur-checked default)")
    p.add_argument("--hackrf-rx-factor", type=int, default=9, help="HackRF RX device rate = this x 226.4 kS/s (9: 2.0376 MS/s, 64 ms per USB transfer)")
    p.add_argument("--callsign", default="OE3TEC")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--fake-native-snr", type=float, default=100.0)
    p.add_argument("--fake-hackrf-tx-ms", type=float, default=20.0)
    p.add_argument("--fake-tail-ms", type=float, default=50.0)
    p.add_argument("--fake-restart-ms", type=float, default=5.6)
    p.add_argument("--fake-chunk-ms", type=float, default=64.3)
    p.add_argument("--verbose", action="store_true")
    p.add_argument("--out", type=Path)
    a = p.parse_args(argv)
    if not (a.turnaround or a.loop or a.smoke):
        p.error("one of --smoke, --turnaround, --loop")
    if a.transmit and (a.conducted or a.fake):
        p.error("--transmit (on air) cannot be combined with --conducted or --fake")
    if not (a.fake or a.conducted or a.transmit):
        p.error("hardware runs transmit: pass --conducted (combiner bench, no antenna), --transmit (on air) or use --fake")
    if a.transmit:
        base = DEFAULT_ONAIR_DBM if a.power_dbm is None else a.power_dbm
        a.lime_dbm = base if a.lime_dbm is None else a.lime_dbm
        a.hackrf_dbm = base if a.hackrf_dbm is None else a.hackrf_dbm
        a.hackrf_max_vga = 47.0 if a.hackrf_max_vga is None else a.hackrf_max_vga
    else:
        a.lime_dbm = -20.0 if a.lime_dbm is None else a.lime_dbm
        a.hackrf_dbm = -35.0 if a.hackrf_dbm is None else a.hackrf_dbm
        a.hackrf_max_vga = 30.0 if a.hackrf_max_vga is None else a.hackrf_max_vga
    guard = contextlib.nullcontext()
    if a.transmit:
        from . import two_station_onair as OA          # gates first: SystemExit before the output folder, a device or anything exists
        a.onair_settings_all = OA.check_gates(a)
        a.onair_settings = (a.onair_settings_all["lime"], a.onair_settings_all["hackrf"])
        guard = OA.OnAir(a, a.onair_settings_all)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = a.out or REPO / "analysis" / "results" / f"two_station_{stamp}"
    with guard as run:
        out.mkdir(parents=True, exist_ok=True)
        t_session = time.time()
        a.deadline = t_session + a.session_max         # whole session, also inside a turn-around series or a loop cell
        pair, setup = build_fake(a) if a.fake else build_hw(a)
        if run is not None:
            run.attach(pair)
        summary = {"created": stamp, "args": {k: str(v) for k, v in vars(a).items()}, "setup": setup, "turnaround": [], "cells": []}
        dirs = a.directions.split(",")
        try:
            summary["noise"] = calibrate_floors(pair)
            print("noise floors:", json.dumps(summary["noise"]), flush=True)
            if a.smoke:
                for d in dirs:
                    rows, s = run_turnaround(pair, d, 3, a.payload_bytes, a.callsign, deadline=a.deadline,
                                          min_ack_delay_s=a.min_ack_delay_ms / 1000.0)
                    summary["turnaround"].append(s)
                    a2 = argparse.Namespace(**vars(a) | {"protocol_s": 4.0, "max_exchanges": 4, "max_wall": 60.0, "verbose": True})
                    summary["cells"].append(run_cell(pair, d, "native", None, "none", a2, out))
            if a.turnaround:
                for d in dirs:
                    rows, s = run_turnaround(pair, d, a.exchanges, a.payload_bytes, a.callsign, deadline=a.deadline,
                                          min_ack_delay_s=a.min_ack_delay_ms / 1000.0)
                    summary["turnaround"].append(s)
                    with open(out / f"turnaround_{d}.csv", "w", newline="") as fh:
                        keys = sorted({k for r in rows for k in r})
                        w = csv.DictWriter(fh, keys)
                        w.writeheader()
                        w.writerows(rows)
                    print(json.dumps(s), flush=True)
                    (out / "summary.json").write_text(json.dumps(summary, indent=1, default=float))
            if a.loop:
                drop = parse_dropout(a.dropout)
                for d in dirs:
                    for snr in a.snr.split(","):
                        for rule in (a.rules.split(",") if drop else ["none"]):
                            if time.time() > a.deadline:
                                print("session limit reached", flush=True)
                                break
                            summary["cells"].append(run_cell(pair, d, snr, drop, rule, a, out))
                            (out / "summary.json").write_text(json.dumps(summary, indent=1, default=float))
            summary["info"] = pair.info()
        finally:
            pair.stop() if hasattr(pair, "stop") else None
            pair.close()
            (out / "summary.json").write_text(json.dumps(summary, indent=1, default=float))
    print("results in", out)
    return summary


if __name__ == "__main__":
    main()

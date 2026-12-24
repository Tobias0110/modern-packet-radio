# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Step (b) of task 0053 item 2: echo tests with an energy detector (no decode). The Lime RX is the observer in both directions (one clock).

    python3 -m bench.latency_echo --direction b1 --reps 30                                   dry run (plan only)
    python3 -m bench.latency_echo --transmit --conducted --direction both --reps 30 --raw /tmp/latency_raw
    python3 -m bench.latency_echo --fake --direction both --reps 5                           software pair, no hardware

b1  The Lime sends a burst (initiator); the HackRF (responder) polls its RX in 1 ms blocks, and when it has seen the burst rise and fall
    (power above the threshold, then `hold` of quiet) it starts its own burst at once. Observer: the Lime RX, which hears its own burst through
    the on-board coupling (about 66 dB) and the HackRF burst through the splitter (32.8 dB).
b2  The HackRF is the initiator; the Lime (responder) detects its burst in its RX and answers with its TX; observer: the same Lime RX.
Measured on the observer's sample clock (strong edges of the shared energy detector, bench.latency_common.Detector, half-level):
    turnaround_s            end of the initiator burst -> start of the responder burst proper
    turnaround_carrier_s    end of the initiator burst -> start of the responder's carrier run (HackRF: LO leakage before its burst)
    turnaround_excl_hold_s  turnaround_s minus the detector hold time (the responder waits for `hold` of quiet before it reacts)
    init_api_to_rf_s        initiator's send() call -> its burst proper (upper bound, the index is read just before the call)
    resp_api_to_rf_s        responder's send() call -> its burst proper
    resp_react_s            host time between the responder's detection of the fall and its send() call (Python overhead)
    resp_tx_s_burst_s       duration of the responder's burst proper (check)
The bursts are frame v1 bursts of the base mode with the callsign in the header (energy only; nothing is decoded). The responder threshold is
set automatically half-way (in dB, 6 dB below the expected burst level) so that it ignores the HackRF's carrier leakage; `--resp-thr-db` overrides.
Rules: --transmit needs --conducted; both radios are opened at the lowest gain; the HackRF TX stream is closed after every burst (HackRfStation);
everything is muted and closed in a finally block (StationPair.close).
"""
import argparse
import sys

import numpy as np

from . import latency_common as LC

FS = LC.FS


# ---------------------------------------------------------------------------------------------------------------- logic (stations: sounder.two_station interface)
def listen_and_answer(resp, det, floor, burst, deadline_s=3.0, p_start=None, answer=True, tag=None, keep_from=None):
    """Poll resp's RX in det.block_s blocks from p_start; on 'fall' start `burst` (resp.send). Returns a dict: found, i_rise, i_fall (resp's own
    sample index of the block that completed the hold), t_fall / t_send (resp.clock()), log (the send log of the station)."""
    blk = det.block
    p = max(resp.now() if p_start is None else p_start, resp.rx_epoch)
    sd = LC.StreamDetector(det, floor)
    out = {"found": False, "i_rise": None}
    t_end = resp.clock() + deadline_s
    while resp.clock() < t_end:
        resp.wait(p + blk)
        n = resp.now()
        while p + blk <= n:
            y = resp.rx(p, p + blk)
            ev = sd.push(float(np.mean(np.abs(y) ** 2)))
            if ev == "rise":
                out["i_rise"] = p
            elif ev == "fall":
                out.update(found=True, i_fall=p + blk, t_fall=resp.clock())
                if answer:
                    log = {}
                    resp.send(burst, tag or {"kind": "echo"}, log)
                    out.update(t_send=resp.clock(), log=log)
                return out
            p += blk
            if (p // blk) % 200 == 0:
                resp.release(p if keep_from is None else min(p, keep_from))
    return out


def pick_pair(segs, c0):
    """(initiator segment, responder segment) of the observer's detections: the first burst starting at or after c0 and the next one."""
    segs = [s for s in segs if s["start"] >= c0]
    return (segs[0], segs[1]) if len(segs) >= 2 else (segs[0] if segs else None, None)


def echo_once(init, resp, obs, b_init, b_resp, det_resp, floor_resp, det_obs, floor_obs, observe_s=1.2, answer_deadline_s=3.0, seq=0):
    """One exchange; returns (row, observer window or None)."""
    c0 = obs.now()
    p_resp = max(resp.now(), resp.rx_epoch)
    ilog = {}
    init.send(b_init, {"kind": "data", "seq": seq}, ilog)
    row = {"seq": seq, "initiator": init.name, "responder": resp.name}
    # when the responder is also the observer (b2), its buffer must keep the observer window from c0 on
    r = listen_and_answer(resp, det_resp, floor_resp, b_resp, answer_deadline_s, p_start=p_resp, tag={"kind": "ack", "seq": seq},
                          keep_from=c0 if resp is obs else None)
    row["responder_detected"] = r["found"]
    if not r["found"]:
        return row, None
    # observer index at the moment of the answer: read after the call, the call itself takes microseconds (Lime) to ms (HackRF queue)
    c_call = obs.now()
    row["resp_react_s"] = r["t_send"] - r["t_fall"]
    n_end = c0 + int((len(b_init) + len(b_resp)) + observe_s * FS)
    obs.wait(n_end)
    y = obs.rx(c0, n_end)
    segs = det_obs.find(y, floor_obs, offset=c0)
    s1, s2 = pick_pair(segs, c0)
    row["n_segments"] = len(segs)
    if s1 is None or s2 is None:
        row["found"] = False
        return row, y
    row["found"] = True
    row["turnaround_s"] = (s2["start"] - s1["end"]) / FS
    row["turnaround_carrier_s"] = (s2["run_start"] - s1["end"]) / FS
    row["turnaround_excl_hold_s"] = row["turnaround_s"] - det_resp.hold_s
    row["init_api_to_rf_s"] = (s1["start"] - c0) / FS
    row["resp_api_to_rf_s"] = (s2["start"] - (c_call - 0)) / FS      # c_call was read after send() returned: lower bound of the call time
    row["resp_tx_s_burst_s"] = s2["duration_s"]
    row["init_burst_s"] = s1["duration_s"]
    row["init_level_dbfs"] = float(LC.db(s1["level"]))
    row["resp_level_dbfs"] = float(LC.db(s2["level"]))
    return row, y


def settle(init, resp):
    """Both stations ready again (HackRF RX restarts after its burst)."""
    for st in (init, resp):
        st.wait_rx_ready()


def run_echo(init, resp, obs, b_init, b_resp, det_resp, floor_resp, det_obs, floor_obs, reps, gap_s=0.3, raw=None, label="", log=print):
    rows = []
    for k in range(reps):
        row, y = echo_once(init, resp, obs, b_init, b_resp, det_resp, floor_resp, det_obs, floor_obs, seq=k)
        rows.append(row)
        if raw is not None and y is not None:
            LC.to_cf32(raw / f"echo_{label}_{k:03d}.cf32", y)
        settle(init, resp)
        obs.host_delay(gap_s) if obs.virtual else obs.wait(obs.now() + int(gap_s * FS))
        obs.release(obs.now() - int(0.2 * FS))
        if k % 5 == 0:
            log(f"{label} rep {k + 1}/{reps}: " + (f"turnaround {row['turnaround_s'] * 1e3:.1f} ms" if row.get("found") else "no echo"))
    metrics = {}
    names = {"turnaround_s": "end of initiator burst -> start of responder burst proper, observer clock",
             "turnaround_carrier_s": "end of initiator burst -> start of the responder carrier run (leakage before the burst)",
             "turnaround_excl_hold_s": "turnaround_s minus the detector hold time",
             "init_api_to_rf_s": "initiator send() call -> its burst proper at the observer (upper bound)",
             "resp_api_to_rf_s": "responder send() call -> its burst proper at the observer",
             "resp_react_s": "responder: detection of the fall -> send() call (host)"}
    for k, d in names.items():
        metrics[f"{label}_{k}"] = {"values": [r.get(k) for r in rows], "description": d}
    return metrics, rows


# ---------------------------------------------------------------------------------------------------------------- set-up
def auto_thr_db(level_dbm, k_db, floor, margin_db=6.0, lo=8.0, hi=40.0):
    """Responder threshold above its floor: 6 dB below the expected burst (dBFS = dBm - k), clamped to 8-40 dB."""
    return float(np.clip(level_dbm - k_db - float(LC.db(floor)) - margin_db, lo, hi))


def build_fake(a):
    from sounder import two_station as TS
    bus = TS.FakeBus()
    var = 10 ** (-12 / 10) * (FS / 34e3) / 10 ** (100.0 / 10)
    lime = TS.FakeStation(bus, "lime", var, tx_delay_s=0.012, coupling_db=a.fake_coupling_db, seed=1)
    hrf = TS.FakeStation(bus, "hackrf", var, tx_delay_s=a.fake_hackrf_tx_ms / 1e3, half_duplex=True, tail_s=0.05, rx_restart_s=0.0056,
                         chunk_s=a.fake_chunk_ms / 1e3, seed=2)
    lime.tx_rms_dbfs = hrf.tx_rms_dbfs = -12.0
    return TS.StationPair(lime, hrf, "a"), {"fake": True}


def build_parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    LC.add_common_args(p, "echo")
    p.add_argument("--direction", choices=["b1", "b2", "both"], default="both", help="b1: HackRF responds; b2: Lime responds")
    p.add_argument("--fake", action="store_true", help="software pair (no hardware, no --transmit needed)")
    p.add_argument("--lime-dbm", type=float, default=-20.0)
    p.add_argument("--hackrf-dbm", type=float, default=-35.0)
    p.add_argument("--hackrf-amp", action="store_true")
    p.add_argument("--lime-rx-gain", type=float, default=50.0)
    p.add_argument("--hackrf-rx", default="32/20", help="LNA/VGA, AMP off")
    p.add_argument("--block-ms", type=float, default=1.0, help="detector block of the responders (a few ms at most)")
    p.add_argument("--obs-block-ms", type=float, default=2.0, help="coarse block of the observer detector (edges are refined to samples)")
    p.add_argument("--hold-ms", type=float, default=3.0)
    p.add_argument("--thr-db", type=float, default=12.0, help="observer threshold above its floor")
    p.add_argument("--resp-thr-db", default="auto", help="responder threshold above its floor, dB, or auto")
    p.add_argument("--payload-bytes", type=int, default=60)
    p.add_argument("--callsign", default="OE3TEC")
    p.add_argument("--gap-s", type=float, default=0.3, help="quiet time between repetitions")
    p.add_argument("--fake-hackrf-tx-ms", type=float, default=20.0)
    p.add_argument("--fake-chunk-ms", type=float, default=0.0)
    p.add_argument("--fake-coupling-db", type=float, default=40.0)
    return p


def directions(a):
    return ["b1", "b2"] if a.direction == "both" else [a.direction]


def main(argv=None):
    a = build_parser().parse_args(argv)
    LC.require_conducted(a)
    det_obs = LC.Detector(block_s=a.obs_block_ms / 1e3, thr_db=a.thr_db, hold_s=a.hold_ms / 1e3)
    if not (a.transmit or a.fake):
        lime_s, hrf_s = LC.station_settings(a.lime_dbm, a.hackrf_dbm, a.hackrf_amp)
        print(f"DRY RUN: {a.reps} exchanges per direction {directions(a)}; Lime TX gain {lime_s['gain']} ({lime_s['lime_dbm']:.1f} dBm), HackRF VGA "
              f"{hrf_s['vga']} AMP {hrf_s['amp']} ({hrf_s['antenna_dbm']} dBm); levels {LC.port_levels(lime_s['lime_dbm'], hrf_s['antenna_dbm'])}")
        if a.raw:
            a.raw.mkdir(parents=True, exist_ok=True)
            LC.to_cf32(a.raw / "echo_burst.cf32", LC.echo_burst(a.callsign, a.payload_bytes, lime_s["rms_dbfs"]))
        return 0
    out = a.out or LC.default_out("echo")
    if a.raw:
        a.raw.mkdir(parents=True, exist_ok=True)
    if a.fake:
        pair, setup = build_fake(a)
        lime_s = {"rms_dbfs": -12.0, "lime_dbm": None}
        hrf_s = {"rms_dbfs": -12.0, "antenna_dbm": None}
        pair.start()
    else:
        lime_s, hrf_s = LC.station_settings(a.lime_dbm, a.hackrf_dbm, a.hackrf_amp)
        pair = LC.build_pair(a, lime_s, hrf_s, a.lime_rx_gain, a.hackrf_rx)
        setup = {"lime_tx": lime_s | {"table_row": None}, "hackrf_tx": hrf_s | {"table_row": None}, "lime_rx_gain": a.lime_rx_gain,
                 "hackrf_rx": a.hackrf_rx, "levels": LC.port_levels(lime_s["lime_dbm"], hrf_s["antenna_dbm"])}
    lime, hrf = pair.st["a"], pair.st["b"]
    metrics, rows_all = {}, {}
    try:
        floors = {s.name: LC.station_floor(s, LC.Detector(block_s=a.block_ms / 1e3), 0.6) for s in (lime, hrf)}
        print("floors (dBFS per sample):", {k: round(float(LC.db(v)), 1) for k, v in floors.items()})
        b_lime = LC.echo_burst(a.callsign, a.payload_bytes, lime_s["rms_dbfs"])
        b_hrf = LC.echo_burst(a.callsign, a.payload_bytes, hrf_s["rms_dbfs"])
        lv = setup.get("levels", {})
        for d in directions(a):
            init, resp, bi, br = (lime, hrf, b_lime, b_hrf) if d == "b1" else (hrf, lime, b_hrf, b_lime)
            if a.resp_thr_db != "auto" or not lv:
                thr = float(a.resp_thr_db) if a.resp_thr_db != "auto" else a.thr_db
            elif d == "b1":
                thr = auto_thr_db(lv["at_hackrf_input_dbm"], LC.HACKRF_RX_K[a.hackrf_rx][0], floors[resp.name])
            else:
                thr = auto_thr_db(lv["at_lime_rx_from_hackrf_dbm"], LC.LIME_RX_K.get(a.lime_rx_gain, (-51.4, 0))[0], floors[resp.name])
            det_resp = LC.Detector(block_s=a.block_ms / 1e3, thr_db=thr, hold_s=a.hold_ms / 1e3)
            print(f"{d}: initiator {init.name}, responder {resp.name} (threshold {thr:.1f} dB above its floor)")
            m, rows = run_echo(init, resp, lime, bi, br, det_resp, floors[resp.name], det_obs, floors["lime"], a.reps, a.gap_s, a.raw, d)
            metrics |= m
            rows_all[d] = rows
            setup[f"resp_thr_db_{d}"] = thr
    finally:
        pair.close()
    LC.write_results(out, "bench.latency_echo", "echo", a, metrics, setup=setup | {"detector_observer": LC.asdict_det(det_obs),
                     "floors_dbfs": {k: float(LC.db(v)) for k, v in floors.items()}}, rows=rows_all)
    print("results in", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

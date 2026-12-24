# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Step (c) of task 0053 item 2: the HackRF's blind time after its own TX, at RF level, without decoding anything.

    python3 -m bench.latency_blind --reps 20                                                 dry run (plan only)
    python3 -m bench.latency_blind --transmit --conducted --reps 20 --raw /tmp/latency_raw
    python3 -m bench.latency_blind --fake --reps 5                                           software pair

The HackRF sends a short burst (frame v1, callsign in the header). At the same time the Lime sends one long train of short tone markers (2 ms,
seeded random gaps of 2-6 ms, one buffer, so the spacing is exact on the Lime's TX clock). After its burst the HackRF restarts its RX; the
first marker it holds in that stream is identified by the interval pattern of the markers it sees (bench.latency_common.match_markers; the gaps
are aperiodic, four markers fix the position), and the Lime RX (the observer, which hears its own train through the on-board coupling and the
HackRF burst through the splitter) gives the time of that marker, and of the end of the HackRF burst, on its own clock.
    blind_s             end of the HackRF burst proper -> first RX sample of the HackRF stream (estimate: if the stream begins inside a marker,
                        the visible part of that marker fixes it to about 0.5 ms, otherwise the middle of the gap before the first complete marker)
    blind_ub_s / blind_lb_s   bounds: start of the first complete marker / end of the last marker before it (width = resolution, at most 6 ms)
    blind_from_carrier_off_s  the same from the end of the HackRF's carrier run (it keeps the carrier on for its tail); None when markers overlap it
    markers_missed      markers between the burst end and the first one the HackRF saw (the cost in ACK time)
When the HackRF sees no unique marker pattern the repetition is logged as missed. Rules as in latency_echo (--transmit needs --conducted, lowest
gain at open, HackRF TX closed after every burst, everything closed in a finally block). The markers carry no callsign: conducted use only.
"""
import argparse
import sys

import numpy as np

from . import latency_common as LC

FS = LC.FS
MARK_S = 0.002


def marker_detector(fs=FS):
    return LC.Detector(block_s=0.0005, thr_db=12.0, hold_s=0.001, min_s=0.001, smooth_s=5e-5, fs=fs)


def markers_in(y, det, floor, mark_s=MARK_S, tol=0.45):
    """Marker detections of a window: (array of complete-marker starts, (start, end) of a partial marker cut by the window start or None)."""
    segs = det.find(y, floor)
    full, partial = [], None
    for s in segs:
        d = s["duration_s"]
        if partial is None and not full and s["run_start"] <= det.block and d < (1 - tol) * mark_s:
            partial = (s["start"], s["end"])
        elif abs(d - mark_s) <= tol * mark_s:
            full.append(s["start"])
    return np.array(full), partial


def first_group(starts_det, max_iv_s=0.0085, min_n=4, n=10, fs=FS):
    """The first run of at least min_n consecutive markers (neighbours closer than mark + max gap: nothing hidden between them), up to n of them."""
    d = np.asarray(starts_det, float)
    cut = [0] + [i + 1 for i in range(len(d) - 1) if (d[i + 1] - d[i]) / fs > max_iv_s] + [len(d)]
    for a, b in zip(cut[:-1], cut[1:]):
        if b - a >= min_n:
            return d[a:min(b, a + n)]
    return None


def analyse_rep(y_obs, c0, y_h, det, floor_obs, floor_h, starts, burst_min_s=0.03, fs=FS):
    """Pure analysis of one repetition. y_obs: observer window starting at index c0; y_h: HackRF stream from its restart (own clock, index 0)."""
    row = {"found": False}
    so = det.find(y_obs, floor_obs, offset=c0)
    burst = [s for s in so if s["duration_s"] >= burst_min_s]
    marks = [s["start"] for s in so if abs(s["duration_s"] - MARK_S) <= 0.45 * MARK_S]
    if not burst or len(marks) < 4:
        row["why"] = "observer: no HackRF burst or too few markers"
        return row
    b = burst[0]
    first = first_group(marks, fs=fs)        # markers under the HackRF burst are hidden: use a run of consecutive ones
    if first is None:
        row["why"] = "observer: no run of 4 consecutive markers"
        return row
    m0 = LC.match_markers(first, starts, fs=fs)
    if m0 is None:
        row["why"] = "observer: markers not matched"
        return row
    k0 = m0[0]
    i0 = float(np.median(first - starts[k0:k0 + len(first)]))
    full, part = markers_in(y_h, det, floor_h)
    grp = first_group(full, fs=fs, n=8)
    if grp is None:
        row["why"] = f"HackRF: no run of 4 consecutive complete markers after its restart ({len(full)} seen)"
        return row
    m = LC.match_markers(grp, starts, fs=fs)
    if m is None:
        row["why"] = "HackRF: marker pattern not matched"
        return row
    k = m[0]
    if grp[0] != full[0]:
        row["why"] = "HackRF: its first complete marker is not part of a consecutive run (dropouts)"
        return row
    t_k = i0 + starts[k]                                       # start of the first complete marker, observer index
    t_prev_end = i0 + starts[k - 1] + int(MARK_S * fs) if k > 0 else None
    if part is not None and t_prev_end is not None:
        est = t_prev_end - (part[1] - part[0])                 # the stream began inside marker k-1: only its tail was visible
    elif t_prev_end is not None:
        est = 0.5 * (t_prev_end + t_k)
    else:
        est = t_k
    row |= {"found": True, "first_marker": int(k), "marker_match_err_s": float(m[1]), "blind_s": (est - b["end"]) / fs,
            "blind_ub_s": (t_k - b["end"]) / fs, "blind_lb_s": None if t_prev_end is None else (t_prev_end - b["end"]) / fs,
            "partial_marker_seen": part is not None, "burst_s": b["duration_s"], "carrier_after_burst_s": (b["run_end"] - b["end"]) / fs}
    overlap = any(b["end"] < s <= b["run_end"] + 2 for s in marks)
    row["blind_from_carrier_off_s"] = None if overlap else (est - b["run_end"]) / fs
    row["markers_missed"] = int(sum(1 for s in marks if b["end"] <= s < est))
    return row


def run_blind(lime, hrf, train, starts, b_hrf, det, floor_lime, floor_hrf, reps, train_s, gap_s=0.4, raw=None, log=print):
    rows = []
    for k in range(reps):
        hrf.wait_rx_ready()
        c0 = lime.now()
        lime.send(train, {"kind": "marker"}, {})
        hrf.send(b_hrf, {"kind": "data", "seq": k}, {})
        n_end = c0 + int((train_s + 0.5) * FS)
        lime.wait(n_end)
        hrf.wait_rx_ready()
        y_obs = lime.rx(c0, c0 + int((train_s + 0.4) * FS))
        e, n = hrf.rx_epoch, hrf.now()
        y_h = hrf.rx(e, n)
        row = analyse_rep(y_obs, c0, y_h, det, floor_lime, floor_hrf, starts)
        row["seq"] = k
        rows.append(row)
        if raw is not None:
            LC.to_cf32(raw / f"blind_obs_{k:03d}.cf32", y_obs)
            LC.to_cf32(raw / f"blind_hackrf_{k:03d}.cf32", y_h)
        lime.release(lime.now() - int(0.2 * FS))
        hrf.release(n)
        if lime.virtual:
            lime.host_delay(gap_s)
        else:
            lime.wait(lime.now() + int(gap_s * FS))
        if k % 5 == 0:
            if row["found"]:
                log(f"rep {k + 1}/{reps}: blind {row['blind_s'] * 1e3:.1f} ms (bounds {row['blind_lb_s'] * 1e3 if row['blind_lb_s'] is not None else float('nan'):.1f}"
                    f"..{row['blind_ub_s'] * 1e3:.1f} ms)")
            else:
                log(f"rep {k + 1}/{reps}: {row.get('why', '?')}")
    names = {"blind_s": "end of the HackRF burst proper -> first sample of its restarted RX stream (estimate)",
             "blind_ub_s": "same, upper bound (first complete marker)", "blind_lb_s": "same, lower bound",
             "blind_from_carrier_off_s": "end of the HackRF carrier run -> first RX sample",
             "markers_missed": "markers lost between burst end and RX restart", "carrier_after_burst_s": "HackRF carrier on after its burst proper"}
    metrics = {f"hackrf_{k}": {"values": [r.get(k) for r in rows], "description": d, "unit": "count" if k == "markers_missed" else "s"}
               for k, d in names.items()}
    return metrics, rows


def build_parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    LC.add_common_args(p, "blind")
    p.add_argument("--fake", action="store_true")
    p.add_argument("--lime-dbm", type=float, default=-20.0)
    p.add_argument("--hackrf-dbm", type=float, default=-35.0)
    p.add_argument("--hackrf-amp", action="store_true")
    p.add_argument("--lime-rx-gain", type=float, default=50.0)
    p.add_argument("--hackrf-rx", default="32/20")
    p.add_argument("--train-s", type=float, default=1.8, help="length of the marker train; must reach past the HackRF burst, its tail and the RX restart")
    p.add_argument("--payload-bytes", type=int, default=20)
    p.add_argument("--callsign", default="OE3TEC")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--gap-s", type=float, default=0.4)
    p.add_argument("--fake-hackrf-tx-ms", type=float, default=20.0)
    p.add_argument("--fake-chunk-ms", type=float, default=0.0)
    p.add_argument("--fake-coupling-db", type=float, default=40.0)
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    LC.require_conducted(a)
    if not (a.transmit or a.fake):
        lime_s, hrf_s = LC.station_settings(a.lime_dbm, a.hackrf_dbm, a.hackrf_amp)
        train, starts, _ = LC.marker_train(a.train_s, lime_s["rms_dbfs"], MARK_S, seed=a.seed)
        print(f"DRY RUN: {a.reps} repetitions; marker train {a.train_s:g} s with {len(starts)} markers of {MARK_S * 1e3:g} ms; Lime TX gain {lime_s['gain']} "
              f"({lime_s['lime_dbm']:.1f} dBm), HackRF VGA {hrf_s['vga']} AMP {hrf_s['amp']} ({hrf_s['antenna_dbm']} dBm); levels "
              f"{LC.port_levels(lime_s['lime_dbm'], hrf_s['antenna_dbm'])}")
        if a.raw:
            a.raw.mkdir(parents=True, exist_ok=True)
            LC.to_cf32(a.raw / "marker_train.cf32", train)
        return 0
    from . import latency_echo as LE
    out = a.out or LC.default_out("blind")
    if a.raw:
        a.raw.mkdir(parents=True, exist_ok=True)
    if a.fake:
        pair, setup = LE.build_fake(a)
        lime_s, hrf_s = {"rms_dbfs": -12.0, "lime_dbm": None}, {"rms_dbfs": -12.0, "antenna_dbm": None}
        pair.start()
    else:
        lime_s, hrf_s = LC.station_settings(a.lime_dbm, a.hackrf_dbm, a.hackrf_amp)
        pair = LC.build_pair(a, lime_s, hrf_s, a.lime_rx_gain, a.hackrf_rx)
        setup = {"lime_tx": lime_s | {"table_row": None}, "hackrf_tx": hrf_s | {"table_row": None}, "lime_rx_gain": a.lime_rx_gain,
                 "hackrf_rx": a.hackrf_rx, "levels": LC.port_levels(lime_s["lime_dbm"], hrf_s["antenna_dbm"])}
    lime, hrf = pair.st["a"], pair.st["b"]
    det = marker_detector()
    try:
        fl = LC.station_floor(lime, det, 0.6)
        fh = LC.station_floor(hrf, det, 0.6)
        print(f"floors: Lime {LC.db(fl):.1f} dBFS, HackRF {LC.db(fh):.1f} dBFS per sample")
        train, starts, _ = LC.marker_train(a.train_s, lime_s["rms_dbfs"], MARK_S, seed=a.seed)
        b_hrf = LC.echo_burst(a.callsign, a.payload_bytes, hrf_s["rms_dbfs"])
        metrics, rows = run_blind(lime, hrf, train, starts, b_hrf, det, fl, fh, a.reps, a.train_s, a.gap_s, a.raw)
    finally:
        pair.close()
    LC.write_results(out, "bench.latency_blind", "blind", a, metrics,
                     setup=setup | {"detector": LC.asdict_det(det), "floors_dbfs": [float(LC.db(fl)), float(LC.db(fh))], "n_markers": len(starts),
                                    "missed": sum(1 for r in rows if not r["found"])}, rows=rows)
    print("results in", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

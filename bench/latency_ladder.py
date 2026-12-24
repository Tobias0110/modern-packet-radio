# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Step (d) of task 0053 item 2: the known-level ladder for the test excerpts (item 7): Lime TX gain steps, all 11 modes of the ladder, the 3 symbol
rates, recorded by the HackRF RX at 226.4 kS/s (analysis.record --device hackrf, no decode here).

    python3 -m bench.latency_ladder --raw /tmp/latency_raw                              dry run: the plan, the commands, the durations
    python3 -m bench.latency_ladder --transmit --conducted --raw /tmp/latency_raw

Per gain step two processes run at once (as bench.combiner_c4 lime_to_hackrf): the HackRF recorder (analysis.record) and the Lime transmitter
(sounder.loopback --conducted --no-switch --frame v1 --payload-mode ladder: frame v1 bursts, callsign in every header, lowest gain first, TX
stopped and muted at the end by the tool itself). The HackRF RX gain pair comes from the C4 table (`bench.latency_common.HACKRF_RX_K`): the most
sensitive pair that keeps the burst RMS at most -16 dBFS (64-QAM peak 8.7 dB below full scale); the level at the HackRF input is the Lime table level
minus the measured path (Lime TX -> output 1 -> pad A -> common, 32.7 dB, bench/combiner_paths.json). After each step the recording is read once and
the bursts are found with the shared energy detector: their level in dBFS and dBm (with the C4 k factor), the number found against the number sent,
the peak. results.json holds these rows (the plan and the check, small); the recordings stay in --raw (cf32 + SigMF metadata, not committed).
The recordings are the input of tools/make_excerpts.py (task 0053 item 7).
"""
import argparse
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

from sounder import frame_v1 as V1

from . import latency_common as LC

FS = LC.FS
RATES = (28300, 14150, 7080)
DEFAULT_GAINS = "0,10,20,30,40,50"
MAX_LIME_GAIN = 50.0           # about -10 dBm at the port, the conducted bench limit


def ladder_burst_times(payload_bytes, rates=RATES, rms=-12.0, callsign="OE3TEC"):
    """Duration (s) of every (mode name, rate) burst of one ladder cycle."""
    out = []
    hdr = V1.Header(source=callsign, dest=V1.BROADCAST)
    for mode, rate in V1.ladder_schedule(rates):
        x, _ = V1.build_burst(hdr, V1.test_payload(0, payload_bytes), mode, rate, rms)
        out.append((V1.fec.MODES[mode]["name"], float(rate), len(x) / FS))
    return out


def cycle_seconds(times, bursts_per_mode, gap_s):
    return sum(t + gap_s for _, _, t in times) * bursts_per_mode


def plan_steps(gains, hackrf_rx_override=None):
    """One row per Lime TX gain: level at the HackRF input and the HackRF RX gain pair (None if even 16/16 is too hot or the step is refused)."""
    rows = []
    for g in gains:
        dbm = LC.lime_table_dbm(g)
        lv = LC.port_levels(dbm)
        row = {"lime_gain": g, "lime_dbm": dbm, "at_hackrf_dbm": lv["at_hackrf_input_dbm"], "hackrf_input_margin_db": lv["hackrf_input_margin_db"]}
        if g > MAX_LIME_GAIN:
            row["refused"] = f"gain above {MAX_LIME_GAIN:g} (conducted bench limit about -10 dBm)"
        elif lv["hackrf_input_margin_db"] < 20.0:
            row["refused"] = "less than 20 dB below the HackRF input limit"
        else:
            pick = LC.pick_hackrf_rx(lv["at_hackrf_input_dbm"], max_rms_dbfs=LC.LADDER_MAX_RMS_DBFS) if not hackrf_rx_override else None
            if hackrf_rx_override:
                k, fl = LC.HACKRF_RX_K[hackrf_rx_override]
                pick = (hackrf_rx_override, k, fl, lv["at_hackrf_input_dbm"] - k)
            if pick is None:
                row["refused"] = "no HackRF RX gain pair keeps the burst below -16 dBFS"
            else:
                name, k, fl, rms = pick
                row |= {"hackrf_rx": name, "k_db": k, "floor_dbm_34k": fl, "expected_rms_dbfs": rms, "expected_snr_34k_db": lv["at_hackrf_input_dbm"] - fl}
        rows.append(row)
    return rows


def analyse_recording(path, k_db, expected_bursts, det=None, fs=FS, signal_offset_hz=-75e3, bw_hz=40e3, floor_pct=10.0, skip_s=1.0):
    """Bursts of a HackRF recording (cf32 as written by analysis.record): count, median level (dBFS, dBm), peak, floor.
    The recorder is tuned +75 kHz off, so the bursts sit at signal_offset_hz and the HackRF DC spike (about -27 dBFS) at 0 Hz: the signal is
    shifted to 0 Hz with the DC removed (analysis.sync.to_baseband) and low-passed to bw_hz before the energy detector (bench 2026-11-04: on the
    raw wideband power the DC spike was the floor and no burst was found). The ladder runs at about 90 % duty, so the floor is a low percentile of
    the block powers, not the median. The first skip_s (HackRF stream start, zero blocks) and the last 0.2 s are not looked at.
    level / floor are per sample in the bw_hz band; the burst (34 kHz occupied) loses well under 0.1 dB in it."""
    from scipy.signal import firwin, lfilter

    from analysis import sync
    det = det or LC.Detector(block_s=0.002, thr_db=12.0, hold_s=0.004, min_s=0.02)
    raw = np.fromfile(path, np.complex64)
    raw = raw[int(skip_s * fs):len(raw) - int(0.2 * fs)]
    peak = float(np.abs(raw).max()) if len(raw) else 0.0
    y, _ = sync.to_baseband(raw, fs, signal_offset_hz, V1.PAYLOAD_RATES[0], int(round(fs / V1.PAYLOAD_RATES[0])))
    h = firwin(129, bw_hz / 2, fs=fs)
    y = lfilter(h, 1.0, y)[64:]
    p = det.block_power(y)
    floor = float(np.percentile(p, floor_pct)) if len(p) else float("nan")
    segs = det.find(y, floor)
    lv = [float(LC.db(s["level"])) for s in segs]
    out = {"samples": int(len(raw)), "floor_dbfs": float(LC.db(floor)), "floor_band_hz": bw_hz, "n_bursts_found": len(segs),
           "n_bursts_expected_min": expected_bursts, "peak_dbfs": float(20 * np.log10(peak + 1e-12)), "clipped": bool(peak > 0.95)}
    if lv:
        med = float(np.median(lv))
        out |= {"level_dbfs_median": med, "level_dbfs_min": min(lv), "level_dbfs_max": max(lv), "level_dbm_median": med + k_db,
                "snr_34k_db_est": med - float(LC.db(floor)) - float(10 * np.log10(bw_hz / 34e3))}
    return out


HACKRF_DEVICE_RATE = 2037600.0      # 9 x 226.4 kS/s, the rate analysis.record picks for the HackRF


def decimate_recording(src, dst, fs_out=FS, chunk=1 << 19):
    """Decimate a device-rate cf32 recording of analysis.record (src.cf32 + .sigmf-meta) to fs_out with the recorder's own filter
    (analysis.record.Decimator, firwin(24 d + 1, 0.8 / d)), write dst.cf32 + .sigmf-meta and delete the device-rate file (it is large)."""
    from scipy.signal import firwin

    from analysis.record import Decimator
    src, dst = Path(src), Path(dst)
    meta = json.loads(src.with_suffix(".sigmf-meta").read_text())
    g = meta["global"]
    d = int(round(g["core:sample_rate"] / fs_out))
    if abs(g["core:sample_rate"] / d - fs_out) > 1e-6 * fs_out:
        raise ValueError(f"{src}: rate {g['core:sample_rate']} is not a multiple of {fs_out}")
    x = np.memmap(src.with_suffix(".cf32"), np.complex64, "r")
    dec = Decimator(firwin(24 * d + 1, 0.8 / d), d)
    with open(dst.with_suffix(".cf32"), "wb") as fh:
        for i in range(0, len(x), chunk):
            dec(np.asarray(x[i:i + chunk])).tofile(fh)
    del x
    g |= {"core:sample_rate": fs_out, "sounder:decimation": d * int(g.get("sounder:decimation", 1)), "core:dataset": dst.with_suffix(".cf32").name,
          "sounder:decimated_after_recording": True}
    dst.with_suffix(".sigmf-meta").write_text(json.dumps(meta, indent=1))
    src.with_suffix(".cf32").unlink()
    src.with_suffix(".sigmf-meta").unlink()
    return dst


def run(cmd, log):
    print("$", " ".join(cmd), flush=True)
    r = subprocess.run(cmd, cwd=LC.REPO, capture_output=True, text=True)
    log.write(" ".join(cmd) + "\n" + r.stdout[-2000:] + r.stderr[-2000:] + "\n")
    if r.returncode:
        raise RuntimeError(f"{cmd[2]} failed: {r.stderr[-600:]}")
    return r.stdout


def commands(a, row, base_h, base_l, dur_tx):
    # recorded at the device rate (no decimation in the read loop) and decimated afterwards (decimate_recording): with the decimation in the loop
    # the HackRF lost samples without an overflow report while the Lime ran (bench 2026-11-04)
    rec = [sys.executable, "-m", "analysis.record", "--device", "hackrf", "--rate", str(HACKRF_DEVICE_RATE), "--offset", "75e3",
           "--gain-elements", "LNA={},VGA={}".format(*row["hackrf_rx"].split("/")), "--duration", f"{dur_tx + 8:.1f}", "--no-gps", "--out", str(base_h)]
    tx = [sys.executable, "-m", "sounder.loopback", "--conducted", "--no-switch", "--frame", "v1", "--payload-mode", "ladder",
          "--ladder-rates", ",".join(str(r) for r in RATES), "--bursts-per-mode", str(a.bursts_per_mode), "--payload-bytes", str(a.payload_bytes),
          "--tx-gain", f"{row['lime_gain']:g}", "--rms-dbfs", "-12", "--rx-gain", "30", "--gap-ms", f"{a.gap_ms:g}", "--callsign", a.callsign,
          "--duration", f"{dur_tx:.1f}", "--out", str(base_l)]
    return rec, tx


def build_parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_argument_group("safety / output")
    g.add_argument("--transmit", action="store_true", help="run the Lime transmitter (needs --conducted); without it a dry run, nothing is opened")
    g.add_argument("--conducted", action="store_true", help="cabled Wilkinson bench, no antenna, no switch")
    g.add_argument("--out", type=Path, help="result folder (default bench/results/latency_ladder_<date>/)")
    g.add_argument("--raw", type=Path, required=True, help="scratch folder for the recordings (not committed)")
    p.add_argument("--gains", default=DEFAULT_GAINS, help="Lime TX gains, comma list (table bench/operating_point.json)")
    p.add_argument("--bursts-per-mode", type=int, default=3)
    p.add_argument("--cycles", type=int, default=1, help="ladder cycles recorded per gain step")
    p.add_argument("--payload-bytes", type=int, default=250)
    p.add_argument("--gap-ms", type=float, default=20.0)
    p.add_argument("--callsign", default="OE3TEC")
    p.add_argument("--hackrf-rx", choices=sorted(LC.HACKRF_RX_K), help="force one HackRF RX gain pair (LNA/VGA) for every step")
    p.add_argument("--recheck", action="store_true", help="only re-analyse the recordings already in --raw (opens no device) and rewrite results.json")
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    LC.require_conducted(a)
    gains = [float(v) for v in a.gains.split(",")]
    times = ladder_burst_times(a.payload_bytes, callsign=a.callsign)
    cyc = cycle_seconds(times, a.bursts_per_mode, a.gap_ms / 1e3)
    dur_tx = a.cycles * cyc + 1.0
    rows = plan_steps(gains, a.hackrf_rx)
    n_exp = a.cycles * len(times) * a.bursts_per_mode
    print(f"ladder: {len(times)} (mode, rate) combinations x {a.bursts_per_mode} bursts = {len(times) * a.bursts_per_mode} bursts, {cyc:.1f} s per cycle, "
          f"recording per step about {dur_tx + 8 + 8:.0f} s of wall time")
    for r in rows:
        print("  gain", r["lime_gain"], "->", {k: (round(v, 1) if isinstance(v, float) else v) for k, v in r.items() if k != "lime_gain"})
    a.raw.mkdir(parents=True, exist_ok=True)
    if not (a.transmit or a.recheck):
        print("DRY RUN: nothing is opened. Commands of the first step:")
        for r in rows:
            if "refused" not in r:
                rec, tx = commands(a, r, a.raw / f"ladder_g{r['lime_gain']:g}_hackrf", a.raw / f"ladder_g{r['lime_gain']:g}_lime", dur_tx)
                print("  ", " ".join(rec), "\n  ", " ".join(tx))
                break
        return 0
    out = a.out or LC.default_out("ladder")
    out.mkdir(parents=True, exist_ok=True)
    log = open(a.raw / "commands.log", "a")
    try:
        for r in rows:
            if "refused" in r:
                print(f"gain {r['lime_gain']:g} skipped: {r['refused']}")
                continue
            bh, bl = a.raw / f"ladder_g{r['lime_gain']:g}_hackrf", a.raw / f"ladder_g{r['lime_gain']:g}_lime"
            bfull = a.raw / f"ladder_g{r['lime_gain']:g}_hackrf_full"
            if a.recheck:
                if not bh.with_suffix(".cf32").exists():
                    print(f"gain {r['lime_gain']:g}: no recording {bh}.cf32")
                    continue
            else:
                rec, tx = commands(a, r, bfull, bl, dur_tx)
                th = threading.Thread(target=lambda: run(rec, log))
                th.start()
                time.sleep(1.0)                               # the recorder is up before the Lime starts
                run(tx, log)
                th.join()
                decimate_recording(bfull, bh)
            r["check"] = analyse_recording(bh.with_suffix(".cf32"), r["k_db"], n_exp)
            print("  ->", {k: (round(v, 1) if isinstance(v, float) else v) for k, v in r["check"].items()})
    finally:
        log.close()
        (out / "results.json").write_text(json.dumps(
            {"tool": "bench.latency_ladder", "step": "ladder", "created": LC.utc_date(), "args": {k: str(v) for k, v in vars(a).items()},
             "metrics": {}, "ladder": {"rows": rows, "burst_times": times, "cycle_s": cyc, "paths_db": {"lime_tx_to_hackrf": LC.LOSS_HACKRF_TO_LIME_TX}}},
            indent=1, default=str))
    print("results in", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

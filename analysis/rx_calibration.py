# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Receiver level calibration (task 0014 part 1): dBFS of the recorder versus power at the receiver input, conducted.

    python3 -m analysis.rx_calibration chain --conducted [--tx-gains 30:56:2]
    python3 -m analysis.rx_calibration receiver --conducted --chain bench/results/rx_cal_chain_<UTC>/chain.json
        [--device hackrf|rtlsdr] [--lna 0:40:8] [--vga 0,20,40] [--amp-settings 0:20,16:20] [--tuner-gains ...]
        [--tx-gains 30:56:4] [--seconds 2]
    add --fake to run both steps against software fakes (Lime, switch, FSU, receiver); the tests do that.

Bench setup (no radiation, switch path `fsu` = RF2 for both steps):
  Step A "chain":    Lime -> switch RF2 -> FSU cable -> Homemade1 -> attenuators (about 48 dB) -> the cable later used for the
                     receiver -> FSU. The FSU channel power (RMS detector, +-20 kHz, as bench/operating_point.py) at each TX gain
                     is the power that will reach the receiver input. It is compared with bench/operating_point.json (same
                     waveform, without attenuators) to report the attenuator + cable loss. Result chain.json (+ chain.csv).
  Step B "receiver": the far end of the cable moved from the FSU to the receiver. For each receiver gain setting: a noise
                     recording with the TX muted (antenna NONE, stream stopped), then the sounder TX runs continuously and the
                     receiver records `--seconds` at each TX gain (ascending; stops at the first clipped point). Per recording:
                     band power in 34 kHz (dBFS), the frame power_db of analysis.analyze (mean in the linear domain) and the clip
                     fraction. Fit per setting: dbm_per_dbfs = P_in - band dBFS, offset_db = P_in - power_db (P_in from the chain
                     file, interpolated to the TX gain), linearity, noise floor, clipping onset. Result analysis/rx_calibration.json
                     (analysis/rx_calibration_<device>.json for other devices than the HackRF) plus bench/results/rx_cal_receiver_<UTC>/.

Safety: TX gain at minimum when the Lime opens (LimeTx), never above MAX_TX_GAIN (56), refused if the chain file predicts more
than MAX_RX_INPUT_DBM (-30 dBm) at the receiver input; the chain step aborts (TX muted) if the measured attenuator + cable loss is
below MIN_CHAIN_LOSS_DB (attenuators not in the chain); the switch is selected before the Lime is configured, is never moved while
the TX runs, only `fsu` is ever selected (never loopback or an on-air path), and returns to `term` at the end, also on errors.
Both steps need --conducted.

Key of a gain setting: setting_key({"AMP": 0, "LNA": 16, "VGA": 20}) = "AMP=0,LNA=16,VGA=20" (names sorted, values rounded to 0.1 dB,
the read-back values that analysis/record.py logs in the SigMF metadata as sounder:gain_elements).
"""
import argparse
import csv
import json
import math
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from sounder import common as C
from sounder.soapy import open_device

REPO = Path(__file__).resolve().parent.parent
CAL_FILE = REPO / "analysis" / "rx_calibration.json"
OP_TABLE = REPO / "bench" / "operating_point.json"
MAX_TX_GAIN = 56.0
MAX_RX_INPUT_DBM = -30.0
MIN_CHAIN_LOSS_DB = 30.0       # a chain with the attenuators has about 48 dB; less means they are missing
RX_RATE = 250e3
RX_OFFSET_HZ = 75e3            # receiver tuned to freq + 75 kHz (record.py default): the signal sits at -75 kHz
BAND_HZ = 34e3
CLIP_MAX = 1e-4                # clip fraction above which a point is not linear
TABLE_MIN_GAIN = 4.0            # operating-point table rows 0 and 2 are not monotonic (task 0009)
CHAIN_LOSS_MARGIN_DB = 20.0    # chain rows used for the mean loss (FSU reading this far above its noise)
NOISE_MARGIN_DB = 10.0         # linear points are at least this far above the noise in 34 kHz
POWER_MARGIN_DB = 20.0         # points for offset_db (frame power_db has a noise bias of about 0.4 dB at 20 dB, 1 dB at 10 dB)
FSU_MARGIN_DB = 20.0           # wanted margin of the FSU reading over the FSU noise (flag below), 10 dB = minimum for the loss figure
FSU_MANUAL_STATEMENT = ("FSU Operating Manual 1313.9646.12-02, channel power section: 'absolute measurement uncertainty < 0.3 dB and "
                        "relative measurement uncertainty < 0.1 dB (each with a confidence level of 95 %)' for the RMS detector; a general "
                        "statement, not the data-sheet level uncertainty at 145 MHz / this attenuation / this input level")
GAIN_NOTE = "frequency, sample rate and gain settings measured"


# --------------------------------------------------------------------------------------------- keys

def _fmt(v):
    return f"{round(float(v), 1) + 0.0:g}"


def parse_key(s):
    """'LNA=16, VGA=20' -> {'LNA': 16.0, 'VGA': 20.0}"""
    out = {}
    for kv in s.split(","):
        k, v = kv.split("=")
        out[k.strip()] = float(v)
    return out


def setting_key(elements):
    """Canonical key of a gain setting: element names sorted, values rounded to 0.1 dB, e.g. 'AMP=0,LNA=16,VGA=20'.
    `elements` is the dict of read-back gains as written by analysis/record.py (sounder:gain_elements) or a 'LNA=16,VGA=20' string."""
    if isinstance(elements, str):
        elements = parse_key(elements)
    return ",".join(f"{k}={_fmt(elements[k])}" for k in sorted(elements))


def key_from_meta(meta):
    """Gain key of a SigMF metadata dict (the parsed .sigmf-meta); None if it has no sounder:gain_elements."""
    g = meta.get("global", meta)
    el = g.get("sounder:gain_elements")
    return setting_key(el) if el else None


def calibration_path(device):
    return CAL_FILE if device == "hackrf" else CAL_FILE.with_name(f"rx_calibration_{device}.json")


def lookup(device, gain_elements, freq_hz=None, rate_hz=None, path=None):
    """Calibration entry for a recording's settings, for the recorder metadata (sounder:calibration).
    None if there is no calibration file for the device; {"note": ...} if the setting (or frequency) is not calibrated."""
    path = Path(path) if path else calibration_path(device)
    if not path.exists():
        return None
    try:
        cal = json.loads(path.read_text())
    except ValueError:
        return {"file": path.name, "note": "calibration file unreadable"}
    ref = {"file": path.name, "measured": cal.get("measured")}
    key = setting_key(gain_elements)
    if cal.get("device") not in (None, device):
        return ref | {"key": key, "note": f"calibration file is for {cal.get('device')}"}
    if freq_hz is not None and cal.get("freq_hz") and abs(freq_hz - cal["freq_hz"]) > 1e6:
        return ref | {"key": key, "note": f"not calibrated at {freq_hz / 1e6:.3f} MHz (calibration at {cal['freq_hz'] / 1e6:.3f} MHz)"}
    s = (cal.get("settings") or {}).get(key)
    if not s or (s.get("offset_db") is None and not (s.get("valid") and s.get("dbm_per_dbfs") is not None)):
        return ref | {"key": key, "note": "this gain setting is not calibrated"}
    out = ref | {"key": key, "offset_db": s["offset_db"], "dbm_per_dbfs": s.get("dbm_per_dbfs"),
                 "measured": s.get("measured", cal.get("measured"))}
    if rate_hz and cal.get("rate_hz") and abs(rate_hz - cal["rate_hz"]) > 1:
        out["note"] = f"calibrated at {cal['rate_hz']:g} S/s, recorded at {rate_hz:g} S/s"
    return out


# --------------------------------------------------------------------------------------------- measurement helpers

def band_power_dbfs(x, fs=RX_RATE, offset=-RX_OFFSET_HZ, bw=BAND_HZ):
    """Power (dBFS: a complex tone of amplitude 1 is 0 dBFS) in +-bw/2 around `offset` (Welch periodogram)."""
    from scipy.signal import welch
    f, pxx = welch(np.asarray(x, np.complex64), fs, nperseg=4096, return_onesided=False)
    sel = np.abs(f - offset) <= bw / 2
    p = float(np.sum(pxx[sel]) * abs(f[1] - f[0]))
    return 10 * math.log10(max(p, 1e-30))


def frame_power_db(x, fs=RX_RATE, offset=-RX_OFFSET_HZ):
    """(mean power_db of the analysis frames, in the linear domain, in dB; frame count). (None, n) if too few frames."""
    from . import analyze
    try:
        frames, _, _ = analyze.analyze(np.asarray(x, np.complex64), fs, offset, C.FrameConfig())
    except Exception:  # noqa: BLE001  (analysis fails on noise-only or distorted recordings)
        return None, 0
    if len(frames) < 5:
        return None, len(frames)
    p = np.array([f["power_db"] for f in frames], float)
    return float(10 * np.log10(np.mean(10 ** (p / 10)))), len(frames)


def parse_list(s, kind=float):
    """'30:56:2' (inclusive range) or '0,10,20' -> list."""
    s = str(s).strip()
    if ":" in s:
        lo, hi, st = (float(v) for v in s.split(":"))
        n = int(math.floor((hi - lo) / st + 1e-9)) + 1
        return [kind(lo + i * st) for i in range(n)]
    return [kind(float(v)) for v in s.split(",") if v.strip()]


def utc_stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def utc_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class TxThread:
    """Context manager: the Lime transmits the blocks in a thread until the block exits (loopback.py pattern)."""

    def __init__(self, radio, blocks, sleep=time.sleep, settle=1.0):
        self.radio, self.blocks, self.sleep, self.settle = radio, blocks, sleep, settle
        self.stop, self.error, self.stats = threading.Event(), None, None

    def _run(self):
        try:
            self.stats = self.radio.transmit(self.blocks, 1e9, stop=self.stop.is_set)
        except Exception as e:  # noqa: BLE001
            self.error = e

    def __enter__(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        self.sleep(self.settle)
        self.check()
        return self

    def check(self):
        if self.error is not None or not self.thread.is_alive():
            raise RuntimeError(f"TX thread stopped: {self.error!r}")

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join(10)
        if self.error is not None and exc[0] is None:
            raise RuntimeError(f"TX thread failed: {self.error!r}")


def tx_blocks():
    from sounder.pulse import sounder_blocks
    return sounder_blocks(C.FrameConfig(modulation="qpsk"), C.RMS_DBFS)


def check_conducted(a):
    if not a.conducted:
        raise SystemExit("refusing to run without --conducted: this tool transmits through the switch path fsu into cables and "
                         "attenuators, no antenna (CLAUDE.md, ADR 0013)")


def check_tx_gains(gains):
    if not gains:
        raise SystemExit("empty TX gain list")
    if max(gains) > MAX_TX_GAIN:
        raise SystemExit(f"TX gain {max(gains):g} is above the limit {MAX_TX_GAIN:g} of this tool")
    return sorted(gains)


# --------------------------------------------------------------------------------------------- step A: chain

def table_fsu_dbm(table, gain, modulation="qpsk"):
    """Reading of the operating-point measurement (after switch + filter, no attenuators) at `gain`, interpolated."""
    rows = [r for r in table["rows"] if r["modulation"] == modulation] or table["rows"]
    rows = sorted(rows, key=lambda r: r.get("gain_set", r["gain"]))
    loss = table["switch_rf2_loss_db"] + table["filter_loss_db"]
    return float(np.interp(gain, [r.get("gain_set", r["gain"]) for r in rows], [r["lime_dbm"] - loss for r in rows]))


def run_chain(a, hw, out, log=print):
    from bench.fsu import band_power_dbm
    check_conducted(a)
    gains = check_tx_gains(parse_list(a.tx_gains))
    table = json.loads(Path(a.op_table).read_text())
    fs, freq = C.SYMBOL_RATE * C.SPS, a.freq
    if abs(freq - table["freq_hz"]) > 1e6:
        raise SystemExit(f"operating-point table measured at {table['freq_hz'] / 1e6:.3f} MHz, not {freq / 1e6:.3f} MHz")
    rows, info, noise = [], {}, None
    sw = hw.switch()
    try:
        sw.select("fsu", mute=lambda: None)  # before the Lime is configured: the TX is silent while the relays move
        radio = hw.lime()
        try:
            radio.configure(fs, freq)  # gain at minimum
            radio.mute()
            fsu = hw.fsu(a.ip)
            try:
                fc = freq
                fsu.setup(fc, 100e3, 1e3, points=1001, detector="RMS", mode="AVER", count=10, level_offset=0.0,
                          att=a.fsu_att, ref=a.fsu_ref)
                info["fsu_settings"] = fsu.settings()
                fsu.single()
                f, y = fsu.trace()
                noise = float(band_power_dbm(f, y, 1e3, fc - 20e3, fc + 20e3, 1.065))
                log(f"FSU noise in +-20 kHz (TX muted, att {a.fsu_att:g} dB): {noise:.1f} dBm")
                radio.unmute(gains[0])

                def measure(g):
                    radio.set_gain(float(g))
                    hw.sleep(0.3)
                    fsu.single()
                    f, y = fsu.trace()
                    p = float(band_power_dbm(f, y, 1e3, fc - 20e3, fc + 20e3, 1.065))
                    lin = 10 ** (p / 10) - 10 ** (noise / 10)
                    pc = 10 * math.log10(lin) if lin > 0 else float("-inf")
                    return p, pc, fsu.overload()["raw"]

                with TxThread(radio, tx_blocks(), hw.sleep) as tx:
                    for g in gains:
                        tx.check()
                        p, pc, ov = measure(g)
                        ref = table_fsu_dbm(table, g)
                        row = {"tx_gain": float(g), "fsu_dbm": p, "p_in_dbm": pc, "above_noise_db": p - noise, "overload": ov,
                               "table_dbm_no_attenuators": ref, "loss_db": ref - pc}
                        rows.append(row)
                        log(f"TX gain {g:4.0f}: {pc:7.2f} dBm ({p - noise:5.1f} dB over FSU noise), table without attenuators "
                            f"{ref:7.2f} dBm, loss {row['loss_db']:5.2f} dB" + (f", FSU OVERLOAD 0x{ov:X}" if ov else ""))
                        if row["above_noise_db"] >= NOISE_MARGIN_DB and row["loss_db"] < MIN_CHAIN_LOSS_DB:
                            raise RuntimeError(f"attenuator + cable loss {row['loss_db']:.1f} dB is below {MIN_CHAIN_LOSS_DB:g} dB: "
                                               "the attenuators are not in the chain; TX muted, stopping")
                    _, pc2, _ = measure(gains[-1])  # repeatability: the strongest gain again (well above the FSU noise)
                    info["repeat"] = {"tx_gain": float(gains[-1]), "first_dbm": rows[-1]["p_in_dbm"], "again_dbm": pc2}
            finally:
                fsu.continuous()
                fsu.close()
        finally:
            radio.close()
    finally:
        sw.close()
    return _chain_result(a, table, rows, info, noise, out, log)


def _chain_result(a, table, rows, info, noise, out, log):
    good = [r for r in rows if r["above_noise_db"] >= NOISE_MARGIN_DB and not r["overload"]]
    for r in rows:
        r["flags"] = [t for t, c in (("below_fsu_margin", r["above_noise_db"] < FSU_MARGIN_DB),
                                     ("below_noise_margin", r["above_noise_db"] < NOISE_MARGIN_DB), ("fsu_overload", bool(r["overload"])))
                      if c]
    if not good:
        raise SystemExit("no usable FSU reading (all within 10 dB of the FSU noise or overloaded): raise the TX gains or lower "
                         "--fsu-att (not below 20 dB without checking CLAUDE.md)")
    loss = np.array([r["loss_db"] for r in good])
    rep = info.get("repeat")
    repeat_db = abs(rep["again_dbm"] - rep["first_dbm"]) if rep else None
    res = {"schema": "rx_cal_chain/1", "measured": utc_iso(), "freq_hz": a.freq, "waveform": "sounder v0 QPSK, -12 dBFS RMS",
           "path": "fsu (RF2)", "bandwidth_hz": 40e3, "detector": "RMS, RBW 1 kHz, 10 averages",
           "fsu": {"att_db": a.fsu_att, "ref_dbm": a.fsu_ref, "noise_dbm_40k": noise, "settings": info.get("fsu_settings", {}),
                   "min_margin_wanted_db": FSU_MARGIN_DB},
           "operating_point_file": str(Path(a.op_table).name), "operating_point_measured": table.get("measured"),
           "attenuation_db": {"loss_mean_db": float(loss.mean()), "loss_std_db": float(loss.std()), "loss_median_db": float(np.median(loss)),
                              "points": len(good), "note": "attenuators + receiver cable; operating-point table (without them) minus "
                              "the FSU reading, so it includes any drift of the Lime since the table was measured"},
           "repeatability_db": repeat_db, "repeat": rep, "rows": rows,
           "warnings": [f"TX gain {r['tx_gain']:g}: {', '.join(r['flags'])}" for r in rows if r["flags"]]}
    out.mkdir(parents=True, exist_ok=True)
    (out / "chain.json").write_text(json.dumps(res, indent=1))
    with open(out / "chain.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, ["tx_gain", "fsu_dbm", "p_in_dbm", "above_noise_db", "overload", "table_dbm_no_attenuators", "loss_db", "flags"])
        w.writeheader()
        w.writerows({k: r[k] for k in w.fieldnames if k != "flags"} | {"flags": " ".join(r["flags"])} for r in rows)
    log(f"attenuator + cable loss {loss.mean():.2f} dB (std {loss.std():.2f} dB over {len(good)} points), repeatability "
        f"{repeat_db if repeat_db is None else round(repeat_db, 2)} dB; written to {out / 'chain.json'}")
    for wmsg in res["warnings"]:
        log("WARNING:", wmsg)
    return res


def chain_input_dbm(chain, gain, table=None):
    """Power at the receiver input for a TX gain: operating-point table reading minus the mean chain loss of the rows at
    least CHAIN_LOSS_MARGIN_DB above the FSU noise (the passive chain loss is constant; the FSU readings at low TX gain are
    noisy). Below the measured chain range (weak inputs for receivers with a low noise floor) the operating-point table
    itself is used, down to TABLE_MIN_GAIN, when `table` is given. Without table values: interpolation of the usable rows.
    Refuses extrapolation above the chain range."""
    rows = sorted((r for r in chain["rows"] if r["above_noise_db"] >= NOISE_MARGIN_DB and not r["overload"]), key=lambda r: r["tx_gain"])
    if len(rows) < 2:
        raise SystemExit("chain file has fewer than two usable rows")
    g = [r["tx_gain"] for r in rows]
    strong = [r for r in rows if r["above_noise_db"] >= CHAIN_LOSS_MARGIN_DB and r.get("table_dbm_no_attenuators") is not None]
    loss = float(np.mean([r["table_dbm_no_attenuators"] - r["p_in_dbm"] for r in strong])) if len(strong) >= 2 else None
    if loss is not None and table is not None and TABLE_MIN_GAIN - 1e-9 <= gain < g[0]:
        return table_fsu_dbm(table, gain) - loss
    if gain < g[0] - 1e-9 or gain > g[-1] + 1e-9:
        raise SystemExit(f"TX gain {gain:g} is outside the measured chain range {g[0]:g}..{g[-1]:g}")
    if loss is not None:
        return float(np.interp(gain, g, [r["table_dbm_no_attenuators"] for r in rows])) - loss
    return float(np.interp(gain, g, [r["p_in_dbm"] for r in rows]))


# --------------------------------------------------------------------------------------------- step B: receiver

def fit_setting(points, noise_dbfs, elements=None, clip_max=CLIP_MAX, margin_db=NOISE_MARGIN_DB, power_margin_db=POWER_MARGIN_DB):
    """Fit one gain setting. points: dicts p_in_dbm, band_dbfs, power_db (or None), clip (fraction), tx_gain.
    Linear points: clip <= clip_max and band at least margin_db above the noise. dbm_per_dbfs = mean(P_in - signal dBFS) with the
    noise power subtracted from the band power; offset_db = mean(P_in - power_db) over the linear points at least power_margin_db
    above the noise (the channel estimate's power_db carries a noise bias that is negligible only well above the noise)."""
    lin = [p for p in points if p["clip"] <= clip_max and p["band_dbfs"] >= noise_dbfs + margin_db]

    def sig(p):
        v = 10 ** (p["band_dbfs"] / 10) - 10 ** (noise_dbfs / 10)
        return 10 * math.log10(v) if v > 0 else float("-inf")
    d_band = np.array([p["p_in_dbm"] - sig(p) for p in lin])
    lp = [p for p in lin if p.get("power_db") is not None and p["band_dbfs"] >= noise_dbfs + power_margin_db]
    d_pow = np.array([p["p_in_dbm"] - p["power_db"] for p in lp])
    s = {"offset_db": None, "dbm_per_dbfs": None, "noise_dbfs_34k": noise_dbfs, "noise_dbm_34k": None, "clip_input_dbm": None,
         "linear_range_db": None, "residual_db": None, "points": len(lp), "points_band": len(lin), "slope": None,
         "residual_band_db": None, "valid": False, "elements": elements}
    clipped = [p["p_in_dbm"] for p in points if p["clip"] > clip_max]
    s["clip_input_dbm"] = min(clipped) if clipped else None
    if len(d_band):
        s["dbm_per_dbfs"] = float(d_band.mean())
        s["residual_band_db"] = float(np.sqrt(np.mean((d_band - d_band.mean()) ** 2)))
        s["noise_dbm_34k"] = noise_dbfs + s["dbm_per_dbfs"]
        s["linear_range_db"] = max(p["p_in_dbm"] for p in lin) - s["noise_dbm_34k"]
    if len(lin) >= 3:
        s["slope"] = float(np.polyfit(np.array([p["p_in_dbm"] for p in lin]), np.array([sig(p) for p in lin]), 1)[0])  # ideal 1
    if len(d_pow):
        s["offset_db"] = float(d_pow.mean())
        s["residual_db"] = float(np.sqrt(np.mean((d_pow - d_pow.mean()) ** 2)))
        s["valid"] = len(d_pow) >= 2
    return s


def make_settings(a):
    if a.device == "hackrf":
        out = [{"AMP": 0.0, "LNA": l, "VGA": v} for l in parse_list(a.lna) for v in parse_list(a.vga)]
        if a.amp_settings and a.amp_settings.lower() != "none":
            for pair in a.amp_settings.split(","):
                l, v = pair.split(":")
                out.append({"AMP": 14.0, "LNA": float(l), "VGA": float(v)})
        return out
    return [{"TUNER": g} for g in parse_list(a.tuner_gains)]


def run_receiver(a, hw, chain, out, log=print):
    check_conducted(a)
    freq = a.freq or chain["freq_hz"]
    tx_gains = check_tx_gains(parse_list(a.tx_gains))
    table = getattr(hw, "table", None)
    if table is None:
        from bench.operating_point import load_table
        table = load_table()
    p_in = {g: chain_input_dbm(chain, g, table) for g in tx_gains}
    worst = max(p_in.values())
    if worst > MAX_RX_INPUT_DBM:
        raise SystemExit(f"the chain file predicts {worst:.1f} dBm at the receiver input for TX gain {max(tx_gains):g}: above the limit "
                         f"{MAX_RX_INPUT_DBM:g} dBm, lower --tx-gains")
    settings = make_settings(a)
    est = len(settings) * (2.6 + len(tx_gains) * 4.2) / 60
    log(f"{len(settings)} receiver settings x {len(tx_gains)} TX gains ({tx_gains[0]:g}..{tx_gains[-1]:g}, input "
        f"{min(p_in.values()):.1f}..{worst:.1f} dBm), {a.seconds:g} s each: at most about {est:.0f} min")
    fs = C.SYMBOL_RATE * C.SPS
    noise, points, keys = {}, {}, []
    serial, rx_info = "", {}
    sw = hw.switch()
    try:
        sw.select("fsu", mute=lambda: None)
        radio = hw.lime()
        try:
            radio.configure(fs, freq)
            radio.mute()  # TX silent (lowest gain, port NONE, no stream) for the noise pass
            rx = hw.receiver(a.device, freq + RX_OFFSET_HZ, RX_RATE)
            try:
                serial = rx.serial()
                for s in settings:  # pass 1: noise, TX muted
                    rx.set_gains(s)
                    hw.sleep(0.3)
                    el = rx.gain_elements()
                    key = setting_key(el)
                    if key in noise:
                        continue
                    keys.append((key, el))
                    x, clip = rx.record(a.seconds)
                    noise[key] = {"noise_dbfs_34k": band_power_dbfs(x), "clip": clip}
                    log(f"{key}: noise {noise[key]['noise_dbfs_34k']:.1f} dBFS in 34 kHz")
                radio.unmute(tx_gains[0])
                with TxThread(radio, tx_blocks(), hw.sleep) as tx:  # pass 2: signal
                    for key, el in keys:
                        rx.set_gains(el)
                        hw.sleep(0.3)
                        pts = []
                        for g in tx_gains:
                            tx.check()
                            radio.set_gain(float(g))
                            hw.sleep(0.4)
                            x, clip = rx.record(a.seconds)
                            band = band_power_dbfs(x)
                            usable = clip <= CLIP_MAX and band >= noise[key]["noise_dbfs_34k"] + POWER_MARGIN_DB
                            pdb, nfr = frame_power_db(x) if usable else (None, 0)
                            pts.append({"tx_gain": float(g), "p_in_dbm": p_in[g], "band_dbfs": band, "power_db": pdb, "frames": nfr,
                                        "clip": clip})
                            log(f"  {key} TX {g:4.0f} ({p_in[g]:6.1f} dBm): band {band:6.1f} dBFS, power_db "
                                f"{'-' if pdb is None else round(pdb, 1)}, clip {clip:.1e}")
                            if clip > CLIP_MAX:
                                break
                        points[key] = pts
                rx_info = rx.info()
            finally:
                rx.close()
        finally:
            radio.close()
    finally:
        sw.close()
    return _receiver_result(a, chain, freq, serial, rx_info, keys, noise, points, out, log)


def _receiver_result(a, chain, freq, serial, rx_info, keys, noise, points, out, log):
    settings = {key: fit_setting(points[key], noise[key]["noise_dbfs_34k"], el) for key, el in keys}
    # level reproducibility of the Lime between gain steps / re-opens: the scatter of the chain loss over the strong rows
    # (a passive chain has one loss) and the repeat reading, taken only when that reading was well above the FSU noise
    strong = [r["loss_db"] for r in chain["rows"] if r["above_noise_db"] >= CHAIN_LOSS_MARGIN_DB and not r["overload"]]
    rep_row = next((r for r in chain["rows"] if r["tx_gain"] == chain.get("repeat", {}).get("tx_gain")), None)
    rep_ok = chain.get("repeatability_db") if rep_row and rep_row["above_noise_db"] >= CHAIN_LOSS_MARGIN_DB else None
    rep = max([v for v in (float(np.std(strong)) if len(strong) >= 3 else None, rep_ok) if v is not None], default=None)

    def unc(s):
        parts = [v for v in (max(rep, 0.05) if rep is not None else None, s.get("residual_db")) if v is not None]
        return float(math.sqrt(sum(v * v for v in parts))) if parts else None
    for s in settings.values():
        s["uncertainty_db"] = unc(s) if s["valid"] else None
    valid = {k: s for k, s in settings.items() if s["valid"]}
    if a.reference_key and a.reference_key not in settings:
        raise SystemExit(f"--reference-key {a.reference_key!r} not measured")
    ref_key = a.reference_key or (max(valid, key=lambda k: (valid[k]["points"], valid[k]["linear_range_db"] or 0)) if valid else None)
    ref = settings.get(ref_key) if ref_key else None
    components = {"fsu_level": {"status": "not verified", "value_db": None, "manual_statement": FSU_MANUAL_STATEMENT},
                  "lime_level_reproducibility_db": rep, "chain_repeat_reading_db": chain.get("repeatability_db"), "fit_residual_db": (ref or {}).get("residual_db"),
                  "chain_loss_std_db": chain["attenuation_db"]["loss_std_db"]}
    top_unc = unc(ref) if ref else None
    cal = {"schema": "rx_calibration/1", "device": a.device, "serial": serial, "freq_hz": freq, "rate_hz": RX_RATE,
           "rx_offset_hz": RX_OFFSET_HZ, "measured": utc_iso(), "valid_for": GAIN_NOTE,
           "chain": {"file": getattr(a, "chain_name", str(a.chain)), "measured": chain.get("measured"),
                     "attenuation_db": chain["attenuation_db"], "repeatability_db": rep, "fsu": chain["fsu"],
                     "operating_point_measured": chain.get("operating_point_measured")},
           "waveform": "sounder v0 QPSK, -12 dBFS RMS", "band_hz": BAND_HZ,
           "definitions": {"dbm_per_dbfs": "P_in_dBm - band power in 34 kHz (dBFS), i.e. dBm = dBFS + dbm_per_dbfs",
                           "offset_db": "P_in_dBm - power_db of analysis.analyze (mean of 10^(power_db/10), in dB)",
                           "noise": "TX muted (port NONE, stream stopped), band power in 34 kHz at the signal offset",
                           "linear_points": f"clip fraction <= {CLIP_MAX:g} and band >= noise + {NOISE_MARGIN_DB:g} dB (dbm_per_dbfs) / "
                                           f"+ {POWER_MARGIN_DB:g} dB (offset_db, frame power_db)",
                           "clip_input_dbm": "lowest input power with clip fraction > 1e-4 (null: no clipping seen up to the highest input)"},
           "uncertainty_components": components, "uncertainty_db": top_unc,
           "uncertainty_note": "root sum of squares of the Lime level reproducibility (chain-loss scatter of the strong rows, repeat reading) and the fit residual of the reference setting; EXCLUDES the "
                               "FSU absolute level uncertainty, which is not verified (see uncertainty_components.fsu_level)",
           "reference_setting": ref_key, "offset_db": (ref or {}).get("offset_db"), "dbm_per_dbfs": (ref or {}).get("dbm_per_dbfs"),
           "settings": settings, "receiver": rx_info}
    out.mkdir(parents=True, exist_ok=True)
    (out / "points.json").write_text(json.dumps({"noise": noise, "points": points}, indent=1))
    with open(out / "points.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["setting", "tx_gain", "p_in_dbm", "band_dbfs", "power_db", "frames", "clip"])
        for k, pts in points.items():
            for p in pts:
                w.writerow([k, p["tx_gain"], p["p_in_dbm"], p["band_dbfs"], p["power_db"], p["frames"], p["clip"]])
    dest = Path(a.cal_out) if a.cal_out else (out / "rx_calibration.json" if a.fake else calibration_path(a.device))
    dest.write_text(json.dumps(cal, indent=1))
    if dest != out / "rx_calibration.json":
        (out / "rx_calibration.json").write_text(json.dumps(cal, indent=1))
    for k, s in settings.items():
        log(f"{k}: " + (f"offset_db {s['offset_db']:.2f}, dbm_per_dbfs {s['dbm_per_dbfs']:.2f}, noise {s['noise_dbm_34k']:.1f} dBm, "
                        f"range {s['linear_range_db']:.1f} dB, residual {s['residual_db']:.2f} dB, {s['points']} points"
                        if s["valid"] else f"no usable linear range ({s['points_band']} band points, {s['points']} with power_db)"))
    log(f"reference {ref_key}: offset_db {cal['offset_db']}, uncertainty {top_unc} dB (without FSU level uncertainty); written to {dest}")
    return cal


# --------------------------------------------------------------------------------------------- real hardware

class SoapyReceiver:
    """HackRF / RTL-SDR RX through SoapySDR as analysis/record.py uses it (manual gain, decimation to 250 kS/s)."""
    SKIP_S = 0.3  # transient after the stream start, discarded

    def __init__(self, device, freq, rate=RX_RATE):
        import SoapySDR
        from . import record
        self.S, self.rec_mod, self.rate, self.RX = SoapySDR, record, rate, SoapySDR.SOAPY_SDR_RX
        self.dev = open_device(SoapySDR, {"driver": record.DRIVERS[device]})
        self.device = device
        self.dev_rate, self.decim = record.pick_rate(self.dev.getSampleRateRange(self.RX, 0), rate, record.MIN_DEVICE_RATE.get(device, 0.0))
        self.dev.setSampleRate(self.RX, 0, self.dev_rate)
        self.dev.setFrequency(self.RX, 0, freq)
        self.dev.setGainMode(self.RX, 0, False)

    def serial(self):
        return str(dict(self.dev.getHardwareInfo()).get("serial", ""))

    def set_gains(self, elements):
        for k, v in elements.items():
            self.dev.setGain(self.RX, 0, k, float(v))

    def gain_elements(self):
        return {n: self.dev.getGain(self.RX, 0, n) for n in self.dev.listGains(self.RX, 0)}

    def record(self, seconds):
        n = int(round((seconds + self.SKIP_S) * self.rate)) * self.decim
        st = self.dev.setupStream(self.RX, self.S.SOAPY_SDR_CF32, [0])
        try:
            with tempfile.TemporaryDirectory() as td:
                lev = self.rec_mod.stream_to_file(self.dev, st, n, "cf32", self.decim, Path(td) / "x.cf32", self.S,
                                                 chunk=max(int(self.dev_rate // 4), 4096))
                x = np.fromfile(Path(td) / "x.cf32", np.complex64)
        finally:
            self.dev.closeStream(st)
        return x[int(self.SKIP_S * self.rate):], lev["clip_fraction"]

    def info(self):
        return {"driver_key": self.dev.getDriverKey(), "hardware_key": self.dev.getHardwareKey(),
                "device_rate": self.dev.getSampleRate(self.RX, 0), "decimation": self.decim,
                "frequency": self.dev.getFrequency(self.RX, 0), "gain_elements": self.gain_elements()}

    def close(self):
        if hasattr(self.dev, "close"):
            self.dev.close()
        self.dev = None


class RealHardware:
    sleep = staticmethod(time.sleep)

    def switch(self):
        from bench.switch import Switch
        return Switch()

    def lime(self):
        from sounder.lime import LimeTx
        return LimeTx()

    def fsu(self, ip):
        from bench.fsu import FSU
        return FSU(ip)

    def receiver(self, device, freq, rate):
        return SoapyReceiver(device, freq, rate)


# --------------------------------------------------------------------------------------------- fakes (tests, --fake)

class FakeWorld:
    """Shared state of the fake bench: switch path, Lime state and the power at the far end of the chain. Receiver model:
    sig_dbfs = P_in + sum(gain elements) + k_db, input-referred noise, TPDF dither + 8-bit quantisation, clipping at 0.992."""
    _template = None

    def __init__(self, table=None, atten_db=48.6, k_db=10.0, noise_dbm_34k=-118.0, seed=1, rx_serial="FAKE0001"):
        self.table = table or json.loads(OP_TABLE.read_text())
        self.atten_db, self.k_db, self.noise_dbm_34k = atten_db, k_db, noise_dbm_34k
        self.rng = np.random.default_rng(seed)
        self.path, self.log = None, []
        self.gain, self.muted, self.running, self.max_gain_seen = 0.0, True, False, 0.0
        self.moved_while_tx = False
        self.rx_serial = rx_serial

    def p_far_end(self):
        if self.path != "fsu" or self.muted or not self.running:
            return None
        return table_fsu_dbm(self.table, self.gain) - self.atten_db

    @classmethod
    def template(cls, n):
        if cls._template is None:
            from . import synth
            t, _ = synth.recording(None, 150, 40, cfo_hz=-RX_OFFSET_HZ)
            cls._template = t / np.sqrt(np.mean(np.abs(t) ** 2))
        t = cls._template
        return t[:n] if len(t) >= n else np.tile(t, int(np.ceil(n / len(t))))[:n]


class FakeSwitch:
    def __init__(self, world):
        self.w, self.closed = world, False

    def select(self, path, mute, on_air=False):
        if self.w.running:
            self.w.moved_while_tx = True
        mute()
        self.w.path = path
        self.w.log.append(("select", path))
        return {"path": path}

    def close(self, mute=lambda: None):
        if not self.closed:
            self.select("term", mute)
            self.closed = True


class FakeLime:
    def __init__(self, world):
        self.w = world
        self.w.gain, self.w.muted = 0.0, True
        self.closed = False

    def configure(self, sample_rate, center_freq, gain=None, **kw):
        self.w.gain = 0.0 if gain is None else gain

    def set_gain(self, gain):
        self.w.gain = gain
        self.w.max_gain_seen = max(self.w.max_gain_seen, gain)

    def mute(self):
        self.w.gain, self.w.muted = 0.0, True

    def unmute(self, gain):
        self.w.muted = False
        self.set_gain(gain)

    def transmit(self, blocks, duration_s, on_block=None, stop=None):
        next(iter(blocks))
        self.w.running = True
        try:
            while not (stop and stop()):
                time.sleep(0.05)
        finally:
            self.w.running = False
        return {"samples": 0}

    def close(self):
        self.w.running, self.w.muted, self.w.gain = False, True, 0.0
        self.closed = True


class FakeFSU:
    def __init__(self, world, ip=None):
        self.w, self.cfg = world, {}
        self.rng = np.random.default_rng(7)

    def setup(self, center, span, rbw, vbw=None, points=1251, detector="RMS", sweep_time=None, att=20.0, ref=10.0, mode="WRIT",
              count=1, level_offset=None):
        self.cfg = {"center": center, "span": span, "rbw": rbw, "points": points, "att": att, "ref": ref}

    def settings(self):
        return {k: str(v) for k, v in self.cfg.items()}

    def single(self, timeout_ms=0):
        pass

    def trace(self):
        c = self.cfg
        f = np.linspace(c["center"] - c["span"] / 2, c["center"] + c["span"] / 2, c["points"])
        df = f[1] - f[0]
        p = self.w.p_far_end()
        lin = np.abs(10 ** (-123.0 / 10) * (1 + 0.02 * self.rng.standard_normal(len(f))))  # about -100 dBm in +-20 kHz
        if p is not None:
            p += 0.02 * self.rng.standard_normal()
            sel = np.abs(f - c["center"]) <= 20e3
            lin = lin + sel * 10 ** (p / 10) * c["rbw"] * 1.065 / df / sel.sum()
        return f, 10 * np.log10(lin)

    def overload(self):
        return {"raw": 0}

    def continuous(self):
        pass

    def close(self):
        pass


class FakeReceiver:
    """Fake HackRF-like receiver on the fake bench (gain, noise, TPDF dither + 8-bit quantisation and clipping)."""

    def __init__(self, world, device="hackrf", freq=None, rate=RX_RATE):
        self.w, self.rate, self.device = world, rate, device
        self.el = {"AMP": 0.0, "LNA": 0.0, "VGA": 0.0} if device == "hackrf" else {"TUNER": 0.0}

    def serial(self):
        return self.w.rx_serial

    def set_gains(self, elements):
        for k, v in elements.items():
            self.el[k] = round(float(v) / 2) * 2.0 if k == "VGA" else float(v)

    def gain_elements(self):
        return dict(self.el)

    def record(self, seconds):
        w, n = self.w, int(round(seconds * self.rate))
        g = sum(self.el.values())
        p = w.p_far_end()
        x = np.zeros(n, complex)
        if p is not None:
            x = x + 10 ** ((p + g + w.k_db) / 20) * FakeWorld.template(n)
        sig = 10 ** ((w.noise_dbm_34k + g + w.k_db) / 20) * np.sqrt(self.rate / BAND_HZ / 2)
        x = x + sig * (w.rng.standard_normal(n) + 1j * w.rng.standard_normal(n))
        lsb = 1 / 127.5
        clip = float(np.mean((np.abs(x.real) > 0.992) | (np.abs(x.imag) > 0.992)))
        q = lambda v: np.clip(np.round((v + (w.rng.random(n) + w.rng.random(n) - 1.0) * lsb) / lsb) * lsb, -0.992, 0.992)  # noqa: E731  (TPDF dither)
        return (q(x.real) + 1j * q(x.imag)).astype(np.complex64), clip

    def info(self):
        return {"driver_key": "fake", "gain_elements": dict(self.el)}

    def close(self):
        pass


class FakeHardware:
    def __init__(self, world=None):
        self.w = world or FakeWorld()

    @staticmethod
    def sleep(s):  # short real sleeps: the fake TX thread needs a moment to start
        time.sleep(0.15 if s >= 0.9 else 0.06)

    def switch(self):
        return FakeSwitch(self.w)

    def lime(self):
        return FakeLime(self.w)

    def fsu(self, ip):
        return FakeFSU(self.w, ip)

    def receiver(self, device, freq, rate):
        return FakeReceiver(self.w, device, freq, rate)


# --------------------------------------------------------------------------------------------- command line

def build_parser():
    p = argparse.ArgumentParser(prog="python3 -m analysis.rx_calibration", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="step", required=True)

    def common(q):
        q.add_argument("--conducted", action="store_true", help="required: cables and attenuators, no antenna")
        q.add_argument("--fake", action="store_true", help="software fakes instead of Lime, switch, FSU and receiver")
        q.add_argument("--out", type=Path, help="result directory (default bench/results/rx_cal_<step>_<UTC>)")
        q.add_argument("--freq", type=float, help="TX centre frequency, Hz (default 144.925 MHz; receiver step: from the chain file)")
    c = sub.add_parser("chain", help="step A: FSU at the far end")
    common(c)
    c.add_argument("--tx-gains", default="30:56:2")
    c.add_argument("--ip", default="192.168.10.10")
    c.add_argument("--fsu-att", type=float, default=20.0, help="FSU RF attenuation, dB (at least 20, CLAUDE.md)")
    c.add_argument("--fsu-ref", type=float, default=-20.0, help="FSU reference level, dBm (signal about -55 dBm)")
    c.add_argument("--op-table", type=Path, default=OP_TABLE)
    r = sub.add_parser("receiver", help="step B: receiver at the far end")
    common(r)
    r.add_argument("--chain", type=Path, required=True, help="chain.json of step A")
    r.add_argument("--device", choices=["hackrf", "rtlsdr"], default="hackrf")
    r.add_argument("--lna", default="0:40:8", help="HackRF LNA gains")
    r.add_argument("--vga", default="0,20,40", help="HackRF VGA gains")
    r.add_argument("--amp-settings", default="0:20,16:20", help="HackRF LNA:VGA pairs measured with the 14 dB amplifier on, or none")
    r.add_argument("--tuner-gains", default="0,8.7,14.4,19.7,28,33.8,38.6,49.6", help="RTL-SDR tuner gains")
    r.add_argument("--tx-gains", default="30:56:4")
    r.add_argument("--seconds", type=float, default=2.0)
    r.add_argument("--reference-key", help="setting of the top-level offset (default: most points)")
    r.add_argument("--cal-out", type=Path, help="calibration file to write (default analysis/rx_calibration[_<device>].json)")
    return p


def main(argv=None, hw=None):
    a = build_parser().parse_args(argv)
    check_conducted(a)
    hw = hw or (FakeHardware() if a.fake else RealHardware())
    if a.step == "chain":
        a.freq = a.freq or C.CENTER_FREQ
        if a.fsu_att < 20.0:
            raise SystemExit('FSU RF attenuation below 20 dB is not allowed here (CLAUDE.md)')
        out = a.out or REPO / "bench" / "results" / f"rx_cal_chain_{utc_stamp()}"
        return run_chain(a, hw, out)
    chain = json.loads(a.chain.read_text())
    a.chain_name = str(a.chain)
    out = a.out or REPO / "bench" / "results" / f"rx_cal_receiver_{utc_stamp()}"
    return run_receiver(a, hw, chain, out)


if __name__ == "__main__":
    main()

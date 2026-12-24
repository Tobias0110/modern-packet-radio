# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Step (a) of task 0053 item 2: Lime TX trigger to RF, on ONE clock (the Lime's own hardware time), seen by the Lime's own RX.

    python3 -m bench.latency_lime_tx --reps 50 --out bench/results/latency_lime_tx_<date>                      dry run: prints the plan only
    python3 -m bench.latency_lime_tx --transmit --conducted --reps 50 --raw /tmp/latency_raw

One burst per repetition (20 ms tone at fc + 10 kHz, a ramp of 0.1 ms) is submitted to the Lime TX stream (stream settings of sounder.lime:
TX_STREAM_ARGS, RX_STREAM_ARGS, 226.4 kS/s, both streams set up before either is activated) in two ways:
  stamp  writeStream with SOAPY_SDR_HAS_TIME | SOAPY_SDR_END_BURST and timeNs = getHardwareTime() + lead. Latency = first RF sample - stamp.
  now    writeStream without a time stamp (END_BURST only). Latency = first RF sample - getHardwareTime() read just before the call.
The RF sample is found in the Lime's own RX (on-board coupling, about 66 dB, docs/hardware/bench-combiner-setup.md C4) with the shared energy
detector (bench.latency_common.Detector, half-level edge); its time is the RX hardware time stamp of its chunk plus the sample offset
(readStream timeNs). The same latency on the host clock (perf_counter at submit, arrival of the RX chunk holding the first RF sample) is logged as
`*_host_s` (upper bound with chunk resolution). The TX stream is deactivated after every burst (re-activated for the next one; it is closed at the
end: closing and setting up a stream while the RX runs stalls LimeSuite's streamer, sounder.lime.setup_stream).
Method detection: if a time-stamped write is refused (ret code, exception) the tool falls back to `now` and logs it; if the burst leaves
long before the stamp (median latency below -lead / 2) the stamp was ignored by the driver and the result is flagged `stamp_ignored`; if the RX
chunks carry no time stamp or getHardwareTime fails, the host-clock numbers are the only ones (`method: host`).
Rules: gain at the minimum first (LimeTx), nothing transmits without --transmit --conducted, the TX gain is unmuted only for the run and the TX
is muted and closed at the end. The probe bursts carry no callsign: conducted use only (CLAUDE.md rule).
"""
import argparse
import sys
import time

import numpy as np

from . import latency_common as LC

FS = LC.FS
HAS_TIME, END_BURST = 1 << 2, 1 << 1        # SoapySDR flag bits (SOAPY_SDR_HAS_TIME, SOAPY_SDR_END_BURST)
TX_ERRORS = {-1: "TIMEOUT", -2: "STREAM_ERROR", -3: "CORRUPTION", -4: "OVERFLOW", -5: "NOT_SUPPORTED", -6: "TIME_ERROR", -7: "UNDERFLOW"}
DEFAULT_LEADS_MS = "100"
BURST_S = 0.020
RX_OFFSET = 50e3


class TimedTxError(RuntimeError):
    pass


# ---------------------------------------------------------------------------------------------------------------- pure analysis
def sample_time_ns(chunks, i, fs=FS):
    """Hardware time (ns) of global RX sample i from the nearest preceding chunk that carries a time stamp; None if no chunk has one."""
    best = None
    for c in chunks:
        if c["t_ns"] is not None and c["idx0"] <= i:
            best = c
        if c["idx0"] > i:
            break
    return None if best is None else best["t_ns"] + (i - best["idx0"]) / fs * 1e9


def analyze_window(chunks, det, floor, dur_s, fs=FS, tol=0.3):
    """First burst of about dur_s seconds in the RX chunks of one repetition (list of {idx0, n, t_ns | None, host, x}).
    Returns {"idx": first RF sample (global index, half-level edge), "t_ns": its hardware time or None, "host": host time of the chunk holding it,
    "level": burst power per sample, "n_bursts": ...} or None."""
    y = np.concatenate([c["x"] for c in chunks])
    base = chunks[0]["idx0"]
    segs = [s for s in det.find(y, floor) if abs(s["duration_s"] - dur_s) <= tol * dur_s]
    if not segs:
        return None
    s = segs[0]
    idx = base + s["start"]
    host = next((c["host"] for c in chunks if c["idx0"] + c["n"] > idx), chunks[-1]["host"])
    return {"idx": float(idx), "t_ns": sample_time_ns(chunks, idx, fs), "host": host, "level": s["level"], "n_bursts": len(segs),
            "run_lead_s": (s["start"] - s["run_start"]) / fs}


# ---------------------------------------------------------------------------------------------------------------- probe
class LimeProbe:
    """The Lime TX + RX streams of one SoapySDR device; everything timing related goes through here (testable with a fake device)."""

    def __init__(self, soapy, dev, tx_stream, rx_stream, fs=FS, det=None, ch=0):
        self.s, self.d, self.tx, self.rx, self.fs, self.ch = soapy, dev, tx_stream, rx_stream, fs, ch
        self.det = det or LC.Detector(block_s=0.001, hold_s=0.002, min_s=0.004)
        self.mtu = dev.getStreamMTU(rx_stream)
        self.buf = np.empty(self.mtu, np.complex64)
        self.idx = 0
        self.chunks = []
        self.overflows = 0
        self.tx_active = False
        self.flag = {"HAS_TIME": getattr(soapy, "SOAPY_SDR_HAS_TIME", HAS_TIME), "END_BURST": getattr(soapy, "SOAPY_SDR_END_BURST", END_BURST)}
        self.status_events = []

    # RX: every chunk is kept with its index, hardware time stamp and host arrival
    def read(self, seconds):
        n_goal = self.idx + int(seconds * self.fs)
        while self.idx < n_goal:
            sr = self.d.readStream(self.rx, [self.buf], self.mtu, timeoutUs=200_000)
            if sr.ret == getattr(self.s, "SOAPY_SDR_OVERFLOW", -4):
                self.overflows += 1
                continue
            if sr.ret in (0, getattr(self.s, "SOAPY_SDR_TIMEOUT", -1)):
                continue
            if sr.ret < 0:
                raise RuntimeError(f"readStream: {sr.ret}")
            t = time.perf_counter()
            has_t = bool(sr.flags & self.flag["HAS_TIME"])
            self.chunks.append({"idx0": self.idx, "n": sr.ret, "t_ns": int(sr.timeNs) if has_t else None, "host": t, "x": self.buf[:sr.ret].copy()})
            self.idx += sr.ret

    def take(self, since_idx):
        """Chunks that contain samples at or after since_idx (and drop the older ones)."""
        self.chunks = [c for c in self.chunks if c["idx0"] + c["n"] > since_idx - self.fs]    # keep 1 s of history
        return [c for c in self.chunks if c["idx0"] + c["n"] > since_idx]

    def hw_time(self):
        try:
            return int(self.d.getHardwareTime(""))
        except Exception:  # noqa: BLE001  (not implemented by the driver, or no stream running yet)
            return None

    # TX
    def tx_on(self):
        self.d.activateStream(self.tx)
        self.tx_active = True

    def tx_off(self):
        if self.tx_active:
            self.d.deactivateStream(self.tx)
            self.tx_active = False

    def write(self, burst, time_ns=None):
        """Write the burst with END_BURST (and HAS_TIME + time_ns when given); raises TimedTxError on a refused call."""
        buf = np.ascontiguousarray(burst, np.complex64)
        i, first = 0, True
        while i < len(buf):
            flags = self.flag["END_BURST"] | (self.flag["HAS_TIME"] if (time_ns is not None and first) else 0)
            try:
                sr = self.d.writeStream(self.tx, [buf[i:]], len(buf) - i, flags, int(time_ns) if (time_ns is not None and first) else 0,
                                        1_000_000)
            except Exception as e:  # noqa: BLE001
                raise TimedTxError(f"writeStream raised {e!r}") from e
            if sr.ret < 0:
                if sr.ret == getattr(self.s, "SOAPY_SDR_TIMEOUT", -1):
                    continue
                raise TimedTxError(f"writeStream returned {sr.ret} ({TX_ERRORS.get(sr.ret, '?')})")
            i += sr.ret
            first = False

    def poll_status(self):
        """TX stream status events after a burst (TIME_ERROR = stamp in the past, UNDERFLOW, ...); list of codes."""
        out = []
        for _ in range(8):
            try:
                sr = self.d.readStreamStatus(self.tx, timeoutUs=1000)
            except Exception:  # noqa: BLE001
                break
            if sr.ret in (0, getattr(self.s, "SOAPY_SDR_TIMEOUT", -1)):
                break
            out.append(sr.ret)
        self.status_events += out
        return out

    # one repetition
    def rep(self, method, burst, floor, lead_ns=0, window_s=0.9, settle_s=0.12):
        """method 'stamp' or 'now'. Returns a dict with the latencies (s) and the bookkeeping; raises TimedTxError when the write is refused."""
        self.read(settle_s)
        self.tx_on()
        try:
            self.read(0.03)
            i0 = self.idx
            h0, p0 = self.hw_time(), time.perf_counter()
            stamp = None if (h0 is None or method == "now") else h0 + lead_ns
            if method == "stamp" and stamp is None:
                raise TimedTxError("getHardwareTime() not available")
            self.write(burst, stamp)
            self.read(window_s)
            status = self.poll_status()
        finally:
            self.tx_off()
        res = analyze_window(self.take(i0), self.det, floor, len(burst) / self.fs, self.fs)
        row = {"method": method, "found": res is not None, "status_events": status, "t_submit_hw_ns": h0, "stamp_ns": stamp,
               "lead_ms": lead_ns / 1e6}
        if res is None:
            return row
        row["level_dbfs"] = float(LC.db(res["level"]))
        ref = stamp if stamp is not None else h0
        row["latency_hw_s"] = None if (res["t_ns"] is None or ref is None) else (res["t_ns"] - ref) / 1e9
        row["latency_host_s"] = res["host"] - p0
        row["rf_hw_ns"] = res["t_ns"]
        return row


def run_probe(probe, burst, floor, reps, leads_ms=(100.0,), log=print):
    """All repetitions. Order: for every lead 'reps' stamped bursts, then 'reps' 'now' bursts. Returns (metrics, info)."""
    rows, fallback = [], None
    plan = [("stamp", lead) for lead in leads_ms] + [("now", 0.0)]
    for method, lead in plan:
        for k in range(reps):
            m = method
            if fallback and method == "stamp":
                break
            try:
                r = probe.rep(m, burst, floor, int(lead * 1e6))
            except TimedTxError as e:
                fallback = f"time-stamped write refused ({e}); fell back to submit-time measurement ('now')"
                log("WARNING:", fallback)
                break
            r["lead_ms_planned"] = lead
            rows.append(r)
            if k % 10 == 0:
                log(f"{method} lead {lead:g} ms rep {k + 1}/{reps}: latency {r.get('latency_hw_s')} s (hw), {r.get('latency_host_s')} s (host)")
    metrics, info = {}, {"fallback": fallback, "rows": rows, "status_events": probe.status_events, "rx_overflows": probe.overflows}
    hw_ok = any(r.get("latency_hw_s") is not None for r in rows)
    info["method"] = "hw_time" if hw_ok else "host"
    for method, lead in plan:
        sel = [r for r in rows if r["method"] == method and r["lead_ms_planned"] == lead]
        if not sel:
            continue
        tag = f"lime_tx_stamp_lead{lead:g}ms" if method == "stamp" else "lime_tx_now"
        lat = [r.get("latency_hw_s") for r in sel]
        if method == "stamp" and any(v is not None for v in lat):
            med = float(np.median([v for v in lat if v is not None]))
            if med < -0.5 * lead / 1e3:
                info.setdefault("stamp_ignored", []).append(lead)
                tag += "_IGNORED"
        metrics[f"{tag}_hw_s"] = {"values": lat, "description": f"{method}: first RF sample at the Lime RX minus "
                                  f"{'stamp' if method == 'stamp' else 'getHardwareTime() before the write'} (one hardware clock)"}
        metrics[f"{tag}_host_s"] = {"values": [r.get("latency_host_s") for r in sel],
                                    "description": f"{method}: RX chunk arrival (host clock) minus host time of the submit; upper bound, chunk resolution"}
        info.setdefault("missing", {})[tag] = sum(1 for r in sel if not r["found"])
    return metrics, info


# ---------------------------------------------------------------------------------------------------------------- hardware
def open_probe(a, lime_s):
    """Lime opened at the lowest gain (LimeTx), RX and TX set up before either is activated, RX streaming. Returns (LimeProbe, LimeTx)."""
    from sounder.lime import RX_STREAM_ARGS, LimeTx
    radio = LimeTx(calibration="stored")                     # TX gain at minimum from the start
    d, soapy = radio.dev, radio.soapy
    RX = soapy.SOAPY_SDR_RX
    try:
        d.setSampleRate(RX, 0, FS)
        d.setFrequency(RX, 0, a.freq + RX_OFFSET)
        d.setAntenna(RX, 0, "Auto")
        d.setGain(RX, 0, a.lime_rx_gain)
        radio.configure(FS, a.freq, lime_s["gain"])
        radio.setup_stream()
        rx_stream = d.setupStream(RX, soapy.SOAPY_SDR_CF32, [0], RX_STREAM_ARGS)
        d.activateStream(rx_stream)
        return LimeProbe(soapy, d, radio.stream, rx_stream), radio
    except BaseException:
        radio.close()
        raise


def close_probe(probe, radio):
    try:
        probe.tx_off()
        probe.d.deactivateStream(probe.rx)
        probe.d.closeStream(probe.rx)
    finally:
        try:
            radio.mute()
        finally:
            radio.close()


def build_parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    LC.add_common_args(p, "lime_tx")
    p.add_argument("--lime-dbm", type=float, default=-20.0, help="Lime TX level at its port (operating-point table; at most -10 on the bench)")
    p.add_argument("--lime-rx-gain", type=float, default=50.0)
    p.add_argument("--lead-ms", default=DEFAULT_LEADS_MS, help="comma list: time stamp = hardware time + lead (stamped bursts, `reps` per lead)")
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    LC.require_conducted(a)
    leads = [float(v) for v in a.lead_ms.split(",")]
    lime_s, _ = LC.station_settings(a.lime_dbm, -35.0)
    burst = LC.tone_burst(BURST_S, lime_s["rms_dbfs"])
    lv = LC.port_levels(lime_s["lime_dbm"])
    rxk, rxfloor = LC.LIME_RX_K.get(a.lime_rx_gain, (None, None))
    print(f"Lime TX gain {lime_s['gain']} ({lime_s['lime_dbm']:.1f} dBm at the port, {lime_s['rms_dbfs']} dBFS); at its own RX "
          f"{lv['at_lime_rx_own_dbm']:.1f} dBm (on-board coupling {LC.LOSS_LIME_COUPLING_DB} dB)")
    if not a.transmit:
        print(f"DRY RUN: {a.reps} stamped bursts per lead {leads} ms and {a.reps} 'now' bursts of {BURST_S * 1e3:g} ms; no device opened.")
        if a.raw:
            a.raw.mkdir(parents=True, exist_ok=True)
            LC.to_cf32(a.raw / "probe_burst.cf32", burst)
        return 0
    out = a.out or LC.default_out("lime_tx")
    probe, radio = open_probe(a, lime_s)
    try:
        probe.read(0.8)
        floor = probe.det.floor(np.concatenate([c["x"] for c in probe.chunks[2:]]))
        print(f"RX floor {LC.db(floor):.1f} dBFS per sample (wide band)")
        metrics, info = run_probe(probe, burst, floor, a.reps, leads)
        info["rows"] = info["rows"] if len(info["rows"]) <= 400 else info["rows"][:400]
    finally:
        close_probe(probe, radio)
    LC.write_results(out, "bench.latency_lime_tx", "lime_tx", a, metrics, setup={"lime_tx": lime_s | {"table_row": None}, "levels": lv,
                     "rx_gain": a.lime_rx_gain, "rx_k_floor": [rxk, rxfloor], "stream_args": "sounder.lime TX_STREAM_ARGS / RX_STREAM_ARGS",
                     "fs": FS, "floor_dbfs": float(LC.db(floor))}, info=info)
    print("results in", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

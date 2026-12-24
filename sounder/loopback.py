# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""LimeSDR Mini loopback: transmit the sounder waveform and record it with the RX of the same board (task 0004).

    python3 -m sounder.loopback --rx-only --duration 60                     occupancy check, TX not configured
    python3 -m sounder.loopback --conducted --modulation 16qam --tx-gain 10 TX+RX at the same time, on-board coupling
    python3 -m sounder.loopback --conducted --cfo 3000 ...                  TX shifted by +3 kHz: known carrier offset

    python3 -m sounder.loopback --conducted --frame v1 --payload-mode "16-QAM 3/4" --payload-rate 28300 --payload-bytes 250
                                                                            frame v1 bursts (ADR 0014/0015), decode with analysis.rx_v1
    python3 -m sounder.loopback --conducted --frame v1 ... --emulate 13.4   Rayleigh fading fd 13.4 Hz in the TX path (task 0011);
                                                                            --emulate 5,ALPINE,7,-3 = fd, tap profile, seed, scale dB

RX is tuned to the TX frequency + --rx-offset (default +50 kHz) so the TX LO leakage and the RX DC spike stay apart;
the signal sits at --rx-offset + --cfo in the recording. Writes <out>.cf32 + <out>.sigmf-meta (recordings/ by default)
and prints the RX level; stops early if the RX gets within 1 dB of full scale. TX runs need --conducted: on-air
transmissions go only through sounder.tx --path antenna (ADR 0013). Check the decode with python3 -m sounder.rxcheck.
"""
import argparse
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import common as C
from . import frame_v1 as V1
from .channel_emu import emulate_blocks, from_spec, write_gain_log
from .lime import CALIBRATION_MODES, RX_STREAM_ARGS, LimeTx
from .measure import dbfs
from .pulse import cw_blocks, sounder_blocks
from .sigmf import utc_now, write_meta
from .soapy import rx_dc_state

REPO = Path(__file__).resolve().parent.parent


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog="python -m sounder.loopback", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--rx-only", action="store_true", help="record only, TX chain untouched")
    p.add_argument("--conducted", action="store_true", help="no antenna fitted (on-board coupling or cable + attenuator)")
    p.add_argument("--callsign", help="required without --conducted")
    p.add_argument("--yes", action="store_true")
    p.add_argument("--mode", choices=["sounder", "cw"], default="sounder")
    p.add_argument("--modulation", choices=list(C.MODULATIONS), default="qpsk")
    p.add_argument("--pilot-spacing", type=int, choices=C.PILOT_SPACINGS, default=C.PILOT_SPACING)
    p.add_argument("--frame", choices=["v0", "v1"], default="v0", help="v1: coded bursts of docs/frame-v1.md (packets with gap)")
    p.add_argument("--payload-mode", default="QPSK 1/2", help="v1: payload mode of the ladder, or 'ladder' (scan all modes)")
    p.add_argument("--payload-rate", type=float, choices=[28300, 14150, 7080], default=14150, help="v1: payload symbol rate")
    p.add_argument("--bursts-per-mode", type=int, default=10, help="v1 ladder: bursts per mode and rate")
    p.add_argument("--ladder-rates", help="v1 ladder: comma-separated payload rates (default: --payload-rate)")
    p.add_argument("--payload-bytes", type=int, default=20, help="v1: user payload bytes")
    p.add_argument("--ack", action="store_true", help="v1: header-only ACK bursts")
    p.add_argument("--gap-ms", type=float, default=20.0, help="v1: gap between bursts")
    p.add_argument("--start-counter", type=int, default=0, help="v1: first sequence number")
    p.add_argument("--rms-dbfs", type=float, default=C.RMS_DBFS)
    p.add_argument("--cw-offset", type=float, default=10e3)
    p.add_argument("--freq", type=float, default=C.CENTER_FREQ, help="TX centre frequency (before --cfo)")
    p.add_argument("--rx-offset", type=float, default=50e3, help="RX centre = freq + rx-offset")
    p.add_argument("--cfo", type=float, default=0.0, help="extra TX shift, Hz (injected carrier offset)")
    p.add_argument("--tx-gain", type=float, help="default: lowest")
    p.add_argument("--rx-gain", type=float, default=30.0)
    p.add_argument("--rx-antenna", default="Auto", help="Auto selects LNAW at 145 MHz")
    p.add_argument("--calibration", choices=CALIBRATION_MODES, default="stored")
    p.add_argument("--duration", type=float, default=10.0)
    p.add_argument("--rx-settle", type=float, default=0.5, help="RX seconds discarded at stream start (transient)")
    p.add_argument("--out", type=Path)
    p.add_argument("--emulate", metavar="FD[,PROFILE[,SEED[,GAIN_DB]]]",
                   help="channel emulator (sounder.channel_emu) between the burst source and the DAC; gain log in <out>.gain.npz")
    p.add_argument("--no-switch", action="store_true", help="do not touch the bench switch (on-board coupling setup)")
    a = p.parse_args(argv)
    a.ladder = a.frame == "v1" and a.payload_mode.strip().lower() == "ladder"
    if a.ladder:
        a.ladder_rates = [float(r) for r in (a.ladder_rates or str(a.payload_rate)).split(",")]
        a.payload_mode = "64-QAM 5/6"  # highest constellation of the scan (metadata, modulation)
    if a.frame == "v1":
        if a.mode != "sounder":
            p.error("--frame v1 sends packets: leave --mode at its default")
        try:
            a.modulation = V1.V1Config(None if a.ack else a.payload_mode).modulation
        except KeyError:
            p.error(f"unknown --payload-mode {a.payload_mode!r}")
    return a


def check_safety(a):
    if a.rx_only or a.conducted:
        return
    sys.exit("TX without --conducted would radiate: on-air runs only through sounder.tx --path antenna (ADR 0013)")


def rx_summary(x, fs, offset, bw=34e3, block_s=0.1):
    """Occupancy / level figures: power in the 34 kHz channel at `offset` per 100 ms block, noise density outside it, DC."""
    from scipy.signal import welch
    n = int(block_s * fs)
    blocks = x[:len(x) // n * n].reshape(-1, n)
    t = np.arange(n) / fs
    chan = []
    for b in blocks:
        f = np.fft.fftfreq(n, 1 / fs)
        s = np.abs(np.fft.fft(b * np.exp(-2j * np.pi * offset * t))) ** 2 / n ** 2
        chan.append(10 * np.log10(s[np.abs(f) <= bw / 2].sum() + 1e-20))
    f, pxx = welch(x, fs, nperseg=4096, return_onesided=False)
    out = (np.abs(f - offset) > bw) & (np.abs(f) > 5e3) & (np.abs(f) < 0.4 * fs)
    chan = np.array(chan)
    return {"channel_offset_hz": offset, "channel_power_dbfs_median": float(np.median(chan)),
            "channel_power_dbfs_max": float(chan.max()), "channel_power_dbfs_p99": float(np.percentile(chan, 99)),
            "noise_density_dbfs_hz": float(10 * np.log10(np.median(pxx[out]))),
            "noise_in_34k_dbfs": float(10 * np.log10(np.median(pxx[out]) * bw)),
            "dc_dbfs": float(20 * np.log10(np.abs(x.mean()) + 1e-12))}


def record(radio, st, fs, n, stop_level_dbfs=-1.0):
    """Read n RX samples from the set-up RX stream st. Returns samples, overflow count and whether the level
    limit stopped it."""
    s = radio.soapy
    d = radio.dev
    buf = np.empty(n, np.complex64)
    mtu = d.getStreamMTU(st)
    over, i, clipped = 0, 0, False
    d.activateStream(st)
    try:
        while i < n:
            sr = d.readStream(st, [buf[i:]], min(mtu, n - i), timeoutUs=1_000_000)
            if sr.ret == s.SOAPY_SDR_OVERFLOW:
                over += 1
                continue
            if sr.ret < 0:
                raise RuntimeError(f"readStream: {s.errToStr(sr.ret)}")
            chunk = buf[i:i + sr.ret]
            i += sr.ret
            if chunk.size and 20 * np.log10(np.max(np.abs(chunk)) + 1e-12) > stop_level_dbfs and i > fs:
                clipped = True
                break
    finally:
        d.deactivateStream(st)
        d.closeStream(st)
    return buf[:i], over, clipped


def make_blocks(a, cfg, fs):
    """TX sample blocks: frame v1 bursts (callsign in every header), the v0 sounder stream or a carrier."""
    if a.ladder:
        return V1.ladder_blocks_v1(a.rms_dbfs, a.gap_ms / 1e3, a.callsign or C.CALLSIGN, a.payload_bytes, a.ladder_rates,
                                   a.bursts_per_mode, V1.BROADCAST, a.start_counter)
    if a.frame == "v1":
        return V1.packet_blocks_v1(a.rms_dbfs, a.gap_ms / 1e3, a.callsign or C.CALLSIGN, a.payload_bytes, a.payload_mode,
                                   a.payload_rate, a.ack, V1.BROADCAST, a.start_counter)
    return sounder_blocks(cfg, a.rms_dbfs) if a.mode == "sounder" else cw_blocks(fs, a.cw_offset, a.rms_dbfs)


def v1_meta(a):
    """Frame v1 parameters of the run for the SigMF metadata (read by analysis.rx_v1)."""
    v1 = V1.v1_params(a.callsign or C.CALLSIGN, a.payload_bytes, a.payload_mode, a.payload_rate, a.ack, a.gap_ms / 1e3, 4,
                      a.start_counter, a.rms_dbfs)
    if a.ladder:
        v1 |= {"payload_mode": "ladder", "payload_rate": None,
               "ladder": {"rates": a.ladder_rates, "bursts_per_mode": a.bursts_per_mode}}
    return v1


def main(argv=None):
    a = parse_args(argv)
    check_safety(a)
    cfg = C.FrameConfig(modulation=a.modulation, pilot_spacing=a.pilot_spacing, callsign=a.callsign or C.CALLSIGN)
    fs = C.SYMBOL_RATE * C.SPS
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    kind = "rxonly" if a.rx_only else f"{a.mode}_{'v1_' if a.frame == 'v1' else ''}{a.modulation}"
    base = a.out or REPO / "recordings" / f"loopback_{kind}_{stamp}"
    base.parent.mkdir(parents=True, exist_ok=True)

    path = {"path": "not switched"}
    sw = None
    if not a.no_switch:
        from bench.switch import LOOPBACK_ATTENUATOR_DB, Switch, loss_db
        sw = Switch()
        # selected before the Lime is configured in this process, so the TX is silent while the relays move
        path = {**sw.select("term" if a.rx_only else "loopback", mute=lambda: None),
                "attenuator_db": None if a.rx_only else LOOPBACK_ATTENUATOR_DB,
                "switch_loss_db": None if a.rx_only else loss_db("loopback", a.freq)}
    radio = LimeTx(calibration=a.calibration)  # TX gain at minimum from the start
    d, RX = radio.dev, radio.soapy.SOAPY_SDR_RX
    tx_thread, tx_stats, stop, emu = None, {}, threading.Event(), None
    try:
        d.setSampleRate(RX, 0, fs)
        d.setFrequency(RX, 0, a.freq + a.rx_offset)
        if a.rx_antenna:
            d.setAntenna(RX, 0, a.rx_antenna)
        d.setGain(RX, 0, a.rx_gain)
        if not a.rx_only:
            radio.configure(fs, a.freq + a.cfo, a.tx_gain)
            radio.setup_stream()  # both streams exist before either starts (see LimeTx.setup_stream)
        rx_stream = d.setupStream(radio.soapy.SOAPY_SDR_RX, radio.soapy.SOAPY_SDR_CF32, [0], RX_STREAM_ARGS)
        if not a.rx_only:
            blocks = make_blocks(a, cfg, fs)
            if a.emulate:
                emu = from_spec(a.emulate, fs)
                blocks = emulate_blocks(blocks, emu)
            tx_thread = threading.Thread(
                target=lambda: tx_stats.update(radio.transmit(blocks, 1e9, stop=stop.is_set)), daemon=True)
            tx_thread.start()
            time.sleep(1.0)
        start = utc_now()
        n_settle = int(a.rx_settle * fs)
        x, over, clipped = record(radio, rx_stream, fs, int(a.duration * fs) + n_settle)
        x = x[n_settle:]  # the first ~0.25 s after the RX stream starts carry a large transient
    finally:
        stop.set()
        if tx_thread:
            tx_thread.join(10)
        rx_info = {"frequency": d.getFrequency(RX, 0), "sample_rate": d.getSampleRate(RX, 0),
                   "antenna": d.getAntenna(RX, 0), "gain": d.getGain(RX, 0),
                   "gain_elements": {n: d.getGain(RX, 0, n) for n in d.listGains(RX, 0)}, **rx_dc_state(d, RX)}
        tx_info = None if a.rx_only else radio.info()
        radio.close()
        if sw:
            sw.close()

    rms, peak = dbfs(x) if len(x) else (None, None)
    summary = rx_summary(x, fs, -a.rx_offset + a.cfo) if len(x) > fs else {}
    print(f"RX {len(x) / fs:.1f} s, RMS {rms:.1f} dBFS, peak {peak:.1f} dBFS, overflows {over}"
          f"{', STOPPED: RX near full scale' if clipped else ''}")
    if summary:
        print(f"channel at {summary['channel_offset_hz'] / 1e3:+.0f} kHz: median {summary['channel_power_dbfs_median']:.1f} dBFS, "
              f"max {summary['channel_power_dbfs_max']:.1f} dBFS; noise in 34 kHz {summary['noise_in_34k_dbfs']:.1f} dBFS; "
              f"DC {summary['dc_dbfs']:.1f} dBFS")
    x.tofile(base.with_suffix(".cf32"))
    params = {"rx_only": a.rx_only, "conducted": a.conducted, "switch": path, "rx": rx_info, "rx_offset_hz": a.rx_offset,
              "cfo_hz": a.cfo, "nominal_offset_hz": -a.rx_offset, "signal_offset_hz": -a.rx_offset + a.cfo + (a.cw_offset if a.mode == "cw" else 0.0),
              "rx_level": {"rms_dbfs": rms, "peak_dbfs": peak}, "rx_summary": summary, "rx_overflows": over, "stopped_near_full_scale": clipped}
    if not a.rx_only:
        params["tx"] = {"mode": a.mode, "rms_dbfs": a.rms_dbfs, "radio": tx_info, "stats": tx_stats,
                        "frequency_hz": a.freq + a.cfo}
        if emu is not None:
            params["tx"]["emulator"] = {"spec": a.emulate, "fd_hz": emu.fd, "seed": emu.seed, "profile": emu.profile_name,
                                        "gain_db": emu.gain_db, "peak": emu.peak, "clipped_samples": emu.n_clipped}
            write_gain_log(base.with_suffix(".gain.npz"), emu)
        if a.frame == "v1":
            params["frame_version"] = params["tx"]["frame_version"] = 1
            params["frame_v1"] = params["tx"]["frame_v1"] = v1_meta(a)
        else:
            params["tx"]["frame"] = params["frame"] = cfg.as_dict()
    write_meta(base.with_suffix(".sigmf-meta"), sample_rate=fs, center_freq=a.freq + a.rx_offset, start_time=start,
               description=f"sounder.loopback {kind}", sounder=params, dataset=base.with_suffix(".cf32").name,
               hw=f"LimeSDR Mini v2 {radio.serial}")
    print(f"wrote {base.with_suffix('.cf32')} and .sigmf-meta")
    return base


if __name__ == "__main__":
    main()

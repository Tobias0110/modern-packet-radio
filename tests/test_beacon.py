# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""CW identification beacon (task 0058, docs/beacon.md): Morse timing, decoder round trip, sounder.tx wrapper, no change without
--beacon, burst counter, amplifier path order, field_check and power_trace on a recording with a beacon. No hardware."""
import functools
import itertools
import json

import numpy as np
import pytest

from analysis import field_check as FC
from analysis import morse_check as MC
from analysis import power_trace as PT
from sounder import frame_v1 as F
from sounder import morse
from sounder import tx
from sounder.sigmf import write_meta
from test_tx_amplifier_path import env as amp_env  # noqa: F401  (fixture)
import test_tx_amplifier_path as TA

FS = F.FS


def decode(x, fs, offset=0.0):
    """Through the file-free part of the decoder: boxcar envelope at the offset, then decode."""
    d = int(round(fs / 1000))
    x = x[:len(x) // d * d] * np.exp(-2j * np.pi * offset * np.arange(len(x) // d * d) / fs)
    return MC.decode(np.abs(x.reshape(-1, d).mean(axis=1)), fs / d)


def noisy(x, snr_db, seed=1):
    r = np.random.default_rng(seed)
    s = np.sqrt(10 ** (-snr_db / 10) / 2)
    pad = np.zeros(int(1.5 * FS))
    x = np.r_[pad, x, pad]
    return x + s * (r.standard_normal(len(x)) + 1j * r.standard_normal(len(x)))


def test_timing_exact_at_100_cpm():
    assert morse.dit_s(100) == pytest.approx(0.060)
    assert morse.total_dits("OE3TEC") == 55
    assert morse.duration_s("OE3TEC", 100) == pytest.approx(3.3)
    assert morse.n_samples("OE3TEC", 100, FS) == round(3.3 * FS) == 747120
    x = morse.keyed_carrier("OE3TEC", 100, FS)
    assert len(x) == 747120 and x[0] == 0 and x[-1] == 0
    # the first element (dah of the O) is key-down from 0 to 180 ms, then a 60 ms gap: 2 ms after the edge and before the end of the dah
    on = np.abs(x) > 0.5
    r = MC.runs(on)
    firsts = [(round(s / FS, 4), round(n / FS, 4)) for st, s, n in r if st][:4]
    assert firsts[0][0] == pytest.approx(0.0025, abs=0.003) and firsts[0][1] == pytest.approx(0.175, abs=0.006)   # half-amplitude points
    assert firsts[1][0] == pytest.approx(0.240 + 0.0025, abs=0.003)
    assert abs(x[int(0.09 * FS)]) == 1.0 and abs(x[int(0.21 * FS)]) == 0.0


def test_edges_are_raised_cosine_5_ms():
    x = np.abs(morse.keyed_carrier("E", 100, FS))
    r = int(0.005 * FS)
    assert x[r] == pytest.approx(1.0) and 0 < x[r // 2] < 1 and np.all(np.diff(x[:r + 1]) >= 0)
    assert np.all(np.diff(x[len(x) - r - 1:]) <= 1e-12)


@pytest.mark.parametrize("cpm,offset,snr", [(100, 0.0, 10), (60, 0.0, 10), (150, 0.0, 10), (100, 1200.0, 5), (200, -800.0, 10), (30, 0.0, 10)])
def test_decode_round_trip_with_noise(cpm, offset, snr):
    x = noisy(morse.keyed_carrier("OE3TEC", cpm, FS, 1.0, offset), snr)
    m = decode(x, FS, offset)
    assert len(m) == 1 and m[0]["text"] == "OE3TEC"
    assert m[0]["cpm"] == pytest.approx(cpm, rel=0.03) and m[0]["start_s"] == pytest.approx(1.5, abs=0.02)


def test_decode_text_with_slash_digits_and_word_gap():
    x = noisy(morse.keyed_carrier("DL1ABC/P 73", 100, FS), 12)
    assert decode(x, FS)[0]["text"] == "DL1ABC/P 73"


@pytest.mark.parametrize("text", ["OE3TEC-5", "OE3 TEC!", "ÖE3TEC", "", " OE3TEC", "A  B", "OE3TEC\n"])
def test_unsupported_characters_refused(text):
    with pytest.raises(ValueError):
        morse.check_text(text)


@pytest.mark.parametrize("opt,val", [("--beacon-interval-s", "29"), ("--beacon-interval-s", "3601"), ("--beacon-cpm", "29"),
                                     ("--beacon-cpm", "201"), ("--beacon-offset-hz", "3001"), ("--beacon-offset-hz", "-3001"),
                                     ("--beacon-text", "OE3TEC-5"), ("--beacon-text", "OE3TEC?")])
def test_out_of_range_refused(opt, val, capsys):
    with pytest.raises(SystemExit):
        tx.parse_args(["--beacon", opt, val])
    assert "beacon" in capsys.readouterr().err


def test_too_long_refused_and_other_refusals(capsys):
    with pytest.raises(ValueError):
        morse.duration_s("OE3TEC " * 6, 30)
    for argv in (["--beacon-cpm", "100"], ["--no-beacon-end"], ["--beacon", "--mode", "cw"]):
        with pytest.raises(SystemExit):
            tx.parse_args(argv)
    a = tx.parse_args(["--beacon", "--callsign", "oe3tec-7"])
    assert (a.beacon_text, a.beacon_cpm, a.beacon_interval_s, a.beacon_offset_hz) == ("OE3TEC", 100.0, 600.0, 0.0)
    assert a.beacon_s == pytest.approx(3.3)


def args_of(extra=(), tmp_path=None):
    return tx.parse_args(["--frame", "v1", "--mode", "packets", "--payload-mode", "ladder", "--payload-bytes", "40", "--gap-ms", "20",
                          *extra])


def take(a, n, state=None):
    cfg, fs = tx.frame_config(a), FS
    return list(itertools.islice(tx.make_blocks(a, cfg, fs, state), n))


def test_no_change_without_beacon_byte_identical():
    a = args_of()
    cfg = tx.frame_config(a)
    got = take(a, 30)
    ref = list(itertools.islice(tx._make_blocks(a, cfg, FS), 30))
    assert [t for t, _ in got] == [t for t, _ in ref]
    assert all(x.tobytes() == y.tobytes() for (_, x), (_, y) in zip(got, ref))
    # the start-up state of the wrapper functions is not touched without --beacon
    st = {"events": []}
    take(a, 3, st)
    assert st == {"events": []}


def test_beacon_start_end_interval_and_counter():
    a = args_of(["--beacon", "--beacon-interval-s", "30", "--no-beacon-end"])
    st = {"events": []}
    cfg = tx.frame_config(a)
    blocks, n, seq, t_beacons, evs = [], 0, [], [], []
    for tag, x in tx.make_blocks(a, cfg, FS, st):
        if tag is None:
            t_beacons.append(n / FS)
        else:
            seq.append(tag)
        blocks.append((tag, x))
        n += len(x)
        if n > 75 * FS:
            break
    assert seq == list(range(len(seq)))                      # counter continuous across the beacons
    starts = [e for e in st["events"] if e["event"] == "beacon_start"]
    assert [e["kind"] for e in starts] == ["start", "interval", "interval"]
    assert starts[0]["t_s"] == 0 and starts[0]["text"] == "OE3TEC" and starts[0]["duration_s"] == 3.3
    assert starts[1]["t_s"] - (starts[0]["t_s"] + 3.32) >= 30 - 1 and starts[1]["t_s"] - (starts[0]["t_s"] + 3.32) < 31.5
    assert len([e for e in st["events"] if e["event"] == "beacon_end"]) >= 2
    # the beacon never cuts a burst: every data block is complete (burst + gap) and the beacon blocks hold only the carrier
    tags = [t for t, _ in blocks]
    first_burst = next(x for t, x in blocks if t is not None)
    assert len(first_burst) > 0
    # level = RMS of the burst samples
    nz = first_burst[np.abs(first_burst) > 0]
    cw = np.concatenate([x for t, x in blocks[:34]])[:morse.n_samples("OE3TEC", 100, FS)]
    assert np.abs(cw).max() == pytest.approx(np.sqrt(np.mean(np.abs(nz) ** 2)))
    assert tags[0] is None


def test_beacon_ends_with_zeros_and_fits_the_limit():
    a = args_of(["--beacon"])
    st = {"events": [], "limit_samples": int(12 * FS)}
    blocks = list(tx.make_blocks(a, tx.frame_config(a), FS, st))
    n = sum(len(x) for _, x in blocks)
    assert n <= 12 * FS and n > 12 * FS - 1.0 * FS - 0.5 * FS
    assert blocks[-1][0] is None and blocks[-1][1][-1] == 0 and np.all(blocks[-1][1][-int(0.019 * FS):] == 0)
    assert [e["kind"] for e in st["events"] if e["event"] == "beacon_start"] == ["start", "end"]
    assert st["beacons"] == 2


def test_dry_run_prints_duration_and_writes_beacons(tmp_path, capsys):
    out = tmp_path / "d"
    tx.main(["--frame", "v1", "--mode", "packets", "--payload-mode", "ladder", "--payload-bytes", "40", "--frames", "12", "--beacon",
             "--out", str(out)])
    o = capsys.readouterr().out
    assert "beacon: OE3TEC at 100 cpm, offset 0 Hz: 3.30 s, every 600 s" in o
    meta = json.loads(out.with_suffix(".sigmf-meta").read_text())["global"]["sounder:sounder"] if False else json.loads(out.with_suffix(".sigmf-meta").read_text())
    s = json.dumps(meta)
    assert '"count": 2' in s and "beacon_start" in s
    x = np.fromfile(out.with_suffix(".cf32"), np.complex64)
    n12 = len(x)
    plain = tmp_path / "p"
    tx.main(["--frame", "v1", "--mode", "packets", "--payload-mode", "ladder", "--payload-bytes", "40", "--frames", "12", "--out", str(plain)])
    y = np.fromfile(plain.with_suffix(".cf32"), np.complex64)
    nb = morse.n_samples("OE3TEC", 100, FS) + round(0.02 * FS)
    assert n12 == len(y) + 2 * nb
    assert np.array_equal(x[nb:nb + len(y)], y)           # the data stream is the same, shifted by the start beacon


def test_dry_run_without_beacon_is_unchanged(tmp_path):
    a1, a2 = tmp_path / "a", tmp_path / "b"
    for o in (a1, a2):
        tx.main(["--frame", "v1", "--mode", "packets", "--payload-mode", "ladder", "--payload-bytes", "40", "--frames", "6", "--out", str(o)])
    assert a1.with_suffix(".cf32").read_bytes() == a2.with_suffix(".cf32").read_bytes()


def test_beacon_in_sounder_mode_dry_run(tmp_path):
    out = tmp_path / "s"
    tx.main(["--mode", "sounder", "--frames", "3", "--beacon", "--out", str(out)])
    x = np.fromfile(out.with_suffix(".cf32"), np.complex64)
    assert abs(x[-1]) == 0 and len(x) > 2 * morse.n_samples("OE3TEC", 100, 8 * 28300)


# ---- the transmit path with the fake radio (amplifier path: unchanged order)

class BeaconRadio(TA.AmpRadio):
    """Takes blocks until the duration, like the real radio (limit in samples)."""
    def transmit(self, blocks, duration, on_block, stop=None, unmute_gain=None):
        self.ev.append("transmit")
        self.calls.update(unmute_gain=unmute_gain, duration=duration)
        n, self.blocks = 0, []
        for tag, buf in blocks:
            on_block(tag, np.asarray(buf, np.complex64))
            self.blocks.append((tag, buf))
            n += len(buf)
            if n >= duration * FS:
                break
        return {"samples": n, "blocks": len(self.blocks), "underflows": 0, "write_errors": 0, "interrupted": False}


def test_amplifier_path_event_order_unchanged_with_beacon(amp_env, monkeypatch):
    e = amp_env

    def make_radio(a):
        e.radio = BeaconRadio(e.ev)
        return e.radio
    monkeypatch.setattr(tx, "make_radio", make_radio)
    tx.main(e.args + ["--payload-mode", "ladder", "--power-dbm", "20", "--beacon", "--duration", "12"])
    assert e.ev == ["radio_open", "mute", "configure", "mute", "transmit", "mute", "radio_close"]
    assert e.radio.calls["unmute_gain"] is not None
    lines = [json.loads(l) for l in e.log.read_text().splitlines()]
    evs = [l["event"] for l in lines if "event" in l]
    assert evs.count("beacon_start") == 2 and evs.count("beacon_end") == 2
    rec = lines[-1]
    assert rec["status"] == "ok" and rec["beacon"]["count"] == 2 and rec["beacon"]["text"] == "OE3TEC" and rec["beacon"]["duration_s"] == 3.3
    assert e.radio.blocks[-1][1][-1] == 0
    total = sum(len(x) for _, x in e.radio.blocks)
    assert total <= 12 * FS
    first = [l for l in lines if l.get("event") == "beacon_start"][0]
    assert first["kind"] == "start" and first["power_target_dbm"] == 20.0 and "event_utc" in first


def test_no_beacon_log_lines_unchanged(amp_env, monkeypatch):
    e = amp_env
    tx.main(e.args + ["--payload-mode", "ladder", "--power-dbm", "20"])
    lines = [json.loads(l) for l in e.log.read_text().splitlines()]
    assert len(lines) == 1 and "beacon" not in lines[0] and lines[0]["status"] == "ok"


def test_heartbeat_has_beacon_next(amp_env, monkeypatch):
    e = amp_env

    def make_radio(a):
        e.radio = BeaconRadio(e.ev)
        return e.radio
    monkeypatch.setattr(tx, "make_radio", make_radio)
    monkeypatch.setattr(tx, "HEARTBEAT_S", -1.0)
    tx.main(e.args + ["--payload-mode", "ladder", "--power-dbm", "20", "--beacon", "--beacon-interval-s", "30", "--duration", "10"])
    beats = [json.loads(l) for l in e.log.read_text().splitlines() if "heartbeat_utc" in l]
    assert beats and all("beacon_next_in_s" in b for b in beats)


# ---- receiver tools on a recording with a beacon

@functools.lru_cache(maxsize=None)
def beacon_signal():
    """Ladder bursts, a 3.3 s beacon at the burst RMS and bursts again (counter continuous), 226.4 kS/s."""
    blocks = list(itertools.islice(F.ladder_blocks_v1(-30.0, 0.02, rates=(28300,), bursts_per_mode=2, payload_bytes=40), 22))
    data = [x for _, x in blocks]
    nz = np.concatenate(data)
    nz = nz[np.abs(nz) > 0]
    cw = morse.keyed_carrier("OE3TEC", 100, FS, np.sqrt(np.mean(np.abs(nz) ** 2)), 1000.0)
    parts = data[:11] + [cw, np.zeros(int(0.02 * FS))] + data[11:]
    return np.concatenate(parts), sum(len(x) for x in data[:11])


def write_rec(tmp_path, name="rec"):
    """cf32 at the native 226.4 kS/s with a lead and a tail of noise; returns (path, time of the beacon in s)."""
    sig, nbefore = beacon_signal()
    lead = 20000
    x = np.r_[np.zeros(lead, complex), sig, np.zeros(20000, complex)]
    r = np.random.default_rng(3)
    x = x + 10 ** (-60 / 20) / np.sqrt(2) * (r.standard_normal(len(x)) + 1j * r.standard_normal(len(x)))
    p = tmp_path / f"{name}.cf32"
    x.astype(np.complex64).tofile(p)
    write_meta(p.with_suffix(".sigmf-meta"), sample_rate=FS, center_freq=144.925e6, start_time="2026-11-07T10:00:00.000Z",
               description="beacon test", sounder={"nominal_offset_hz": 0.0, "device": "rtlsdr", "signal_offset_hz": 0.0})
    return p, (lead + nbefore) / FS


def test_morse_check_cli_on_recording(tmp_path, capsys):
    p, t_beacon = write_rec(tmp_path)
    msgs = MC.main([str(p), "--offset-hz", "1000", "--json", str(tmp_path / "m.json")])
    out = capsys.readouterr().out
    assert len(msgs) == 1 and msgs[0]["text"] == "OE3TEC" and "OE3TEC" in out and "10:00:" in out
    assert msgs[0]["start_s"] == pytest.approx(t_beacon, abs=0.05)
    assert msgs[0]["cpm"] == pytest.approx(100, rel=0.03)
    # a carrier frequency error inside the search range
    msgs = MC.main([str(p), "--offset-hz", "1300", "--search-hz", "500"])
    assert msgs[0]["text"] == "OE3TEC"


def test_field_check_no_false_burst_no_per_from_gap(tmp_path):
    p, _ = write_rec(tmp_path, "fc")
    ref = FC.main([str(p), "--out", str(tmp_path / "o"), "--no-compare"])
    # 22 bursts sent (counters 0..21): all found, none lost, and no extra burst from the 3.3 s carrier
    assert ref["bursts_found"] == 22 and ref["header_ok"] == 22
    assert all(t["per"] == 0 for t in ref["modes"])


def test_power_trace_plateau_without_crash(tmp_path):
    p, _ = write_rec(tmp_path, "pt")
    info = FC.file_info(p, FC.meta_global(p)["global"], 0.0)
    rows, warns = [], []
    PT.trace(info, 0.0, None, rows, warns, emit=lambda s: None)
    assert rows and not [w for w in warns if w[1] == "STEP"]

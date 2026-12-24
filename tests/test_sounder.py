# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Acceptance tests for task 0001 (sounder frame v0 and dry-run transmit tool)."""
import contextlib
import io
import json
import sys
from pathlib import Path

import numpy as np
import pytest

from sounder import common as C
from sounder.coding import bits_to_bytes, crc32_bits, prbs15_period
from sounder.frame import decode_header, frame_symbols, header_bytes, payload_bits, pilot_symbols
from sounder.measure import acf_sidelobe_db, occupied_bw, papr_db
from sounder.pulse import ContinuousShaper, packet_blocks, rrc, shape, sounder_blocks
from sounder.qam import corner_amplitude, qam_demap, qam_map
from sounder import tx

REPO = Path(__file__).resolve().parent.parent


def stream(cfg, frames=60, sps=C.SPS):
    g = sounder_blocks(cfg, C.RMS_DBFS, sps)
    return np.concatenate([next(g)[1] for _ in range(frames)])


@pytest.mark.parametrize("mod", C.MODULATIONS)
def test_occupied_bandwidth(mod):
    x = stream(C.FrameConfig(modulation=mod))
    assert occupied_bw(x, C.SYMBOL_RATE * C.SPS) <= 34e3


@pytest.mark.parametrize("mod", C.MODULATIONS)
def test_papr_prbs_payload(mod):
    """Max over mean power of one PRBS-15 period of payload symbols (pilots excluded)."""
    bps = C.MODULATIONS[mod]
    x = shape(qam_map(np.tile(prbs15_period(), bps), bps))
    trim = C.RRC_SPAN * C.SPS
    assert abs(papr_db(x[trim:-trim]) - C.PAPR_DB[mod]) <= 0.5


def test_preamble_sidelobes():
    p = C.PREAMBLE_SYMBOLS
    assert len(p) == C.PREAMBLE_LEN
    assert np.allclose(np.abs(p), 1)
    assert acf_sidelobe_db(p) <= -18
    periodic = np.abs(np.fft.ifft(np.abs(np.fft.fft(p)) ** 2))
    assert periodic[1:].max() < 1e-9 * periodic[0]


def test_preamble_sidelobes_after_matched_filter():
    """At symbol-spaced lags the shaped preamble keeps its symbol-level sidelobes (Nyquist pulse).
    Between symbols the raised-cosine pulse's own sidelobes (about -14 dB at 1.5 T) dominate for any sequence."""
    sps = C.SPS
    y = shape(C.PREAMBLE_SYMBOLS, sps)
    c = np.abs(np.correlate(y, y, "full"))[len(y) - 1::sps]
    assert 20 * np.log10(c[1:C.PREAMBLE_LEN].max() / c[0]) <= -18


@pytest.mark.parametrize("p", C.PILOT_SPACINGS)
@pytest.mark.parametrize("mod", C.MODULATIONS)
def test_pilot_positions(p, mod):
    cfg = C.FrameConfig(modulation=mod, pilot_spacing=p)
    lay = C.frame_layout(cfg)
    pos = lay.positions(C.PILOT)
    ndata = C.HEADER_SYMBOLS + cfg.payload_symbols
    nblocks = -(-ndata // (p - 1))
    assert np.array_equal(pos[:-1], C.PREAMBLE_LEN + p * np.arange(nblocks))
    assert pos[-1] == lay.length - 1
    assert np.all(lay.positions(C.PREAMBLE) == np.arange(C.PREAMBLE_LEN))
    assert len(lay.positions(C.HEADER)) == C.HEADER_SYMBOLS
    assert len(lay.positions(C.PAYLOAD)) == cfg.payload_symbols
    s = frame_symbols(cfg, 3)
    assert np.allclose(s[pos], pilot_symbols(cfg, len(pos)))
    assert np.allclose(np.abs(s[pos]), corner_amplitude(cfg.bits_per_symbol))
    assert np.allclose(np.abs(s[pos]), np.abs(s).max())  # pilots at maximum amplitude


@pytest.mark.parametrize("mod", C.MODULATIONS)
def test_callsign_in_every_header(mod):
    cfg = C.FrameConfig(modulation=mod, callsign="oe3tec")
    for counter in range(0, 2000, 37):
        s = frame_symbols(cfg, counter)
        h = decode_header(cfg, s)
        assert h == {"callsign": "OE3TEC", "counter": counter, "mode_id": cfg.mode_id,
                     "payload_symbols": cfg.payload_symbols, "crc_ok": True}
        assert header_bytes(cfg, counter).startswith(b"OE3TEC  ")


def test_header_crc_detects_errors():
    cfg = C.FrameConfig()
    s = frame_symbols(cfg, 5)
    i = C.frame_layout(cfg).positions(C.HEADER)[10]
    s[i] = -s[i]
    assert not decode_header(cfg, s)["crc_ok"]


@pytest.mark.parametrize("alpha,sps,span", [(0.2, 8, 12), (0.2, 8, 16), (0.25, 8, 12), (0.2, 16, 16), (0.35, 4, 10)])
def test_rrc_equals_reference(alpha, sps, span):
    sys.path.insert(0, str(REPO / "sim"))
    with contextlib.redirect_stdout(io.StringIO()):
        import cmp
    assert np.allclose(rrc(alpha, sps, span), cmp.rrc(alpha, sps, span), atol=1e-12)


def test_rrc_span_and_nyquist():
    h = rrc()
    assert C.RRC_SPAN >= 12 and len(h) == C.RRC_SPAN * C.SPS + 1
    rc = np.convolve(h, h)
    mid = len(rc) // 2
    zeros = rc[mid % C.SPS::C.SPS]
    zeros = np.delete(zeros, mid // C.SPS)
    assert np.max(np.abs(zeros)) < 0.01 * rc[mid]


@pytest.mark.parametrize("mod", C.MODULATIONS)
def test_qam_roundtrip_gray_unit_energy(mod):
    bps = C.MODULATIONS[mod]
    bits = np.tile(prbs15_period(), bps)
    s = qam_map(bits, bps)
    assert np.array_equal(qam_demap(s, bps), bits)
    assert abs(np.mean(np.abs(s) ** 2) - 1) < 0.01
    # Gray: horizontal neighbours differ in one bit
    m = bps // 2
    lv = np.unique(np.round(s.real, 9))
    pts = qam_demap(lv + 1j * lv[0], bps).reshape(-1, bps)[:, :m]
    assert np.all(np.sum(pts[1:] != pts[:-1], axis=1) == 1)


def test_payload_prbs_continues_and_crc32():
    cfg = C.FrameConfig(modulation="16qam")
    n = cfg.payload_prbs_bits
    both = np.r_[payload_bits(cfg, 4), payload_bits(cfg, 5)]
    assert np.array_equal(both, prbs15_period()[4 * n:6 * n])
    pcfg = C.FrameConfig(crc32=True)
    b = payload_bits(pcfg, 9)
    assert len(b) == pcfg.payload_bits
    assert np.array_equal(b[-32:], crc32_bits(b[:-32]))


def test_mode_id_roundtrip():
    for mod in C.MODULATIONS:
        for p in C.PILOT_SPACINGS:
            for rs in C.SYMBOL_RATES:
                for crc in (False, True):
                    cfg = C.FrameConfig(modulation=mod, pilot_spacing=p, symbol_rate=rs, crc32=crc)
                    assert C.FrameConfig.from_mode_id(cfg.mode_id) == cfg


def test_continuous_shaper_is_seamless():
    cfg = C.FrameConfig()
    syms = [frame_symbols(cfg, c) for c in range(3)]
    sh = ContinuousShaper()
    y = np.concatenate([sh(s) for s in syms])
    ref = shape(np.concatenate(syms))
    assert np.allclose(y, ref[:len(y)])


def test_packet_burst_ramp_and_level():
    cfg = C.FrameConfig(crc32=True)
    g = packet_blocks(cfg, -12.0, gap_s=0.01)
    _, x = next(g)
    nburst = C.frame_layout(cfg).length * C.SPS + len(rrc()) - 1
    assert len(x) == nburst + round(0.01 * cfg.symbol_rate * C.SPS)
    assert np.all(x[nburst:] == 0)
    assert abs(x[0]) < 1e-4 and abs(x[nburst - 1]) < 1e-4
    assert abs(10 * np.log10(np.mean(np.abs(x[:nburst]) ** 2)) + 12) < 0.3


def test_dry_run_writes_cf32_and_metadata(tmp_path):
    base = tmp_path / "run"
    tx.main(["--dry-run", "--frames", "5", "--out", str(base)])
    x = np.fromfile(base.with_suffix(".cf32"), np.complex64)
    meta = json.loads(base.with_suffix(".sigmf-meta").read_text())
    g = meta["global"]
    assert g["core:datatype"] == "cf32_le" and g["core:sample_rate"] == C.SYMBOL_RATE * C.SPS
    assert meta["captures"][0]["core:frequency"] == C.CENTER_FREQ
    assert len(meta["annotations"]) == 5
    assert len(x) == 5 * C.frame_layout(C.FrameConfig()).length * C.SPS + C.RRC_SPAN * C.SPS  # incl. filter tail
    assert g["sounder:frame"]["callsign"] == "OE3TEC"
    assert -12.5 < g["sounder:measured_file"]["rms_dbfs"] < -11.5
    assert g["sounder:measured_file"]["peak_dbfs"] < -3


def test_dry_run_frames_recoverable(tmp_path):
    """Matched filter + sampling at the annotated instants returns the transmitted symbols."""
    base = tmp_path / "run"
    tx.main(["--modulation", "64qam", "--frames", "4", "--out", str(base), "--start-counter", "100"])
    x = np.fromfile(base.with_suffix(".cf32"), np.complex64)
    meta = json.loads(base.with_suffix(".sigmf-meta").read_text())
    cfg = C.FrameConfig(modulation="64qam")
    h = rrc()
    y = np.convolve(x, h)[len(h) // 2:]
    for a in meta["annotations"]:
        c = a["sounder:counter"]
        z = y[a["core:sample_start"] + C.SPS * np.arange(C.frame_layout(cfg).length)]
        ref = frame_symbols(cfg, c)
        z = z * np.vdot(z, ref) / np.vdot(z, z)
        assert decode_header(cfg, z)["counter"] == c
        assert 10 * np.log10(np.mean(np.abs(ref) ** 2) / np.mean(np.abs(z - ref) ** 2)) > 35  # ISI floor of the truncated RRC


@pytest.mark.parametrize("argv,msg", [
    (["--transmit"], "--callsign"),
    (["--transmit", "--callsign", "OE3TEC", "--mode", "cw"], "--conducted"),
    (["--transmit", "--callsign", "OE3TEC", "--freq", "144.970e6"], "data segment"),
    (["--rms-dbfs", "-2"], "full scale"),
])
def test_safety_refusals(argv, msg, tmp_path):
    with pytest.raises(SystemExit) as e:
        tx.main(argv + ["--out", str(tmp_path / "x")])
    assert msg in str(e.value)
    assert not (tmp_path / "x.cf32").exists()

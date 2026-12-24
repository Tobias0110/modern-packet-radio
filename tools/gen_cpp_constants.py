# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0053 item 5: writes the C++ constants header and its JSON copy from the Python sources (never hand-copied).

    python3 tools/gen_cpp_constants.py            # writes cpp/generated/modem_constants.h and modem_constants.json
    python3 tools/gen_cpp_constants.py --check    # exit 1 when the committed files differ from the generator output (drift test)
    python3 tools/gen_cpp_constants.py --out DIR  # write somewhere else

Every constant is imported from the module that defines it (frame v1, fec, olla, airtime, hwprofile, the receiver modules); the comment
above it in the header names the Python source. The output is deterministic (no dates, no host data; floats with repr()). Header
style: C++17 `static constexpr`, UPPER_SNAKE_CASE names from the Python names (docs/cpp-port/cpp-style-guide.md sections 2.5 and 6);
macros only for the include guard. Values that the C++ code must compute itself and test against Python (filter taps, the interleaver
permutation, sequences) are NOT in the header: only the parameters that define them.
"""
import argparse
import inspect
import json
import sys
import zlib
from fractions import Fraction
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import numpy as np  # noqa: E402

from analysis import rate_adapter_0063 as RA, rate_adapter_0067 as RA67, channel_filter as CF, impulse_blanker as IB, rx_v1 as RX, rx_v1_eq as EQ, rx_v1_search as SE, rx_v1_sync as SY  # noqa: E402
from tools import spdx_headers  # noqa: E402
from modem import fec, olla  # noqa: E402
from sim import viterbi_int as VI  # noqa: E402
from sounder import coding, common, frame_v1 as F  # noqa: E402
from tnc import airtime, callsign, hwprofile, native_wire, pack  # noqa: E402

OUT_DIR = REPO / "cpp" / "generated"
GUARD = "MODEM_CONSTANTS_H"
GROUPS = []            # (group name, description)
ENTRIES = []           # dicts: group, name, value, src, hex, note


def group(name, description):
    GROUPS.append((name, description))
    return name


def add(grp, name, value, src, hex=False, note=""):
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, (tuple, list, np.ndarray)):
        value = [v.item() if isinstance(v, np.generic) else v for v in value]
    assert all(e["name"] != name for e in ENTRIES), f"duplicate constant name {name}"
    ENTRIES.append({"group": grp, "name": name, "value": value, "src": src, "hex": hex, "note": note})


def defaults(fn, *names):
    """Default values of keyword parameters of a function (so the thresholds are not copied by hand)."""
    p = inspect.signature(fn).parameters
    return {n: p[n].default for n in names}


def collect():
    ENTRIES.clear()
    GROUPS.clear()
    # ---------------------------------------------------------------- rates
    g = group("rates", "Sample and symbol rates (ADR 0019: every rate is the 226.4 kS/s device rate divided by an integer)")
    add(g, "FS", F.FS, "sounder/frame_v1.py FS", note="device / processing sample rate, S/s")
    add(g, "BASE_SPS", F.BASE_SPS, "sounder/frame_v1.py BASE_SPS", note="samples per symbol of preamble, header, ACK, base mode")
    add(g, "BASE_RATE", F.BASE_RATE, "sounder/frame_v1.py BASE_RATE", note="7075 sym/s")
    add(g, "PAYLOAD_SPS", F.PAYLOAD_SPS, "sounder/frame_v1.py PAYLOAD_SPS", note="samples per symbol of rate index 0 / 1 / 2")
    add(g, "PAYLOAD_RATES", F.PAYLOAD_RATES, "sounder/frame_v1.py PAYLOAD_RATES", note="28300 / 14150 / 7075 sym/s")
    add(g, "CLI_RATES", F.CLI_RATES, "sounder/frame_v1.py CLI_RATES", note="rounded labels of the same rates")
    add(g, "AMP_REF_SPS", F.AMP_REF_SPS, "sounder/frame_v1.py AMP_REF_SPS", note="segment amplitude = sqrt(sps / AMP_REF_SPS), equal mean power per segment")
    add(g, "CENTER_FREQ", common.CENTER_FREQ, "sounder/common.py CENTER_FREQ", note="test frequency, Hz")
    add(g, "MAX_OCCUPIED_BW", common.MAX_OCCUPIED_BW, "sounder/common.py MAX_OCCUPIED_BW", note="Hz")
    # ---------------------------------------------------------------- frame
    g = group("frame", "Frame v1 layout (docs/frame-v1.md): burst = preamble | header block | training | payload block")
    add(g, "PREAMBLE_LEN", F.PREAMBLE_LEN, "sounder/frame_v1.py PREAMBLE_LEN", note="Frank code 8x8 symbols")
    add(g, "FRANK_M", 8, "sounder/frame_v1.py PREAMBLE = frank(8)", note="Frank code order of the preamble; TRAINING = frank(6) has length TRAIN_LEN")
    add(g, "TRAIN_LEN", F.TRAIN_LEN, "sounder/frame_v1.py TRAIN_LEN", note="training symbols at the payload rate (Frank 6x6)")
    add(g, "PILOT_SPACING", F.PILOT_SPACING, "sounder/frame_v1.py PILOT_SPACING", note="default; one pilot every PILOT_SPACING symbols, one closing pilot")
    add(g, "PILOT_SPACINGS", common.PILOT_SPACINGS, "sounder/common.py PILOT_SPACINGS", note="configurable spacings")
    add(g, "PRBS9_ORDER", 9, "sounder/coding.py prbs9_period", note="pilot sign sequence: PRBS-9, period 511, seed all ones; BPSK on the diagonal")
    add(g, "PRBS9_PERIOD", 511, "sounder/coding.py prbs9_period", note="pilot sign sequence period")
    add(g, "PRBS15_TAPS", (15, 14), "sounder/coding.py prbs15", note="payload scrambler x^15 + x^14 + 1, seed all ones")
    add(g, "SCRAMBLER_MUL", 4099, "sounder/frame_v1.py scrambler_bits", note="start offset (SCRAMBLER_MUL seq + 1) mod SCRAMBLER_PERIOD")
    add(g, "SCRAMBLER_PERIOD", 32767, "sounder/frame_v1.py scrambler_bits")
    add(g, "HEADER_BYTES", F.HEADER_BYTES, "sounder/frame_v1.py HEADER_BYTES", note="big endian, see Header.pack")
    add(g, "HEADER_CRC_BYTES", F.HEADER_BYTES - 2, "sounder/frame_v1.py Header.pack", note="the header CRC-16 covers the first 20 bytes; CRC at bytes 20..21")
    add(g, "HEADER_SYMBOLS", F.HEADER_SYMBOLS, "sounder/frame_v1.py HEADER_SYMBOLS", note="data symbols of the header (QPSK 1/2), without pilots")
    add(g, "HEADER_SYMBOLS_WITH_PILOTS", airtime.HDR_SYMS, "tnc/airtime.py HDR_SYMS", note="header block symbols including pilots")
    add(g, "HEADER_MODE_ID", F.HEADER_MODE["id"], "sounder/frame_v1.py HEADER_MODE", note="ladder index of the header mode (QPSK 1/2)")
    add(g, "CALLSIGN_FIELD_LEN", 8, "sounder/frame_v1.py Header.pack", note="source callsign, space padded")
    add(g, "TYPE_DATA", F.TYPE_DATA, "sounder/frame_v1.py TYPE_DATA")
    add(g, "TYPE_ACK", F.TYPE_ACK, "sounder/frame_v1.py TYPE_ACK")
    add(g, "VERSION", F.VERSION, "sounder/frame_v1.py VERSION")
    add(g, "BROADCAST", F.BROADCAST, "sounder/frame_v1.py BROADCAST", hex=True, note="destination hash of a broadcast; a hash of 0xFFFF becomes 0xFFFE")
    add(g, "MAX_SSID_CODE", callsign.MAX_SSID_CODE, "tnc/callsign.py MAX_SSID_CODE",
        note="header byte 19 = the sender's SSID code (task 0093): 0 none, 1-15 numeric, 16-41 = A-Z; above: an invalid header")
    add(g, "NO_PAYLOAD", F.NO_PAYLOAD, "sounder/frame_v1.py NO_PAYLOAD", note="mode field value of a header-only frame")
    add(g, "MAX_CW_BYTES", F.MAX_CW_BYTES, "sounder/frame_v1.py MAX_CW_BYTES", note="codeword bytes on the air including its CRC-32")
    add(g, "CRC_BYTES", F.CRC_BYTES, "sounder/frame_v1.py CRC_BYTES", note="CRC-32 per codeword")
    add(g, "CW_USER", airtime.CW_USER, "tnc/airtime.py CW_USER", note="user bytes per codeword at most")
    add(g, "MAX_CODEWORDS", F.MAX_CODEWORDS, "sounder/frame_v1.py MAX_CODEWORDS", note="one bit per codeword of the 16-bit ACK bitmap")
    add(g, "MAX_USER_BYTES", F.MAX_CODEWORDS * airtime.CW_USER, "sounder/frame_v1.py payload_length", note="user bytes per burst at most")
    add(g, "SINR_CODE_OFFSET_DB", 10.0, "sounder/frame_v1.py sinr_code", note="report byte = round((SINR dB + 10) x SINR_CODE_STEPS_PER_DB), clipped 0..254")
    add(g, "SINR_CODE_STEPS_PER_DB", 4.0, "sounder/frame_v1.py sinr_code")
    add(g, "SINR_CODE_NONE", F.sinr_code(None), "sounder/frame_v1.py sinr_code", note="no report")
    add(g, "SINR_CODE_MAX", 254, "sounder/frame_v1.py sinr_code")
    add(g, "OFFSET_BYTES", pack.OFFSET_BYTES, "tnc/pack.py OFFSET_BYTES", note="offset field at the start of every codeword's user bytes (task 0093 D)")
    add(g, "ACK_FLAG", pack.ACK_FLAG, "tnc/pack.py ACK_FLAG", hex=True, note="bit 15 of codeword 0's offset field: the sender wants the radio ACK")
    add(g, "MAX_LOCAL_CALLS", native_wire.MAX_LOCAL_CALLS, "tnc/native_wire.py MAX_LOCAL_CALLS",
        note="local calls of a station: the primary + up to 10 aux (ARDOP MYAUX); the ACK decision's settings hold their hashes (task 0093 D)")
    add(g, "RAMP_S", airtime.RAMP_S, "tnc/airtime.py RAMP_S", note="tail of a burst after its last symbol, s")
    # ---------------------------------------------------------------- coding
    g = group("coding", "Coding: K=7 convolutional code, puncturing, interleaver (ADR 0014, 0018), CRCs")
    add(g, "CONV_G", fec.G, "modem/fec.py G", hex=True, note="octal 133 and 171; A (G[0]) first, then B; MSB acts on the newest bit")
    add(g, "CONV_K", 7, "modem/fec.py G", note="constraint length")
    add(g, "CONV_TAIL", fec.TAIL, "modem/fec.py TAIL", note="zero tail bits")
    for r, pat in fec.PUNCT.items():
        add(g, "PUNCT_" + r.replace("/", "_"), pat, "modem/fec.py PUNCT", note=f"puncture pattern of rate {r} over A1 B1 A2 B2 ... (1 = kept)")
    add(g, "INTERLEAVER_SEED", fec.INTERLEAVER_SEED, "modem/fec.py INTERLEAVER_SEED", hex=True,
        note='ADR 0018: ASCII "modm"; state = (SEED + n) mod 2^32 (1 if 0), warm-up outputs discarded, Fisher-Yates from i = n-1 down, xorshift32')
    add(g, "XORSHIFT32_SHIFTS", (13, 17, 5), "modem/fec.py _xorshift32", note="x ^= x << 13; x ^= x >> 17; x ^= x << 5")
    add(g, "INTERLEAVER_WARMUP", 8, "modem/fec.py interleaver", note="xorshift32 outputs discarded before the shuffle")
    add(g, "CRC16_POLY", 0x1021, "sounder/coding.py crc16_ccitt", hex=True, note="CRC-16/CCITT-FALSE, MSB first, no reflection, no final xor")
    add(g, "CRC16_INIT", 0xFFFF, "sounder/coding.py crc16_ccitt", hex=True)
    add(g, "CRC16_CHECK", coding.crc16_ccitt(b"123456789"), "sounder/coding.py crc16_ccitt", hex=True, note="CRC of the ASCII string 123456789 (self-test value)")
    add(g, "CRC32_POLY_REFLECTED", 0xEDB88320, "sounder/coding.py crc32_bits (zlib.crc32)", hex=True,
        note="reflected IEEE 802.3 polynomial, init and final xor 0xFFFFFFFF; sent big endian after the codeword bytes")
    add(g, "CRC32_CHECK", zlib.crc32(b"123456789"), "zlib.crc32", hex=True, note="CRC of the ASCII string 123456789 (self-test value)")
    # ---------------------------------------------------------------- modes
    g = group("modes", "Mode ladder (ADR 0014): index 0..10, header field mode id = rate << 4 | mode")
    add(g, "N_MODES", len(fec.MODES), "modem/fec.py MODES")
    add(g, "MODE_BITS_PER_SYMBOL", [m["bits_per_symbol"] for m in fec.MODES], "modem/fec.py MODES", note="2 = QPSK, 4 = 16-QAM, 6 = 64-QAM (Gray)")
    add(g, "MODE_CODE_NUM", [Fraction(m["rate"]).numerator for m in fec.MODES], "modem/fec.py MODES", note="code rate numerator")
    add(g, "MODE_CODE_DEN", [Fraction(m["rate"]).denominator for m in fec.MODES], "modem/fec.py MODES", note="code rate denominator")
    add(g, "MODE_NAME", [m["name"] for m in fec.MODES], "modem/fec.py MODES")
    add(g, "MODE_DESIGN_ES_N0_DB", [olla.DESIGN_DB[m["name"]] for m in fec.MODES], "modem/olla.py DESIGN_DB", note="design Es/N0 thresholds, dB (ADR 0014)")
    add(g, "MODE_INFO_BITS_PER_SYMBOL", [olla._bps(m) for m in fec.MODES], "modem/olla.py _bps", note="code rate x bits per symbol")
    add(g, "RATE_MASK", 3, "sounder/frame_v1.py Header.mode_id", note="symbol-rate index is 2 bits of the mode id")
    add(g, "MODE_MASK", 15, "sounder/frame_v1.py Header.mode_id")
    # ---------------------------------------------------------------- olla
    g = group("olla", "Rate controller defaults (ADR 0016; the controller is not part of the C++ module, the values are for the TNC side)")
    d = defaults(olla.Olla.__init__, "alpha", "up", "down", "margin", "lo", "hi", "lost_margin", "lost_to_base")
    for k, v in d.items():
        add(g, "OLLA_" + k.upper(), v, "modem/olla.py Olla.__init__")
    add(g, "OLLA_REF_BW", olla.REF_BW, "modem/olla.py REF_BW", note="Hz, reference bandwidth of the 34 kHz SNR")
    # ---------------------------------------------------------------- pulse
    g = group("pulse", "Pulse shaping and receiver filters (taps are computed by the C++ code; these are their parameters)")
    add(g, "RRC_ALPHA", common.RRC_ALPHA, "sounder/common.py RRC_ALPHA")
    add(g, "RRC_SPAN", common.RRC_SPAN, "sounder/common.py RRC_SPAN", note="symbols")
    add(g, "KAISER_BETA", F.KAISER_BETA, "sounder/frame_v1.py KAISER_BETA", note="TX default window on the RRC taps (ADR 0024 addendum); plain RRC is an option; windowed taps renormalised to unit energy")
    sh = F.Shaping()
    add(g, "SHAPING_RAMP_SYMBOLS", sh.ramp_symbols if sh.ramp_symbols is not None else 4, "sounder/frame_v1.py Shaping / build_burst", note="burst ramp over the outer symbols")
    add(g, "RRC_TAPS", [len(F._rrc(s)) for s in F.PAYLOAD_SPS], "sounder/frame_v1.py _rrc", note="RRC tap count at sps 8 / 16 / 32 (span x sps + 1)")
    add(g, "RRC_TAPS_SEARCH_MF", len(SE._H_MF), "analysis/rx_v1_search.py _H_MF", note="matched filter of the search stream, sps 8 at 56.6 kS/s")
    add(g, "SEARCH_DEC_FACTOR", SE.D, "analysis/rx_v1_search.py D", note="decimation of the search stream")
    add(g, "SEARCH_DEC_TAPS", len(SE._H_DEC), "analysis/rx_v1_search.py decimator_taps", note="firwin(2*10*D+1, 1/D, kaiser)")
    add(g, "SEARCH_DEC_KAISER_BETA", 5.0, "analysis/rx_v1_search.py decimator_taps", note="beta in the firwin call (not an importable name)")
    add(g, "CHANNEL_FILTER_PASS_HZ", CF.PASS_HZ, "analysis/channel_filter.py PASS_HZ")
    add(g, "CHANNEL_FILTER_STOP_HZ", CF.STOP_HZ, "analysis/channel_filter.py STOP_HZ")
    add(g, "CHANNEL_FILTER_ATT_DB", CF.ATT_DB, "analysis/channel_filter.py ATT_DB")
    add(g, "CHANNEL_FILTER_TAPS", len(CF.taps()), "analysis/channel_filter.py taps", note="signal.kaiserord + firwin: odd length")
    add(g, "CHANNEL_FILTER_TAPS_F64", np.fromfile(REPO / "sim" / "vectors" / "channel_filter" / "taps.f64", "<f8"),
        "sim/vectors/channel_filter/taps.f64", note="the stored taps of ADR 0023 (not re-derived; tests/test_cpp_constants.py checks them against analysis/channel_filter.py taps); used by the fused decimating filter of the idle stage")
    # ---------------------------------------------------------------- rate adapter
    g = group("rate_adapter", "RX rate adapters device rate -> 226.4 kS/s (task 0075 item 2b; the prototype taps are computed by the C++ code from these parameters)")
    ra_rates = (192_000, 150_000, 200_000)
    ra_rt = [RA.Rates(r, RA67.CHOSEN[r][1]) for r in ra_rates]
    ra_beta = {rt.beta for rt in ra_rt}
    assert ra_beta == {RA.BETA} and all(RA67.CHOSEN[r][0] == 16 for r in ra_rates)
    add(g, "RATE_ADAPTER_CORE_RATE_HZ", int(RA.FS_CORE), "analysis/rate_adapter_0063.py FS_CORE")
    add(g, "RATE_ADAPTER_TAPS_PER_PHASE", 16, "analysis/rate_adapter_0067.py CHOSEN (taps of every chosen design)")
    add(g, "RATE_ADAPTER_KAISER_BETA", RA.BETA, "analysis/rate_adapter_0063.py BETA", note="Kaiser window of the prototype")
    add(g, "RATE_ADAPTER_IO_RATES_HZ", [int(rt.fs_io) for rt in ra_rt], "analysis/rate_adapter_0067.py RATES / CHOSEN", note="192 kS/s (SX1255 target), 150 kS/s (HAT, 32-bit slots), 200 kS/s")
    add(g, "RATE_ADAPTER_RX_L", [rt.l_rx for rt in ra_rt], "analysis/rate_adapter_0063.py Rates.l_rx", note="up factor, 226.4 kS/s / io rate in lowest terms")
    add(g, "RATE_ADAPTER_RX_M", [rt.m_rx for rt in ra_rt], "analysis/rate_adapter_0063.py Rates.m_rx", note="down factor")
    add(g, "RATE_ADAPTER_FC_HZ", [float(RA67.CHOSEN[r][1]) for r in ra_rates], "analysis/rate_adapter_0067.py CHOSEN", note="prototype cut-off at the up rate io x L: 58 kHz at 192 kS/s, 52 kHz at 150 / 200 kS/s")
    # ---------------------------------------------------------------- blanker
    g = group("blanker", "Impulse blanker (task 0024 / 0026; analysis/impulse_blanker.py Params and module constants)")
    P = IB.Params()
    for k in ("thr", "guard_us", "merge_us", "agree_db", "occ_db", "strict_db", "max_duty", "block_us"):
        add(g, "BLANKER_" + k.upper(), getattr(P, k), "analysis/impulse_blanker.py Params." + k)
    add(g, "BLANKER_BAND_LO_HZ", P.band_lo, "analysis/impulse_blanker.py Params.band_lo", note="side band below the channel (the n12 layout of the vectors uses 25..37.5 kHz)")
    add(g, "BLANKER_BAND_HI_HZ", P.band_hi, "analysis/impulse_blanker.py Params.band_hi")
    add(g, "BLANKER_MED_MS", IB.MED_MS, "analysis/impulse_blanker.py MED_MS")
    add(g, "BLANKER_PRE_POST_US", IB.PRE_POST_US, "analysis/impulse_blanker.py PRE_POST_US")
    add(g, "BLANKER_LIMIT_WIN_S", IB.LIMIT_WIN_S, "analysis/impulse_blanker.py LIMIT_WIN_S")
    add(g, "BLANKER_DC_EXCL_HZ", IB.DC_EXCL_HZ, "analysis/impulse_blanker.py DC_EXCL_HZ")
    add(g, "BLANKER_EDGE", IB.EDGE, "analysis/impulse_blanker.py EDGE", note="usable band |f| < EDGE x fs")
    add(g, "BLANKER_MIN_BAND_HZ", IB.MIN_BAND_HZ, "analysis/impulse_blanker.py MIN_BAND_HZ")
    add(g, "BLANKER_NTAPS", IB.NTAPS, "analysis/impulse_blanker.py NTAPS", note="side-band band-pass FIR taps")
    add(g, "ERASE_NV", RX.ERASE_NV, "analysis/rx_v1.py ERASE_NV", note="noise variance given to erased symbols")
    add(g, "ERASE_SPAN", RX.ERASE_SPAN, "analysis/rx_v1.py ERASE_SPAN", note="symbols erased on each side of a blanked sample")
    # ---------------------------------------------------------------- search
    g = group("search", "Burst search v2 (analysis/rx_v1_search.py; defaults of detect())")
    dd = defaults(SE.detect, "ratio", "win_ms", "coh_threshold", "search", "top_k", "nfft", "n_fine")
    add(g, "SEARCH_EDGE_RATIO", dd["ratio"], "analysis/rx_v1_search.py detect(ratio)", note="power rise ratio of the window edge detector")
    add(g, "SEARCH_WIN_MS", dd["win_ms"], "analysis/rx_v1_search.py detect(win_ms)")
    add(g, "SEARCH_COH_THRESHOLD", dd["coh_threshold"], "analysis/rx_v1_search.py detect(coh_threshold)", note="minimum preamble correlation rho of a candidate")
    add(g, "SEARCH_SPAN", dd["search"], "analysis/rx_v1_search.py detect(search)", note="search range around an edge")
    add(g, "SEARCH_TOP_K", dd["top_k"], "analysis/rx_v1_search.py detect(top_k)")
    add(g, "SEARCH_NFFT", dd["nfft"], "analysis/rx_v1_search.py detect(nfft)")
    add(g, "SEARCH_N_FINE", dd["n_fine"], "analysis/rx_v1_search.py detect(n_fine)")
    add(g, "SEARCH_NPSD", SE.NPSD, "analysis/rx_v1_search.py NPSD")
    add(g, "SEARCH_ROT_BLOCK", SE.ROT_BLOCK, "analysis/rx_v1_search.py ROT_BLOCK")
    add(g, "SEARCH_FINE_RATIO", SE.FINE_RATIO, "analysis/rx_v1_search.py FINE_RATIO")
    add(g, "SEARCH_HYPOTHESES_HZ", SE.HYPOTHESES, "analysis/rx_v1_search.py HYPOTHESES", note="coarse CFO hypotheses, 3 kHz grid")
    add(g, "SEARCH_AMBIGUITY_CELLS", SE.AMBIGUITY_CELLS, "analysis/rx_v1_search.py AMBIGUITY_CELLS")
    add(g, "SEARCH_RRC_DELAY", SE.RRC_DELAY, "analysis/rx_v1_search.py RRC_DELAY", note="first preamble peak after the burst start, samples")
    add(g, "SYNC_HEADER_TOTAL", SY.HEADER_TOTAL, "analysis/rx_v1_sync.py HEADER_TOTAL", note="preamble + header block symbols")
    # ---------------------------------------------------------------- receiver
    g = group("receiver", "Header and payload receiver (analysis/rx_v1.py, rx_v1_eq.py)")
    add(g, "RX_NT_HDR", RX.NT_HDR, "analysis/rx_v1.py NT_HDR", note="regressor columns offered to the equalizer selection, header")
    add(g, "RX_NT_PAY", RX.NT_PAY, "analysis/rx_v1.py NT_PAY")
    add(g, "RX_PAD", RX.PAD, "analysis/rx_v1.py PAD", note="samples around a segment for the filters and the equalizer reach")
    add(g, "RX_SFO_RANGE_PPM", RX.SFO_RANGE, "analysis/rx_v1.py SFO_RANGE", note="full grid: +-range")
    add(g, "RX_SFO_STEP_PPM", RX.SFO_STEP, "analysis/rx_v1.py SFO_STEP")
    add(g, "RX_SFO_MIN_PILOTS", RX.SFO_MIN_PILOTS, "analysis/rx_v1.py SFO_MIN_PILOTS")
    add(g, "RX_SFO_PROP_RANGE_PPM", RX.SFO_PROP_RANGE, "analysis/rx_v1.py SFO_PROP_RANGE", note="reduced (5-point) grid option")
    add(g, "RX_SFO_PROP_STEP_PPM", RX.SFO_PROP_STEP, "analysis/rx_v1.py SFO_PROP_STEP")
    add(g, "RX_SFO_PROP_SKIP", RX.SFO_PROP_SKIP, "analysis/rx_v1.py SFO_PROP_SKIP", note="bursts shorter than this many symbols skip the clock search")
    add(g, "RX_SFO_GRID_DEFAULT", RX.SFO_GRID, "analysis/rx_v1.py SFO_GRID", note='"full" = specification (13-point grid, task 0057 item 2); "rec" (Python only, not in the C++ specification) and "proposal" are Python options')
    add(g, "RX_TRACK_MS", RX.TRACK_MS, "analysis/rx_v1.py TRACK_MS")
    add(g, "RX_TRACK_HALVES", RX.TRACK_HALVES, "analysis/rx_v1.py TRACK_HALVES", note="candidate half windows in pilots")
    add(g, "RX_ADAPT_TOL", RX.ADAPT_TOL, "analysis/rx_v1.py ADAPT_TOL")
    add(g, "RX_PILOT_PASS", RX.PILOT_PASS, "analysis/rx_v1.py PILOT_PASS")
    add(g, "RX_SFO_TRACK", RX.SFO_TRACK, "analysis/rx_v1.py SFO_TRACK")
    add(g, "RX_HDR_DOPPLER", RX.HDR_DOPPLER, "analysis/rx_v1.py HDR_DOPPLER")
    add(g, "RX_HDR_HALF", RX.HDR_HALF, "analysis/rx_v1.py HDR_HALF", note="header gain tracking under Doppler: half window of the local regression, pilots")
    add(g, "RX_HDR_LOCAL_RATIO", RX.HDR_LOCAL_RATIO, "analysis/rx_v1.py HDR_LOCAL_RATIO", note="the local header gain is chosen when its pilot residual is below this ratio of the static one")
    add(g, "RX_ADAPT_TRACK", RX.ADAPT_TRACK, "analysis/rx_v1.py ADAPT_TRACK")
    add(g, "RX_NV_RAW", RX.NV_RAW, "analysis/rx_v1.py NV_RAW")
    add(g, "RX_OFFSET_LS", RX.OFFSET_LS, "analysis/rx_v1.py OFFSET_LS", note="off by default (ADR 0021)")
    add(g, "RX_OFFSET_POST", RX.OFFSET_POST, "analysis/rx_v1.py OFFSET_POST")
    add(g, "EQ_KAPPA", EQ.KAPPA, "analysis/rx_v1_eq.py KAPPA", note="ridge weight in units of the noise variance estimate")
    add(g, "EQ_CONST_TOL", EQ.CONST_TOL, "analysis/rx_v1_eq.py CONST_TOL")
    add(g, "RX_DC_FIT_TOL", RX.DC_FIT_TOL, "analysis/rx_v1.py DC_FIT_TOL", note="task 0092 A (b): the PRESS factor 1 + tol of the DC column in the payload retraining")
    add(g, "EQ_TAP_COUNTS", EQ.TAP_COUNTS, "analysis/rx_v1_eq.py TAP_COUNTS", note="candidate T/2 equalizer lengths")
    add(g, "EQ_PHASE_UNWRAP", EQ.PHASE_UNWRAP, "analysis/rx_v1_eq.py PHASE_UNWRAP")
    # ---------------------------------------------------------------- timing
    g = group("timing", "Protocol timing of the ideal chain (tnc/airtime.py, ADR 0016); the hardware profiles below override the radio-dependent ones")
    add(g, "EXCHANGE_OVERHEAD_S", airtime.EXCHANGE_OVERHEAD_S, "tnc/airtime.py EXCHANGE_OVERHEAD_S")
    add(g, "HEADER_S", airtime.HEADER_S, "tnc/airtime.py HEADER_S", note="air time of preamble + header block")
    add(g, "ACK_S", airtime.ACK_S, "tnc/airtime.py ACK_S", note="header-only ACK burst incl. ramp")
    add(g, "TA_S", airtime.TA_S, "tnc/airtime.py TA_S")
    add(g, "ACK_MARGIN_S", airtime.ACK_MARGIN_S, "tnc/airtime.py ACK_MARGIN_S")
    add(g, "ACK_TIMEOUT_S", airtime.ACK_TIMEOUT_S, "tnc/airtime.py ACK_TIMEOUT_S")
    # ---------------------------------------------------------------- hardware profiles
    g = group("hwprofile", "Hardware profiles (tnc/hwprofile.py): defaults of the create() parameters of the module, all presets")
    # Task 0071: the decode-model fields and the h3_* presets are NOT exported yet (the C++ port owner decides how the module takes them; cpp/ unchanged).
    fields = [f for f in hwprofile.HwProfile.__dataclass_fields__ if f not in ("name", "measured", "decode_streaming") + hwprofile._MODEL_FIELDS]
    add(g, "HW_PROFILE_FIELDS", fields, "tnc/hwprofile.py HwProfile", note="field order of the C struct HwProfile (all seconds, 0..1)")
    for pname, prof in hwprofile.PRESETS.items():
        if prof.has_decode_model:
            continue
        pre = "HW_" + pname.upper().replace("-", "_") + "_"
        for f in fields:
            add(g, pre + f.upper(), getattr(prof, f), f"tnc/hwprofile.py PRESETS['{pname}'].{f}")
        add(g, pre + "MEASURED", list(prof.measured), f"tnc/hwprofile.py PRESETS['{pname}'].measured", note="fields that are placeholders until measured")
    # ---------------------------------------------------------------- quantiser and TX symbol chain (task 0072 item 5d)
    g = group("quantiser", "Soft-value quantiser (precision study 2026-10-29 section 3: 8 bit, adaptive scale, target 0.5) and the symbol constants of the TX chain")
    qd = defaults(VI.make_decoder, "llr_bits", "target")
    add(g, "QUANT_BITS", qd["llr_bits"], "sim/viterbi_int.py make_decoder(llr_bits)", note="soft-value width in front of the integer Viterbi")
    add(g, "QUANT_TARGET", qd["target"], "sim/viterbi_int.py make_decoder(target)", note="fraction of full scale that the mean |llr| of a codeword is mapped to")
    add(g, "QUANT_QMAX", VI.qmax_of(qd["llr_bits"]), "sim/viterbi_int.py qmax_of(QUANT_BITS)", note="2^(bits-1) - 1; -128 is never produced")
    assert len(F.TRAINING) == F.TRAIN_LEN and int(round(len(F.TRAINING) ** 0.5)) ** 2 == F.TRAIN_LEN
    add(g, "TRAINING_FRANK_M", int(round(len(F.TRAINING) ** 0.5)), "sounder/frame_v1.py TRAINING = frank(6)", note="Frank code order of the training sequence (TRAIN_LEN = m x m)")
    add(g, "PRBS9_TAP", 5, "sounder/coding.py prbs9_period (_lfsr(9, 5, ...))", note="PRBS-9 x^9 + x^5 + 1: second exponent (the order is PRBS9_ORDER)")


# ---------------------------------------------------------------- output
def ctype_of(v, hexfmt=False):
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        if hexfmt and 0 <= v < 2**32:
            return "uint32_t"
        return "int32_t" if -2**31 <= v < 2**31 else "int64_t"
    if isinstance(v, float):
        return "double"
    if isinstance(v, str):
        return "const char*"
    raise TypeError(type(v))


def lit(v, hexfmt):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return f"0x{v:X}u" if hexfmt and v >= 0 else str(v)
    if isinstance(v, float):
        s = repr(v)
        return s if any(c in s for c in ".en") else s + ".0"
    if isinstance(v, str):
        return json.dumps(v)
    raise TypeError(type(v))


def render_header():
    L = ["// GENERATED by tools/gen_cpp_constants.py from the Python sources. DO NOT EDIT: tests/test_cpp_constants.py fails on any difference.",
         f"// SPDX-License-Identifier: {spdx_headers.SPDX_ID}", f"// Copyright (C) {spdx_headers.HOLDER}",
         "// Task 0053 item 5, docs/cpp-port/porting-guide.md section 3. C++17 (static constexpr, docs/cpp-port/cpp-style-guide.md); names follow the Python names.",
         "// Values the C++ code computes itself (filter taps, interleaver permutation, sequences) are not listed; their parameters are.",
         f"#ifndef {GUARD}", f"#define {GUARD}", "", "#include <cstddef>", "#include <cstdint>", ""]
    for gname, desc in GROUPS:
        L.append(f"// ---------------------------------------------------------------- {gname}: {desc}")
        for e in (x for x in ENTRIES if x["group"] == gname):
            v, name = e["value"], e["name"]
            L.append("// " + e["src"] + (": " + e["note"] if e["note"] else ""))
            if isinstance(v, list):
                if not v:
                    L.append(f"static constexpr std::size_t {name}_COUNT = 0;")
                    continue
                t = ctype_of(v[0], e["hex"])
                assert all(ctype_of(x, e["hex"]) == t for x in v), name
                body = ", ".join(lit(x, e["hex"]) for x in v)
                L.append(f"static constexpr std::size_t {name}_COUNT = {len(v)};")
                L.append(f"static constexpr {t} {name}[{len(v)}] = {{{body}}};")
            else:
                t = ctype_of(v, e["hex"])
                if t == "const char*":
                    L.append(f"static constexpr const char* {name} = {lit(v, False)};")
                else:
                    L.append(f"static constexpr {t} {name} = {lit(v, e['hex'])};")
        L.append("")
    L.append(f"#endif  // {GUARD}")
    return "\n".join(L) + "\n"


def render_json():
    out = {"generator": "tools/gen_cpp_constants.py", "groups": {}}
    for gname, desc in GROUPS:
        out["groups"][gname] = {"description": desc, "constants": {
            e["name"]: {"value": e["value"], "source": e["src"], **({"note": e["note"]} if e["note"] else {})}
            for e in ENTRIES if e["group"] == gname}}
    return json.dumps(out, indent=1) + "\n"


# ---------------------------------------------------------------- error codes (task 0081 item B4; the list is tools/cpp_error_codes.py)
def _error_codes():
    import cpp_error_codes as EC     # tools/ is this script's directory
    names = [c[0] for c in EC.CODES]
    values = [c[1] for c in EC.CODES]
    assert len(set(names)) == len(names) and len(set(values)) == len(values), "error code names and values are unique"
    groups = {g[0] for g in EC.GROUPS}
    assert all(0 < v <= 0xFFFF and (v >> 8) in groups for v in values), "every value is in a declared group"
    return EC


def render_error_codes_h():
    EC = _error_codes()
    L = ["// GENERATED by tools/gen_cpp_constants.py from tools/cpp_error_codes.py. DO NOT EDIT: tests/test_cpp_constants.py fails on any difference.",
         f"// SPDX-License-Identifier: {spdx_headers.SPDX_ID}", f"// Copyright (C) {spdx_headers.HOLDER}",
         "// The module's error codes (docs/cpp-port/cpp-style-guide.md 4.1): one enum for the whole module, grouped by subsystem (high byte = group).",
         "#ifndef MODEM_GENERATED_ERROR_CODES_H", "#define MODEM_GENERATED_ERROR_CODES_H", "", "#include <cstdint>", "", "namespace modem {", "",
         "enum class ErrorCode : uint16_t {"]
    for gv, gname, gdesc in EC.GROUPS:
        L.append(f"    // {gname}: {gdesc}")
        for name, v, desc in (c for c in EC.CODES if c[1] >> 8 == gv):
            L.append(f"    {name} = 0x{v:04X},   // {desc}")
    L += ["};", "", f"static constexpr int32_t ERROR_CODE_COUNT = {len(EC.CODES)};", "",
          "// The name of a code (\"OUT_OF_MEMORY\"); \"UNKNOWN_ERROR_CODE\" for a value that is not in the list.",
          "const char* error_code_name(ErrorCode code);", "", "// Every code of the list in its order (for tests).",
          "ErrorCode error_code_at(int32_t index);", "", "}  // namespace modem", "", "#endif  // MODEM_GENERATED_ERROR_CODES_H"]
    return "\n".join(L) + "\n"


def render_error_codes_cpp():
    EC = _error_codes()
    L = ["// GENERATED by tools/gen_cpp_constants.py from tools/cpp_error_codes.py. DO NOT EDIT: tests/test_cpp_constants.py fails on any difference.",
         f"// SPDX-License-Identifier: {spdx_headers.SPDX_ID}", f"// Copyright (C) {spdx_headers.HOLDER}", '#include "error_codes.h"', "", "namespace modem {", "",
         "const char* error_code_name(ErrorCode code) {", "    switch (code) {"]
    for name, _, _ in EC.CODES:
        L.append(f'    case ErrorCode::{name}: return "{name}";')
    L += ["    }", '    return "UNKNOWN_ERROR_CODE";', "}", "", "ErrorCode error_code_at(int32_t index) {",
          "    static constexpr ErrorCode ALL[ERROR_CODE_COUNT] = {" + ", ".join(f"ErrorCode::{c[0]}" for c in EC.CODES) + "};",
          "    return ALL[index];", "}", "", "}  // namespace modem"]
    return "\n".join(L) + "\n"


def render_error_codes_json():
    EC = _error_codes()
    return json.dumps({"generator": "tools/gen_cpp_constants.py", "source": "tools/cpp_error_codes.py",
                       "groups": {g[1]: {"value": g[0], "description": g[2]} for g in EC.GROUPS},
                       "codes": [{"name": n, "value": v, "description": d} for n, v, d in EC.CODES]}, indent=1) + "\n"


def generate():
    collect()
    return {"modem_constants.h": render_header(), "modem_constants.json": render_json(),
            "error_codes.h": render_error_codes_h(), "error_codes.cpp": render_error_codes_cpp(), "error_codes.json": render_error_codes_json()}


def counts():
    return {g: sum(1 for e in ENTRIES if e["group"] == g) for g, _ in GROUPS}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="compare with the committed files, exit 1 on a difference")
    ap.add_argument("--out", default=str(OUT_DIR))
    a = ap.parse_args(argv)
    files = generate()
    out = Path(a.out)
    if a.check:
        bad = [n for n, t in files.items() if not (out / n).is_file() or (out / n).read_text() != t]
        if bad:
            print("cpp constants differ from the generator output: " + ", ".join(bad) + " (run tools/gen_cpp_constants.py)")
            return 1
        print("cpp constants up to date")
        return 0
    out.mkdir(parents=True, exist_ok=True)
    for n, t in files.items():
        (out / n).write_text(t)
    c = counts()
    print(f"{sum(c.values())} constants in {len(c)} groups: " + ", ".join(f"{k} {v}" for k, v in c.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())

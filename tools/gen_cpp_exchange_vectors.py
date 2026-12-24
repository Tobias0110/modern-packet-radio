# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0093 D: test vectors for the C++ ACK decision of the receiver (cpp/src/exchange/), generated from the Python reference (porting guide 3)
into cpp/tests/vectors/exchange.json (kind "exchange").

    python3 tools/gen_cpp_exchange_vectors.py            # writes exchange.json
    python3 tools/gen_cpp_exchange_vectors.py --check    # exit 1 when the committed file differs from the generator output
    python3 tools/gen_cpp_exchange_vectors.py --bounds   # prints the stated bounds (expiry of the answered table, late-ACK bound of three bursts) per profile

The specification is docs/cpp-port/design-note-receiver-ack-20261212.md section 4 (rules 1-7 of 4.2). The Python reference of each part:
  source_address   frame_v1.address_hash(Header.source_call) of a received header (raw source-field bytes, byte 19); SSID_OUT_OF_RANGE where
                   format_call raises ValueError, NOT_ASCII where callsign_hash raises UnicodeEncodeError. Where Python's tnc.callsign.address
                   re-canonicalises a received text that no Python sender writes (a field ending in '-0' or '-0N'), the C++ hashes the text as
                   received: those cases carry "canonical_differs" and the literal hash (review package 0093 section D).
  single           (a) one decoded burst: rules 1-3 and 5 as the note writes them (ref_decide below), rules 4, 6, 7 by RxAssembly.ack_wanted
                   (probe=True for rule 4, the decoded codeword 0 for rule 6, the codeword count for rule 7); the ACK header of an answered burst is
                   rx_v1.ack_for_burst(record, source=the local call that was addressed), packed.
  exchanges        (b) whole exchanges of tnc.radio_ack.run_exchange (the emulator's receiver): every transmission with its candidate and the answer
                   run_exchange gave (the `answers` it hands to env.ack_ok); the rules give the C++ status. A transmission where the rules and
                   run_exchange differ is marked "divergence" with the cause (note 4.2: "if the porting agent finds an exchange where rules 1-7 and
                   run_exchange answer differently, it reports it").
  ack_bursts       frame_v1.build_burst of ACK headers (with and without an SSID): the packed header bytes and every STRIDE-th sample.
  timing           ack_timing of note 4.4 in device samples: the earliest start and the per-burst late bound (task 0094 C: the sender's time-out
                   HwProfile.ack_timeout_for with the receiver's own decode model and k, m of the profile) of three example bursts per profile.
  decode_grid      the 198 cells of the decode fit of the product profile (analysis/results/pi_checks_0091/board_demod_v3b.log, V3b on; the
                   streaming profile h3_streaming on the same cells): f = HwProfile.decode_ready_s and the time-out ack_timeout_for, exact (float
                   samples) and rounded; C++ must be within one sample.
  late_grid        the 165 cells (11 modes x 3 rates x 1 / 64 / 512 / 2048 / 7936 user bytes) of the update 81 report (question 2): an ACK that
                   starts at the receiver's own decode-ready time is never counted late (late: the ACK's END after the bound).
The decode model, k and m are read from the profile (`decode_model`), never copied: a change of the profile needs only a regeneration.
Times are device samples at DEVICE_RATE (the SX1255 rate of the product, 192 kS/s; porting guide 7: time in the module is the device counter).
"""
import argparse
import hashlib
import json
import math
import struct
import sys
import types
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from analysis import rx_v1  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402
from tnc import airtime, ax25, callsign as cs, hwprofile, limits, native_wire, pack  # noqa: E402
from tnc.aggregator import Aggregator, RateBook  # noqa: E402
from tnc.radio_ack import RxAssembly, run_exchange  # noqa: E402

OUT = REPO / "cpp" / "tests" / "vectors" / "exchange.json"
SEED = 93041
DEVICE_RATE = 192000
STRIDE = 16
PRODUCT_PROFILE = hwprofile.PRODUCT_PRESET     # owner 2026-12-16 (task 0094): pi4_hat150, the image's MODEM_HW_PROFILE
FIT_LOG = REPO / "analysis" / "results" / "pi_checks_0091" / "board_demod_v3b.log"     # the decode fit of pi4_hat150 (198 cells, V3b on)
FIT_SECTION = "demod_neon_v3b1"
LATE_GRID_SIZES = (1, 64, 512, 2048, 7936)       # user bytes of the 165-cell grid of the update 81 report (45 cells above the old 53.21 ms)
TABLE_CAPACITY = 8
STATUS_RULE = {"NO_ACKS_DISABLED": 1, "NO_HEADER": 2, "NO_NOT_DATA": 2, "NO_SSID_INVALID": 2, "NO_SOURCE_NOT_ASCII": 2, "NO_PAYLOAD_INVALID": 2,
               "NO_PAYLOAD_OVER_CAPACITY": 2, "NO_BROADCAST": 3, "NO_NOT_ADDRESSED": 3, "ANSWER_HEADER_ONLY": 4, "NO_HEADER_ONLY_REFUSED": 4,
               "ANSWER_REPEAT": 5, "ANSWER_FLAG": 6, "NO_FLAG_CLEAR": 6, "ANSWER_CODEWORD0_LOST": 7, "NO_SINGLE_CODEWORD_LOST": 7}


def fl(x):
    return float("%.9g" % x)


def samples(seconds):
    return int(round(seconds * DEVICE_RATE))


# ---------------------------------------------------------------- the stated bounds (task 0093 D.2, D.4; decision 7c)
def longest_burst():
    """(air time s, mode, rate) of the longest data burst: MAX_USER_BYTES in the slowest mode at the slowest symbol rate."""
    n = F.MAX_CODEWORDS * airtime.CW_USER
    return max((airtime.burst_s(n, m, r), m, r) for m in range(len(F.fec.MODES)) for r in range(3))


def burst_of(mode, rate, n_user):
    return types.SimpleNamespace(opt=types.SimpleNamespace(mode=mode, rate=rate), n_user=n_user)


def late_bound_s(hw, mode, rate, n_user, min_ack_delay_s=0.0):
    """Task 0094 C (owner 2026-12-16): the late-ACK bound of a burst = the end of the sender's ACK slot as the sender computes it,
    HwProfile.ack_timeout_for = TA + ACK + m + max(0, g - TA/2), g = max(TA/2, min ACK delay, f x (1 + k)), from the end of the burst. A header-only
    burst (mode NO_PAYLOAD, n_user 0) has no decode term (the probe time-out of run_exchange: ack_timeout_s + ack_delay_extra_s)."""
    if mode == F.NO_PAYLOAD:
        return hw.probe_timeout_s(min_ack_delay_s)
    return hw.ack_timeout_for(burst_of(mode, rate, n_user), None, min_ack_delay_s)


def decode_model(hw, rate_hz=DEVICE_RATE):
    """Settings.decode of the C++ (cpp/src/exchange/settings.h DecodeModel) from a hardware profile, in device samples: c0, c1 per information bit,
    c2 per symbol of the three payload rates, the streaming flag, k and m of the sender's rule (HwProfile.ack_ready_k, ack_margin_total_s). The
    receiver's own model: what the sender assumes of it when both run the same profile (the product)."""
    return {"c0": fl(hw.decode_c0_s * rate_hz), "c1_per_bit": fl(hw.decode_c1_s_per_bit * rate_hz),
            "c2_per_symbol": [fl(c * rate_hz) for c in hw.decode_c2_s_per_symbol], "streaming": bool(hw.decode_streaming),
            "k": fl(hw.ack_ready_k), "margin": int(round(hw.ack_margin_total_s * rate_hz)),
            "tx_output_latency": int(round(hw.tx_output_latency_s * rate_hz))}


# the three example bursts of the report (task 0094 C.3): (name, mode, rate, user bytes)
def example_bursts():
    _, m, r = longest_burst()
    return (("header-only burst (a probe; its answer is the ACK burst)", F.NO_PAYLOAD, 0, 0),
            ("1000 user bytes in 64-QAM 3/4 at 28.3 ksym/s", 9, 0, 1000),
            ("the longest slow burst: 7936 user bytes, %s at 7.08 ksym/s" % F.fec.MODES[m]["name"], m, r, F.MAX_CODEWORDS * airtime.CW_USER))


def answer_expiry_s(hw, min_ack_delay_s=0.0):
    """Design note 4.1: the bound of one exchange = four transmissions (the first + retry_max 3) of the longest burst, each with its ACK slot (the
    sender's ACK time-out of that burst, HwProfile.ack_timeout_for, the longest wait before a repeat)."""
    d, m, r = longest_burst()
    burst = types.SimpleNamespace(opt=types.SimpleNamespace(mode=m, rate=r), n_user=F.MAX_CODEWORDS * airtime.CW_USER)
    return 4 * (d + hw.ack_timeout_for(burst, None, min_ack_delay_s))


def bounds():
    out = {}
    d, m, r = longest_burst()
    for name in dict.fromkeys((PRODUCT_PROFILE, "pi4_batch_neon", "protocol")):
        hw = hwprofile.PRESETS[name]
        rows = {}
        for delay in (0.0, limits.ACK_DELAY_RANGE_S[1]):
            late = []
            for text, mode, rate, n in example_bursts():
                t = late_bound_s(hw, mode, rate, n, delay)
                late.append({"burst": text, "mode": mode, "rate": rate, "n_user": n, "late_ack_bound_s": fl(t), "late_ack_bound_192k": samples(t),
                             "late_ack_bound_150k": int(round(t * 150000))})
            rows[str(delay)] = {"late_ack_bound": late, "answer_expiry_s": fl(answer_expiry_s(hw, delay)),
                                "answer_expiry_192k": samples(answer_expiry_s(hw, delay)), "answer_expiry_150k": int(round(answer_expiry_s(hw, delay) * 150000))}
        out[name] = {"ta_s": fl(hw.ta_s), "ack_s": fl(hw.ack_s), "k": fl(hw.ack_ready_k), "m_s": fl(hw.ack_margin_total_s), "min_ack_delay": rows}
    return {"longest_burst_s": fl(d), "longest_burst_mode": m, "longest_burst_rate": r, "profiles": out}


# ---------------------------------------------------------------- settings
SETTINGS = []          # every distinct settings value of the file; cases refer to it by index


def settings_index(st):
    if st not in SETTINGS:
        SETTINGS.append(st)
    return SETTINGS.index(st)


def settings(calls, acks=True, header_only=True, min_delay_s=0.0, hw=None):
    hw = hw or hwprofile.PRESETS[PRODUCT_PROFILE]
    lc = []
    for c in calls:
        base, code = cs.split(c)
        lc.append({"text": c, "hash": F.address_hash(c), "base_hex": base.upper().ljust(8).encode("ascii")[:8].hex(), "ssid": code})
    return {"acks_enabled": acks, "answer_header_only": header_only, "local_calls": lc, "min_ack_delay": samples(min_delay_s),
            "turnaround": samples(hw.ta_s), "ack_duration": samples(hw.ack_s), "decode": decode_model(hw),
            "answer_expiry": samples(answer_expiry_s(hw, min_delay_s))}


# ---------------------------------------------------------------- the reference of the rules
def raw_header(source_field, ssid, dest, seq, mode=F.NO_PAYLOAD, rate=0, length=0, type_=F.TYPE_DATA):
    """22 header bytes with the source field exactly as given (Header.pack upper-cases; received air data need not be)."""
    body = (struct.pack(">B8sHH", type_ << 4 | F.VERSION, bytes(source_field), dest & 0xFFFF, seq & 0xFFFF)
            + struct.pack(">BHHBB", (rate & 3) << 4 | (mode & 15), length, 0, 255, ssid))
    return body + struct.pack(">H", F.crc16_ccitt(body))


def source_address(h):
    """(status, hash, literal hash) of Header.source_call: Python's address_hash and the hash of the text as received."""
    try:
        call = h.source_call
    except ValueError:
        return "SSID_OUT_OF_RANGE", None, None
    try:
        return "VALID", F.address_hash(call), F.callsign_hash(call)
    except UnicodeEncodeError:
        return "NOT_ASCII", None, None


def key_of(h, raw):
    return (bytes(raw[1:9]), h.src_ssid)


def ref_decide(c, table, st):
    """Rules 1-7 of design note 4.2. c: dict of the candidate (h = Header.unpack, raw = the 22 bytes, crc_ok, demod, cw_ok list, cw0 = user bytes
    of codeword 0 or None, end). table: {key: (seq, end)}. Returns (status, local index or -1); updates the table like the C++."""
    h = c["h"]
    if not st["acks_enabled"]:
        return "NO_ACKS_DISABLED", -1
    if not c["crc_ok"]:
        return "NO_HEADER", -1
    if h.type != F.TYPE_DATA:
        return "NO_NOT_DATA", -1
    sa, _, lit = source_address(h)
    if sa == "SSID_OUT_OF_RANGE":
        return "NO_SSID_INVALID", -1
    if sa == "NOT_ASCII":
        return "NO_SOURCE_NOT_ASCII", -1
    header_only = h.mode == F.NO_PAYLOAD
    if not header_only and not h.has_payload:
        return "NO_PAYLOAD_INVALID", -1
    n = len(F.codeword_sizes(h.length)) if h.has_payload else 0
    if n > F.MAX_CODEWORDS:
        return "NO_PAYLOAD_OVER_CAPACITY", -1
    if h.dest == F.BROADCAST:
        return "NO_BROADCAST", -1
    local = next((i for i, lc in enumerate(st["local_calls"]) if lc["hash"] == h.dest), -1)
    if local < 0:
        return "NO_NOT_ADDRESSED", -1
    rx = RxAssembly([])
    k = key_of(h, c["raw"])
    if header_only:
        if not (st["answer_header_only"] and rx.ack_wanted(0, probe=True)):
            return "NO_HEADER_ONLY_REFUSED", local
        status = "ANSWER_HEADER_ONLY"
    elif k in table and table[k][0] == h.seq and c["end"] - table[k][1] <= st["answer_expiry"]:
        status = "ANSWER_REPEAT"
    elif c["cw0"] is not None:
        if not rx.ack_wanted(n, c["cw0"]):
            return "NO_FLAG_CLEAR", local
        status = "ANSWER_FLAG"
    else:
        if not rx.ack_wanted(n, None):
            return "NO_SINGLE_CODEWORD_LOST", local
        status = "ANSWER_CODEWORD0_LOST"
    table[k] = (h.seq, c["end"])     # the single cases and the exchanges never fill the table (capacity TABLE_CAPACITY)
    return status, local


def ack_hex(c, st, local):
    """rx_v1.ack_for_burst of the candidate as a receive() record, with the addressed local call as the ACK's source."""
    rec = {"header": c["h"], "sinr_pay_db": c["sinr"][0], "sinr_pay_pilot_db": c["sinr"][1], "sinr_hdr_db": c["sinr"][2]}
    if c["demod"]:
        rec["cw_ok"] = list(c["cw_ok"])
    a = rx_v1.ack_for_burst(rec, source=st["local_calls"][local]["text"])
    return a.pack().hex()


def nan_or(x):
    return None if x is None or not np.isfinite(x) else fl(x)


def candidate_json(c):
    head = (c["cw0"] or b"")[:pack.OFFSET_BYTES].ljust(pack.OFFSET_BYTES, b"\0") if c["cw0"] is not None else bytes(pack.OFFSET_BYTES)
    return {"header_hex": bytes(c["raw"]).hex(), "crc_ok": c["crc_ok"], "payload_demodulated": c["demod"],
            "cw_ok": F.ack_bitmap(c["cw_ok"]) if c["demod"] else 0, "cw0_hex": head.hex(),
            "sinr": [nan_or(v) for v in c["sinr"]], "end": c["end"]}


def candidate(raw, crc_ok=True, demod=None, cw_ok=None, cw0=None, sinr=(20.5, 19.75, 17.0), end=1000000):
    h = F.Header.unpack(raw)
    n = len(F.codeword_sizes(h.length)) if h.has_payload else 0
    if demod is None:
        demod = h.has_payload
    cw_ok = list(cw_ok) if cw_ok is not None else ([True] * n if demod else [])
    if demod and cw_ok and cw_ok[0] and cw0 is None:
        cw0 = b"\x80\x00" + bytes(max(0, F.codeword_sizes(h.length)[0] - F.CRC_BYTES - 2))
    if not (demod and cw_ok and cw_ok[0]):
        cw0 = None
    sinr = tuple(np.nan if v is None else v for v in sinr)
    return {"h": h, "raw": raw, "crc_ok": crc_ok, "demod": demod, "cw_ok": cw_ok, "cw0": cw0, "sinr": sinr, "end": end}


# ---------------------------------------------------------------- (a) single bursts
def field(text):
    return text.encode("latin-1").ljust(8, b" ")[:8]


def single_cases():
    st = settings(["OE3BBB", "OE3BBB-1", "OE3BBB-C", "WIDE1-1"])
    st_off = dict(st, acks_enabled=False)
    st_noprobe = dict(st, answer_header_only=False)
    me, aux1, auxc, alias = (lc["hash"] for lc in st["local_calls"])
    L = lambda n: F.payload_length(n)  # noqa: E731
    exp = st["answer_expiry"]
    cases = []

    def add(name, c, s=st, table=None):
        cases.append((name, c, s, dict(table or {})))

    src = field("OE3AAA")
    add("acks disabled", candidate(raw_header(src, 1, aux1, 1, 6, 0, L(1200))), st_off)
    add("header CRC failed", candidate(raw_header(src, 1, aux1, 2, 6, 0, L(1200)), crc_ok=False))
    add("an ACK is never answered", candidate(raw_header(src, 0, me, 3, type_=F.TYPE_ACK)))
    add("type 7 is not data", candidate(raw_header(src, 0, me, 4, 6, 0, L(300), type_=7)))
    for code in (42, 63, 0xC0):
        add(f"SSID code {code} is an invalid header", candidate(raw_header(src, code, me, 5, 6, 0, L(300))))
    add("non-ASCII source", candidate(raw_header(b"OE3\xc4AA  ", 0, me, 6, 6, 0, L(300))))
    add("mode 12 with a length", candidate(raw_header(src, 0, me, 7, 12, 0, L(300)), demod=False))
    add("mode 6 with length 4", candidate(raw_header(src, 0, me, 8, 6, 0, 4), demod=False))
    add("length of 17 codewords", candidate(raw_header(src, 0, me, 9, 6, 0, 8001), demod=False))
    add("broadcast with the flag", candidate(raw_header(src, 0, F.BROADCAST, 10, 6, 0, L(300))))
    add("another SSID of our base", candidate(raw_header(src, 0, F.address_hash("OE3BBB-2"), 11, 6, 0, L(300))))
    add("a foreign station", candidate(raw_header(src, 0, F.address_hash("DL1ABC"), 12, 6, 0, L(300))))
    for name, d in (("primary", me), ("aux -1", aux1), ("aux -C", auxc), ("alias WIDE1-1", alias)):
        add(f"header-only to the {name}", candidate(raw_header(src, 3, d, 13, F.NO_PAYLOAD)))
    add("header-only refused (7b)", candidate(raw_header(src, 3, me, 14, F.NO_PAYLOAD)), st_noprobe)
    add("header-only with no header SINR", candidate(raw_header(src, 0, aux1, 15, F.NO_PAYLOAD), sinr=(None, None, None)))
    add("header-only refused although in the table", candidate(raw_header(src, 0, me, 16, F.NO_PAYLOAD)), st_noprobe,
        {(src, 0): (16, 999000)})
    rep = raw_header(src, 17, aux1, 20, 6, 0, L(400))
    add("a repeat in the table (rule 5)", candidate(rep, cw_ok=[False]), table={(src, 17): (20, 950000)})
    add("a repeat at the expiry", candidate(rep, cw_ok=[False]), table={(src, 17): (20, 1000000 - exp)})
    add("a repeat past the expiry", candidate(rep, cw_ok=[False]), table={(src, 17): (20, 1000000 - exp - 1)})
    add("another sequence of the source in the table", candidate(rep, cw_ok=[False]), table={(src, 17): (19, 990000)})
    add("the same sequence from another SSID", candidate(rep, cw_ok=[False]), table={(src, 18): (20, 990000)})
    add("a repeat with codeword 0 decoded and no flag", candidate(rep, cw0=b"\x00\x10" + bytes(394)), table={(src, 17): (20, 990000)})
    for n_user, oks, cw0, name in ((1200, [True, True, True], None, "flag set, all decoded"),
                                   (1200, [True, False, True], b"\x00\x00" + bytes(398), "flag clear"),
                                   (1200, [True, True, False], b"\x7f\xff" + bytes(398), "every bit but the flag"),
                                   (1, [True], b"\x80", "codeword 0 of one user byte"),
                                   (2, [True], b"\x80\x00", "codeword 0 of two user bytes with the flag"),
                                   (1200, [False, True, True], None, "codeword 0 lost of three"),
                                   (1200, [False, False, False], None, "all lost of three"),
                                   (300, [False], None, "single codeword lost"),
                                   (7936, [False] + [True] * 15, None, "16 codewords, codeword 0 lost"),
                                   (7936, [True] * 16, None, "16 codewords, flag")):
        add(name, candidate(raw_header(src, 16, aux1, 30 + len(cases), 6, 0, L(n_user)), cw_ok=oks, cw0=cw0))
    add("payload not demodulated, three codewords", candidate(raw_header(src, 0, me, 60, 6, 1, L(1200)), demod=False))
    add("payload not demodulated, one codeword", candidate(raw_header(src, 0, me, 61, 6, 1, L(300)), demod=False))
    add("payload SINR missing: pilot SINR", candidate(raw_header(src, 5, me, 62, 9, 2, L(800)), sinr=(None, 12.4, 9.0)))
    add("no payload SINR at all", candidate(raw_header(src, 5, me, 63, 9, 2, L(800)), sinr=(None, None, 9.0)))
    add("SINR clipped high", candidate(raw_header(src, 41, me, 64, 9, 0, L(800)), sinr=(80.0, None, 9.0)))
    add("SINR clipped low", candidate(raw_header(src, 15, me, 65, 9, 0, L(800)), sinr=(-30.0, None, 9.0)))
    add("lower-case source field", candidate(raw_header(field("oe3aaa"), 2, me, 66, 6, 0, L(300))))
    add("source field with a leading blank", candidate(raw_header(field(" OE3AAA"), 2, me, 67, 6, 0, L(300))))
    add("source field '-05' (Python re-canonicalises)", candidate(raw_header(field("X-05"), 0, me, 68, 6, 0, L(300))))
    add("source field 'AB-0' with SSID 3", candidate(raw_header(field("AB-0"), 3, me, 69, 6, 0, L(300))))
    # task 0095 B: the invalid-payload boundaries on both sides (mode ids 11 .. 14, length <= CRC_BYTES; mode id 15 is header-only whatever its length)
    add("mode 11 with a length", candidate(raw_header(src, 0, me, 80, 11, 0, L(300)), demod=False))
    add("mode 14 with a length", candidate(raw_header(src, 0, me, 81, 14, 0, L(300)), demod=False))
    add("mode 10 (the last valid) with a length", candidate(raw_header(src, 0, me, 82, 10, 0, L(300))))
    add("mode 11 with length 0", candidate(raw_header(src, 0, me, 83, 11, 0, 0), demod=False))
    add("mode 6 with length 0", candidate(raw_header(src, 0, me, 84, 6, 0, 0), demod=False))
    add("mode 6 with length 5 (the smallest payload, accepted)", candidate(raw_header(src, 0, me, 85, 6, 0, 5), cw0=b"\x80"))   # one user byte: no room for the offset, flag clear
    add("mode 15 with a length is still header-only", candidate(raw_header(src, 0, me, 86, F.NO_PAYLOAD, 0, 300)))
    rng = np.random.default_rng(SEED)
    pool = [me, aux1, auxc, alias, F.BROADCAST, F.address_hash("OE3BBB-2")]
    for k in range(80):   # random mixtures of the branches
        mode = int(rng.choice([F.NO_PAYLOAD, 0, 4, 6, 10]))
        n_user = int(rng.integers(1, 3000))
        length = 0 if mode == F.NO_PAYLOAD else L(n_user)
        raw = raw_header(field(str(rng.choice(["OE3AAA", "DL1XYZ", "OE3TEC"]))), int(rng.choice([0, 1, 7, 15, 16, 41])),
                         int(rng.choice(pool)), int(rng.integers(0, 65536)), mode, int(rng.integers(0, 3)), length)
        h = F.Header.unpack(raw)
        n = len(F.codeword_sizes(h.length)) if h.has_payload else 0
        oks = [bool(rng.random() < 0.6) for _ in range(n)]
        cw0 = None
        if n and oks[0]:
            cw0 = bytes([int(rng.choice([0x80, 0x00, 0xC1]))]) + bytes(F.codeword_sizes(h.length)[0] - F.CRC_BYTES - 1)
        table = {}
        if rng.random() < 0.3:
            table[key_of(h, raw)] = (h.seq if rng.random() < 0.7 else (h.seq + 1) & 0xFFFF, 1000000 - int(rng.integers(0, 2 * exp)))
        s = st if rng.random() < 0.8 else st_noprobe
        add(f"random {k}", candidate(raw, cw_ok=oks, cw0=cw0, sinr=(float(rng.normal(15, 8)), float(rng.normal(14, 8)), float(rng.normal(12, 5)))),
            s, table)
    return cases


def run_single():
    out, branches = [], {}
    for name, c, st, table in single_cases():
        before = [{"field_hex": k[0].hex(), "ssid": k[1], "seq": v[0], "end": v[1]} for k, v in table.items()]
        tbl = dict(table)
        status, local = ref_decide(c, tbl, st)
        branches[status] = branches.get(status, 0) + 1
        entry = {"name": name, "settings": settings_index(st), "table": before, "candidate": candidate_json(c), "status": status, "local_call": local}
        if status.startswith("ANSWER"):
            entry["ack_hex"] = ack_hex(c, st, local)
        sa, py_hash, lit = source_address(c["h"]) if c["crc_ok"] else (None, None, None)
        if sa == "VALID" and py_hash != lit:
            entry["canonical_differs"] = {"python_hash": py_hash, "literal_hash": lit}
            if "ack_hex" in entry:   # the C++ ACK goes to the hash of the text as received (review package 0093 D)
                a = F.Header.unpack(bytes.fromhex(entry["ack_hex"]))
                a.dest = lit
                entry["ack_hex"] = a.pack().hex()
        k = key_of(c["h"], c["raw"])
        entry["in_table_after"] = k in tbl and tbl[k][0] == c["h"].seq and tbl[k][1] == c["end"]
        out.append(entry)
    missing = set(STATUS_RULE) - set(branches)
    assert not missing, f"single cases miss the branches {missing}"
    return out, branches


# ---------------------------------------------------------------- (b) whole exchanges against run_exchange
class Scripted:
    """Losses per transmission (header, codewords, ACK) from a script, or drawn; records every transmission and run_exchange's answer."""

    def __init__(self, rng=None, hdr=(), cw=(), ack=(), p=(0.85, 0.75, 0.85)):
        self.rng, self.hdr, self.cw, self.ack, self.p = rng, list(hdr), list(cw), list(ack), p
        self.tx = []

    def on_transmission(self, burst, cws, t, d, probe):
        self.tx.append({"cws": list(cws), "t": t, "d": d, "probe": probe, "answers": None})

    def hdr_ok(self, opt, t, d):
        ok = self.hdr.pop(0) if self.hdr else (self.rng.random() < self.p[0] if self.rng is not None else True)
        self.tx[-1]["hdr_ok"] = bool(ok)
        return bool(ok)

    def cw_ok(self, opt, n, t, d):
        r = self.cw.pop(0) if self.cw else ([bool(self.rng.random() < self.p[1]) for _ in range(n)] if self.rng is not None else [True] * n)
        assert len(r) == n
        self.tx[-1]["cw_ok"] = list(r)
        return list(r)

    def ack_ok(self, t, answers):
        self.tx[-1]["answers"] = bool(answers)
        ok = self.ack.pop(0) if self.ack else (self.rng.random() < self.p[2] if self.rng is not None else True)
        return bool(answers and ok)

    def report(self, t):
        return 17.0

    def report_hdr(self, t):
        return 15.0


def data_burst(dest, n_frames, size, policy, seq):
    ag = Aggregator(rates=RateBook(force=(int(6), 0)), ack_policy=policy)
    for i in range(n_frames):
        ag.add(ax25.i_frame(dest, "OE3AAA", i % 8, 0, bytes([i + 1]) * size), dest, 0.0)
    b = ag.build(0.0)
    b.seq = seq
    assert b.ack_requested == pack.ack_requested(b.codewords[0])     # the flag of codeword 0 is the sender's ACK request
    return b


def probe_burst(dest, seq):
    return types.SimpleNamespace(seq=seq, key=dest, frames=[], opt=types.SimpleNamespace(mode=0, rate=0), codewords=[], sizes=[], n_user=0,
                                 air_s=airtime.ACK_S, bcast=False, ack_requested=False, probe=True, tries=0, ping=None)


def transmissions_of(burst, source, env, out, hw, t0, probe_answers=True):
    """Candidates of every transmission of one exchange (the receiver's view) with run_exchange's answer. probe_answers: the receiver's
    Settings::answer_header_only (run_exchange's ENABLEPINGACK switch)."""
    base, code = cs.split(source)
    o = run_exchange(burst, t0, env, hw=hw, probe_answers=probe_answers)
    rows = []
    for tx, att in zip(env.tx, o.attempts):
        cws = tx["cws"]
        if tx["probe"]:
            raw = raw_header(field(base), code, F.address_hash(burst.key), burst.seq, F.NO_PAYLOAD)
            c = candidate(raw, crc_ok=tx["hdr_ok"], demod=False, end=samples(att[1]))
        else:
            n_send = burst.n_user if len(cws) == len(burst.codewords) else sum(burst.sizes[i] for i in cws)
            raw = raw_header(field(base), code, F.address_hash(burst.key), burst.seq, burst.opt.mode, burst.opt.rate, F.payload_length(n_send))
            oks = tx["cw_ok"] if tx["hdr_ok"] else [False] * len(cws)
            cw0 = burst.codewords[cws[0]] if tx["hdr_ok"] and oks[0] else None
            assert len(F.codeword_sizes(F.payload_length(n_send))) == len(cws)
            c = candidate(raw, crc_ok=tx["hdr_ok"], demod=tx["hdr_ok"], cw_ok=oks, cw0=cw0, end=samples(att[1]))
        rows.append((c, tx["answers"] if tx["answers"] is not None else False, tx["answers"] is None))
    out.extend(rows)
    return o.t_end


def exchange_scenarios():
    hw = hwprofile.PRESETS[PRODUCT_PROFILE]
    st = settings(["OE3BBB", "OE3BBB-1"])
    st_noprobe = dict(st, answer_header_only=False)
    rng = np.random.default_rng(SEED + 1)
    scen = []

    def scripted(name, items, s=st):
        """items: (source, burst, script kwargs) run one after the other on one timeline."""
        rows, t = [], 1.0
        for source, burst, kw in items:
            env = Scripted(**kw)
            t = transmissions_of(burst, source, env, rows, hw, t, s["answer_header_only"]) + 0.05
        scen.append((name, s, rows))

    b4 = lambda seq, d="OE3BBB-1": data_burst(d, 7, 241, "aggregated", seq)  # noqa: E731   4 codewords, flag set
    b1 = lambda seq, d="OE3BBB": data_burst(d, 1, 241, "all", seq)  # noqa: E731           1 codeword, flag set
    bn = lambda seq, d="OE3BBB": data_burst(d, 7, 241, "none", seq)  # noqa: E731          4 codewords, no flag
    scripted("first transmission answered", [("OE3AAA-1", b4(100), {})])
    scripted("one codeword lost, the repeat of a subset", [("OE3AAA-1", b4(101), dict(cw=[[True, False, True, False], [True, True]]))])
    scripted("codeword 0 lost: rule 7, then the repeat of codeword 0", [("OE3AAA-1", b4(102), dict(cw=[[False, True, True, True], [True]]))])
    scripted("ACK lost twice: the same set repeated", [("OE3AAA-1", b4(103), dict(cw=[[True, False, False, True]] * 3 + [[True, True]], ack=[False, False]))])
    scripted("header lost: the whole burst again", [("OE3AAA-1", b4(104), dict(hdr=[False, True]))])
    scripted("retries to the limit, every ACK lost", [("OE3AAA-1", b4(105), dict(cw=[[True, False, True, True]] * 4, ack=[False] * 4))])
    scripted("retries to the limit, codewords keep failing", [("OE3AAA-1", b4(106), dict(cw=[[False] * 4, [False] * 4, [False] * 4, [False] * 4]))])
    scripted("single codeword with flag, ACK lost once", [("OE3CCC", b1(107), dict(ack=[False]))])
    scripted("single codeword lost then decoded", [("OE3CCC", b1(108), dict(cw=[[False], [True]]))])
    scripted("burst without an ACK request", [("OE3CCC", bn(109), {})])
    scripted("probe answered", [("OE3AAA-1", probe_burst("OE3BBB-1", 110), {})])
    scripted("probe, header lost twice", [("OE3AAA-1", probe_burst("OE3BBB", 111), dict(hdr=[False, False, True]))])
    scripted("probe refused (7b): three tries", [("OE3AAA-1", probe_burst("OE3BBB", 112), {})], st_noprobe)
    scripted("interleaved sources, one after the other", [("OE3AAA-1", b4(113), dict(cw=[[True, False, True, True], [True]])),
                                                           ("OE3AAA-2", b4(113), dict(ack=[False])),
                                                           ("OE3CCC", b1(114), {}),
                                                           ("OE3AAA-1", b4(115), dict(ack=[False, False]))])
    # divergences the note asks to report (marked by the rule comparison below, not by hand)
    scripted("single codeword: header lost, then codeword 0 lost on the repeat", [("OE3CCC", b1(116), dict(hdr=[False, True, True], cw=[[True], [False], [True]]))])
    scripted("no ACK request, codeword 0 lost of four", [("OE3CCC", bn(117), dict(cw=[[False, True, True, True]]))])
    # two exchanges whose transmissions alternate at the receiver (each source's own timeline; the decision has no notion of the channel)
    for k in range(2):
        a_rows, b_rows = [], []
        transmissions_of(b4(200 + k), "OE3AAA-1", Scripted(cw=[[True, False, True, True], [False], [True]], ack=[True, False, True]), a_rows, hw, 1.0)
        transmissions_of(b4(200 + k), "OE3AAA-3", Scripted(ack=[False, False, True]), b_rows, hw, 1.001)
        rows = [r for pair in zip(a_rows, b_rows) for r in pair] + a_rows[len(b_rows):] + b_rows[len(a_rows):]
        scen.append((f"two sources with the same sequence, alternating ({k})", st, rows))
    for k in range(40):   # random losses
        items = []
        for j in range(int(rng.integers(1, 5))):
            src = str(rng.choice(["OE3AAA-1", "OE3AAA-2", "OE3CCC", "OE3DDD-Z"]))
            kind = rng.random()
            seq = int(rng.integers(0, 65536))
            dest = str(rng.choice(["OE3BBB", "OE3BBB-1"]))
            if kind < 0.15:
                b = probe_burst(dest, seq)
            elif kind < 0.4:
                b = data_burst(dest, 1, int(rng.integers(20, 480)), "all", seq)
            else:
                b = data_burst(dest, int(rng.integers(2, 12)), int(rng.integers(100, 250)), "aggregated", seq)
            items.append((src, b, dict(rng=rng)))
        scripted(f"random {k}", items, st if rng.random() < 0.85 else st_noprobe)
    return scen


def divergence_cause(c, status, answers, no_slot):
    if no_slot:
        return "no ACK slot: the sender asked for no ACK (flag clear), the rules answer a lost codeword 0 of a multi-codeword burst (rule 7)"
    if answers and not status.startswith("ANSWER"):
        return ("run_exchange answers every repeat whose header was seen; the rules answer a repeat only through the table (rule 5) or its codeword 0: "
                "here no transmission of the burst was answered before and its single codeword 0 was lost")
    return "other"


def run_exchanges():
    out, n_div, n_tx, causes = [], 0, 0, {}
    for name, st, rows in exchange_scenarios():
        table, txs = {}, []
        for c, answers, no_slot in rows:
            status, local = ref_decide(c, table, st)
            t = {"candidate": candidate_json(c), "status": status, "run_exchange": answers}
            if status.startswith("ANSWER"):
                t["ack_hex"] = ack_hex(c, st, local)
            if status.startswith("ANSWER") != answers:
                cause = divergence_cause(c, status, answers, no_slot)
                t["divergence"] = cause
                n_div += 1
                causes[cause] = causes.get(cause, 0) + 1
            txs.append(t)
            n_tx += 1
        out.append({"name": name, "settings": settings_index(st), "capacity": TABLE_CAPACITY, "transmissions": txs})
    assert "other" not in causes, "an unexplained divergence between the rules and run_exchange"
    return out, n_tx, n_div, causes


# ---------------------------------------------------------------- ACK bursts, source addresses, timing
def ack_bursts():
    out = []
    data = F.Header(type=F.TYPE_DATA, source="OE3AAA", src_ssid=16, dest="OE3BBB-1", seq=4711)
    plain = F.Header(type=F.TYPE_DATA, source="OE3AAA", dest="OE3BBB", seq=12)
    for name, h, oks, local, sinr in (("with SSIDs", data, [True, False, True], "OE3BBB-1", 21.3),
                                      ("without SSIDs", plain, [], "OE3BBB", 9.75),
                                      ("aux letter SSID, all lost", data, [False] * 16, "OE3BBB-C", None)):
        a = F.ack_for(h, oks, local, sinr)
        x, info = F.build_burst(a)
        idx = np.arange(0, len(x), STRIDE)
        out.append({"name": name, "header_hex": a.pack().hex(), "n_samples": len(x), "stride": STRIDE,
                    "rms": fl(float(np.sqrt(np.mean(np.abs(x) ** 2)))), "samples": [fl(v) for z in x[idx] for v in (z.real, z.imag)],
                    "sha256_q20": hashlib.sha256(np.round(np.c_[x.real, x.imag] * 2**20).astype(np.int64).tobytes()).hexdigest()})
    return out


def source_address_cases():
    rng = np.random.default_rng(SEED + 2)
    alphabet = b"ABCDEOZ019-  \t\x00az\x80\xc3"
    fields = [field("OE3AAA"), field("oe3aaa"), field(" OE3AAA"), field("OE3AAA\t"), b"        ", b"\x00" * 8, field("AB-0"), field("X-05"),
              field("WIDE1"), b"OE3\x80AAA ", b"OE3AAAA\xc3"]
    out = []
    for f in fields:
        for code in (0, 1, 9, 10, 15, 16, 41, 42, 63, 64, 255):
            out.append((f, code))
    for _ in range(120):
        f = bytes(rng.choice(list(alphabet), 8).astype(np.uint8))
        out.append((f, int(rng.choice([0, 1, 5, 10, 15, 16, 30, 41, 42, 200]))))
    rows = []
    for f, code in out:
        h = F.Header.unpack(raw_header(f, code, 0x1234, 1))
        sa, py_hash, lit = source_address(h)
        r = {"field_hex": f.hex(), "ssid": code, "status": sa}
        if sa == "VALID":
            r["hash"] = lit
            if py_hash != lit:
                r["canonical_differs"] = py_hash
        rows.append(r)
    return rows


def header_hex(mode, rate, n_user):
    length = F.payload_length(n_user) if mode != F.NO_PAYLOAD else 0
    return F.Header(type=F.TYPE_DATA, source="OE3AAA", dest=F.address_hash("OE3BBB"), seq=7, mode=mode, rate=rate, length=length).pack().hex()


def timing_cases():
    rows = []
    for name in dict.fromkeys((PRODUCT_PROFILE, "pi4_batch_neon", "protocol", "hackrf", "h3_streaming")):
        hw = hwprofile.PRESETS[name]
        for delay in (0.0, 0.0071, 0.0595, 0.5):
            st = settings(["OE3BBB"], min_delay_s=delay, hw=hw)
            end = 123456789012
            floor = (st["turnaround"] + 1) // 2
            for text, mode, rate, n in example_bursts():
                t = late_bound_s(hw, mode, rate, n, delay)
                rows.append({"profile": name, "min_ack_delay_s": delay, "burst": text, "settings": settings_index(st), "burst_end": end,
                             "header_hex": header_hex(mode, rate, n), "earliest_start": end + max(floor, st["min_ack_delay"]),
                             "late_bound_exact": fl(t * DEVICE_RATE), "late_after": end + samples(t) - st["ack_duration"]})
    return rows


def fit_cells():
    """The 198 rows (2 passes x 11 modes x 512 / 2048 / 7936 user bytes x 3 rates) of the decode fit of the product profile."""
    from analysis import decode_model_0076 as M
    return [(r["mode"], r["rate"], r["bytes"], r["pass"]) for r in M.board_rows(FIT_LOG, FIT_SECTION)]


def decode_grid():
    """Python's f and time-out (HwProfile.decode_ready_s, ack_timeout_for) on the 198 cells of the fit, for the product profile (batch) and
    h3_streaming (the streaming counts), minimum ACK delay 0 (the delays are covered by `timing`)."""
    rows = []
    cells = fit_cells()
    for name in dict.fromkeys((PRODUCT_PROFILE, "h3_streaming")):
        hw = hwprofile.PRESETS[name]
        for delay in (0.0,):
            st = settings_index(settings(["OE3BBB"], min_delay_s=delay, hw=hw))
            for mode, rate, n, pas in cells:
                t = late_bound_s(hw, mode, rate, n, delay)
                rows.append({"profile": name, "min_ack_delay_s": delay, "settings": st, "pass": pas, "mode": mode, "rate": rate, "n_user": n,
                             "header_hex": header_hex(mode, rate, n), "f_exact": fl(hw.decode_ready_s(mode, rate, n) * DEVICE_RATE),
                             "late_bound_exact": fl(t * DEVICE_RATE), "late_bound": samples(t)})
    return rows


def late_grid():
    """The 165 cells of the update 81 report: the receiver's own ACK (start = burst end + max(TA/2, min ACK delay, its own f)); its END against the bound."""
    hw = hwprofile.PRESETS[PRODUCT_PROFILE]
    st = settings_index(settings(["OE3BBB"], hw=hw))
    rows = []
    for mode in range(len(F.fec.MODES)):
        for rate in range(3):
            for n in LATE_GRID_SIZES:
                f = hw.decode_ready_s(mode, rate, n)
                rows.append({"mode": mode, "rate": rate, "n_user": n, "settings": st, "header_hex": header_hex(mode, rate, n),
                             "f_exact": fl(f * DEVICE_RATE), "own_start_s": fl(max(hw.ack_floor, f)), "ack_s": fl(hw.ack_s),
                             "late_bound_s": fl(late_bound_s(hw, mode, rate, n))})
    return rows


def build():
    SETTINGS.clear()
    single, branches = run_single()
    exchanges, n_tx, n_div, causes = run_exchanges()
    return {"kind": "exchange", "generator": "tools/gen_cpp_exchange_vectors.py", "seed": SEED, "device_rate": DEVICE_RATE,
            "constants": {"ACK_FLAG": pack.ACK_FLAG, "OFFSET_BYTES": pack.OFFSET_BYTES, "MAX_SSID_CODE": cs.MAX_SSID_CODE,
                          "MAX_LOCAL_CALLS": native_wire.MAX_LOCAL_CALLS, "BROADCAST": F.BROADCAST},
            "bounds": bounds(), "branches": branches, "source_address": source_address_cases(), "single": single,
            "exchanges": exchanges, "exchange_transmissions": n_tx, "divergences": n_div, "divergence_causes": causes,
            "ack_bursts": ack_bursts(), "timing": timing_cases(), "decode_grid": decode_grid(), "late_grid": late_grid(),
            "settings": list(SETTINGS)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--bounds", action="store_true")
    a = ap.parse_args(argv)
    if a.bounds:
        print(json.dumps(bounds(), indent=1))
        return 0
    doc = build()
    data = json.dumps(doc, separators=(",", ":")).encode() + b"\n"
    if a.check:
        if not OUT.exists() or OUT.read_bytes() != data:
            print(f"{OUT}: differs from the generator output (run tools/gen_cpp_exchange_vectors.py)", file=sys.stderr)
            return 1
        return 0
    OUT.write_bytes(data)
    print(f"wrote {OUT} ({len(data) / 1024:.1f} kB): {len(doc['single'])} single cases, {len(doc['exchanges'])} exchanges with "
          f"{doc['exchange_transmissions']} transmissions ({doc['divergences']} divergences: {doc['divergence_causes']}), branches {doc['branches']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

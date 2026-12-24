# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Sounder frame v1 (ADR 0014 / 0015 / 0019): mixed-rate burst with a coded header and a coded payload. Definition: docs/frame-v1.md.

    burst = preamble (Frank 8x8, base rate) | header block (base rate, QPSK 1/2, pilots) | training (payload rate)
            | payload block (payload rate, pilots)

Device rate 226.4 kS/s; base rate 7.075 ksym/s (32 samples/symbol, ADR 0019: preamble, header, header-only ACK, base mode);
payload rates 28.3 / 14.15 / 7.075 ksym/s (8 / 16 / 32 samples/symbol, labelled 28.3 / 14.15 / 7.08 k). Every segment is
shaped with its own RRC (alpha 0.2, span 16 symbols) and the tails are added. All segments have the same mean sample power
(segment amplitude sqrt(sps / 16)), so Es of the header (sps 32) is 3 dB above that of a 14.15 k and 6 dB above that of a
28.3 k payload and equal to that of a 7.075 k payload.
"""
import hashlib
import itertools
import struct
import zlib
from dataclasses import asdict, dataclass, replace
from functools import lru_cache

import numpy as np
from scipy.signal import upfirdn

from modem import fec
from tnc import callsign as cs

from .coding import bytes_to_bits, bits_to_bytes, crc16_ccitt, prbs9_period, prbs15
from .common import CALLSIGN, RRC_ALPHA, RRC_SPAN
from .pulse import rc_ramp, rrc
from .qam import corner_amplitude

FS = 226_400.0
BASE_SPS = 32
BASE_RATE = FS / BASE_SPS                          # 7075 (ADR 0019)
AMP_REF_SPS = 16                                    # segment amplitude 1 at 16 samples/symbol (natural scale of the payloads)
PAYLOAD_SPS = (8, 16, 32)                           # symbol-rate index 0 / 1 / 2
PAYLOAD_RATES = tuple(FS / s for s in PAYLOAD_SPS)  # 28300, 14150, 7075
RATE_LABELS = ("28.3k", "14.15k", "7.08k")
CLI_RATES = (28300, 14150, 7080)                    # the same rates as --payload-rate values (sounder.tx / loopback)
PREAMBLE_LEN = 64
PILOT_SPACING = 16
TRAIN_LEN = 36
MAX_CW_BYTES = 500                                  # codeword bytes on the air including its CRC-32
CRC_BYTES = 4
MAX_CODEWORDS = 16                                  # one bit per codeword in the 16-bit ACK bitmap
NO_PAYLOAD = 15
HEADER_BYTES = 22
HEADER_MODE = fec.mode(0)                           # QPSK 1/2
HEADER_SYMBOLS = fec.n_symbols(8 * (HEADER_BYTES), HEADER_MODE)  # 182
TYPE_DATA, TYPE_ACK, VERSION = 0, 1, 1
BROADCAST = 0xFFFF


# ---------------------------------------------------------------- sequences
def frank(m):
    """Frank polyphase code of length m*m: constant amplitude."""
    k = np.arange(m * m)
    return np.exp(2j * np.pi * (k // m) * (k % m) / m)


PREAMBLE = frank(8)
TRAINING = frank(6)  # aperiodic autocorrelation sidelobes -25.1 dB


def sidelobe_db(s):
    """Highest aperiodic autocorrelation sidelobe relative to the peak, dB."""
    a = np.abs(np.correlate(s, s, "full"))
    n = len(s)
    peak = a[n - 1]
    a[n - 1] = 0
    return float(20 * np.log10(a.max() / peak))


def segment_amplitude(sps):
    """Equal mean power in every segment: amplitude sqrt(sps / 16) (28.3 k payload 0.707, 14.15 k 1, 7.08 k and header 1.414)."""
    return float(np.sqrt(sps / AMP_REF_SPS))


def rate_index(symbol_rate):
    """Index 0 / 1 / 2 of a payload symbol rate (28300 / 14150 / 7080 or 7075 accepted)."""
    return int(np.argmin([abs(symbol_rate - r) for r in PAYLOAD_RATES]))


def pilot_mask(n_data, spacing=PILOT_SPACING):
    """True at pilot positions of a block with n_data data symbols: pilot before data 0, spacing-1, ...; one closing pilot."""
    nb = -(-n_data // (spacing - 1))
    m = np.zeros(n_data + nb + 1, bool)
    m[np.arange(nb) * spacing] = True
    m[-1] = True
    return m


def pilot_values(n, bits_per_symbol):
    """BPSK on the diagonal at the constellation's corner amplitude, signs from PRBS-9 (as frame v0)."""
    signs = 1.0 - 2.0 * prbs9_period()[np.arange(n) % 511]
    return signs * corner_amplitude(bits_per_symbol) * np.exp(1j * np.pi / 4)


def insert_pilots(data, bits_per_symbol, spacing=PILOT_SPACING):
    m = pilot_mask(len(data), spacing)
    out = np.empty(len(m), complex)
    out[~m] = data
    out[m] = pilot_values(int(m.sum()), bits_per_symbol)
    return out


# ---------------------------------------------------------------- header
def callsign_hash(callsign):
    """16-bit destination hash: CRC-16/CCITT-FALSE of the upper-case callsign without padding (0xFFFF is the broadcast value). The text is
    hashed as given (the C++ `callsign_hash` is the same function); the caller passes the canonical full call (task 0093: `address_hash`)."""
    h = crc16_ccitt(callsign.strip().upper().encode("ascii"))
    return 0xFFFE if h == BROADCAST else h


def address_hash(call):
    """Destination hash of a station (task 0093 A.1): callsign_hash of the canonical full call `tnc.callsign.address` (base, plus -SSID when
    the SSID is not 0; '-0' is no SSID). OE3TEC-1 and OE3TEC-2 are different stations with different hashes."""
    return callsign_hash(cs.address(call))


def sinr_code(db):
    """SINR report byte = round((SINR dB + 10) x 4) (round half up) clipped to 0 .. 254 (-10 .. +53.5 dB); 255 = no report."""
    if db is None or not np.isfinite(db):
        return 255
    return int(np.clip(np.floor((db + 10.0) * 4.0 + 0.5), 0, 254))


def sinr_from_code(code):
    """SINR in dB of a report byte (None for 255): code / 4 - 10."""
    return None if code == 255 else code / 4.0 - 10.0


def ack_bitmap(cw_ok):
    """16-bit ACK bitmap of the per-codeword CRC results: bit i (bit 0 = codeword 0) set when codeword i was received correctly."""
    if len(cw_ok) > MAX_CODEWORDS:
        raise ValueError("at most 16 codewords per burst can be acknowledged")
    return sum(1 << i for i, ok in enumerate(cw_ok) if ok)


def bitmap_flags(bitmap, n):
    """The first n bits of an ACK bitmap as a list of bool (inverse of ack_bitmap)."""
    return [bool(bitmap >> i & 1) for i in range(n)]


@dataclass
class Header:
    """Header v1 (22 bytes, big endian): type/version, source callsign, destination hash, sequence, mode id, length,
    ack, SINR report, src_ssid, CRC-16/CCITT-FALSE over the first 20 bytes. crc_ok is only meaningful after unpack.
    source: the BASE callsign of the sending local call (legal identification in clear, ADR 0008); src_ssid (byte 19, task 0093; formerly the
    reserved flags byte): its SSID code 0..41 (0 none, 1-15 numeric, 16-41 = A-Z, tnc.callsign), bits 6-7 zero. source + src_ssid = the sender's
    full call (`source_call`). dest: destination hash (`address_hash` of the full call; a str is hashed that way).
    seq: sequence number of the burst; in an ACK frame the sequence number of the acknowledged data burst.
    length: payload bytes on the air including the CRC-32 of every codeword (0 without payload).
    ack: ACK frame: bitmap of correctly received codewords (bit 0 = codeword 0, unused bits 0); data frame: 0.
    sinr: report byte, see sinr_code."""
    type: int = TYPE_DATA
    version: int = VERSION
    source: str = CALLSIGN
    dest: int = BROADCAST
    seq: int = 0
    mode: int = NO_PAYLOAD      # ladder index 0..10, 15 = no payload
    rate: int = 0               # payload symbol-rate index 0 / 1 / 2
    length: int = 0             # payload bytes on the air, including the CRC-32 of every codeword
    ack: int = 0                # ACK frame: bitmap of received codewords; data frame: 0
    sinr: int = 255
    src_ssid: int = 0           # SSID code of the sender (byte 19, task 0093); 0 = none
    crc_ok: bool = True

    def __post_init__(self):
        if isinstance(self.dest, str):
            self.dest = address_hash(self.dest)

    @property
    def address_ok(self):
        """The SSID code is a valid one (0..41). A received header with a code above 41 is an invalid header for the link layer: not delivered,
        counted, not acknowledged (task 0093 A.2)."""
        return 0 <= self.src_ssid <= cs.MAX_SSID_CODE

    @property
    def source_call(self):
        """Full call of the sender: source field + byte 19 (ValueError for a code above 41)."""
        return cs.format_call(self.source.strip().upper(), self.src_ssid)

    @property
    def mode_id(self):
        return (self.rate & 3) << 4 | (self.mode & 15)

    @property
    def has_payload(self):
        return self.mode != NO_PAYLOAD and self.mode < len(fec.MODES) and self.length > 4

    @property
    def sinr_db(self):
        return sinr_from_code(self.sinr)

    def acked(self, n):
        """Per-codeword acknowledgement of the first n codewords (ACK frames)."""
        return bitmap_flags(self.ack, n)

    def pack(self):
        if not self.address_ok:
            raise ValueError(f"src_ssid {self.src_ssid} outside 0..{cs.MAX_SSID_CODE}")
        body = (struct.pack(">B8sHH", self.type << 4 | self.version & 15,
                            self.source.upper().ljust(8).encode("ascii")[:8], self.dest & 0xFFFF, self.seq & 0xFFFF)
                + struct.pack(">BHHBB", self.mode_id, self.length, self.ack & 0xFFFF, self.sinr, self.src_ssid))
        assert len(body) == HEADER_BYTES - 2
        return body + struct.pack(">H", crc16_ccitt(body))

    @classmethod
    def unpack(cls, data):
        t, call, dest, seq = struct.unpack(">B8sHH", data[:13])
        mid, length, ack, sinr, src_ssid = struct.unpack(">BHHBB", data[13:20])
        (crc,) = struct.unpack(">H", data[20:22])
        return cls(type=t >> 4, version=t & 15, source=call.decode("ascii", "replace").rstrip(), dest=dest, seq=seq,
                   mode=mid & 15, rate=mid >> 4 & 3, length=length, ack=ack, sinr=sinr, src_ssid=src_ssid,
                   crc_ok=crc == crc16_ccitt(data[:20]))

    def as_dict(self):
        d = asdict(self)
        d["mode_name"] = fec.MODES[self.mode]["name"] if self.mode < len(fec.MODES) else ""
        return d


# ---------------------------------------------------------------- payload
def test_payload(seq, n_bytes):
    """Test content regenerable from the sequence number (SHAKE-128 of a fixed tag and seq)."""
    return hashlib.shake_128(b"modem-v1-test" + int(seq & 0xFFFF).to_bytes(2, "big")).digest(n_bytes)


test_payload.__test__ = False  # not a pytest test


def scrambler_bits(seq, n):
    """Public scrambler: PRBS-15 (x^15 + x^14 + 1) starting at bit offset (4099 seq + 1) mod 32767."""
    return prbs15((4099 * (seq & 0xFFFF) + 1) % 32767, n)


def codeword_sizes(n_bytes):
    """Equal split of the n_bytes on the air (CRCs included) into the fewest codewords of at most MAX_CW_BYTES
    (the first ones are one byte longer)."""
    n = max(1, -(-n_bytes // MAX_CW_BYTES))
    base, rem = divmod(n_bytes, n)
    return [base + 1] * rem + [base] * (n - rem)


def payload_length(n_user):
    """Header length field for n_user user bytes: n_user plus a CRC-32 per codeword, n = ceil(n_user / 496) codewords
    (at most MAX_CODEWORDS, i.e. 7936 user bytes, 8000 bytes on the air)."""
    n = max(1, -(-n_user // (MAX_CW_BYTES - CRC_BYTES)))
    if n > MAX_CODEWORDS:
        raise ValueError("payload too long: at most 16 codewords of 496 user bytes")
    return n_user + CRC_BYTES * n


def user_length(length):
    """User bytes of a payload of `length` bytes on the air (inverse of payload_length)."""
    return length - CRC_BYTES * len(codeword_sizes(length))


def payload_layout(length, md):
    """Codeword sizes (bytes on the air, CRC included), symbols per codeword and data symbols in total for a payload of
    `length` bytes on the air."""
    sizes = codeword_sizes(length)
    syms = [fec.n_symbols(8 * b, md) for b in sizes]
    return {"bytes": sizes, "symbols": syms, "n_data": sum(syms)}


def frame_payload(user):
    """User bytes in codewords: each codeword = its share of the user bytes + CRC-32 (zlib, big endian) over that share;
    the codeword sizes follow from payload_length(len(user)). Returns the concatenation (before scrambling)."""
    user = bytes(user)
    out, i = b"", 0
    for size in codeword_sizes(payload_length(len(user))):
        chunk = user[i:i + size - CRC_BYTES]
        out += chunk + zlib.crc32(chunk).to_bytes(4, "big")
        i += size - CRC_BYTES
    return out


def encode_payload(user, seq, md):
    """Data symbols of the payload block (without pilots): codewords with their CRC-32, scrambler over the whole
    concatenation, one fec block per codeword."""
    md = fec.mode(md)
    framed = frame_payload(user)
    bits = bytes_to_bits(framed) ^ scrambler_bits(seq, 8 * len(framed))
    out, i = [], 0
    for b in codeword_sizes(len(framed)):
        out.append(fec.encode_block(bits[i:i + 8 * b], md))
        i += 8 * b
    return np.concatenate(out)


def descramble(bits, seq):
    """Decoded info bits of all codewords (concatenated, length = 8 x bytes on the air) -> (user bytes, per-codeword CRC ok list).
    The user bytes of codewords whose CRC failed are the unreliable decoded bytes (kept for bit error counts)."""
    raw = bits_to_bytes(np.asarray(bits, np.uint8) ^ scrambler_bits(seq, len(bits)))
    user, ok, i = b"", [], 0
    for size in codeword_sizes(len(raw)):
        chunk, crc = raw[i:i + size - CRC_BYTES], raw[i + size - CRC_BYTES:i + size]
        user += chunk
        ok.append(zlib.crc32(chunk).to_bytes(4, "big") == crc)
        i += size
    return user, ok


def ack_for(header, cw_ok, source=CALLSIGN, sinr_db=None):
    """Header of the ACK frame for a received data burst with header `header` (a Header): sequence field = sequence number of the
    acknowledged burst, destination = hash of its sender's full call (source field + byte 19, task 0093), bitmap of the per-codeword CRC
    results `cw_ok` (list of bool, bit 0 = codeword 0), SINR report of the acknowledged burst (payload SINR, header SINR if there was no
    payload). `source`: the LOCAL call that was addressed (full call; its base goes to the source field, its SSID code to byte 19), not
    necessarily the primary."""
    base, code = cs.split(source)
    return Header(type=TYPE_ACK, source=base, dest=address_hash(header.source_call), seq=header.seq, ack=ack_bitmap(cw_ok),
                  sinr=sinr_code(sinr_db), src_ssid=code)


# ---------------------------------------------------------------- burst
@lru_cache(maxsize=None)
def _rrc(sps, span=RRC_SPAN, beta=None):
    """RRC taps (alpha 0.2); with beta a Kaiser window over the span, renormalised to unit energy (TX only, task 0031)."""
    h = rrc(RRC_ALPHA, sps, span)
    if beta is not None:
        h = h * np.kaiser(len(h), beta)
        h = h / np.sqrt(np.sum(h ** 2))
    return h


RAMP_SHAPES = ("rc", "hann2", "blackman")
KAISER_BETA = 6.0       # TX default since task 0047 (ADR 0024 addendum, owner 2026-11-01)


def ramp_window(n, kind="rc"):
    """Rising edge of n samples: rc = raised cosine (today), hann2 = raised cosine squared, blackman = rising half of a Blackman window."""
    t = (np.arange(n) + 0.5) / n
    if kind == "rc":
        return 0.5 - 0.5 * np.cos(np.pi * t)
    if kind == "hann2":
        return (0.5 - 0.5 * np.cos(np.pi * t)) ** 2
    if kind == "blackman":
        return 0.42 - 0.5 * np.cos(np.pi * t) + 0.08 * np.cos(2 * np.pi * t)
    raise ValueError(f"unknown ramp shape {kind!r}")


@dataclass(frozen=True)
class Shaping:
    """Transmit-only burst shaping (task 0031 item 4; frame v1 bits unchanged, a v1 receiver needs no change). Default: Kaiser beta
    KAISER_BETA on the RRC taps (ADR 0024, default since task 0047); PLAIN = the plain RRC (the default before 2026-11-01).
    ramp_symbols: burst ramp over the outer symbols (None: the ramp_symbols argument, 4); ramp_shape: rc / hann2 / blackman.
    ramp_mode: "extend" (a ramp longer than the RRC tail, span/2 symbols, gets e = ramp - span/2 extra lead-in symbols in front of the
    preamble (cyclic extension of the Frank code, base rate) and e extra pilot symbols after the last symbol (at that segment's rate);
    airtime cost e/7075 s + e/payload rate) or "taper" (the ramp tapers real preamble / closing symbols, no airtime cost).
    rrc_span: RRC length in symbols (16); kaiser_beta: Kaiser window on the RRC taps (None: no window, the plain RRC).
    preamble_ramp: raised-cosine amplitude ramp over the first n preamble symbols (they are tapered: may cost sync)."""
    ramp_symbols: int = None
    ramp_shape: str = "rc"
    ramp_mode: str = "extend"
    rrc_span: int = RRC_SPAN
    kaiser_beta: float = KAISER_BETA
    preamble_ramp: int = 0

    @classmethod
    def parse(cls, text):
        """'' / 'default' (Kaiser), 'plain' or 'today' (plain RRC; 'today' = the name before task 0047), or items such as
        'ramp=16,shape=hann2,mode=taper,span=24,beta=6,pre=8' ('plain,ramp=16': plain RRC with that ramp)."""
        keys = {"ramp": ("ramp_symbols", int), "shape": ("ramp_shape", str), "mode": ("ramp_mode", str), "span": ("rrc_span", int),
                "beta": ("kaiser_beta", float), "pre": ("preamble_ramp", int)}
        kw = {}
        for item in (text or "").split(","):
            if item.strip() in ("plain", "today"):
                kw["kaiser_beta"] = None
            elif item.strip() and item.strip() != "default":
                k, _, v = item.partition("=")
                kw[keys[k.strip()][0]] = keys[k.strip()][1](v)
        return cls(**kw)

    @classmethod
    def parse_variant(cls, text):
        """Study variant names (task 0031 tools sim/tx_spectrum.py, sim/acs_sim.py): relative to the plain RRC unless they set beta
        ('today' = plain, 'ramp=16' = plain RRC with that ramp), so the results of those studies stay reproducible."""
        return cls.parse(text if "beta=" in (text or "") else f"plain,{text or ''}")

    @property
    def label(self):
        """Log label: "plain", "kaiser6", or "custom" for anything else than the plain / Kaiser RRC with today's ramp and span."""
        if replace(self, kaiser_beta=None) != PLAIN:
            return "custom"
        return "plain" if self.kaiser_beta is None else f"kaiser{self.kaiser_beta:g}"


PLAIN = Shaping(kaiser_beta=None)


def shape(symbols, sps, h=None):
    """Full convolution with the RRC (n*sps + span*sps samples); symbol k peaks at sample k*sps + span*sps/2."""
    h = _rrc(sps) if h is None else h
    y = upfirdn(h, symbols, up=sps)
    out = np.zeros(len(symbols) * sps + len(h) - 1, complex)
    out[:len(y)] = y
    return out


def build_burst(header, payload=None, mode=None, symbol_rate=BASE_RATE, rms_dbfs=None, ramp_symbols=4, shaping=None):
    """Burst for a header (Header or dict of its fields) and optional user payload bytes (CRC-32 is appended).

    mode: ladder id / name / dict (required with payload). Header fields mode, rate and length are set here.
    Returns (complex baseband at FS, info). info: segment timing in samples (preamble_peak, header_peak,
    training_peak, payload_peak: index of the first symbol of each segment), length, symbol counts, durations in ms,
    es_header / es_payload (Es of the header and of the payload data symbols at the natural scale, amplitude^2).
    rms_dbfs scales the whole burst to that RMS (None: natural scale, equal mean power per segment).
    shaping: Shaping or None (= Shaping(): Kaiser RRC span 16, raised-cosine ramp over the outer ramp_symbols of the tail;
    PLAIN for the plain RRC)."""
    sh = shaping or Shaping()
    span, beta, kind = sh.rrc_span, sh.kaiser_beta, sh.ramp_shape
    ramp_n = ramp_symbols if sh.ramp_symbols is None else sh.ramp_symbols
    ext = max(0, ramp_n - span // 2) if sh.ramp_mode == "extend" else 0   # extra symbols in front of the preamble / after the last symbol
    if sh.ramp_mode not in ("extend", "taper"):
        raise ValueError(f"unknown ramp mode {sh.ramp_mode!r}")
    h = Header(**header) if isinstance(header, dict) else replace(header)
    if h.type == TYPE_DATA and h.ack:
        raise ValueError("data frames carry ack = 0 (bytes 16-17 are reserved there)")
    sps_p = PAYLOAD_SPS[rate_index(symbol_rate)] if payload is not None else BASE_SPS
    md = fec.mode(mode) if payload is not None else None
    if payload is not None:
        if len(payload) == 0:
            raise ValueError("empty payload")
        h.mode, h.rate, h.length = md["id"], rate_index(symbol_rate), payload_length(len(payload))
    else:
        h.mode, h.rate, h.length = NO_PAYLOAD, 0, 0
    hdr_data = fec.encode_block(bytes_to_bits(h.pack()), HEADER_MODE)
    hdr_syms = insert_pilots(hdr_data, 2)
    a_h = segment_amplitude(BASE_SPS)
    pre = PREAMBLE.copy()
    if sh.preamble_ramp:
        pre[:sh.preamble_ramp] *= ramp_window(sh.preamble_ramp, "rc")
    base = a_h * np.r_[PREAMBLE[-ext:] if ext else [], pre, hdr_syms]
    if ext and payload is None:
        base = np.r_[base, a_h * pilot_values(ext, 2)]
    h_base = _rrc(BASE_SPS, span, beta)
    d = span * BASE_SPS // 2                           # filter delay, base rate
    p_pre = d + ext * BASE_SPS
    p_hdr = p_pre + PREAMBLE_LEN * BASE_SPS
    p_train = p_hdr + len(hdr_syms) * BASE_SPS         # one base symbol period (32 samples) after the last header symbol
    end_base = len(base) * BASE_SPS + len(h_base) - 1
    x = np.zeros(end_base, complex)
    x[:end_base] += shape(base, BASE_SPS, h_base)
    info = {"fs": FS, "preamble_peak": p_pre, "header_peak": p_hdr, "training_peak": None, "payload_peak": None,
            "n_preamble": PREAMBLE_LEN, "n_header": len(hdr_syms), "n_training": 0, "n_payload": 0, "n_payload_data": 0,
            "symbol_rate": symbol_rate if payload is not None else BASE_RATE, "sps_payload": sps_p, "mode": md["name"] if md else None,
            "header": h.as_dict(), "es_header": a_h ** 2, "es_payload": a_h ** 2, "codewords": []}
    if payload is not None:
        a_p = segment_amplitude(sps_p)
        data = encode_payload(payload, h.seq, md)
        pay = insert_pilots(data, md["bits_per_symbol"])
        pay = a_p * np.r_[TRAINING, pay, pilot_values(ext, md["bits_per_symbol"]) if ext else []]
        p_pay = p_train + TRAIN_LEN * sps_p
        seg = shape(pay, sps_p, _rrc(sps_p, span, beta))
        start = p_train - span * sps_p // 2
        x = np.r_[x, np.zeros(max(0, start + len(seg) - len(x)), complex)]
        x[start:start + len(seg)] += seg
        info |= {"training_peak": p_train, "payload_peak": p_pay, "n_training": TRAIN_LEN, "n_payload": len(pay) - TRAIN_LEN - ext,
                 "n_payload_data": len(data), "es_payload": a_p ** 2, "codewords": payload_layout(h.length, md)["bytes"]}
    nr0, nr1 = ramp_n * BASE_SPS, ramp_n * sps_p
    if sh.ramp_mode == "extend" and (nr0 > d + ext * BASE_SPS or nr1 > span * sps_p // 2 + ext * sps_p):
        raise ValueError("ramp longer than the filter tail")
    if kind == "rc":
        x[:nr0] *= rc_ramp(nr0)
        x[-nr1:] *= rc_ramp(nr1)[::-1]
    else:
        x[:nr0] *= ramp_window(nr0, kind)
        x[-nr1:] *= ramp_window(nr1, kind)[::-1]
    if rms_dbfs is not None:
        x *= 10 ** (rms_dbfs / 20) / np.sqrt(np.mean(np.abs(x) ** 2))
    ms = lambda n, r: 1e3 * n / r  # noqa: E731
    pr = info["symbol_rate"]
    info["length"] = len(x)
    info["durations_ms"] = {"preamble": ms(PREAMBLE_LEN, BASE_RATE), "header": ms(len(hdr_syms), BASE_RATE),
                            "training": ms(info["n_training"], pr), "payload": ms(info["n_payload"], pr),
                            "symbols": ms(PREAMBLE_LEN + len(hdr_syms), BASE_RATE) + ms(info["n_training"] + info["n_payload"], pr),
                            "burst": ms(len(x), FS)}
    return x, info


def packet_blocks_v1(rms_dbfs, gap_s, source=CALLSIGN, payload_bytes=20, mode=0, symbol_rate=BASE_RATE, ack=False,
                     dest=BROADCAST, start_seq=0, ramp_symbols=4, shaping=None):
    """Bursts of test payloads (or header-only ACKs, bitmap 0x0001, SINR report none) with consecutive sequence numbers, each followed by a gap of zeros.
    Yields (seq, samples) like pulse.packet_blocks."""
    gap = np.zeros(int(round(gap_s * FS)), complex)
    seq = start_seq & 0xFFFF
    while True:
        h = Header(type=TYPE_ACK if ack else TYPE_DATA, source=source, dest=dest, seq=seq, ack=0x0001 if ack else 0)
        x, _ = build_burst(h, None if ack else test_payload(seq, payload_bytes), mode, symbol_rate, rms_dbfs, ramp_symbols, shaping)
        yield seq, np.r_[x, gap]
        seq = (seq + 1) & 0xFFFF


def ladder_schedule(rates=(PAYLOAD_RATES[0],)):
    """(mode id, payload symbol rate) of one ladder cycle: all fec.MODES (QPSK 1/2 ... 64-QAM 5/6) at each rate in turn."""
    return [(md["id"], PAYLOAD_RATES[rate_index(r)]) for r in rates for md in fec.MODES]


def ladder_step(i, bursts_per_mode, rates=(PAYLOAD_RATES[0],)):
    """(mode id, rate) of the i-th burst (from 0) of a ladder scan."""
    sched = ladder_schedule(rates)
    return sched[(i // bursts_per_mode) % len(sched)]


def ladder_cycle(i, bursts_per_mode, rates=(PAYLOAD_RATES[0],)):
    """Ladder cycle (from 0) of the i-th burst (from 0): one cycle is the whole ladder_schedule(rates)."""
    return i // (bursts_per_mode * len(ladder_schedule(rates)))


def ladder_blocks_v1(rms_dbfs, gap_s, source=CALLSIGN, payload_bytes=250, rates=(PAYLOAD_RATES[0],), bursts_per_mode=10,
                     dest=BROADCAST, start_seq=0, ramp_symbols=4, shaping=None, alt_shaping=None):
    """Ladder scan: `bursts_per_mode` test-payload bursts per mode, through ladder_schedule(rates), repeating; the sequence
    number keeps counting. The receiver reads mode and rate from every header. Yields (seq, samples) like packet_blocks_v1.
    alt_shaping: Shaping of every odd ladder cycle (task 0033 item 3a; None: every cycle uses `shaping`)."""
    gap = np.zeros(int(round(gap_s * FS)), complex)
    seq = start_seq & 0xFFFF
    for i in itertools.count():
        mode, rate = ladder_step(i, bursts_per_mode, rates)
        sh = alt_shaping if alt_shaping is not None and ladder_cycle(i, bursts_per_mode, rates) % 2 else shaping
        h = Header(type=TYPE_DATA, source=source, dest=dest, seq=seq)
        x, _ = build_burst(h, test_payload(seq, payload_bytes), mode, rate, rms_dbfs, ramp_symbols, sh)
        yield seq, np.r_[x, gap]
        seq = (seq + 1) & 0xFFFF


@dataclass(frozen=True)
class V1Config:
    """What sounder.tx needs of a frame v1 run: payload mode (None: header-only ACK), payload symbol rate, bytes, callsign."""
    mode: str = None
    symbol_rate: float = BASE_RATE
    payload_bytes: int = 20
    callsign: str = CALLSIGN

    @property
    def modulation(self):
        return "qpsk" if self.mode is None else fec.mode(self.mode)["modulation"]

    def as_dict(self):
        return asdict(self) | {"modulation": self.modulation}


def v1_params(source, payload_bytes, mode, symbol_rate, ack, gap_s, ramp_symbols, start_seq, rms_dbfs, shaping=None):
    """Frame v1 parameters for the SigMF metadata (read by analysis.rx_v1)."""
    h = Header(source=source)
    _, info = build_burst(h, None if ack else test_payload(start_seq, payload_bytes), mode, symbol_rate, rms_dbfs, ramp_symbols, shaping)
    md = None if ack else fec.mode(mode)
    return {"version": 1, "fs": FS, "base_rate": BASE_RATE, "base_sps": BASE_SPS, "callsign": source, "ack": bool(ack),
            "payload_mode": md["name"] if md else None, "payload_rate": symbol_rate if not ack else None,
            "payload_bytes": None if ack else payload_bytes, "test_payload": True, "gap_s": gap_s,
            "ramp_symbols": ramp_symbols, "start_seq": start_seq, "rrc_alpha": RRC_ALPHA, "rrc_span": (shaping or Shaping()).rrc_span, "shaping": asdict(shaping or Shaping()),
            "pilot_spacing": PILOT_SPACING, "training_len": TRAIN_LEN, "burst": {k: info[k] for k in (
                "length", "preamble_peak", "header_peak", "training_peak", "payload_peak", "durations_ms")}}

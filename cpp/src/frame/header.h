// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Frame header v1 (sounder/frame_v1.py Header, callsign_hash, sinr_code, sinr_from_code, ack_bitmap, bitmap_flags): 22 bytes, big endian,
// CRC-16/CCITT-FALSE over the first 20. Field widths are those of the frame definition (docs/frame-v1.md); nothing here changes them.
// Pure functions on plain data, no state.
#ifndef MODEM_FRAME_HEADER_H
#define MODEM_FRAME_HEADER_H

#include <cstdint>

#include "base/closed_types.h"
#include "forward.h"
#include "frame/callsign.h"
#include "modem_constants.h"

namespace modem {

// sounder/frame_v1.py Header. Exact widths: type and version 4 bits each on the air, mode 4 bits, rate 2 bits (packed as mode_id).
// source holds the 8 bytes of the callsign field as they are on the air (upper case, padded with spaces); callsign_text() gives the
// text the Python Header.source holds after unpack (trailing white space removed). Task 0093: source is the BASE callsign of the sending local
// call and src_ssid (byte 19, the former reserved flags byte) its SSID code; together they are the sender's full call. The canonical text of a call
// and its hash are made in Python (tnc/callsign.py address); this module receives hashes and codes.
struct Header {
    uint8_t type;       // 0 data, 1 ACK (TYPE_DATA, TYPE_ACK); 0..15 can be packed
    uint8_t version;    // 1; only the low 4 bits are packed
    Callsign source;
    AddressHash dest;   // hash of the destination's full call (callsign_hash of its canonical text), BROADCAST = 0xFFFF
    uint16_t seq;
    uint8_t mode;       // ladder index 0..10, NO_PAYLOAD (15) = no payload; only the low 4 bits are packed
    uint8_t rate;       // payload symbol-rate index 0 / 1 / 2; only the low 2 bits are packed
    uint16_t length;    // payload bytes on the air including the CRC-32 of every codeword
    uint16_t ack;       // ACK frame: bitmap of received codewords (bit 0 = codeword 0); data frame: 0
    uint8_t sinr;       // report byte, see sinr_code(); 255 = no report
    SsidCode src_ssid;  // SSID code of the sender, 0..MAX_SSID_CODE (0 none, 1-15 numeric, 16-41 = A-Z); a received byte keeps its value, see header_ssid_status
    bool crc_ok;        // only meaningful after header_unpack()
};

// Header() of the Python dataclass: type data, version 1, dest broadcast, seq 0, mode NO_PAYLOAD, rate 0, length 0, ack 0,
// sinr 255, src_ssid 0, crc_ok true. The callsign (Python default CALLSIGN, a station setting, not a frame constant) is 8 spaces.
Header header_defaults();

// Header.source = text: .upper().ljust(8)[:8] encoded as ASCII. Error: a byte above 0x7F (Python raises when encoding).
ErrorOr<void> header_set_source(Header& header, Span<const uint8_t> text);

// Header.source of the Python object after unpack: the field without trailing white space (Python str.rstrip: bytes 9..13,
// 28..31, 32), as text with a NUL. out.size() must be at least CALLSIGN_FIELD_LEN + 1; returns the length. Bytes above 0x7F are
// copied unchanged (Python's decode("ascii", "replace") would give U+FFFD).
int32_t callsign_text(const Header& header, Span<char> out);

// Header.mode_id: (rate & 3) << 4 | (mode & 15)
uint8_t header_mode_id(const Header& header);

// Header.has_payload: mode != NO_PAYLOAD and mode < N_MODES and length > 4 (= CRC_BYTES)
bool header_has_payload(const Header& header);

// Header.pack(): 22 bytes, source upper-cased, CRC-16 over the first 20. Errors: type above 15 (Python:
// struct.error), src_ssid above MAX_SSID_CODE (Python: ValueError; a sender never sends an invalid code), a source byte above 0x7F (Python:
// UnicodeEncodeError). out.size() != HEADER_BYTES aborts (a programming error).
ErrorOr<void> header_pack(const Header& header, Span<uint8_t> out);

// Header.unpack(): data.size() >= HEADER_BYTES (extra bytes ignored like the Python slices). crc_ok = CRC-16 of the first 20 bytes
// equals bytes 20, 21. A wrong CRC is not an error (crc_ok false). Fewer than HEADER_BYTES bytes abort (a programming error).
void header_unpack(Span<const uint8_t> data, Header& header);

// The sender's SSID code of a received header (Header.address_ok, task 0093): air data, so an outcome, never an abort or an error. OUT_OF_RANGE
// (byte 19 above MAX_SSID_CODE, bits 6-7 included) makes the header invalid for the link layer: not delivered, counted, never acknowledged.
// Success: VALID.
enum class SsidStatus : uint8_t { VALID, OUT_OF_RANGE };
const char* status_name(SsidStatus status);
bool status_succeeded(SsidStatus status);
SsidStatus header_ssid_status(const Header& header);

// callsign_hash(): CRC-16/CCITT-FALSE of the callsign stripped of white space on both ends and upper-cased (ASCII), 0xFFFF
// (BROADCAST) replaced by 0xFFFE. The destination hash of a station is this hash of its canonical full call (base, plus -SSID when the SSID is
// not 0; Python frame_v1.address_hash, task 0093); the text is hashed as given, the canonicalisation ('-0' removed) is Python's.
// Errors: a byte above 0x7F; more than CALLSIGN_HASH_MAX_LENGTH characters after stripping (the
// Python function takes any length; the limit only sizes a stack buffer, a callsign has 8 characters on the air).
static constexpr int32_t CALLSIGN_HASH_MAX_LENGTH = 32;
ErrorOr<AddressHash> callsign_hash(Span<const uint8_t> callsign);

// sinr_code(db): round-half-up((db + 10) x 4) clipped to 0..254; 255 for "no report": Python None and any non-finite value
// (None is NaN here).
uint8_t sinr_code(double db);

// sinr_from_code(): code / 4 - 10 dB; present is false for 255 (Python None).
struct SinrReport {
    bool present;
    double db;
};
SinrReport sinr_from_code(uint8_t code);

// ack_bitmap(cw_ok): bit i set when cw_ok[i] is non-zero. Error: more than MAX_CODEWORDS entries.
ErrorOr<uint16_t> ack_bitmap(Span<const uint8_t> cw_ok);

// bitmap_flags(bitmap, n): out[i] = bit i of the bitmap (0 / 1), n = out.size(); entries from 16 on are 0 like the Python shift.
void bitmap_flags(uint16_t bitmap, Span<uint8_t> out);

}  // namespace modem

#endif

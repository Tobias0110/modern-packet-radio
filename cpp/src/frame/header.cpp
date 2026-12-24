// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "frame/header.h"

#include <cmath>

#include "base/check.h"
#include "base/error_or.h"
#include "base/span.h"
#include "frame/crc.h"

namespace modem {

namespace {

// bytes Python's str.strip() / rstrip() remove from an ASCII string
bool is_white(uint8_t c) { return (c >= 9 && c <= 13) || (c >= 28 && c <= 32); }

uint8_t upper(uint8_t c) { return (c >= 'a' && c <= 'z') ? static_cast<uint8_t>(c - 'a' + 'A') : c; }

}  // namespace

Header header_defaults() {
    Header header;
    header.type = TYPE_DATA;
    header.version = VERSION;
    for (int32_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        header.source.bytes[i] = ' ';
    header.dest = AddressHash(BROADCAST);
    header.seq = 0;
    header.mode = NO_PAYLOAD;
    header.rate = 0;
    header.length = 0;
    header.ack = 0;
    header.sinr = SINR_CODE_NONE;
    header.src_ssid = SsidCode(0);
    header.crc_ok = true;
    return header;
}

// Header.source = text, as packed by Header.pack(): upper().ljust(8).encode("ascii")[:8]
ErrorOr<void> header_set_source(Header& header, Span<const uint8_t> text) {
    for (ptrdiff_t i = 0; i < text.size(); i++)
        if (text[i] > 0x7F)
            return Error{ErrorCode::TEXT_NOT_ASCII, String::format("callsign byte %td is not ASCII (0x%02X)", i, static_cast<unsigned>(text[i]))};
    for (ptrdiff_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        header.source.bytes[i] = i < text.size() ? upper(text[i]) : static_cast<uint8_t>(' ');
    return {};
}

// Header.unpack: call.decode(...).rstrip()
int32_t callsign_text(const Header& header, Span<char> out) {
    MODULE_ASSERT(out.size() >= CALLSIGN_FIELD_LEN + 1, "callsign_text: output too short");
    int32_t length = CALLSIGN_FIELD_LEN;
    while (length > 0 && is_white(header.source.bytes[length - 1]))
        length--;
    for (int32_t i = 0; i < length; i++)
        out[i] = static_cast<char>(header.source.bytes[i]);
    out[length] = '\0';
    return length;
}

// Header.mode_id
uint8_t header_mode_id(const Header& header) { return static_cast<uint8_t>((header.rate & RATE_MASK) << 4 | (header.mode & MODE_MASK)); }

// Header.has_payload
bool header_has_payload(const Header& header) { return header.mode != NO_PAYLOAD && header.mode < N_MODES && header.length > CRC_BYTES; }

// Header.pack
ErrorOr<void> header_pack(const Header& header, Span<uint8_t> out) {
    // impossible by construction: the only caller (encode_header_block) passes a local array of HEADER_BYTES
    if (out.size() != HEADER_BYTES)
        fatal("header_pack: output size is not HEADER_BYTES");
    if (header.type > 15)
        return Error{ErrorCode::FIELD_TOO_WIDE, String::format("header_pack: type %u does not fit 4 bits", static_cast<unsigned>(header.type))};
    if (header.src_ssid.value() > MAX_SSID_CODE)
        return Error{ErrorCode::FIELD_TOO_WIDE, String::format("header_pack: SSID code %u above %d", static_cast<unsigned>(header.src_ssid.value()), MAX_SSID_CODE)};
    for (int32_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        if (header.source.bytes[i] > 0x7F)
            return Error{ErrorCode::TEXT_NOT_ASCII, String::format("header_pack: callsign byte %d is not ASCII (0x%02X)", i, static_cast<unsigned>(header.source.bytes[i]))};
    out[0] = static_cast<uint8_t>(header.type << 4 | (header.version & 15));
    for (int32_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        out[1 + i] = upper(header.source.bytes[i]);
    out[9] = static_cast<uint8_t>(header.dest.value() >> 8);   // the closed types leave at the wire boundary
    out[10] = static_cast<uint8_t>(header.dest.value() & 0xFF);
    out[11] = static_cast<uint8_t>(header.seq >> 8);
    out[12] = static_cast<uint8_t>(header.seq & 0xFF);
    out[13] = header_mode_id(header);
    out[14] = static_cast<uint8_t>(header.length >> 8);
    out[15] = static_cast<uint8_t>(header.length & 0xFF);
    out[16] = static_cast<uint8_t>(header.ack >> 8);
    out[17] = static_cast<uint8_t>(header.ack & 0xFF);
    out[18] = header.sinr;
    out[19] = header.src_ssid.value();
    const uint16_t crc = crc16_ccitt(out.slice(0, HEADER_CRC_BYTES));
    out[20] = static_cast<uint8_t>(crc >> 8);
    out[21] = static_cast<uint8_t>(crc & 0xFF);
    return {};
}

// Header.unpack
void header_unpack(Span<const uint8_t> data, Header& header) {
    // impossible by construction: the only caller (HeaderBlockDecoder::decode) passes a local array of HEADER_BYTES
    if (data.size() < HEADER_BYTES)
        fatal("header_unpack: fewer than HEADER_BYTES bytes");
    header.type = data[0] >> 4;
    header.version = data[0] & 15;
    for (int32_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        header.source.bytes[i] = data[1 + i];
    header.dest = AddressHash(static_cast<uint16_t>(data[9] << 8 | data[10]));
    header.seq = static_cast<uint16_t>(data[11] << 8 | data[12]);
    header.mode = data[13] & MODE_MASK;
    header.rate = (data[13] >> 4) & RATE_MASK;
    header.length = static_cast<uint16_t>(data[14] << 8 | data[15]);
    header.ack = static_cast<uint16_t>(data[16] << 8 | data[17]);
    header.sinr = data[18];
    header.src_ssid = SsidCode(data[19]);
    const uint16_t sent = static_cast<uint16_t>(data[20] << 8 | data[21]);
    header.crc_ok = sent == crc16_ccitt(data.slice(0, HEADER_CRC_BYTES));
}

// SsidStatus
const char* status_name(SsidStatus status) {
    switch (status) {
        case SsidStatus::VALID:
            return "VALID";
        case SsidStatus::OUT_OF_RANGE:
            return "OUT_OF_RANGE";
    }
    fatal("status_name: value outside the enum");
}

bool status_succeeded(SsidStatus status) {
    switch (status) {
        case SsidStatus::VALID:
            return true;
        case SsidStatus::OUT_OF_RANGE:
            return false;
    }
    fatal("status_succeeded: value outside the enum");
}

// Header.address_ok
SsidStatus header_ssid_status(const Header& header) { return header.src_ssid.value() <= MAX_SSID_CODE ? SsidStatus::VALID : SsidStatus::OUT_OF_RANGE; }

// callsign_hash
ErrorOr<AddressHash> callsign_hash(Span<const uint8_t> callsign) {
    ptrdiff_t first = 0;
    ptrdiff_t last = callsign.size();
    while (first < last && is_white(callsign[first]))
        first++;
    while (last > first && is_white(callsign[last - 1]))
        last--;
    const ptrdiff_t count = last - first;
    if (count > CALLSIGN_HASH_MAX_LENGTH)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("callsign_hash: %td characters, at most %d", count, CALLSIGN_HASH_MAX_LENGTH)};
    uint8_t text[CALLSIGN_HASH_MAX_LENGTH];   // upper-cased copy: crc16_ccitt() takes one buffer
    for (ptrdiff_t i = 0; i < count; i++) {
        if (callsign[first + i] > 0x7F)
            return Error{ErrorCode::TEXT_NOT_ASCII, String::format("callsign_hash: byte %td is not ASCII (0x%02X)", first + i, static_cast<unsigned>(callsign[first + i]))};
        text[i] = upper(callsign[first + i]);
    }
    const uint16_t crc = crc16_ccitt(Span<const uint8_t>(text, count));
    return AddressHash(crc == BROADCAST ? static_cast<uint16_t>(0xFFFE) : crc);
}

// sinr_code
uint8_t sinr_code(double db) {
    if (!std::isfinite(db))
        return SINR_CODE_NONE;
    double code = std::floor((db + SINR_CODE_OFFSET_DB) * SINR_CODE_STEPS_PER_DB + 0.5);
    if (code < 0.0)
        code = 0.0;
    if (code > SINR_CODE_MAX)
        code = SINR_CODE_MAX;
    return static_cast<uint8_t>(code);
}

// sinr_from_code
SinrReport sinr_from_code(uint8_t code) {
    SinrReport report;
    report.present = code != SINR_CODE_NONE;
    report.db = report.present ? code / SINR_CODE_STEPS_PER_DB - SINR_CODE_OFFSET_DB : 0.0;
    return report;
}

// ack_bitmap
ErrorOr<uint16_t> ack_bitmap(Span<const uint8_t> cw_ok) {
    if (cw_ok.size() > MAX_CODEWORDS)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("ack_bitmap: %td codewords, at most %d can be acknowledged", cw_ok.size(), MAX_CODEWORDS)};
    uint32_t bitmap = 0;
    for (ptrdiff_t i = 0; i < cw_ok.size(); i++)
        if (cw_ok[i] != 0)
            bitmap |= uint32_t{1} << i;
    return static_cast<uint16_t>(bitmap);
}

// bitmap_flags
void bitmap_flags(uint16_t bitmap, Span<uint8_t> out) {
    for (ptrdiff_t i = 0; i < out.size(); i++)
        out[i] = i < MAX_CODEWORDS ? static_cast<uint8_t>((bitmap >> i) & uint32_t{1}) : static_cast<uint8_t>(0);
}

}  // namespace modem

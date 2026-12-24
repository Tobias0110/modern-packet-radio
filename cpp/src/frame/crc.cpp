// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "frame/crc.h"

#include "base/check.h"
#include "base/span.h"
#include "modem_constants.h"

namespace modem {

namespace {

// 256-entry tables, built at compile time from the generated polynomials (constants of the frame definition).
struct Crc16Table {
    uint16_t entry[256];
};
struct Crc32Table {
    uint32_t entry[256];
};

constexpr Crc16Table make_crc16_table() {
    Crc16Table table{};
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t crc = i << 8;
        for (int32_t bit = 0; bit < 8; bit++)
            crc = (crc & 0x8000u) != 0 ? ((crc << 1) ^ CRC16_POLY) : (crc << 1);
        table.entry[i] = static_cast<uint16_t>(crc & 0xFFFFu);
    }
    return table;
}

constexpr Crc32Table make_crc32_table() {
    Crc32Table table{};
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t crc = i;
        for (int32_t bit = 0; bit < 8; bit++)
            crc = (crc & 1u) != 0 ? ((crc >> 1) ^ CRC32_POLY_REFLECTED) : (crc >> 1);
        table.entry[i] = crc;
    }
    return table;
}

constexpr Crc16Table CRC16_TABLE = make_crc16_table();
constexpr Crc32Table CRC32_TABLE = make_crc32_table();

}  // namespace

// sounder/coding.py crc16_ccitt
uint16_t crc16_ccitt(Span<const uint8_t> data) {
    uint32_t crc = CRC16_INIT;
    for (ptrdiff_t i = 0; i < data.size(); i++)
        crc = ((crc << 8) & 0xFFFFu) ^ CRC16_TABLE.entry[((crc >> 8) ^ data[i]) & 0xFFu];
    return static_cast<uint16_t>(crc);
}

// zlib.crc32
uint32_t crc32_zlib(Span<const uint8_t> data) {
    uint32_t crc = 0xFFFFFFFFu;
    for (ptrdiff_t i = 0; i < data.size(); i++)
        crc = (crc >> 8) ^ CRC32_TABLE.entry[(crc ^ data[i]) & 0xFFu];
    return crc ^ 0xFFFFFFFFu;
}

// sounder/frame_v1.py frame_payload
void crc32_append(Span<uint8_t> codeword) {
    // impossible by construction: every codeword of a payload_length(n_user) payload holds its CRC_BYTES (payload_length adds 4 per codeword); the size
    // comes from the user length, not from a received length
    if (codeword.size() < CRC_BYTES)
        fatal("crc32_append: codeword shorter than its CRC-32");
    const ptrdiff_t body = codeword.size() - CRC_BYTES;
    const uint32_t crc = crc32_zlib(codeword.slice(0, body));
    for (int32_t i = 0; i < CRC_BYTES; i++)
        codeword[body + i] = static_cast<uint8_t>(crc >> (8 * (CRC_BYTES - 1 - i)));
}

// sounder/frame_v1.py descramble (the per-codeword CRC comparison)
bool crc32_check(Span<const uint8_t> codeword) {
    // impossible by construction (caller duty): no library caller (the decoder compares the CRC inside descramble, whose codeword sizes come from
    // codeword_size of a layout length that is at least CRC_BYTES per codeword)
    if (codeword.size() < CRC_BYTES)
        fatal("crc32_check: codeword shorter than its CRC-32");
    const ptrdiff_t body = codeword.size() - CRC_BYTES;
    const uint32_t crc = crc32_zlib(codeword.slice(0, body));
    uint32_t sent = 0;
    for (int32_t i = 0; i < CRC_BYTES; i++)
        sent = (sent << 8) | codeword[body + i];
    return crc == sent;
}

}  // namespace modem

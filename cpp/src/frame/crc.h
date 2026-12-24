// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// CRC-16/CCITT-FALSE (header, callsign hash) and CRC-32 (zlib, one per payload codeword) of the frame definition
// (sounder/coding.py crc16_ccitt, zlib.crc32 as used by sounder/frame_v1.py frame_payload / descramble). Whole-buffer functions:
// no state between calls.
#ifndef MODEM_FRAME_CRC_H
#define MODEM_FRAME_CRC_H

#include <cstdint>

#include "forward.h"

namespace modem {

// sounder/coding.py crc16_ccitt(): poly 0x1021, init 0xFFFF, MSB first, no reflection, no final xor.
uint16_t crc16_ccitt(Span<const uint8_t> data);

// zlib.crc32(): reflected IEEE 802.3 polynomial, init and final xor 0xFFFFFFFF.
uint32_t crc32_zlib(Span<const uint8_t> data);

// sounder/frame_v1.py frame_payload(): the last CRC_BYTES of `codeword` receive the big-endian CRC-32 of the bytes before them.
// A codeword shorter than CRC_BYTES aborts (a programming error: a codeword always carries its CRC).
void crc32_append(Span<uint8_t> codeword);

// sounder/frame_v1.py descramble(): true when the last CRC_BYTES of `codeword` are the big-endian CRC-32 of the bytes before
// them. A codeword shorter than CRC_BYTES aborts (a programming error: a codeword always carries its CRC).
bool crc32_check(Span<const uint8_t> codeword);

}  // namespace modem

#endif

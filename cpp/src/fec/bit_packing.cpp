// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "fec/bit_packing.h"

#include "base/check.h"
#include "base/error_or.h"
#include "base/span.h"

namespace modem {

// sounder/coding.py bits_to_bytes
ErrorOr<void> pack_bits(Span<const uint8_t> bits, Span<uint8_t> bytes) {
    // impossible by construction: the only caller packs HEADER_INFO_BITS = 8 * HEADER_BYTES bits into a HEADER_BYTES array
    if (bytes.size() != (bits.size() + 7) / 8)
        fatal("pack_bits: output size is not ceil(bits / 8)");
    for (ptrdiff_t i = 0; i < bytes.size(); i++)
        bytes[i] = 0;
    for (ptrdiff_t i = 0; i < bits.size(); i++) {
        if (bits[i] > 1)
            return Error{ErrorCode::INVALID_BIT, String::format("pack_bits: bit %td has the value %u", i, static_cast<unsigned>(bits[i]))};
        bytes[i / 8] = static_cast<uint8_t>(bytes[i / 8] | (bits[i] << (7 - i % 8)));
    }
    return {};
}

// sounder/coding.py bytes_to_bits
void unpack_bits(Span<const uint8_t> bytes, Span<uint8_t> bits) {
    // impossible by construction: every caller slices the bits as 8 x the byte count of the span it unpacks (header constants; TX layout.bytes[i]; no
    // received value enters)
    if (bits.size() != 8 * bytes.size())
        fatal("unpack_bits: output size is not 8 x the byte count");
    for (ptrdiff_t i = 0; i < bits.size(); i++)
        bits[i] = static_cast<uint8_t>((bytes[i / 8] >> (7 - i % 8)) & 1);
}

}  // namespace modem

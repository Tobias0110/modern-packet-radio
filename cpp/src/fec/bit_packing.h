// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Bits <-> bytes between the decoder (one bit per byte, as fec.viterbi returns them) and the CRC / scrambler
// (sounder/coding.py bytes_to_bits, bits_to_bytes = np.unpackbits / np.packbits: MSB first).
#ifndef MODEM_FEC_BIT_PACKING_H
#define MODEM_FEC_BIT_PACKING_H

#include <cstdint>

#include "forward.h"

namespace modem {

// np.packbits: bits[i] (0 / 1, one per byte) -> bytes, first bit in the MSB; a last partial byte is zero padded.
// bytes.size() must be (bits.size() + 7) / 8 (otherwise the call aborts: a programming error). Error: a bit value above 1.
ErrorOr<void> pack_bits(Span<const uint8_t> bits, Span<uint8_t> bytes);

// np.unpackbits: bytes -> 8 x bytes.size() bits, MSB first. bits.size() must be 8 x bytes.size() (otherwise the call aborts: a programming error).
void unpack_bits(Span<const uint8_t> bytes, Span<uint8_t> bits);

}  // namespace modem

#endif

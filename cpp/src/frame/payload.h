// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Payload layout and framing of frame v1 (sounder/frame_v1.py codeword_sizes, payload_length, user_length, payload_layout,
// frame_payload, descramble; modem/fec.py n_symbols). Free functions on plain data: one payload per call, no state.
// Sizes are bytes on the air (CRC-32 of every codeword included) unless a name says user bytes.
#ifndef MODEM_FRAME_PAYLOAD_H
#define MODEM_FRAME_PAYLOAD_H

#include <cstdint>

#include "forward.h"
#include "modem_constants.h"

namespace modem {

// codeword_sizes(n_bytes): equal split of n_bytes (CRCs included) into the fewest codewords of at most MAX_CW_BYTES, the first ones
// one byte longer. codeword_count = len(codeword_sizes(n_bytes)) = max(1, ceil(n_bytes / 500)); codeword_size = its element
// `index` (0 <= index < count). n_bytes >= 0 (programming errors abort in debug builds). No limit of MAX_CODEWORDS here, like Python.
int32_t codeword_count(int32_t n_bytes);
int32_t codeword_size(int32_t n_bytes, int32_t index);

// payload_length(n_user): header length field for n_user user bytes: n_user + CRC_BYTES x n, n = max(1, ceil(n_user / 496)).
// Errors: n_user < 0; n above MAX_CODEWORDS ("payload too long", more than MAX_USER_BYTES = 7936 user bytes).
ErrorOr<int32_t> payload_length(int32_t n_user);

// user_length(length): user bytes of a payload of `length` bytes on the air (inverse of payload_length).
// Error: length < CRC_BYTES (Python returns a negative number there).
ErrorOr<int32_t> user_length(int32_t length);

// modem/fec.py n_symbols(k_info, md): ceil(coded_bits(k_info) / bits_per_symbol) of ladder mode `mode`; the last symbol is padded
// with zero bits. Errors: mode out of range, k_info < 0.
ErrorOr<int32_t> n_symbols(int32_t k_info_bits, int32_t mode);

// payload_layout(length, md): per codeword the bytes on the air, the data symbols (n_symbols of 8 x bytes) and the coded bits
// (fec.coded_bits, before the zero padding of the last symbol), plus the totals.
struct PayloadLayout {
    int32_t n_codewords;
    int32_t n_data;          // data symbols in total (without pilots)
    int32_t n_coded_bits;    // coded bits in total, sum over the codewords
    int32_t bytes[MAX_CODEWORDS];
    int32_t symbols[MAX_CODEWORDS];
    int32_t coded[MAX_CODEWORDS];
};
// Errors: length < 0, mode out of range, more than MAX_CODEWORDS codewords (Python returns longer lists; such a length is not a valid
// frame, length above 8000).
ErrorOr<PayloadLayout> payload_layout(int32_t length, int32_t mode);

// frame_payload(user): each codeword = its share of the user bytes + big-endian CRC-32 of that share; framed.size() must be
// payload_length(user.size()) (otherwise the call aborts: a programming error). Error: payload too long.
ErrorOr<void> frame_payload(Span<const uint8_t> user, Span<uint8_t> framed);

// descramble(bits, seq): bits = decoded info bits of all codewords concatenated (0 / 1 per byte, a multiple of 8, 8 x bytes on the
// air), scrambled with the PRBS-15 of `seq`. user receives the user bytes (the unreliable decoded bytes of codewords whose CRC failed
// included), cw_ok[i] = 1 when the CRC-32 of codeword i is right, else 0. user.size() must be user_length(bits.size() / 8) and
// cw_ok.size() codeword_count(bits.size() / 8). Errors: bits.size() not a multiple of 8 or below 8 x CRC_BYTES (Python gives odd
// results for 1 .. 3 bytes), a bit above 1. Wrong output sizes abort (a programming error).
ErrorOr<void> descramble(const Scrambler& scrambler, Span<const uint8_t> bits, uint16_t seq, Span<uint8_t> user, Span<uint8_t> cw_ok);

}  // namespace modem

#endif

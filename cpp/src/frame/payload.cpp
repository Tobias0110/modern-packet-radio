// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "frame/payload.h"

#include "base/check.h"
#include "frame/crc.h"
#include "fec/puncture.h"
#include "frame/scrambler.h"

namespace modem {

// frame_v1.py codeword_sizes: n = max(1, ceil(n_bytes / MAX_CW_BYTES)); the first (n_bytes mod n) are one byte longer
int32_t codeword_count(int32_t n_bytes) {
    MODULE_ASSERT(n_bytes >= 0, "codeword_count: negative size");
    const int32_t n = (n_bytes + MAX_CW_BYTES - 1) / MAX_CW_BYTES;
    return n < 1 ? 1 : n;
}

int32_t codeword_size(int32_t n_bytes, int32_t index) {
    const int32_t n = codeword_count(n_bytes);
    MODULE_ASSERT(index >= 0 && index < n, "codeword_size: index out of range");
    return n_bytes / n + (index < n_bytes % n ? 1 : 0);
}

// frame_v1.py payload_length
ErrorOr<int32_t> payload_length(int32_t n_user) {
    if (n_user < 0)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("payload_length: %d user bytes", n_user)};
    int32_t n = (n_user + CW_USER - 1) / CW_USER;
    if (n < 1)
        n = 1;
    if (n > MAX_CODEWORDS)
        return Error{ErrorCode::PAYLOAD_TOO_LONG, String::format("payload too long: %d user bytes, at most %d codewords of %d user bytes", n_user, MAX_CODEWORDS, CW_USER)};
    return n_user + CRC_BYTES * n;
}

// frame_v1.py user_length
ErrorOr<int32_t> user_length(int32_t length) {
    if (length < CRC_BYTES)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("user_length: length %d is shorter than a CRC-32", length)};
    return length - CRC_BYTES * codeword_count(length);
}

// modem/fec.py n_symbols
ErrorOr<int32_t> n_symbols(int32_t k_info_bits, int32_t mode) {
    if (k_info_bits < 0)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("n_symbols: %d info bits", k_info_bits)};
    auto pattern = TRY(puncture_pattern(mode));
    const int32_t bits_per_symbol = MODE_BITS_PER_SYMBOL[mode];
    return (coded_bits(k_info_bits, pattern) + bits_per_symbol - 1) / bits_per_symbol;
}

// frame_v1.py payload_layout
ErrorOr<PayloadLayout> payload_layout(int32_t length, int32_t mode) {
    if (length < 0)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("payload_layout: length %d", length)};
    auto pattern = TRY(puncture_pattern(mode));
    PayloadLayout layout;
    layout.n_codewords = codeword_count(length);
    if (layout.n_codewords > MAX_CODEWORDS)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("payload_layout: length %d needs %d codewords, at most %d", length, layout.n_codewords, MAX_CODEWORDS)};
    layout.n_data = 0;
    layout.n_coded_bits = 0;
    for (int32_t i = 0; i < MAX_CODEWORDS; i++) {
        layout.bytes[i] = 0;
        layout.symbols[i] = 0;
        layout.coded[i] = 0;
    }
    for (int32_t i = 0; i < layout.n_codewords; i++) {
        layout.bytes[i] = codeword_size(length, i);
        layout.coded[i] = coded_bits(8 * layout.bytes[i], pattern);
        auto symbols = n_symbols(8 * layout.bytes[i], mode);
        if (symbols.is_error())
            return symbols.error().reword(String::format("payload_layout: codeword %d of %d", i, layout.n_codewords));
        layout.symbols[i] = symbols.value();
        layout.n_data += layout.symbols[i];
        layout.n_coded_bits += layout.coded[i];
    }
    return layout;
}

// frame_v1.py frame_payload
ErrorOr<void> frame_payload(Span<const uint8_t> user, Span<uint8_t> framed) {
    if (user.size() > MAX_USER_BYTES)
        return Error{ErrorCode::PAYLOAD_TOO_LONG, String::format("payload too long: %td user bytes, at most %d", user.size(), MAX_USER_BYTES)};
    auto length = TRY(payload_length(static_cast<int32_t>(user.size())));
    // impossible by construction: the only caller (TxFrameEncoder::encode_payload) slices framed with payload_length(user.size()); the receive path
    // no longer calls frame_payload (task 0085 F1), so a received header length cannot reach it
    if (framed.size() != length)
        fatal("frame_payload: output size is not payload_length(user.size())");
    const int32_t n = codeword_count(length);
    ptrdiff_t from = 0;
    ptrdiff_t to = 0;
    for (int32_t i = 0; i < n; i++) {
        const int32_t size = codeword_size(length, i);
        const ptrdiff_t chunk = size - CRC_BYTES;
        for (ptrdiff_t j = 0; j < chunk; j++)
            framed[to + j] = user[from + j];
        crc32_append(framed.slice(to, size));
        from += chunk;
        to += size;
    }
    return {};
}

// frame_v1.py descramble
ErrorOr<void> descramble(const Scrambler& scrambler, Span<const uint8_t> bits, uint16_t seq, Span<uint8_t> user, Span<uint8_t> cw_ok) {
    if (bits.size() % 8 != 0 || bits.size() < 8 * CRC_BYTES)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("descramble: %td bits, need a multiple of 8 and at least %d", bits.size(), 8 * CRC_BYTES)};
    const ptrdiff_t raw_size = bits.size() / 8;
    if (raw_size > 65535)   // the 16-bit length field of the header; also keeps the int32 arithmetic below safe
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("descramble: %td bytes", raw_size)};
    const int32_t raw_length = static_cast<int32_t>(raw_size);
    const int32_t n = codeword_count(raw_length);
    // impossible by construction: the only caller (decode_payload) passes user of user_length(length) = length - 4 * codeword_count(length), the
    // expression checked here, with raw_length = length
    if (user.size() != raw_length - CRC_BYTES * n)
        fatal("descramble: user size is not raw_length - 4 * codeword_count");
    // impossible by construction: the only caller passes cw_ok of lay.n_codewords = codeword_count(length), with raw_length = length
    if (cw_ok.size() != n)
        fatal("descramble: cw_ok size is not codeword_count(raw_length)");
    for (ptrdiff_t i = 0; i < bits.size(); i++)
        if (bits[i] > 1)
            return Error{ErrorCode::INVALID_BIT, String::format("descramble: bit %td has the value %u", i, static_cast<unsigned>(bits[i]))};
    // raw byte k = packbits(bits) ^ scrambler byte k; user bytes go straight to `user`, the 4 CRC bytes of a codeword stay local
    ptrdiff_t k = 0;
    ptrdiff_t out = 0;
    for (int32_t i = 0; i < n; i++) {
        const int32_t size = codeword_size(raw_length, i);
        const ptrdiff_t chunk_start = out;
        for (int32_t j = 0; j < size - CRC_BYTES; j++, k++, out++) {
            uint32_t value = 0;
            for (int32_t b = 0; b < 8; b++)
                value = (value << 1) | bits[8 * k + b];
            user[out] = static_cast<uint8_t>(value ^ scrambler.scrambler_byte(seq, k));
        }
        uint32_t sent = 0;
        for (int32_t j = 0; j < CRC_BYTES; j++, k++) {
            uint32_t value = 0;
            for (int32_t b = 0; b < 8; b++)
                value = (value << 1) | bits[8 * k + b];
            sent = (sent << 8) | ((value ^ scrambler.scrambler_byte(seq, k)) & 0xFFu);
        }
        cw_ok[i] = crc32_zlib(user.slice(chunk_start, out - chunk_start)) == sent ? 1 : 0;
    }
    return {};
}

}  // namespace modem

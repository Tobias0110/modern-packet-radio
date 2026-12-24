// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "frame/tx_frame.h"

#include <cmath>
#include <utility>

#include "base/check.h"
#include "fec/bit_packing.h"
#include "fec/puncture.h"
#include "frame/header_block.h"
#include "frame/payload.h"

namespace modem {

// frame_v1.py rate_index: int(np.argmin([abs(symbol_rate - r) for r in PAYLOAD_RATES]))
int32_t rate_index(double symbol_rate) {
    int32_t best = 0;
    double best_distance = std::fabs(symbol_rate - PAYLOAD_RATES[0]);
    for (int32_t i = 1; i < static_cast<int32_t>(PAYLOAD_RATES_COUNT); i++) {
        const double distance = std::fabs(symbol_rate - PAYLOAD_RATES[i]);
        if (distance < best_distance) {
            best = i;
            best_distance = distance;
        }
    }
    return best;
}

ErrorOr<int32_t> payload_coded_bits(int32_t n_user, int32_t mode) {
    auto length = TRY(payload_length(n_user));
    auto layout = TRY(payload_layout(length, mode));
    return layout.n_coded_bits;
}

ErrorOr<TxFrameEncoder> TxFrameEncoder::create() {
    auto scrambler = Scrambler::create();
    if (scrambler.is_error())
        return scrambler.error().reword(String::from_literal("TxFrameEncoder: scrambler"));
    auto encoder = CodewordEncoder::create(8 * MAX_CW_BYTES);
    if (encoder.is_error())
        return encoder.error().reword(String::from_literal("TxFrameEncoder: codeword encoder"));
    auto framed = TRY(Buffer<uint8_t>::create(MAX_USER_BYTES + CRC_BYTES * MAX_CODEWORDS));
    auto info = TRY(Buffer<uint8_t>::create(8 * MAX_CW_BYTES));
    return TxFrameEncoder(scrambler.release_value(), encoder.release_value(), std::move(framed), std::move(info));
}

TxFrameEncoder::TxFrameEncoder(Scrambler&& scrambler, CodewordEncoder&& encoder, Buffer<uint8_t>&& framed, Buffer<uint8_t>&& info)
    : m_scrambler(std::move(scrambler)), m_encoder(std::move(encoder)), m_framed(std::move(framed)), m_info(std::move(info)) {}

TxFrameEncoder::TxFrameEncoder(TxFrameEncoder&& other)
    : m_scrambler(std::move(other.m_scrambler)), m_encoder(std::move(other.m_encoder)), m_framed(std::move(other.m_framed)),
      m_info(std::move(other.m_info)) {}

// frame_v1.py encode_payload
ErrorOr<void> TxFrameEncoder::encode_payload(Span<const uint8_t> user, uint16_t seq, int32_t mode, Span<uint8_t> out_bits) {
    if (user.size() > MAX_USER_BYTES)
        return Error{ErrorCode::PAYLOAD_TOO_LONG, String::format("payload too long: %td user bytes, at most %d", user.size(), MAX_USER_BYTES)};
    const int32_t n_user = static_cast<int32_t>(user.size());
    auto length = TRY(payload_length(n_user));
    auto layout = TRY(payload_layout(length, mode));
    // impossible by construction: BurstBuilder::start_burst slices out_bits with payload_coded_bits(n_user, mode) =
    // payload_layout(payload_length(n_user), mode).n_coded_bits, the value recomputed here (requirement on the binding: it never hands in its own
    // output)
    if (out_bits.size() != layout.n_coded_bits)
        fatal("TxFrameEncoder::encode_payload: output size differs from the layout");
    const Span<uint8_t> framed = m_framed.slice(0, length);
    TRY(frame_payload(user, framed));
    m_scrambler.scramble_bytes(seq, framed);   // bytes_to_bits(framed) ^ scrambler_bits(seq, 8 x len), in the packed domain
    ptrdiff_t from = 0;
    ptrdiff_t to = 0;
    for (int32_t i = 0; i < layout.n_codewords; i++) {
        const ptrdiff_t size = layout.bytes[i];
        const Span<uint8_t> info = m_info.slice(0, 8 * size);
        unpack_bits(framed.slice(from, size), info);
        TRY(m_encoder.encode_codeword(info, mode, out_bits.slice(to, layout.coded[i])));
        from += size;
        to += layout.coded[i];
    }
    return {};
}

// frame_v1.py build_burst (header and payload bits)
ErrorOr<BurstBits> TxFrameEncoder::encode_burst(const Header& header, bool has_payload, int32_t mode, int32_t rate, Span<const uint8_t> user,
                                                Span<uint8_t> header_bits, Span<uint8_t> payload_bits) {
    BurstBits result;
    result.header = header;
    result.header_bits = HEADER_CODED_BITS;
    result.payload_bits = 0;
    result.n_codewords = 0;
    if (result.header.type == TYPE_DATA && result.header.ack != 0)
        return Error{ErrorCode::RESERVED_FIELD_SET, String::from_literal("data frames carry ack = 0 (bytes 16-17 are reserved there)")};
    if (has_payload) {
        if (user.is_empty())
            return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("empty payload")};
        if (rate < 0 || rate >= static_cast<int32_t>(PAYLOAD_SPS_COUNT))
            return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("payload rate index %d outside 0..%d", rate, static_cast<int32_t>(PAYLOAD_SPS_COUNT) - 1)};
        auto length = TRY(payload_length(static_cast<int32_t>(user.size())));
        auto layout = TRY(payload_layout(length, mode));   // also checks the mode
        result.header.mode = static_cast<uint8_t>(mode);
        result.header.rate = static_cast<uint8_t>(rate);
        result.header.length = static_cast<uint16_t>(length);
        result.payload_bits = layout.n_coded_bits;
        result.n_codewords = layout.n_codewords;
    } else {
        result.header.mode = NO_PAYLOAD;
        result.header.rate = 0;
        result.header.length = 0;
        // impossible by construction: BurstBuilder::start_burst passes payload_bits.slice(0, 0) when has_payload is false; the span is not used
        // without a payload, so a release build that continues cannot read or write out of bounds (MODULE_ASSERT)
        MODULE_ASSERT(payload_bits.is_empty(), "encode_burst: payload bits for a burst without payload");
    }
    auto header_ok = encode_header_block(m_encoder, result.header, header_bits);
    if (header_ok.is_error())
        return header_ok.error().reword(String::from_literal("encode_burst: header block"));
    if (has_payload) {
        auto payload_ok = encode_payload(user, result.header.seq, mode, payload_bits);
        if (payload_ok.is_error())
            return payload_ok.error().reword(String::from_literal("encode_burst: payload"));
    }
    return result;
}

}  // namespace modem

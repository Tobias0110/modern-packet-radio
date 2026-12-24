// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "frame/header_block.h"

#include <utility>

#include "base/check.h"
#include "base/frame_geometry.h"
#include "fec/bit_packing.h"
#include "fec/codeword_encoder.h"
#include "modem_constants.h"

namespace modem {

// Constant geometry (task 0087 A.4, audit row 58): the header mode is rate 1/2 and coded_bits(HEADER_INFO_BITS) of that pattern is HEADER_CODED_BITS. The same
// count as fec/puncture.cpp coded_bits (kept_count of base/frame_geometry.h) evaluated at compile time on the generated pattern table.
static_assert(MODE_CODE_NUM[HEADER_MODE_ID] == 1 && MODE_CODE_DEN[HEADER_MODE_ID] == 2, "the header mode is rate 1/2 (PUNCT_1_2)");
static_assert(kept_count(2 * (HEADER_INFO_BITS + CONV_TAIL), static_cast<int32_t>(PUNCT_1_2_COUNT), count_set(Span<const int32_t>(PUNCT_1_2, PUNCT_1_2_COUNT), static_cast<int32_t>(PUNCT_1_2_COUNT)),
                         Span<const int32_t>(PUNCT_1_2, PUNCT_1_2_COUNT)) ==
                  HEADER_CODED_BITS,
              "HEADER_CODED_BITS is coded_bits(HEADER_INFO_BITS) of the rate 1/2 pattern");

// frame_v1.py build_burst: fec.encode_block(bytes_to_bits(h.pack()), HEADER_MODE) before the QAM map
ErrorOr<void> encode_header_block(CodewordEncoder& encoder, const Header& header, Span<uint8_t> out_bits) {
    uint8_t packed[HEADER_BYTES];
    TRY(header_pack(header, Span<uint8_t>(packed, HEADER_BYTES)));
    uint8_t info[HEADER_INFO_BITS];
    unpack_bits(Span<const uint8_t>(packed, HEADER_BYTES), Span<uint8_t>(info, HEADER_INFO_BITS));
    return encoder.encode_codeword(Span<const uint8_t>(info, HEADER_INFO_BITS), HEADER_MODE_ID, out_bits);
}

ErrorOr<HeaderBlockDecoder> HeaderBlockDecoder::create() {
    // the header mode is rate 1/2 and 2 * (176 + CONV_TAIL) = 364 = HEADER_CODED_BITS: static_asserts at the top of this file (task 0087 A.4, audit row 58)
    auto viterbi = ViterbiDecoder::create(HEADER_INFO_BITS);
    if (viterbi.is_error())
        return viterbi.error().reword(String::from_literal("HeaderBlockDecoder: Viterbi decoder"));
    auto interleaver = Interleaver::create(HEADER_CODED_BITS);
    if (interleaver.is_error())
        return interleaver.error().reword(String::from_literal("HeaderBlockDecoder: interleaver"));
    auto deinterleaved = TRY(Buffer<int8_t>::create(HEADER_CODED_BITS));
    auto bits = TRY(Buffer<uint8_t>::create(HEADER_INFO_BITS));
    return HeaderBlockDecoder(viterbi.release_value(), interleaver.release_value(), std::move(deinterleaved), std::move(bits));
}

HeaderBlockDecoder::HeaderBlockDecoder(ViterbiDecoder&& viterbi, Interleaver&& interleaver, Buffer<int8_t>&& deinterleaved,
                                       Buffer<uint8_t>&& bits)
    : m_viterbi(std::move(viterbi)), m_interleaver(std::move(interleaver)), m_deinterleaved(std::move(deinterleaved)), m_bits(std::move(bits)) {}

HeaderBlockDecoder::HeaderBlockDecoder(HeaderBlockDecoder&& other)
    : m_viterbi(std::move(other.m_viterbi)), m_interleaver(std::move(other.m_interleaver)),
      m_deinterleaved(std::move(other.m_deinterleaved)), m_bits(std::move(other.m_bits)) {}

// analysis/rx_v1.py: fec.decode_blocks(zd, nvd, 8 * HEADER_BYTES, HEADER_MODE) -> bits_to_bytes(bits)
ErrorOr<void> HeaderBlockDecoder::decode_bytes(Span<const int8_t> soft, Span<uint8_t> out) {
    // impossible by construction: the callers pass m_quantised, a buffer created with HEADER_CODED_BITS
    if (soft.size() != HEADER_CODED_BITS)
        fatal("HeaderBlockDecoder::decode_bytes: soft size is not HEADER_CODED_BITS");
    // impossible by construction: decode() passes a local array of HEADER_BYTES
    if (out.size() != HEADER_BYTES)
        fatal("HeaderBlockDecoder::decode_bytes: output size is not HEADER_BYTES");
    TRY(m_interleaver.deinterleave_soft(soft, m_deinterleaved.span()));
    TRY(m_viterbi.decode_codeword(m_deinterleaved.const_span(), HEADER_MODE_ID, m_bits.span()));
    return pack_bits(m_bits.const_span(), out);
}

// analysis/rx_v1.py: F.Header.unpack(bits_to_bytes(bits))
ErrorOr<void> HeaderBlockDecoder::decode(Span<const int8_t> soft, Header& header) {
    uint8_t bytes[HEADER_BYTES];
    TRY(decode_bytes(soft, Span<uint8_t>(bytes, HEADER_BYTES)));
    header_unpack(Span<const uint8_t>(bytes, HEADER_BYTES), header);
    return {};
}

}  // namespace modem

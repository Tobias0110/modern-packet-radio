// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "fec/codeword_encoder.h"

#include <utility>

#include "base/check.h"
#include "fec/conv_encoder.h"
#include "fec/puncture.h"
#include "modem_constants.h"

namespace modem {

ErrorOr<CodewordEncoder> CodewordEncoder::create(int32_t max_info_bits) {
    if (max_info_bits < 1 || max_info_bits > MAX_CW_BYTES * 8)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("max_info_bits %d outside 1..%d", max_info_bits, MAX_CW_BYTES * 8)};
    const ptrdiff_t full_bits = 2 * (static_cast<ptrdiff_t>(max_info_bits) + CONV_TAIL);
    auto coded = TRY(Buffer<uint8_t>::create(full_bits));
    auto kept = TRY(Buffer<uint8_t>::create(full_bits));
    auto interleaver = Interleaver::create(static_cast<int32_t>(full_bits));
    if (interleaver.is_error())
        return interleaver.error().reword(String::from_literal("CodewordEncoder: interleaver"));
    return CodewordEncoder(max_info_bits, std::move(coded), std::move(kept), interleaver.release_value());
}

CodewordEncoder::CodewordEncoder(int32_t max_info_bits, Buffer<uint8_t>&& coded, Buffer<uint8_t>&& kept, Interleaver&& interleaver)
    : m_max_info_bits(max_info_bits), m_coded(std::move(coded)), m_kept(std::move(kept)), m_interleaver(std::move(interleaver)) {}

CodewordEncoder::CodewordEncoder(CodewordEncoder&& other)
    : m_max_info_bits(other.m_max_info_bits), m_coded(std::move(other.m_coded)), m_kept(std::move(other.m_kept)),
      m_interleaver(std::move(other.m_interleaver)) {}

// modem/fec.py encode_block: puncture(conv_encode(info)) -> interleave
ErrorOr<void> CodewordEncoder::encode_codeword(Span<const uint8_t> info, int32_t mode, Span<uint8_t> out_bits) {
    const PuncturePattern pattern = TRY(puncture_pattern(mode));
    const ptrdiff_t k = info.size();
    if (k < 1 || k > m_max_info_bits)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("codeword of %td info bits outside 1..%d", k, m_max_info_bits)};
    const int32_t n_tx = coded_bits(static_cast<int32_t>(k), pattern);
    // impossible by construction: the output is sliced with coded_bits(k, pattern) of the same codeword by every caller (TX layout.coded[i];
    // HEADER_CODED_BITS; Demodulator::sinr_header / sinr_payload slice m_r.coded with the same layout entry); the layout comes from payload_layout,
    // which already bounded the received length and mode
    if (out_bits.size() != n_tx)
        fatal("CodewordEncoder: output size differs from coded_bits(k, mode)");
    const Span<uint8_t> coded = m_coded.slice(0, 2 * (k + CONV_TAIL));
    const Span<uint8_t> kept = m_kept.slice(0, n_tx);
    TRY(conv_encode(info, coded));
    puncture_bits(coded, pattern, kept);
    return m_interleaver.interleave_bits(kept, out_bits);
}

}  // namespace modem

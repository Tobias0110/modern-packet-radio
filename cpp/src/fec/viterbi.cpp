// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "fec/viterbi.h"

#include <cstring>
#include <utility>

#include "base/check.h"
#include "fec/puncture.h"
#include "modem_constants.h"

namespace modem {

ErrorOr<ViterbiDecoder> ViterbiDecoder::create(int32_t max_info_bits) {
    if (max_info_bits < 1 || max_info_bits > MAX_CW_BYTES * 8)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("max_info_bits %d outside 1..%d", max_info_bits, MAX_CW_BYTES * 8)};
    const ptrdiff_t steps = max_info_bits + CONV_TAIL;
    auto full_soft = TRY(Buffer<int8_t>::create(2 * steps));
    auto decisions = TRY(Buffer<uint64_t>::create(steps));
    auto metrics = TRY(Buffer<uint16_t>::create(VITERBI_STATES));
    ViterbiDecoder decoder(max_info_bits, std::move(full_soft), std::move(decisions), std::move(metrics));
    viterbi_tables(decoder.m_tables);
    return decoder;
}

ViterbiDecoder::ViterbiDecoder(int32_t max_info_bits, Buffer<int8_t>&& full_soft, Buffer<uint64_t>&& decisions,
                               Buffer<uint16_t>&& metrics)
    : m_tables(), m_max_info_bits(max_info_bits), m_full_soft(std::move(full_soft)), m_decisions(std::move(decisions)),
      m_metrics(std::move(metrics)) {}

ViterbiDecoder::ViterbiDecoder(ViterbiDecoder&& other)
    : m_tables(other.m_tables), m_max_info_bits(other.m_max_info_bits), m_full_soft(std::move(other.m_full_soft)),
      m_decisions(std::move(other.m_decisions)), m_metrics(std::move(other.m_metrics)) {}

ErrorOr<void> ViterbiDecoder::decode_codeword(Span<const int8_t> soft, int32_t mode, Span<uint8_t> out_bits) {
    const ptrdiff_t steps = out_bits.size() + CONV_TAIL;
    if (out_bits.size() < 1 || out_bits.size() > m_max_info_bits)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("codeword of %td info bits outside 1..%d", out_bits.size(), m_max_info_bits)};
    return decode(soft, mode, out_bits, m_decisions.slice(0, steps), m_metrics.span());
}

ErrorOr<void> ViterbiDecoder::decode_codeword_traced(Span<const int8_t> soft, int32_t mode, Span<uint8_t> out_bits,
                                                     Span<uint64_t> decisions, Span<uint16_t> final_metrics) {
    if (out_bits.size() < 1 || out_bits.size() > m_max_info_bits)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("codeword of %td info bits outside 1..%d", out_bits.size(), m_max_info_bits)};
    // impossible by construction: only diagnostic callers pass trace buffers, carved from out_bits.size() + CONV_TAIL and VITERBI_STATES; the
    // receiver calls decode_codeword; viterbi_acs writes both
    if (decisions.size() != out_bits.size() + CONV_TAIL || final_metrics.size() != VITERBI_STATES)
        fatal("ViterbiDecoder: trace buffers of the wrong size");
    return decode(soft, mode, out_bits, decisions, final_metrics);
}

// modem/fec.py decode_blocks(): depuncture(deinterleaved soft values) -> viterbi(); integer form sim/viterbi_int.py
ErrorOr<void> ViterbiDecoder::decode(Span<const int8_t> soft, int32_t mode, Span<uint8_t> out_bits, Span<uint64_t> decisions,
                                     Span<uint16_t> final_metrics) {
    const PuncturePattern pattern = TRY(puncture_pattern(mode));
    const int32_t k_info = static_cast<int32_t>(out_bits.size());
    const int32_t expected = coded_bits(k_info, pattern);
    // impossible by construction: soft is sliced with n_tx = coded_bits(k, pattern of the same mode) from the same k at both library callers
    // (PayloadDecoder::decode_codeword, HeaderBlockDecoder via HEADER_CODED_BITS, equal to coded_bits(HEADER_INFO_BITS) as create() checks); no
    // received value can make the two differ; depuncture_soft reads soft through a raw pointer
    if (soft.size() != expected)
        fatal("ViterbiDecoder: soft value count differs from coded_bits(k, mode)");
    Span<int8_t> full = m_full_soft.slice(0, 2 * (k_info + CONV_TAIL));
    depuncture_soft(soft, pattern, full);
    viterbi_acs(m_tables, full, decisions, final_metrics);
    viterbi_traceback(decisions, out_bits);
    return {};
}

}  // namespace modem

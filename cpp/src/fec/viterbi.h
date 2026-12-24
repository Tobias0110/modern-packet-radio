// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Codeword decoder: depuncturing by mode + Viterbi K = 7 with int8 soft input and wrapping int16 metrics (task 0070 item 4).
// Rule 1 of the streaming-ready design (answers-to-open-questions-20261115.md section 1): one call decodes one codeword; the
// object owns only scratch memory sized at create(); no state is carried from one call to the next, so batch (a loop over
// the codewords after the burst) and streaming (one call when a codeword is complete) call the same function.
#ifndef MODEM_FEC_VITERBI_H
#define MODEM_FEC_VITERBI_H

#include <cstdint>

#include "base/buffer.h"
#include "fec/viterbi_kernel.h"
#include "forward.h"

namespace modem {

class ViterbiDecoder {
public:
    // Scratch for codewords of up to max_info_bits info bits (MAX_CW_BYTES x 8 = 4000 for the payload).
    static ErrorOr<ViterbiDecoder> create(int32_t max_info_bits);
    ViterbiDecoder(ViterbiDecoder&& other);
    ViterbiDecoder(const ViterbiDecoder&) = delete;
    ViterbiDecoder& operator=(const ViterbiDecoder&) = delete;
    ViterbiDecoder& operator=(ViterbiDecoder&&) = delete;

    // modem/fec.py decode_blocks() after the deinterleaver, for one codeword: depuncture() + viterbi() in the integer form of
    // sim/viterbi_int.py. soft: the kept (not punctured) int8 soft values in transmission order after deinterleaving
    // (> 0 means bit 0), coded_bits(K, mode) of them; mode: ladder index 0..10; out_bits: K = out_bits.size() info bits,
    // one bit (0 / 1) per byte, the 6 tail bits are not returned. Errors: mode out of range, K outside 1..max_info_bits.
    // A wrong number of soft values aborts (a programming error).
    ErrorOr<void> decode_codeword(Span<const int8_t> soft, int32_t mode, Span<uint8_t> out_bits);

    // Test hook (porting guide 3 "comparison hooks"): as decode_codeword, and also returns the K + 6 decision words and the
    // 64 final metrics (modulo 2^16) into the caller's spans.
    ErrorOr<void> decode_codeword_traced(Span<const int8_t> soft, int32_t mode, Span<uint8_t> out_bits, Span<uint64_t> decisions,
                                         Span<uint16_t> final_metrics);

    const ViterbiTables& tables() const { return m_tables; }
    int32_t max_info_bits() const { return m_max_info_bits; }

private:
    ViterbiDecoder(int32_t max_info_bits, Buffer<int8_t>&& full_soft, Buffer<uint64_t>&& decisions, Buffer<uint16_t>&& metrics);
    ErrorOr<void> decode(Span<const int8_t> soft, int32_t mode, Span<uint8_t> out_bits, Span<uint64_t> decisions,
                         Span<uint16_t> final_metrics);

    ViterbiTables m_tables;
    int32_t m_max_info_bits;
    Buffer<int8_t> m_full_soft;      // 2 x (max_info_bits + 6) depunctured soft values
    Buffer<uint64_t> m_decisions;    // max_info_bits + 6 decision words
    Buffer<uint16_t> m_metrics;      // 64 final metrics
};

}  // namespace modem

#endif

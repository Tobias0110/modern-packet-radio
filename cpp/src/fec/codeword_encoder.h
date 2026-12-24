// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Transmit side of one codeword: conv_encode + puncture + interleave (modem/fec.py encode_block without the QAM mapping).
// Rule 1 of the streaming-ready design: one call encodes one codeword; the object owns scratch only.
#ifndef MODEM_FEC_CODEWORD_ENCODER_H
#define MODEM_FEC_CODEWORD_ENCODER_H

#include <cstdint>

#include "base/buffer.h"
#include "fec/interleaver.h"
#include "forward.h"

namespace modem {

class CodewordEncoder {
public:
    // Scratch for codewords of up to max_info_bits info bits (MAX_CW_BYTES x 8 = 4000 for the payload).
    static ErrorOr<CodewordEncoder> create(int32_t max_info_bits);
    CodewordEncoder(CodewordEncoder&& other);
    CodewordEncoder(const CodewordEncoder&) = delete;
    CodewordEncoder& operator=(const CodewordEncoder&) = delete;
    CodewordEncoder& operator=(CodewordEncoder&&) = delete;

    // modem/fec.py encode_block() up to the interleaved bits: info (0 / 1 per byte, K = info.size()) -> out_bits (coded_bits(K, mode)
    // bits, one per byte, in transmission order; the QAM mapper pads the last symbol with zero bits). mode: ladder index 0..10.
    // Errors: mode out of range, K outside 1..max_info_bits, an info bit above 1. A wrong out_bits size aborts (a programming error).
    ErrorOr<void> encode_codeword(Span<const uint8_t> info, int32_t mode, Span<uint8_t> out_bits);

    int32_t max_info_bits() const { return m_max_info_bits; }

private:
    CodewordEncoder(int32_t max_info_bits, Buffer<uint8_t>&& coded, Buffer<uint8_t>&& kept, Interleaver&& interleaver);

    int32_t m_max_info_bits;
    Buffer<uint8_t> m_coded;     // 2 x (max_info_bits + 6) coded bits before puncturing
    Buffer<uint8_t> m_kept;      // the punctured bits before interleaving
    Interleaver m_interleaver;
};

}  // namespace modem

#endif

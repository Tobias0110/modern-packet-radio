// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Header block coding of frame v1 up to the interleaved bits (frame_v1.py build_burst: fec.encode_block(bytes_to_bits(h.pack()),
// HEADER_MODE) without the QAM map and the pilots) and the receive side (analysis/rx_v1.py: fec.decode_blocks(...) then
// F.Header.unpack(bits_to_bytes(bits))) from quantised soft values. The header is one QPSK 1/2 codeword of HEADER_BYTES x 8 info bits.
// One call = one header; the decoder object holds scratch only (rules 1 and 2 of the streaming-ready design).
#ifndef MODEM_FRAME_HEADER_BLOCK_H
#define MODEM_FRAME_HEADER_BLOCK_H

#include <cstdint>

#include "base/buffer.h"
#include "base/span.h"
#include "fec/interleaver.h"
#include "fec/viterbi.h"
#include "forward.h"
#include "frame/header.h"

namespace modem {

static constexpr int32_t HEADER_INFO_BITS = 8 * HEADER_BYTES;     // 176
static constexpr int32_t HEADER_CODED_BITS = 2 * HEADER_SYMBOLS;  // 364 = coded_bits(176, rate 1/2); QPSK: 2 bits per data symbol

// build_burst(): the header's coded and interleaved bits (0 / 1 per byte, transmission order), HEADER_CODED_BITS of them, one pair per
// QPSK data symbol (the pilots are inserted by the mapper). `encoder` needs max_info_bits >= HEADER_INFO_BITS.
// Errors: those of header_pack and of the encoder; a wrong out size aborts (a programming error).
ErrorOr<void> encode_header_block(CodewordEncoder& encoder, const Header& header, Span<uint8_t> out_bits);

class HeaderBlockDecoder {
public:
    static ErrorOr<HeaderBlockDecoder> create();
    HeaderBlockDecoder(HeaderBlockDecoder&& other);
    HeaderBlockDecoder(const HeaderBlockDecoder&) = delete;
    HeaderBlockDecoder& operator=(const HeaderBlockDecoder&) = delete;
    HeaderBlockDecoder& operator=(HeaderBlockDecoder&&) = delete;

    // decode_blocks() for the header: soft = HEADER_CODED_BITS int8 soft values in transmission order (> 0 means bit 0, the
    // quantised LLRs of the QPSK data symbols; the quantiser is a separate step), deinterleave, Viterbi (decode_codeword, mode
    // HEADER_MODE_ID), pack: the HEADER_BYTES decoded bytes into out (Header.unpack input). Wrong sizes abort (a programming error).
    ErrorOr<void> decode_bytes(Span<const int8_t> soft, Span<uint8_t> out);

    // decode_bytes() and Header.unpack(): a wrong CRC is not an error (header.crc_ok = false).
    ErrorOr<void> decode(Span<const int8_t> soft, Header& header);

    // The HEADER_INFO_BITS decoded info bits (0 / 1 per byte) of the last decode_bytes() / decode(); valid until the next call (comparison hook
    // and the receiver's header SINR, which re-encodes the decoded bits as rx_v1.py does).
    Span<const uint8_t> info_bits() const { return m_bits.const_span(); }

private:
    HeaderBlockDecoder(ViterbiDecoder&& viterbi, Interleaver&& interleaver, Buffer<int8_t>&& deinterleaved, Buffer<uint8_t>&& bits);

    ViterbiDecoder m_viterbi;
    Interleaver m_interleaver;
    Buffer<int8_t> m_deinterleaved;   // HEADER_CODED_BITS
    Buffer<uint8_t> m_bits;           // HEADER_INFO_BITS
};

}  // namespace modem

#endif

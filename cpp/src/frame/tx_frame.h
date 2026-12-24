// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Integer transmit chain of frame v1: header fields + mode + user bytes -> the coded, interleaved bits of the header block and of the
// payload block, exactly what sounder/frame_v1.py build_burst hands to the QAM mapper (fec.encode_block without the map). Everything
// after this point (mapping, pilots, shaping) is float and a later module. One call builds one burst; the object owns scratch only
// (rules 1 and 2 of the streaming-ready design). This is also the entry point of the long differential run against Python (task 0072 5f):
// encode_burst() with the same fields and payload must give the bits of Python's encode_block calls, bit for bit.
#ifndef MODEM_FRAME_TX_FRAME_H
#define MODEM_FRAME_TX_FRAME_H

#include <cstdint>

#include "base/buffer.h"
#include "fec/codeword_encoder.h"
#include "forward.h"
#include "frame/header.h"
#include "frame/scrambler.h"

namespace modem {

// Largest payload block: MAX_CODEWORDS codewords of MAX_CW_BYTES at rate 1/2, 2 x (8 x 500 + CONV_TAIL) coded bits each.
static constexpr int32_t MAX_PAYLOAD_CODED_BITS = MAX_CODEWORDS * 2 * (8 * MAX_CW_BYTES + CONV_TAIL);

// frame_v1.py rate_index(symbol_rate): index 0 / 1 / 2 of the payload rate nearest to symbol_rate (28300 / 14150 / 7080 or 7075
// accepted); the first of equal distances (np.argmin). A NaN gives 0 like np.argmin.
int32_t rate_index(double symbol_rate);

// Coded bits of the payload block of n_user user bytes in ladder mode `mode` = the size of the output of encode_payload.
// Errors: payload too long, mode out of range.
ErrorOr<int32_t> payload_coded_bits(int32_t n_user, int32_t mode);

// What encode_burst() produced. header is the header as it is sent (mode, rate and length set from the payload like build_burst).
struct BurstBits {
    Header header;
    int32_t header_bits;     // HEADER_CODED_BITS
    int32_t payload_bits;    // 0 without payload
    int32_t n_codewords;     // 0 without payload
};

class TxFrameEncoder {
public:
    // Scratch for the largest frame (MAX_CODEWORDS codewords of MAX_CW_BYTES): scrambler period, framed bytes, one codeword's bits.
    static ErrorOr<TxFrameEncoder> create();
    TxFrameEncoder(TxFrameEncoder&& other);
    TxFrameEncoder(const TxFrameEncoder&) = delete;
    TxFrameEncoder& operator=(const TxFrameEncoder&) = delete;
    TxFrameEncoder& operator=(TxFrameEncoder&&) = delete;

    // frame_v1.py encode_payload() up to the interleaved bits: frame_payload (CRC-32 per codeword), scrambler over the whole
    // concatenation, then per codeword conv encode + puncture + interleave. out_bits (0 / 1 per byte) receives the codewords one
    // after the other, each with coded_bits(8 x size, mode) bits (the mapper pads the last symbol of every codeword with zero bits).
    // out_bits.size() must be payload_coded_bits(user.size(), mode). An empty user payload is allowed (Python's encode_payload does;
    // build_burst rejects it). Errors: payload too long, mode out of range. A wrong out size aborts (a programming error).
    ErrorOr<void> encode_payload(Span<const uint8_t> user, uint16_t seq, int32_t mode, Span<uint8_t> out_bits);

    // frame_v1.py build_burst() up to the bits: the header (a copy; mode, rate and length are overwritten from the payload, or set to
    // NO_PAYLOAD / 0 / 0 without one) and, when has_payload, the payload block of `user` in ladder mode `mode` and payload rate index
    // `rate` (0 / 1 / 2). header_bits.size() must be HEADER_CODED_BITS; payload_bits.size() payload_coded_bits(user.size(), mode),
    // or 0 without payload (then mode, rate and user are not used). Errors as build_burst raises: a data frame with ack != 0,
    // an empty payload, plus those of encode_payload and header_pack, a rate above 2. Wrong sizes of header_bits or payload_bits abort (programming errors).
    ErrorOr<BurstBits> encode_burst(const Header& header, bool has_payload, int32_t mode, int32_t rate, Span<const uint8_t> user,
                                    Span<uint8_t> header_bits, Span<uint8_t> payload_bits);

private:
    TxFrameEncoder(Scrambler&& scrambler, CodewordEncoder&& encoder, Buffer<uint8_t>&& framed, Buffer<uint8_t>&& info);

    Scrambler m_scrambler;
    CodewordEncoder m_encoder;     // max_info_bits = 8 x MAX_CW_BYTES, also used for the header (176 bits)
    Buffer<uint8_t> m_framed;      // payload_length(MAX_USER_BYTES) bytes
    Buffer<uint8_t> m_info;        // 8 x MAX_CW_BYTES info bits of one codeword
};

}  // namespace modem

#endif

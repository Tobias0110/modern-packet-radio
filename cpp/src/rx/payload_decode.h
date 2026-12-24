// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Payload decode chain of the receiver (stages 19 and 20, task 0075 item 3b; analysis/rx_v1.py _cw_jobs, _decode_jobs, _finish and
// modem/fec.py decode_blocks): per codeword soft demap (rx/demap.h) -> the coded_bits kept -> quantise (fec/quantise.h: adaptive scale,
// int8) -> deinterleave -> depuncture + Viterbi (fec/viterbi.h) -> info bits; per burst the codewords are concatenated, descrambled
// and CRC-32 checked (frame/payload.h descramble), and the ACK bitmap is formed (frame/header.h ack_bitmap).
//
// The integer decoder is normative (owner 2026-11-17, option B): this chain is compared with the Python INTEGER path
// (sim/viterbi_int.py make_decoder: adaptive_scale + quantise + viterbi_int), not with the float Viterbi that is the Python default.
// Rule 1 of the streaming-ready design: decode_codeword() handles one codeword and keeps nothing between calls (batch = a loop
// over the codewords of the burst after the equaliser, streaming = one call when a codeword is complete); decode_payload() is that
// loop plus the descrambler, which needs the bits of all codewords (the scrambler runs over the concatenation). The object owns
// scratch sized in create() and the constant scrambler period.
#ifndef MODEM_RX_PAYLOAD_DECODE_H
#define MODEM_RX_PAYLOAD_DECODE_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/frame_geometry.h"   // is_pilot_position()
#include "base/pointers.h"
#include "base/span.h"
#include "fec/interleaver.h"
#include "fec/soft_status.h"
#include "fec/viterbi.h"
#include "forward.h"
#include "frame/scrambler.h"
#include "modem_constants.h"

namespace modem {

// Test hook of decode_codeword (porting guide 3 "comparison hooks"): the float LLRs of the kept coded bits and their int8 quantisation,
// both in transmission order (before the deinterleaver), coded_bits(K, mode) each; the scale of the quantiser is returned in `scale`.
struct CodewordTrace {
    Span<float> llr;
    Span<int8_t> quantised;
    double scale;
};

// Result of decode_codeword. With ERASED the out_bits are all 0, the Viterbi was not run and the scale is 0.
struct CodewordDecode {
    SoftStatus status;
    double scale;                  // quantiser scale (diagnostic)
    bool succeeded() const { return status_succeeded(status); }
};

// Result of decode_payload.
struct PayloadDecodeResult {
    int32_t n_codewords;
    int32_t user_bytes;
    bool all_ok;                   // every codeword's CRC-32 is right
    uint16_t bitmap;               // frame_v1.py ack_bitmap(cw_ok)
    int32_t n_erased;              // codewords with no usable soft information (ERASED): their cw_ok is 0 whatever their CRC says
};

// is_pilot_position(index, n_data, spacing) (frame_v1.py pilot_mask() in closed form, used to strip the pilots without a mask table) is constexpr in
// base/frame_geometry.h since task 0087 A.4.

class PayloadDecoder {
public:
    // Scratch for codewords of up to MAX_CW_BYTES bytes (4000 info bits) in every mode; the burst loop needs MAX_CODEWORDS of them.
    static ErrorOr<PayloadDecoder> create();
    PayloadDecoder(PayloadDecoder&& other);
    PayloadDecoder(const PayloadDecoder&) = delete;
    PayloadDecoder& operator=(const PayloadDecoder&) = delete;
    PayloadDecoder& operator=(PayloadDecoder&&) = delete;

    // One codeword: symbols = its data symbols (pilots already removed), n_symbols(K, mode) of them; noise_var one per symbol or a single
    // value; mode ladder index 0..10; out_bits K = out_bits.size() info bits, 0 / 1 per byte (the 6 tail bits are not returned).
    // Returns status and quantiser scale (diagnostic). `trace` (optional, may be null) receives the LLRs and the quantised values: its spans must
    // be coded_bits(K, mode) long. Errors: mode out of range, K outside 1..8 x MAX_CW_BYTES. Wrong sizes abort (programming errors).
    // A non-finite or non-positive noise variance or a non-finite symbol (LLR not finite) gives ERASED: out_bits all 0, no Viterbi run.
    ErrorOr<CodewordDecode> decode_codeword(Span<const std::complex<float>> symbols, Span<const float> noise_var, int32_t mode, Span<uint8_t> out_bits,
                                    Nullable<const CodewordTrace> trace = nullptr);

    // A whole payload block of a burst: block = the equalised symbols of the payload (data and pilots, pilot_block_length(n_data, spacing)
    // of them with n_data from payload_layout(length, mode)); noise_var one per block symbol or a single value; length = header length
    // field (payload bytes on the air, CRC-32 of each codeword included); seq = header sequence (scrambler); pilot spacing 8 / 16 / 32 / 72.
    // user (user_length(length) bytes) receives the user bytes (also those of codewords whose CRC failed: unreliable), cw_ok (one entry per
    // codeword) 1 / 0 for the CRC-32 of each codeword (always 0 for an erased codeword, counted in n_erased). Errors: those of payload_layout / decode_codeword, spacing below 2. A wrong block, variance, user or cw_ok size aborts (a programming error).
    ErrorOr<PayloadDecodeResult> decode_payload(Span<const std::complex<float>> block, Span<const float> noise_var, int32_t length, int32_t mode,
                                                uint16_t seq, int32_t pilot_spacing, Span<uint8_t> user, Span<uint8_t> cw_ok);

    // The decoded info bits of every codeword of the last decode_payload(), concatenated (0 / 1 per byte, before the descrambler: the scrambled framed
    // bits); valid until the next decode_payload(). The receiver's payload SINR re-encodes them, as rx_v1.py _finish() does.
    Span<const uint8_t> info_bits() const { return m_bits.const_span().slice(0, m_bit_count); }

private:
    PayloadDecoder(Scrambler&& scrambler, ViterbiDecoder&& viterbi, Interleaver&& interleaver, Buffer<float>&& llr, Buffer<int8_t>&& quantised,
                   Buffer<int8_t>&& deinterleaved, Buffer<std::complex<float>>&& gathered, Buffer<float>&& gathered_nv, Buffer<uint8_t>&& bits);

    Scrambler m_scrambler;
    ViterbiDecoder m_viterbi;
    Interleaver m_interleaver;
    Buffer<float> m_llr;                           // symbols x bits_per_symbol of the largest codeword
    Buffer<int8_t> m_quantised;                    // coded bits of the largest codeword
    Buffer<int8_t> m_deinterleaved;
    Buffer<std::complex<float>> m_gathered;        // data symbols of one codeword taken out of the block
    Buffer<float> m_gathered_nv;
    Buffer<uint8_t> m_bits;                        // info bits of every codeword of a burst, concatenated
    ptrdiff_t m_bit_count = 0;                     // of them: those of the last decode_payload()
};

}  // namespace modem

#endif

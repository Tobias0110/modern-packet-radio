// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/payload_decode.h"

#include <utility>

#include "base/check.h"
#include "fec/puncture.h"
#include "fec/quantise.h"
#include "frame/header.h"
#include "frame/payload.h"
#include "rx/demap.h"
#include "tx/pilots.h"

namespace modem {

typedef std::complex<float> Cf;

namespace {

static constexpr int32_t MAX_INFO_BITS = 8 * MAX_CW_BYTES;
static constexpr int32_t MAX_CODED_BITS = 2 * (MAX_INFO_BITS + CONV_TAIL);   // rate 1/2 is the longest
static constexpr int32_t MAX_CW_SYMBOLS = (MAX_CODED_BITS + 1) / 2;          // QPSK

}  // namespace

ErrorOr<PayloadDecoder> PayloadDecoder::create() {
    auto scrambler = Scrambler::create();
    if (scrambler.is_error())
        return scrambler.error().reword(String::from_literal("PayloadDecoder: scrambler"));
    auto viterbi = ViterbiDecoder::create(MAX_INFO_BITS);
    if (viterbi.is_error())
        return viterbi.error().reword(String::from_literal("PayloadDecoder: Viterbi decoder"));
    auto interleaver = Interleaver::create(MAX_CODED_BITS);
    if (interleaver.is_error())
        return interleaver.error().reword(String::from_literal("PayloadDecoder: interleaver"));
    auto llr = TRY(Buffer<float>::create(MAX_CODED_BITS + 5));   // whole symbols of up to 6 bits
    auto quantised = TRY(Buffer<int8_t>::create(MAX_CODED_BITS));
    auto deinterleaved = TRY(Buffer<int8_t>::create(MAX_CODED_BITS));
    auto gathered = TRY(Buffer<Cf>::create(MAX_CW_SYMBOLS));
    auto gathered_nv = TRY(Buffer<float>::create(MAX_CW_SYMBOLS));
    auto bits = TRY(Buffer<uint8_t>::create(MAX_INFO_BITS * MAX_CODEWORDS));
    return PayloadDecoder(scrambler.release_value(), viterbi.release_value(), interleaver.release_value(), std::move(llr),
                          std::move(quantised), std::move(deinterleaved), std::move(gathered), std::move(gathered_nv),
                          std::move(bits));
}

PayloadDecoder::PayloadDecoder(Scrambler&& scrambler, ViterbiDecoder&& viterbi, Interleaver&& interleaver, Buffer<float>&& llr, Buffer<int8_t>&& quantised,
                               Buffer<int8_t>&& deinterleaved, Buffer<Cf>&& gathered, Buffer<float>&& gathered_nv, Buffer<uint8_t>&& bits)
    : m_scrambler(std::move(scrambler)), m_viterbi(std::move(viterbi)), m_interleaver(std::move(interleaver)), m_llr(std::move(llr)),
      m_quantised(std::move(quantised)), m_deinterleaved(std::move(deinterleaved)), m_gathered(std::move(gathered)),
      m_gathered_nv(std::move(gathered_nv)), m_bits(std::move(bits)) {}

PayloadDecoder::PayloadDecoder(PayloadDecoder&& other)
    : m_scrambler(std::move(other.m_scrambler)), m_viterbi(std::move(other.m_viterbi)), m_interleaver(std::move(other.m_interleaver)),
      m_llr(std::move(other.m_llr)), m_quantised(std::move(other.m_quantised)), m_deinterleaved(std::move(other.m_deinterleaved)),
      m_gathered(std::move(other.m_gathered)), m_gathered_nv(std::move(other.m_gathered_nv)), m_bits(std::move(other.m_bits)), m_bit_count(other.m_bit_count) {}

// modem/fec.py decode_blocks() for one codeword: soft_demap(...)[:n_tx], deinterleave, depuncture, Viterbi; the quantiser of sim/viterbi_int.py
// make_decoder() sits in front of the Viterbi. It is applied BEFORE the deinterleaver here (the scale is a mean over the codeword, the same
// for any order of the entries; int8 values are what the deinterleaver and the decoder take).
ErrorOr<CodewordDecode> PayloadDecoder::decode_codeword(Span<const Cf> symbols, Span<const float> noise_var, int32_t mode, Span<uint8_t> out_bits,
                                                Nullable<const CodewordTrace> trace) {
    auto pattern = TRY(puncture_pattern(mode));
    const int32_t k = static_cast<int32_t>(out_bits.size());
    if (k < 1 || k > MAX_INFO_BITS)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("decode_codeword: %d info bits outside 1..%d", k, MAX_INFO_BITS)};
    auto n_sym = TRY(n_symbols(k, mode));
    // impossible by construction: decode_payload slices the symbols with lay.symbols[cw], which payload_layout computed with the very function
    // n_symbols(k, mode) compared here, from the same k = 8 * lay.bytes[cw]; both sides come from one layout of one received length and mode (already
    // bounded by payload_layout and the block guards of Demodulator), so no received value can make them differ
    if (symbols.size() != n_sym)
        fatal("PayloadDecoder::decode_codeword: symbol count differs from n_symbols(k, mode)");
    const int32_t n_tx = coded_bits(k, pattern);
    const int32_t bits_per_symbol = MODE_BITS_PER_SYMBOL[mode];   // mode is valid: puncture_pattern() accepted it
    // impossible by construction: decode_payload passes no trace; diagnostic callers carve the spans from n_tx
    if (!trace.is_null() && (trace.get()->llr.size() != n_tx || trace.get()->quantised.size() != n_tx))
        fatal("PayloadDecoder::decode_codeword: trace spans of the wrong size");
    Span<float> llr = m_llr.slice(0, symbols.size() * bits_per_symbol);
    auto demapped = TRY(soft_demap(symbols, noise_var, bits_per_symbol, llr));
    Span<float> kept = llr.slice(0, n_tx);
    Span<int8_t> q = m_quantised.slice(0, n_tx);
    SoftScale scale = {demapped, 0.0};
    if (scale.succeeded()) {
        scale = quantise_codeword(kept, q);
    } else {   // the demapper wrote zeros
        for (ptrdiff_t i = 0; i < n_tx; i++)
            q[i] = 0;
    }
    if (!trace.is_null()) {
        const NonNull<const CodewordTrace> out = trace.get();
        for (ptrdiff_t i = 0; i < n_tx; i++) {
            out->llr[i] = kept[i];
            out->quantised[i] = q[i];
        }
    }
    if (!scale.succeeded()) {
        for (ptrdiff_t i = 0; i < out_bits.size(); i++)
            out_bits[i] = 0;
        return CodewordDecode{SoftStatus::ERASED, 0.0};
    }
    Span<int8_t> dq = m_deinterleaved.slice(0, n_tx);
    TRY(m_interleaver.deinterleave_soft(q, dq));
    TRY(m_viterbi.decode_codeword(dq, mode, out_bits));
    return CodewordDecode{SoftStatus::VALID, scale.scale};
}

ErrorOr<PayloadDecodeResult> PayloadDecoder::decode_payload(Span<const Cf> block, Span<const float> noise_var, int32_t length, int32_t mode, uint16_t seq,
                                                            int32_t pilot_spacing, Span<uint8_t> user, Span<uint8_t> cw_ok) {
    m_bit_count = 0;
    if (pilot_spacing < 2)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("decode_payload: pilot spacing %d below 2", pilot_spacing)};
    const PayloadLayout lay = TRY(payload_layout(length, mode));
    const int32_t block_length = pilot_block_length(lay.n_data, pilot_spacing);
    // impossible by construction: Demodulator slices block with pilot_block_length(layout.n_data, PILOT_SPACING) of the layout of the same received
    // (length, mode), and decode_payload recomputes the same layout (after the block > m_max_block status)
    if (block.size() != block_length)
        fatal("PayloadDecoder::decode_payload: block size differs from the pilot block length");
    // impossible by construction: Demodulator slices pay_nv with the same block as pay_zt
    if (noise_var.size() != block_length && noise_var.size() != 1)
        fatal("PayloadDecoder::decode_payload: noise variance count is neither the block length nor 1");
    const int32_t user_bytes = TRY(user_length(length));
    // impossible by construction: Demodulator slices user with user_length(kept.length) and cw_ok with n_codewords of payload_layout(kept.length,
    // ...), both recomputed here from the same length; header_has_payload guarantees length > CRC_BYTES
    if (user.size() != user_bytes || cw_ok.size() != lay.n_codewords)
        fatal("PayloadDecoder::decode_payload: user or cw_ok size differs from the layout");
    // _cw_jobs: the data symbols of the block in order, cut per codeword by layout["symbols"]
    uint8_t erased[MAX_CODEWORDS];
    int32_t n_erased = 0;
    int32_t position = 0;   // next block position
    ptrdiff_t bit_offset = 0;
    for (int32_t cw = 0; cw < lay.n_codewords; cw++) {
        const int32_t n = lay.symbols[cw];
        for (int32_t i = 0; i < n; i++) {
            while (is_pilot_position(position, lay.n_data, pilot_spacing))
                position++;
            m_gathered[i] = block[position];
            m_gathered_nv[i] = noise_var.size() == 1 ? noise_var[0] : noise_var[position];
            position++;
        }
        const int32_t k = 8 * lay.bytes[cw];
        auto decoded = decode_codeword(m_gathered.const_span().slice(0, n), m_gathered_nv.const_span().slice(0, n), mode, m_bits.slice(bit_offset, k));
        if (decoded.is_error())
            return decoded.error().reword(String::format("decode_payload: codeword %d of %d", cw, lay.n_codewords));
        erased[cw] = decoded.value().succeeded() ? 0 : 1;
        n_erased += erased[cw];
        bit_offset += k;
    }
    m_bit_count = bit_offset;
    TRY(descramble(m_scrambler, m_bits.const_span().slice(0, bit_offset), seq, user, cw_ok));
    for (int32_t cw = 0; cw < lay.n_codewords; cw++)   // an erased codeword is never ok, whatever the CRC of its zero bits says
        if (erased[cw] != 0)
            cw_ok[cw] = 0;
    PayloadDecodeResult result;
    result.n_codewords = lay.n_codewords;
    result.user_bytes = user_bytes;
    result.all_ok = true;
    for (ptrdiff_t i = 0; i < cw_ok.size(); i++)
        result.all_ok = result.all_ok && cw_ok[i] != 0;
    result.bitmap = TRY(ack_bitmap(Span<const uint8_t>(cw_ok.data(), cw_ok.size())));
    result.n_erased = n_erased;
    return result;
}

}  // namespace modem

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/header_decode.h"

#include <utility>

#include "base/check.h"
#include "base/frame_geometry.h"
#include "fec/quantise.h"
#include "rx/demap.h"
#include "rx/payload_decode.h"

namespace modem {

// Constant geometry (task 0087 A.4, audit row 69): the non-pilot positions of HEADER_SYMBOLS_WITH_PILOTS at PILOT_SPACING are the HEADER_SYMBOLS data symbols
static_assert(HEADER_SYMBOLS_WITH_PILOTS - count_pilot_positions(HEADER_SYMBOLS_WITH_PILOTS, HEADER_SYMBOLS, PILOT_SPACING) == HEADER_SYMBOLS,
              "removing the pilots of the header block leaves HEADER_SYMBOLS data symbols");

typedef std::complex<float> Cf;

bool header_accepted(const Header& header) { return header.crc_ok && header.version == VERSION; }

bool header_replaces(const Header& candidate, bool have_kept, const Header& kept) { return !have_kept || (candidate.crc_ok && !kept.crc_ok); }

ErrorOr<HeaderDecoder> HeaderDecoder::create() {
    auto block_decoder = HeaderBlockDecoder::create();
    if (block_decoder.is_error())
        return block_decoder.error().reword(String::from_literal("HeaderDecoder: block decoder"));
    auto data = TRY(Buffer<Cf>::create(HEADER_SYMBOLS));
    auto data_nv = TRY(Buffer<float>::create(HEADER_SYMBOLS));
    auto llr = TRY(Buffer<float>::create(HEADER_CODED_BITS));
    auto quantised = TRY(Buffer<int8_t>::create(HEADER_CODED_BITS));
    return HeaderDecoder(block_decoder.release_value(), std::move(data), std::move(data_nv), std::move(llr), std::move(quantised));
}

HeaderDecoder::HeaderDecoder(HeaderBlockDecoder&& block_decoder, Buffer<Cf>&& data, Buffer<float>&& data_nv, Buffer<float>&& llr, Buffer<int8_t>&& quantised)
    : m_block_decoder(std::move(block_decoder)), m_data(std::move(data)), m_data_nv(std::move(data_nv)), m_llr(std::move(llr)), m_quantised(std::move(quantised)) {}

HeaderDecoder::HeaderDecoder(HeaderDecoder&& other)
    : m_block_decoder(std::move(other.m_block_decoder)), m_data(std::move(other.m_data)), m_data_nv(std::move(other.m_data_nv)), m_llr(std::move(other.m_llr)),
      m_quantised(std::move(other.m_quantised)) {}

// receive(): zd = hs["z"][~_HDR_MASK], nvd likewise; fec.decode_blocks(zd, nvd, 8 * HEADER_BYTES, HEADER_MODE); F.Header.unpack(bits_to_bytes(bits))
ErrorOr<SoftStatus> HeaderDecoder::decode(Span<const Cf> z, Span<const float> noise_var, Header& header, Nullable<const HeaderTrace> trace) {
    // impossible by construction: Demodulator passes hdr_zt, carved with HEADER_BLOCK = HEADER_SYMBOLS_WITH_PILOTS
    if (z.size() != HEADER_SYMBOLS_WITH_PILOTS)
        fatal("HeaderDecoder::decode: symbol count is not HEADER_SYMBOLS_WITH_PILOTS");
    // impossible by construction: Demodulator passes hdr_nv, carved with HEADER_BLOCK
    if (noise_var.size() != HEADER_SYMBOLS_WITH_PILOTS && noise_var.size() != 1)
        fatal("HeaderDecoder::decode: noise variance count is neither the block length nor 1");
    // impossible by construction: Demodulator passes no trace; diagnostic callers carve HEADER_CODED_BITS values
    if (!trace.is_null() && (trace.get()->llr.size() != HEADER_CODED_BITS || trace.get()->quantised.size() != HEADER_CODED_BITS))
        fatal("HeaderDecoder::decode: trace spans of the wrong size");
    int32_t n = 0;
    for (int32_t i = 0; i < HEADER_SYMBOLS_WITH_PILOTS; i++) {
        if (is_pilot_position(i, HEADER_SYMBOLS, PILOT_SPACING))
            continue;
        m_data[n] = z[i];
        m_data_nv[n] = noise_var.size() == 1 ? noise_var[0] : noise_var[i];
        n++;
    }
    // n == HEADER_SYMBOLS: the static_assert at the top of this file (task 0087 A.4, audit row 69); the writes above are bounded by m_data of HEADER_SYMBOLS entries
    SoftStatus status = TRY(soft_demap(m_data.const_span(), m_data_nv.const_span(), 2, m_llr.span()));
    if (status == SoftStatus::ERASED) {   // m_llr is all zeros: the quantiser output is zeros too
        for (ptrdiff_t i = 0; i < m_quantised.size(); i++)
            m_quantised[i] = 0;
    } else {
        status = quantise_codeword(m_llr.const_span(), m_quantised.span()).status;
    }
    if (!trace.is_null()) {
        const NonNull<const HeaderTrace> out = trace.get();
        for (int32_t i = 0; i < HEADER_CODED_BITS; i++) {
            out->llr[i] = m_llr[i];
            out->quantised[i] = m_quantised[i];
        }
    }
    if (status == SoftStatus::ERASED) {
        header = header_defaults();
        header.crc_ok = false;
        return SoftStatus::ERASED;
    }
    TRY(m_block_decoder.decode(m_quantised.const_span(), header));
    return SoftStatus::VALID;
}

}  // namespace modem

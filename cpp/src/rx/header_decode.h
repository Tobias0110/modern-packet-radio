// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Header decode of the receiver (stage 16, task 0075 item 3b; analysis/rx_v1.py receive(): the header block): the equalised header symbols of
// one burst candidate (HEADER_SYMBOLS_WITH_PILOTS of them) -> pilots stripped (pilot_mask(HEADER_SYMBOLS)) -> QPSK soft demap (rx/demap.h) ->
// quantise (fec/quantise.h) -> HeaderBlockDecoder (deinterleave, depuncture, Viterbi, CRC-16 in header_unpack) -> Header. As for the payload
// the integer Viterbi is the normative decoder. One call = one candidate; no state between calls (rule 1).
// The selection among the ambiguity cells (receive(): up to AMBIGUITY_CELLS rounds; a candidate replaces the kept header when there is none or
// when it has a valid CRC and the kept one has not; the rounds stop at a header with a valid CRC and VERSION) is the caller's loop; its two
// decisions are header_replaces() and header_accepted().
#ifndef MODEM_RX_HEADER_DECODE_H
#define MODEM_RX_HEADER_DECODE_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/pointers.h"
#include "base/span.h"
#include "forward.h"
#include "frame/header_block.h"
#include "modem_constants.h"

namespace modem {

// Test hook: the LLRs and quantised values of the HEADER_CODED_BITS kept bits, transmission order; scale of the quantiser.
struct HeaderTrace {
    Span<float> llr;
    Span<int8_t> quantised;
    double scale;
};

// receive(): `ok = h.crc_ok and h.version == F.VERSION`
bool header_accepted(const Header& header);

// receive(): `final[g] is None or (h.crc_ok and not final[g][3].crc_ok)`: true when the new candidate replaces the kept header (`have_kept` false: none yet).
bool header_replaces(const Header& candidate, bool have_kept, const Header& kept);

class HeaderDecoder {
public:
    static ErrorOr<HeaderDecoder> create();
    HeaderDecoder(HeaderDecoder&& other);
    HeaderDecoder(const HeaderDecoder&) = delete;
    HeaderDecoder& operator=(const HeaderDecoder&) = delete;
    HeaderDecoder& operator=(HeaderDecoder&&) = delete;

    // z: the HEADER_SYMBOLS_WITH_PILOTS equalised symbols of the header block (data and pilots, the pilot positions of frame v1 pilot_mask are
    // skipped); noise_var one per symbol or a single value. A wrong CRC is not an error (header.crc_ok = false). `trace` may be null.
    // Wrong sizes abort (a programming error). ERASED (a non-finite or non-positive noise variance, a non-finite symbol): header = header_defaults() with crc_ok false (the
    // caller treats it as a header whose CRC failed); the trace spans are still filled (zeros or the non-finite values as they are).
    ErrorOr<SoftStatus> decode(Span<const std::complex<float>> z, Span<const float> noise_var, Header& header, Nullable<const HeaderTrace> trace = nullptr);

    // The decoded header info bits of the last decode() (HEADER_INFO_BITS, 0 / 1 per byte); valid until the next decode(); not meaningful after an
    // ERASED decode (the Viterbi did not run).
    Span<const uint8_t> info_bits() const { return m_block_decoder.info_bits(); }

private:
    HeaderDecoder(HeaderBlockDecoder&& block_decoder, Buffer<std::complex<float>>&& data, Buffer<float>&& data_nv, Buffer<float>&& llr, Buffer<int8_t>&& quantised);

    HeaderBlockDecoder m_block_decoder;
    Buffer<std::complex<float>> m_data;   // HEADER_SYMBOLS
    Buffer<float> m_data_nv;
    Buffer<float> m_llr;                  // HEADER_CODED_BITS
    Buffer<int8_t> m_quantised;
};

}  // namespace modem

#endif

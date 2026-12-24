// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "tx/burst.h"

#include <algorithm>
#include <cmath>
#include <utility>

#include "base/check.h"
#include "frame/header_block.h"
#include "frame/payload.h"
#include "modem_constants.h"
#include "tx/pilots.h"

namespace modem {

namespace {

constexpr int32_t N_RATES = 3;   // PAYLOAD_SPS_COUNT

ptrdiff_t taps_offset(int32_t rate) {
    ptrdiff_t offset = 0;
    for (int32_t r = 0; r < rate; r++)
        offset += rrc_tap_count(PAYLOAD_SPS[r], RRC_SPAN);
    return offset;
}

// Largest data-symbol count and coded-bit count over the ladder for max_user_bytes
ErrorOr<void> largest_payload(int32_t max_user_bytes, int32_t& max_data_symbols, int32_t& max_coded_bits) {
    max_data_symbols = 0;
    max_coded_bits = 0;
    auto length = TRY(payload_length(max_user_bytes));
    for (int32_t mode = 0; mode < N_MODES; mode++) {
        auto layout = TRY(payload_layout(length, mode));
        max_data_symbols = std::max(max_data_symbols, layout.n_data);
        max_coded_bits = std::max(max_coded_bits, layout.n_coded_bits);
    }
    return {};
}

}  // namespace

ErrorOr<BurstBuilder> BurstBuilder::create(int32_t max_user_bytes, double kaiser_beta) {
    static_assert(PAYLOAD_SPS_COUNT == N_RATES && PAYLOAD_SPS[N_RATES - 1] == BASE_SPS, "the taps of the base segment are those of the last rate");
    if (max_user_bytes < 1 || max_user_bytes > MAX_USER_BYTES)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("max_user_bytes %d outside 1..%d", max_user_bytes, MAX_USER_BYTES)};
    int32_t max_data_symbols = 0;
    int32_t max_coded_bits = 0;
    auto largest = largest_payload(max_user_bytes, max_data_symbols, max_coded_bits);
    if (largest.is_error())
        return largest.error().reword(String::from_literal("BurstBuilder: largest payload"));
    auto frame = TxFrameEncoder::create();
    if (frame.is_error())
        return frame.error().reword(String::from_literal("BurstBuilder: frame encoder"));
    auto header_bits = TRY(Buffer<uint8_t>::create(HEADER_CODED_BITS));
    auto payload_bits = TRY(Buffer<uint8_t>::create(max_coded_bits));
    auto data = TRY(Buffer<std::complex<float>>::create(std::max(max_data_symbols, HEADER_SYMBOLS)));
    auto base = TRY(Buffer<std::complex<float>>::create(BURST_BASE_SYMBOLS));
    auto payload = TRY(Buffer<std::complex<float>>::create(TRAIN_LEN + pilot_block_length(max_data_symbols, PILOT_SPACING)));
    Buffer<float> tap_table = TRY(Buffer<float>::create(taps_offset(N_RATES)));
    for (int32_t r = 0; r < N_RATES; r++) {
        auto made = rrc_taps(RRC_ALPHA, PAYLOAD_SPS[r], RRC_SPAN, kaiser_beta, tap_table.slice(taps_offset(r), rrc_tap_count(PAYLOAD_SPS[r], RRC_SPAN)));
        if (made.is_error())
            return made.error().reword(String::format("BurstBuilder: RRC taps of rate index %d", r));
    }
    auto ramp = TRY(Buffer<float>::create(RRC_SPAN / 2 * BASE_SPS));
    return BurstBuilder(max_user_bytes, frame.release_value(), std::move(header_bits), std::move(payload_bits), std::move(data),
                        std::move(base), std::move(payload), std::move(tap_table), std::move(ramp));
}

BurstBuilder::BurstBuilder(int32_t max_user_bytes, TxFrameEncoder&& frame, Buffer<uint8_t>&& header_bits, Buffer<uint8_t>&& payload_bits,
                           Buffer<std::complex<float>>&& data, Buffer<std::complex<float>>&& base, Buffer<std::complex<float>>&& payload,
                           Buffer<float>&& taps, Buffer<float>&& ramp)
    : m_max_user_bytes(max_user_bytes), m_frame(std::move(frame)), m_render(), m_burst_started(false), m_header_bits(std::move(header_bits)), m_payload_bits(std::move(payload_bits)),
      m_data(std::move(data)), m_base(std::move(base)), m_payload(std::move(payload)), m_taps(std::move(taps)), m_ramp(std::move(ramp)) {}

BurstBuilder::BurstBuilder(BurstBuilder&& other)
    : m_max_user_bytes(other.m_max_user_bytes), m_frame(std::move(other.m_frame)), m_render(other.m_render), m_burst_started(other.m_burst_started), m_header_bits(std::move(other.m_header_bits)),
      m_payload_bits(std::move(other.m_payload_bits)), m_data(std::move(other.m_data)), m_base(std::move(other.m_base)),
      m_payload(std::move(other.m_payload)), m_taps(std::move(other.m_taps)), m_ramp(std::move(other.m_ramp)) {}

Span<const float> BurstBuilder::taps_of_rate(int32_t rate) const {
    return m_taps.const_span().slice(taps_offset(rate), rrc_tap_count(PAYLOAD_SPS[rate], RRC_SPAN));
}

ErrorOr<int32_t> BurstBuilder::burst_length(bool has_payload, int32_t mode, int32_t rate, int32_t n_user) const {
    if (!has_payload)
        return burst_sample_count(0, BASE_SPS, RRC_SPAN);
    if (rate < 0 || rate >= N_RATES)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("payload rate index %d outside 0..%d", rate, N_RATES - 1)};
    if (n_user < 1)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("payload of %d user bytes (at least 1)", n_user)};
    auto length = TRY(payload_length(n_user));
    auto data_symbols = TRY(payload_data_symbols(length, mode));
    return burst_sample_count(TRAIN_LEN + pilot_block_length(data_symbols, PILOT_SPACING), PAYLOAD_SPS[rate], RRC_SPAN);
}

ErrorOr<int32_t> BurstBuilder::max_burst_length() const {
    int32_t longest = 0;
    for (int32_t mode = 0; mode < N_MODES; mode++) {
        auto length = TRY(burst_length(true, mode, N_RATES - 1, m_max_user_bytes));
        longest = std::max(longest, length);
    }
    return longest;
}

ErrorOr<BurstInfo> BurstBuilder::build_burst(const Header& header, bool has_payload, int32_t mode, int32_t rate, Span<const uint8_t> user,
                                             const BurstRender& render, Span<std::complex<float>> out) {
    if (has_payload && user.size() > m_max_user_bytes)
        return Error{ErrorCode::ABOVE_CAPACITY, String::format("%td user bytes, this builder was created for at most %d", user.size(), m_max_user_bytes)};
    auto length = TRY(burst_length(has_payload, mode, rate, static_cast<int32_t>(user.size())));
    // impossible by construction (requirement on the BurstTransceiver and the binding): the caller allocates out from burst_length() of the same arguments; the
    // TX path has no received data
    if (out.size() != length)
        fatal("BurstBuilder::build_burst: output size differs from burst_length()");
    BurstRender natural = render;
    natural.rms_dbfs = std::nan("");          // applied after the last block: it needs the energy of the whole burst
    const BurstInfo info = TRY(start_burst(header, has_payload, mode, rate, user, natural));
    ptrdiff_t done = 0;
    while (render_remaining() > 0) {          // the batch call is a loop over blocks (here one block: all that is left)
        auto block = TRY(render_block(out.slice(done, render_remaining())));
        done += block;
    }
    apply_rms_scaling(out, render.rms_dbfs);
    return info;
}

ErrorOr<int32_t> BurstBuilder::render_block(Span<std::complex<float>> out) {
    MODULE_ASSERT(m_burst_started, "BurstBuilder::render_block with no burst in flight (start_burst first)");
    return modem::render_block(m_render, out);
}

int32_t BurstBuilder::render_remaining() const { return modem::render_remaining(m_render); }

ErrorOr<BurstInfo> BurstBuilder::start_burst(const Header& header, bool has_payload, int32_t mode, int32_t rate, Span<const uint8_t> user,
                                             const BurstRender& render) {
    m_burst_started = false;                  // a new start ends the burst before it, also when this one fails
    m_render = BurstRenderState();
    if (has_payload && user.size() > m_max_user_bytes)
        return Error{ErrorCode::ABOVE_CAPACITY, String::format("%td user bytes, this builder was created for at most %d", user.size(), m_max_user_bytes)};
    const int32_t n_samples = TRY(burst_length(has_payload, mode, rate, static_cast<int32_t>(user.size())));
    // stage 0, the integer chain: header fields -> the header as sent, the coded header bits and the coded payload bits
    int32_t payload_bits_size = 0;
    if (has_payload) {
        payload_bits_size = TRY(payload_coded_bits(static_cast<int32_t>(user.size()), mode));
    }
    const BurstBits bits = TRY(m_frame.encode_burst(header, has_payload, mode, rate, user, m_header_bits.span(), m_payload_bits.slice(0, payload_bits_size)));
    // stage 1, bits -> symbols
    auto base = header_segment_symbols(m_header_bits.const_span(), m_data.slice(0, HEADER_SYMBOLS), m_base.span());
    if (base.is_error())
        return base.error().reword(String::from_literal("start_burst: header segment"));
    BurstInfo info;
    info.header = bits.header;
    info.preamble_peak = burst_preamble_peak(RRC_SPAN);
    info.header_peak = burst_header_peak(RRC_SPAN);
    info.training_peak = -1;
    info.payload_peak = -1;
    info.n_header = HEADER_SYMBOLS_WITH_PILOTS;
    info.n_training = 0;
    info.n_payload = 0;
    info.n_payload_data = 0;
    info.n_codewords = bits.n_codewords;
    info.sps_payload = BASE_SPS;
    info.length = n_samples;
    int32_t n_payload_segment = 0;
    int32_t rate_of_payload = N_RATES - 1;
    if (has_payload) {
        const int32_t length = bits.header.length;
        auto data_symbols = TRY(payload_data_symbols(length, mode));
        const int32_t block = pilot_block_length(data_symbols, PILOT_SPACING);
        n_payload_segment = TRAIN_LEN + block;
        rate_of_payload = rate;
        info.sps_payload = PAYLOAD_SPS[rate];
        auto segment = payload_segment_symbols(m_payload_bits.const_span().slice(0, payload_bits_size), length, mode, info.sps_payload, m_data.span(),
                                               m_payload.slice(0, n_payload_segment));
        if (segment.is_error())
            return segment.error().reword(String::from_literal("start_burst: payload segment"));
        info.training_peak = burst_training_peak(RRC_SPAN);
        info.payload_peak = info.training_peak + TRAIN_LEN * info.sps_payload;
        info.n_training = TRAIN_LEN;
        info.n_payload = block;
        info.n_payload_data = data_symbols;
    }
    // stage 2, symbols -> samples: the state only; render_block shapes
    auto state = render_start(m_base.const_span(), m_payload.const_span().slice(0, n_payload_segment), info.sps_payload, taps_of_rate(N_RATES - 1),
                              taps_of_rate(rate_of_payload), RRC_SPAN, render, m_ramp.span());
    if (state.is_error())
        return state.error().reword(String::from_literal("start_burst: render start"));
    m_render = state.release_value();
    m_burst_started = true;
    return info;
}

}  // namespace modem

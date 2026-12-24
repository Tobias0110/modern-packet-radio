// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "tx/burst_stages.h"

#include <algorithm>
#include <cmath>

#include "base/check.h"
#include "frame/payload.h"
#include "frame/scrambler.h"
#include "tx/mapper.h"
#include "tx/pilots.h"
#include "tx/sequences.h"

namespace modem {

namespace {

void scale_in_place(Span<std::complex<float>> symbols, double amplitude) {
    const float a = static_cast<float>(amplitude);
    for (ptrdiff_t i = 0; i < symbols.size(); i++)
        symbols[i] = std::complex<float>(symbols[i].real() * a, symbols[i].imag() * a);
}

int32_t filter_delay(int32_t span) { return span * BASE_SPS / 2; }   // d of build_burst: the RRC delay at the base rate

}  // namespace

BurstRender burst_render_defaults() {
    BurstRender render;
    render.ramp_symbols = SHAPING_RAMP_SYMBOLS;
    render.ramp_shape = RampShape::RAISED_COSINE;
    render.rms_dbfs = std::nan("");
    return render;
}

ErrorOr<void> header_segment_symbols(Span<const uint8_t> header_bits, Span<std::complex<float>> data_scratch, Span<std::complex<float>> out) {
    // impossible by construction: BurstBuilder::create carves the three spans from the constants HEADER_CODED_BITS, HEADER_SYMBOLS and
    // BURST_BASE_SYMBOLS
    if (header_bits.size() != 2 * HEADER_SYMBOLS || data_scratch.size() != HEADER_SYMBOLS || out.size() != BURST_BASE_SYMBOLS)
        fatal("header_segment_symbols: span sizes differ from the header constants");
    TRY(qam_map(header_bits, 2, data_scratch));
    TRY(frank(FRANK_M, out.slice(0, PREAMBLE_LEN)));
    TRY(insert_pilots(data_scratch, 2, PILOT_SPACING, out.slice(PREAMBLE_LEN, HEADER_SYMBOLS_WITH_PILOTS)));
    scale_in_place(out, segment_amplitude(BASE_SPS));
    return {};
}

ErrorOr<int32_t> payload_data_symbols(int32_t length, int32_t mode) {
    auto layout = TRY(payload_layout(length, mode));
    return layout.n_data;
}

ErrorOr<void> payload_segment_symbols(Span<const uint8_t> payload_bits, int32_t length, int32_t mode, int32_t sps,
                                      Span<std::complex<float>> data_scratch, Span<std::complex<float>> out) {
    const PayloadLayout layout = TRY(payload_layout(length, mode));
    const int32_t bits_per_symbol = MODE_BITS_PER_SYMBOL[mode];
    // impossible by construction: start_burst slices payload_bits with payload_coded_bits(n_user, mode), which is
    // payload_layout(payload_length(n_user), mode).n_coded_bits, the value compared here
    if (payload_bits.size() != layout.n_coded_bits)
        fatal("payload_segment_symbols: payload bit count differs from the layout");
    if (sps < 1)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("payload segment: sps %d below 1", sps)};
    // impossible by construction: BurstBuilder::create sizes m_data for the largest payload of max_user_bytes (at least max(max_data_symbols,
    // HEADER_SYMBOLS)), and build_burst refuses a longer user length with ABOVE_CAPACITY before the segment is built
    if (data_scratch.size() < layout.n_data)
        fatal("payload_segment_symbols: data scratch smaller than the data symbols");
    const int32_t block_length = pilot_block_length(layout.n_data, PILOT_SPACING);
    // impossible by construction: start_burst slices out with TRAIN_LEN + pilot_block_length(payload_data_symbols(length, mode)), the formula checked
    // here, from the same layout
    if (out.size() != TRAIN_LEN + block_length)
        fatal("payload_segment_symbols: output size is not TRAIN_LEN + the pilot block length");
    // every codeword is its own qam_map call (the zero padding of the last symbol is per codeword), as fec.encode_block per codeword
    ptrdiff_t bit_offset = 0;
    ptrdiff_t symbol_offset = 0;
    for (int32_t i = 0; i < layout.n_codewords; i++) {
        TRY(qam_map(payload_bits.slice(bit_offset, layout.coded[i]), bits_per_symbol, data_scratch.slice(symbol_offset, layout.symbols[i])));
        bit_offset += layout.coded[i];
        symbol_offset += layout.symbols[i];
    }
    TRY(frank(TRAINING_FRANK_M, out.slice(0, TRAIN_LEN)));
    TRY(insert_pilots(data_scratch.slice(0, layout.n_data), bits_per_symbol, PILOT_SPACING, out.slice(TRAIN_LEN, block_length)));
    scale_in_place(out, segment_amplitude(sps));
    return {};
}

int32_t burst_preamble_peak(int32_t span) { return filter_delay(span); }
int32_t burst_header_peak(int32_t span) { return filter_delay(span) + PREAMBLE_LEN * BASE_SPS; }
int32_t burst_training_peak(int32_t span) { return burst_header_peak(span) + HEADER_SYMBOLS_WITH_PILOTS * BASE_SPS; }

int32_t burst_sample_count(int32_t n_payload_symbols, int32_t sps_payload, int32_t span) {
    const int32_t base_end = BURST_BASE_SYMBOLS * BASE_SPS + span * BASE_SPS;
    if (n_payload_symbols <= 0)
        return base_end;
    const int32_t start = burst_training_peak(span) - span * sps_payload / 2;
    return std::max(base_end, start + n_payload_symbols * sps_payload + span * sps_payload);
}

ErrorOr<BurstRenderState> render_start(Span<const std::complex<float>> base, Span<const std::complex<float>> payload, int32_t sps_payload,
                                       Span<const float> taps_base, Span<const float> taps_payload, int32_t span, const BurstRender& render,
                                       Span<float> ramp_scratch) {
    const bool has_payload = payload.size() > 0;
    // impossible by construction: the base buffer of BurstBuilder is created with BURST_BASE_SYMBOLS and filled by header_segment_symbols
    if (base.size() != BURST_BASE_SYMBOLS)
        fatal("render_start: base is not BURST_BASE_SYMBOLS symbols");
    if (span < 2 || span % 2 != 0)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("render_burst: RRC span %d", span)};
    if (has_payload && sps_payload < 1)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("render_burst: payload sps %d below 1", sps_payload)};
    // impossible by construction: BurstBuilder takes taps_base and taps_payload from the taps built with rrc_tap_count(sps, RRC_SPAN) = span * sps + 1
    // for the same RRC_SPAN it passes as span
    if (taps_base.size() != span * BASE_SPS + 1 || (has_payload && taps_payload.size() != span * sps_payload + 1))
        fatal("render_start: tap counts differ from span * sps + 1");
    if (render.ramp_symbols < 1 || render.ramp_symbols > span / 2)
        return Error{ErrorCode::NOT_SUPPORTED, String::format("render_burst: ramp over %d symbols outside 1 .. %d (longer ramps need the extend mode, not ported)", render.ramp_symbols, span / 2)};
    if (std::isfinite(render.rms_dbfs))
        return Error{ErrorCode::NOT_SUPPORTED, String::format("render_start: RMS scaling needs the energy of the whole burst, it cannot be applied block by block (render_burst applies it after the last block)")};
    const int32_t sps_last = has_payload ? sps_payload : BASE_SPS;
    BurstRenderState state;
    state.base = base;
    state.payload = payload;
    state.taps_base = taps_base;
    state.taps_payload = taps_payload;
    state.sps_payload = has_payload ? sps_payload : BASE_SPS;
    state.n_samples = burst_sample_count(static_cast<int32_t>(payload.size()), sps_payload, span);
    state.next = 0;
    state.base_end = BURST_BASE_SYMBOLS * BASE_SPS + span * BASE_SPS;
    state.payload_start = has_payload ? burst_training_peak(span) - span * sps_payload / 2 : 0;
    state.ramp_head = render.ramp_symbols * BASE_SPS;
    state.ramp_tail = render.ramp_symbols * sps_last;
    state.ramp_shape = render.ramp_shape;
    state.ramp_scratch = ramp_scratch;
    state.ramp_loaded = BurstRenderState::RAMP_NONE;
    // impossible by construction: ramp_symbols is in 1..span/2 (NOT_SUPPORTED above) and every sps <= BASE_SPS, so max(ramp_head, ramp_tail) <=
    // RRC_SPAN / 2 * BASE_SPS, the size of BurstBuilder's ramp buffer
    if (ramp_scratch.size() < std::max(state.ramp_head, state.ramp_tail))
        fatal("render_start: ramp scratch smaller than the ramp");
    return state;
}

int32_t render_remaining(const BurstRenderState& state) { return state.n_samples - state.next; }

ErrorOr<int32_t> render_block(BurstRenderState& state, Span<std::complex<float>> out) {
    const int32_t first = state.next;
    const int32_t count = static_cast<int32_t>(std::min<ptrdiff_t>(out.size(), state.n_samples - first));
    if (count <= 0)
        return 0;
    const int32_t last = first + count;                      // one past the last sample of this block
    for (int32_t i = 0; i < count; i++)
        out[i] = std::complex<float>(0.0f, 0.0f);
    // the segments (the base first, then the payload added on top: the order of render_burst's whole-burst shape_add calls)
    if (first < state.base_end) {
        const int32_t hi = std::min(last, state.base_end);
        auto shaped = shape_add_range(state.base, BASE_SPS, state.taps_base, first, out.slice(0, hi - first));
        if (shaped.is_error())
            return shaped.error().reword(String::from_literal("render_block: base segment"));
    }
    if (state.payload.size() > 0) {
        const int32_t payload_end = state.payload_start + static_cast<int32_t>(state.payload.size()) * state.sps_payload + static_cast<int32_t>(state.taps_payload.size()) - 1;
        const int32_t lo = std::max(first, state.payload_start);
        const int32_t hi = std::min(last, payload_end);
        if (lo < hi) {
            auto shaped = shape_add_range(state.payload, state.sps_payload, state.taps_payload, lo - state.payload_start, out.slice(lo - first, hi - lo));
            if (shaped.is_error())
                return shaped.error().reword(String::from_literal("render_block: payload segment"));
        }
    }
    // x[:nr0] *= ramp(nr0); x[-nr1:] *= ramp(nr1)[::-1]
    if (first < state.ramp_head) {
        const Span<float> head = state.ramp_scratch.slice(0, state.ramp_head);
        if (state.ramp_loaded != BurstRenderState::RAMP_HEAD) {
            ramp_window(state.ramp_shape, head);
            state.ramp_loaded = BurstRenderState::RAMP_HEAD;
        }
        for (int32_t n = first; n < std::min(last, state.ramp_head); n++)
            out[n - first] = std::complex<float>(out[n - first].real() * head[n], out[n - first].imag() * head[n]);
    }
    if (last > state.n_samples - state.ramp_tail) {
        const Span<float> tail = state.ramp_scratch.slice(0, state.ramp_tail);
        if (state.ramp_loaded != BurstRenderState::RAMP_TAIL) {
            ramp_window(state.ramp_shape, tail);
            state.ramp_loaded = BurstRenderState::RAMP_TAIL;
        }
        for (int32_t n = std::max(first, state.n_samples - state.ramp_tail); n < last; n++) {
            const int32_t i = state.n_samples - 1 - n;
            out[n - first] = std::complex<float>(out[n - first].real() * tail[i], out[n - first].imag() * tail[i]);
        }
    }
    state.next = last;
    return count;
}

void apply_rms_scaling(Span<std::complex<float>> samples, double rms_dbfs) {
    if (!std::isfinite(rms_dbfs))
        return;
    double energy = 0.0;
    for (ptrdiff_t i = 0; i < samples.size(); i++)
        energy += static_cast<double>(samples[i].real()) * samples[i].real() + static_cast<double>(samples[i].imag()) * samples[i].imag();
    const float gain = static_cast<float>(std::pow(10.0, rms_dbfs / 20.0) / std::sqrt(energy / static_cast<double>(samples.size())));
    for (ptrdiff_t i = 0; i < samples.size(); i++)
        samples[i] = std::complex<float>(samples[i].real() * gain, samples[i].imag() * gain);
}

ErrorOr<void> render_burst(Span<const std::complex<float>> base, Span<const std::complex<float>> payload, int32_t sps_payload,
                           Span<const float> taps_base, Span<const float> taps_payload, int32_t span, const BurstRender& render,
                           Span<float> ramp_scratch, Span<std::complex<float>> out) {
    BurstRender natural = render;
    natural.rms_dbfs = std::nan("");          // the RMS scaling needs the whole burst: applied below, after the last block
    BurstRenderState state = TRY(render_start(base, payload, sps_payload, taps_base, taps_payload, span, natural, ramp_scratch));
    // impossible by construction (caller duty): out is carved from burst_sample_count of the same symbol counts; BurstBuilder::build_burst has its
    // own check
    if (out.size() != state.n_samples)
        fatal("render_burst: output size differs from the burst sample count");
    while (render_remaining(state) > 0) {         // the batch call is a loop over blocks (here one block: all that is left)
        TRY(render_block(state, out.slice(state.next, render_remaining(state))));
    }
    apply_rms_scaling(out, render.rms_dbfs);
    return {};
}

}  // namespace modem

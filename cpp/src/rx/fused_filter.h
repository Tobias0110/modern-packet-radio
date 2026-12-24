// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Fused decimating channel filter of the idle stage (stage 1'; analysis/idle_load_0054.py FRONT_ENDS["fused"] = dec_poly(y, CF.taps()); handoff
// section 12): the 125-tap channel filter of ADR 0023 ("same" alignment, y[n] = sum_k h[k] x[n + 62 - k], zeros outside the stream) evaluated
// only at every 4th sample, z[m] = y[4 m], sample m at input index 4 m, m < ceil(n / 4). It replaces channel filter + 81-tap decimator while
// no burst is being decoded (not bit-equal to them: -61 dB rms, the decimator's own slope is missing). float32 samples and taps; the taps are
// the stored sim/vectors/channel_filter/taps.f64 (CHANNEL_FILTER_TAPS_F64 of the generated constants), rounded once to float32.
//
// State + advance (rule 2 of the streaming-ready design): advance() consumes blocks of any size <= max_block and writes the outputs that
// became complete (output m needs the input 4 m + 62); finish() ends the stream (zeros after the last sample) and writes the rest. Any split of
// the input into blocks gives bit-identical output (every output is the same ordered sum over the same 125 values). State: the last 124
// input samples and the counters n_in, m_out. filter() is the whole-array form (reset, blocks, finish); after finish() call reset().
#ifndef MODEM_RX_FUSED_FILTER_H
#define MODEM_RX_FUSED_FILTER_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/span.h"
#include "forward.h"

namespace modem {

static constexpr int32_t FUSED_TAPS = 125;
static constexpr int32_t FUSED_FACTOR = 4;
static constexpr int32_t FUSED_DELAY = 62;      // taps centre: input 4 m + 62 is the newest input of output m
static constexpr int32_t FUSED_HISTORY = 124;   // input samples kept between blocks

// Number of outputs of a whole-stream filtering of n_in samples: ceil(n_in / 4).
int32_t fused_length(int32_t n_in);
// Output capacity that advance() needs for a block of n samples (n + 3) / 4 + 1; finish() needs at most 17 more (62 / 4 + 2).
int32_t fused_block_capacity(int32_t n);

class FusedFilter {
public:
    // max_block: the largest block advance() accepts. Errors: max_block < 1.
    static ErrorOr<FusedFilter> create(int32_t max_block);
    FusedFilter(FusedFilter&& other);
    FusedFilter(const FusedFilter&) = delete;
    FusedFilter& operator=(const FusedFilter&) = delete;
    FusedFilter& operator=(FusedFilter&&) = delete;

    // Consumes the next block (x.size() <= max_block, else an error) and writes the outputs that became complete; returns their number
    // (out.size() >= the number of outputs that become complete, at most fused_block_capacity(x.size()); a smaller span aborts, a programming error).
    ErrorOr<int32_t> advance(Span<const std::complex<float>> x, Span<std::complex<float>> out);

    // Ends the stream: writes the outputs m_out .. ceil(n_in / 4) - 1 (zeros beyond the last sample); returns their number (at most 17).
    int32_t finish(Span<std::complex<float>> out);

    // The whole array: reset(), advance() in blocks of max_block, finish(); out.size() == fused_length(y.size()) (otherwise the call aborts).
    ErrorOr<void> filter(Span<const std::complex<float>> y, Span<std::complex<float>> out);

    int64_t input_count() const { return m_n_in; }     // input samples consumed
    int64_t output_count() const { return m_m_out; }   // next output index

    // 124 zeros of history, counters 0 (a stream start).
    void reset();

    // The taps in data order (tap u multiplies input 4 m - 62 + u): the channel filter reversed (it is symmetric; the reversal keeps the
    // definition y[n] = sum_k h[k] x[n + 62 - k] without relying on the symmetry), float32.
    Span<const float> taps() const { return m_taps.const_span(); }

private:
    FusedFilter(Buffer<float>&& taps, Buffer<std::complex<float>>&& work, int32_t max_block);
    int32_t run(int64_t last_output, int64_t work_start, Span<std::complex<float>> out);   // outputs m_out .. last_output; m_work[0] is the input work_start

    Buffer<float> m_taps;
    Buffer<std::complex<float>> m_work;   // [0, 124): history; [124, ...): the block (or zeros for finish())
    int32_t m_max_block;
    int64_t m_n_in;
    int64_t m_m_out;
};

}  // namespace modem

#endif

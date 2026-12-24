// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/fused_filter.h"

#include <cstring>
#include <utility>

#include "base/check.h"
#include "base/string.h"
#include "modem_constants.h"
#include "rx/idle_kernel.h"

namespace modem {

typedef std::complex<float> Cf;

static_assert(CHANNEL_FILTER_TAPS_F64_COUNT == FUSED_TAPS, "the stored channel filter has 125 taps");
static_assert(FUSED_HISTORY == FUSED_TAPS - 1 && FUSED_DELAY == FUSED_TAPS / 2, "centred 125-tap filter");

int32_t fused_length(int32_t n_in) { return (n_in + FUSED_FACTOR - 1) / FUSED_FACTOR; }

int32_t fused_block_capacity(int32_t n) { return (n + FUSED_FACTOR - 1) / FUSED_FACTOR + 1; }

FusedFilter::FusedFilter(Buffer<float>&& taps, Buffer<Cf>&& work, int32_t max_block)
    : m_taps(std::move(taps)), m_work(std::move(work)), m_max_block(max_block), m_n_in(0), m_m_out(0) {}

FusedFilter::FusedFilter(FusedFilter&& other)
    : m_taps(std::move(other.m_taps)), m_work(std::move(other.m_work)), m_max_block(other.m_max_block), m_n_in(other.m_n_in), m_m_out(other.m_m_out) {}

ErrorOr<FusedFilter> FusedFilter::create(int32_t max_block) {
    if (max_block < 1)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("FusedFilter: max_block must be positive")};
    Buffer<float> t = TRY(Buffer<float>::create(FUSED_TAPS));
    // finish() puts up to 62 zeros behind the history
    auto work = TRY(Buffer<Cf>::create(FUSED_HISTORY + (max_block > FUSED_DELAY ? max_block : FUSED_DELAY)));
    for (int32_t u = 0; u < FUSED_TAPS; u++)   // tap u of data order = h[124 - u]
        t[u] = static_cast<float>(CHANNEL_FILTER_TAPS_F64[FUSED_TAPS - 1 - u]);
    return FusedFilter(std::move(t), std::move(work), max_block);
}

void FusedFilter::reset() {
    m_work.fill_zero();
    m_n_in = 0;
    m_m_out = 0;
}

// Outputs m_out .. last_output; m_work[0] holds the input index work_start (zeros before the stream).
int32_t FusedFilter::run(int64_t last_output, int64_t work_start, Span<Cf> out) {
    if (last_output < m_m_out)
        return 0;
    const int32_t count = static_cast<int32_t>(last_output - m_m_out + 1);
    // output m reads the inputs 4 m - 62 .. 4 m + 62
    const int64_t first = FUSED_FACTOR * m_m_out - FUSED_DELAY - work_start;
    idle_fir(m_taps.const_span().slice(0, FUSED_TAPS), m_work.const_span().slice(first, FUSED_FACTOR * (count - 1) + FUSED_TAPS), FUSED_FACTOR, out.slice(0, count));
    m_m_out = last_output + 1;
    return count;
}

ErrorOr<int32_t> FusedFilter::advance(Span<const Cf> x, Span<Cf> out) {
    const int64_t n = x.size();
    if (n > m_max_block)
        return Error{ErrorCode::ABOVE_CAPACITY, String::format("FusedFilter::advance: block of %d samples above max_block %d", static_cast<int>(n), m_max_block)};
    const int64_t n_after = m_n_in + n;
    // last output m with 4 m + 62 <= n_after - 1
    const int64_t last = n_after - 1 - FUSED_DELAY >= 0 ? (n_after - 1 - FUSED_DELAY) / FUSED_FACTOR : -1;
    // impossible by construction (requirement on the BurstTransceiver): the caller carves out from fused_block_capacity(max_block); the block size is a device
    // constant, no received content
    if (last >= m_m_out && out.size() < last - m_m_out + 1)
        fatal("FusedFilter::advance: output span too small (carve it with fused_block_capacity)");
    if (n > 0)
        memcpy(static_cast<void*>(m_work.data() + FUSED_HISTORY), static_cast<const void*>(x.data()), static_cast<size_t>(n) * sizeof(Cf));
    const int32_t produced = run(last, m_n_in - FUSED_HISTORY, out);
    // history := the last 124 inputs of (old history + x)
    memmove(static_cast<void*>(m_work.data()), static_cast<const void*>(m_work.data() + n), static_cast<size_t>(FUSED_HISTORY) * sizeof(Cf));
    m_n_in = n_after;
    return produced;
}

int32_t FusedFilter::finish(Span<Cf> out) {
    const int64_t last = (m_n_in + FUSED_FACTOR - 1) / FUSED_FACTOR - 1;   // ceil(n_in / 4) - 1
    // impossible by construction: callers carve out from fused_block_capacity plus the 17 trailing outputs; FusedFilter::filter passes the rest of
    // its own fused_length output
    if (last >= m_m_out && out.size() < last - m_m_out + 1)
        fatal("FusedFilter::finish: output span too small");
    // zeros behind the history: the inputs n_in .. n_in + 61
    memset(static_cast<void*>(m_work.data() + FUSED_HISTORY), 0, static_cast<size_t>(FUSED_DELAY) * sizeof(Cf));
    return run(last, m_n_in - FUSED_HISTORY, out);
}

ErrorOr<void> FusedFilter::filter(Span<const Cf> y, Span<Cf> out) {
    // impossible by construction (caller duty): out is carved with fused_length(y.size())
    if (out.size() != fused_length(static_cast<int32_t>(y.size())))
        fatal("FusedFilter::filter: output size is not ceil(n / 4)");
    reset();
    ptrdiff_t done = 0;
    for (ptrdiff_t pos = 0; pos < y.size(); pos += m_max_block) {
        const ptrdiff_t len = y.size() - pos < m_max_block ? y.size() - pos : m_max_block;
        auto got = TRY(advance(Span<const Cf>(y.data() + pos, len), Span<Cf>(out.data() + done, out.size() - done)));
        done += got;
    }
    finish(Span<Cf>(out.data() + done, out.size() - done));
    return {};
}

}  // namespace modem

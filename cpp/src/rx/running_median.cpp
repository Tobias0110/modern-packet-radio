// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/running_median.h"

#include <cstring>
#include <utility>

#include "base/check.h"
#include "base/string.h"

namespace modem {

RunningMedian::RunningMedian(int32_t half_width, Buffer<float>&& ring, Buffer<float>&& sorted)
    : m_half(half_width), m_ring_mask(static_cast<int32_t>(ring.size()) - 1), m_pushed(0), m_produced(0), m_ring(std::move(ring)),
      m_sorted(std::move(sorted)) {}

RunningMedian::RunningMedian(RunningMedian&& other)
    : m_half(other.m_half), m_ring_mask(other.m_ring_mask), m_pushed(other.m_pushed), m_produced(other.m_produced),
      m_ring(std::move(other.m_ring)), m_sorted(std::move(other.m_sorted)) {}

ErrorOr<RunningMedian> RunningMedian::create(int32_t half_width) {
    if (half_width < 1 || half_width > 4096)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("RunningMedian: half width %d outside 1 .. 4096", static_cast<int>(half_width))};
    int32_t ring_size = 1;
    while (ring_size < 2 * half_width + 2)
        ring_size *= 2;
    auto ring = TRY(Buffer<float>::create(ring_size));
    auto sorted = TRY(Buffer<float>::create(2 * half_width + 1));
    return RunningMedian(half_width, std::move(ring), std::move(sorted));
}

void RunningMedian::reset() {
    m_pushed = 0;
    m_produced = 0;
    m_ring.fill_zero();
    m_sorted.fill_zero();
}

float RunningMedian::value_at(int64_t i) const {
    if (i < 0)
        i = 0;
    if (i > m_pushed - 1)
        i = m_pushed - 1;
    return m_ring[static_cast<ptrdiff_t>(i & m_ring_mask)];
}

// first index with m_sorted[i] >= value among the first n entries
static int32_t lower_bound_index(Span<const float> sorted, int32_t n, float value) {
    int32_t lo = 0, hi = n;
    while (lo < hi) {
        const int32_t mid = (lo + hi) / 2;
        if (sorted[mid] < value)
            lo = mid + 1;
        else
            hi = mid;
    }
    return lo;
}

// Removes one occurrence of `value` from the sorted window of 2 h + 1 entries (it is one of them).
void RunningMedian::erase_sorted(float value) {
    const int32_t n = 2 * m_half + 1;
    const Span<float> s = m_sorted.span();
    const int32_t at = lower_bound_index(s, n, value);
    MODULE_ASSERT(at < n && s[at] == value, "RunningMedian: erased value not in the window");
    memmove(s.data() + at, s.data() + at + 1, static_cast<size_t>(n - 1 - at) * sizeof(float));
}

// Insert into the window of n - 1 entries (after erase_sorted).
void RunningMedian::insert_sorted(float value) {
    const int32_t n = 2 * m_half;
    const Span<float> s = m_sorted.span();
    const int32_t at = lower_bound_index(s, n, value);
    memmove(s.data() + at + 1, s.data() + at, static_cast<size_t>(n - at) * sizeof(float));
    s[at] = value;
}

float RunningMedian::produce_next() {
    const int64_t k = m_produced;
    const Span<float> s = m_sorted.span();
    if (k == 0) {
        // window of out[0]: v[-h .. h] with the edge rule; insertion sort (once per stream)
        int32_t n = 0;
        for (int64_t i = -m_half; i <= m_half; i++) {
            const float v = value_at(i);
            int32_t j = n++;
            while (j > 0 && s[j - 1] > v) {
                s[j] = s[j - 1];
                j--;
            }
            s[j] = v;
        }
    } else {
        erase_sorted(value_at(k - 1 - m_half));
        insert_sorted(value_at(k + m_half));
    }
    m_produced++;
    return s[m_half];
}

bool RunningMedian::push(float value, float& median) {
    m_ring[static_cast<ptrdiff_t>(m_pushed & m_ring_mask)] = value;
    m_pushed++;
    if (m_pushed < m_half + 1)
        return false;
    median = produce_next();
    return true;
}

float RunningMedian::finish_one() {
    MODULE_ASSERT(m_produced < m_pushed, "RunningMedian::finish_one without a pending output");
    return produce_next();
}

}  // namespace modem

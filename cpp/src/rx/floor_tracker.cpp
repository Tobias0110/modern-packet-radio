// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/floor_tracker.h"

#include <cmath>
#include <cstring>
#include <utility>

namespace modem {

float power_to_db(float power) {
    const float p = power > 1e-30f ? power : 1e-30f;
    return 10.0f * log10f(p);
}

FloorTracker::FloorTracker(Buffer<uint16_t>&& sub, Buffer<uint32_t>&& total)
    : m_sub(std::move(sub)), m_total(std::move(total)), m_current(0), m_fill(0), m_used(1), m_count(0), m_in_window(0), m_floor_db(0.0f) {}

FloorTracker::FloorTracker(FloorTracker&& other)
    : m_sub(std::move(other.m_sub)), m_total(std::move(other.m_total)), m_current(other.m_current), m_fill(other.m_fill),
      m_used(other.m_used), m_count(other.m_count), m_in_window(other.m_in_window), m_floor_db(other.m_floor_db) {}

ErrorOr<FloorTracker> FloorTracker::create() {
    auto sub = TRY(Buffer<uint16_t>::create(static_cast<ptrdiff_t>(FLOOR_SUBWINDOWS) * FLOOR_BINS));
    auto total = TRY(Buffer<uint32_t>::create(FLOOR_BINS));
    return FloorTracker(std::move(sub), std::move(total));
}

void FloorTracker::reset() {
    m_sub.fill_zero();
    m_total.fill_zero();
    m_current = 0;
    m_fill = 0;
    m_used = 1;
    m_count = 0;
    m_in_window = 0;
    m_floor_db = 0.0f;
}

void FloorTracker::add(float median_power) {
    if (m_fill == FLOOR_SUBWINDOW_BLOCKS) {
        // roll: the next sub-window is the oldest one once all 100 are in use; its values leave the sum
        m_current = (m_current + 1) % FLOOR_SUBWINDOWS;
        const Span<uint16_t> sub = m_sub.slice(static_cast<ptrdiff_t>(m_current) * FLOOR_BINS, FLOOR_BINS);
        if (m_used == FLOOR_SUBWINDOWS) {
            for (int32_t b = 0; b < FLOOR_BINS; b++) {
                m_total[b] -= sub[b];
                m_in_window -= sub[b];
                sub[b] = 0;
            }
        } else {
            m_used++;
        }
        m_fill = 0;
    }
    int32_t bin = static_cast<int32_t>(floorf((power_to_db(median_power) - FLOOR_DB_MIN) / FLOOR_BIN_DB));
    if (bin < 0)
        bin = 0;
    if (bin > FLOOR_BINS - 1)
        bin = FLOOR_BINS - 1;
    m_sub[static_cast<ptrdiff_t>(m_current) * FLOOR_BINS + bin]++;
    m_total[bin]++;
    m_in_window++;
    m_fill++;
    m_count++;
    // update times: start-up (count a power of two while the first sub-window fills) and the end of every sub-window
    const bool power_of_two = (m_count & (m_count - 1)) == 0;
    if ((power_of_two && m_count < FLOOR_SUBWINDOW_BLOCKS) || m_fill == FLOOR_SUBWINDOW_BLOCKS)
        recompute();
}

void FloorTracker::recompute() {
    const int64_t rank = (m_in_window - 1) / 10;   // floor(0.1 (N - 1))
    int64_t acc = 0;
    int32_t bin = 0;
    for (; bin < FLOOR_BINS - 1; bin++) {
        acc += m_total[bin];
        if (acc > rank)
            break;
    }
    m_floor_db = FLOOR_DB_MIN + (static_cast<float>(bin) + 0.5f) * FLOOR_BIN_DB;
}

}  // namespace modem

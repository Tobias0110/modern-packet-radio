// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Streaming running median with "nearest" edges (scipy.ndimage.median_filter(v, size = 2 half_width + 1, mode="nearest")).
// out[k] = median of v[k - h .. k + h] where indices below 0 take v[0] and indices above the last value take the last value.
// Streaming form: push() gives out[k] as soon as v[k + h] has arrived (so out[0] after h + 1 values); finish_one() then gives the
// h outputs that wait for the end of the stream (the last value repeated). The result is the exact median (the middle element of
// the sorted window: the value, not an approximation), kept in a sorted array with binary-search insert and erase.
// State: a ring of the last 2 h + 2 values, the sorted window (2 h + 1 values) and two counters; nothing is allocated after create().
// Used by the impulse blanker (handoff section 4: h = 62 for the 125-block local median, h = 3 for the 7-block pre / post median).
// Inputs must not be NaN (the blanker clamps non-finite block powers before pushing).
#ifndef MODEM_RX_RUNNING_MEDIAN_H
#define MODEM_RX_RUNNING_MEDIAN_H

#include <cstdint>

#include "base/buffer.h"
#include "forward.h"

namespace modem {

class RunningMedian {
public:
    static ErrorOr<RunningMedian> create(int32_t half_width);
    RunningMedian(RunningMedian&& other);
    RunningMedian(const RunningMedian&) = delete;
    RunningMedian& operator=(const RunningMedian&) = delete;
    RunningMedian& operator=(RunningMedian&&) = delete;

    // Restores the state of a stream start.
    void reset();

    // Feeds the next value. Returns true and sets `median` to out[count() - 1 - h] when that output is complete.
    bool push(float value, float& median);

    // Outputs still owed at the end of the stream: min(count(), h) after the last push(); 0 once they are all produced.
    int32_t pending() const { return static_cast<int32_t>(m_pushed - m_produced); }
    // The next owed output (precondition pending() > 0; call it pending() times).
    float finish_one();

    int64_t count() const { return m_pushed; }        // values pushed
    int64_t produced() const { return m_produced; }   // outputs produced

private:
    RunningMedian(int32_t half_width, Buffer<float>&& ring, Buffer<float>&& sorted);
    float value_at(int64_t i) const;    // v[clamp(i, 0, count - 1)]
    float produce_next();
    void insert_sorted(float value);
    void erase_sorted(float value);
    int32_t m_half;
    int32_t m_ring_mask;
    int64_t m_pushed;
    int64_t m_produced;
    Buffer<float> m_ring;
    Buffer<float> m_sorted;   // the current window, ascending (valid once m_produced > 0)
};

}  // namespace modem

#endif

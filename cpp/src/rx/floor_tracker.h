// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Sliding noise floor of the impulse blanker (handoff section 5: "the port keeps the floor over a sliding 10 s of med values").
// floor = 10th percentile of the local medians of the last 100 sub-windows of 2515 blocks (about 100 ms each, 10 s in all), kept as
// a histogram of 10 log10(median) in 0.25 dB bins (clamped to -140 .. +100 dB); the percentile is the centre of the bin that holds the
// order statistic floor(0.1 (N - 1)) (numpy's "linear" percentile rounds between two neighbours: the bin error is at most 0.125 dB,
// within the 0.5 dB budget of the handoff). The floor is recomputed once per sub-window and, at the start of a stream, when the count
// of values is a power of two (the values seen so far; handoff section 5 "at start-up use the values seen so far").
// State: 100 sub-window histograms (uint16), their sum (uint32), counters. Nothing is allocated after create().
#ifndef MODEM_RX_FLOOR_TRACKER_H
#define MODEM_RX_FLOOR_TRACKER_H

#include <cstdint>

#include "base/buffer.h"
#include "forward.h"

namespace modem {

static constexpr int32_t FLOOR_SUBWINDOWS = 100;
static constexpr int32_t FLOOR_SUBWINDOW_BLOCKS = 2515;   // int(0.1 s x 226400 / 9)
static constexpr int32_t FLOOR_BINS = 960;                // 240 dB in 0.25 dB steps
static constexpr float FLOOR_DB_MIN = -140.0f;
static constexpr float FLOOR_BIN_DB = 0.25f;

// 10 log10(max(power, 1e-30)) in dB.
float power_to_db(float power);

class FloorTracker {
public:
    static ErrorOr<FloorTracker> create();
    FloorTracker(FloorTracker&& other);
    FloorTracker(const FloorTracker&) = delete;
    FloorTracker& operator=(const FloorTracker&) = delete;
    FloorTracker& operator=(FloorTracker&&) = delete;

    void reset();
    // Adds one local median (linear power); the floor is up to date for this value afterwards.
    void add(float median_power);
    // Current floor in dB (valid after the first add()); the centre of the percentile's bin.
    float floor_db() const { return m_floor_db; }
    int64_t count() const { return m_count; }   // values added since reset()

private:
    FloorTracker(Buffer<uint16_t>&& sub, Buffer<uint32_t>&& total);
    void recompute();
    Buffer<uint16_t> m_sub;     // [sub-window][bin]
    Buffer<uint32_t> m_total;   // sum over the sub-windows in use
    int32_t m_current;          // sub-window being filled
    int32_t m_fill;             // values in it
    int32_t m_used;             // sub-windows holding values (including the current one)
    int64_t m_count;
    int64_t m_in_window;        // values in the total histogram
    float m_floor_db;
};

}  // namespace modem

#endif

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Stage 17 of the frame v1 receiver: the sample-clock grid search of one burst (analysis/rx_v1.py clock_grid_search "full" grid, sample_clock; handoff
// section 11 and "Clock grid"). The clock offset eps (ppm, positive = receiver clock fast) scales the symbol spacing of the payload block,
// pos_k = p0 + sps (1 + eps 1e-6) k. For each of the 13 grid points -90, -75, ..., +90 ppm the cost is the leave-one-out error (PRESS, 3 centre taps)
// of one equaliser trained on the 36 training symbols and applied to the pilots (rx/equalizer.h: eq_regressors, eq_train_select with the counts 1 and 3,
// eq_apply, eq_press), the pilot gain tracked in between (rx/tracking.h PilotTracker::track_at_pilots); the first minimum wins and is refined by the parabola through its two neighbours when it is
// an interior point and the curvature is positive. Fewer than RX_SFO_MIN_PILOTS pilots: no search, 0 ppm.
//
// State + advance (rule 2 of the streaming-ready design): begin() sets the burst layout (p0, samples per symbol, pilot indices); advance() takes the next
// block of the matched-filter stream (the stream the regressors read, sample 0 = the origin of p0) and only appends it to the store; finish() evaluates the
// grid and returns the result. Every cost needs the training and ALL pilots of the burst, so nothing can be evaluated before finish(); the store is the
// whole matched-filter stream of the burst (create(max_samples, max_pilots) sizes it, nothing is allocated afterwards). Any split of the stream into
// blocks gives bit-identical results (the blocks are copied verbatim, the arithmetic happens in finish() in the order of the Python code). Early output
// of a partial result would need the checkpoint model of docs/cpp-port/streaming-rx-0054.md (not implemented). No constant (offset) regressor: rx_v1
// OFFSET_LS is False and the only vector rx_v1 ever hands to train_select / press is none (docs/cpp-port/review-package-0075.md).
#ifndef MODEM_RX_CLOCK_GRID_H
#define MODEM_RX_CLOCK_GRID_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/span.h"
#include "base/stage_timing.h"
#include "forward.h"
#include "modem_constants.h"
#include "rx/tracking.h"

namespace modem {

// Points of the "full" grid: arange(-RX_SFO_RANGE_PPM, RX_SFO_RANGE_PPM + 1, RX_SFO_STEP_PPM) = 13.
static constexpr int32_t CLOCK_GRID_POINTS = static_cast<int32_t>(2.0 * RX_SFO_RANGE_PPM / RX_SFO_STEP_PPM) + 1;

struct ClockGridBurst {
    double p0;                       // position of the first training symbol in the stream given to advance() (float sample index)
    int32_t sps;                     // payload samples per symbol (the regressor tap spacing is sps / 2)
    int32_t half;                    // half window (pilots) of the gain tracker
    int32_t bits_per_symbol;         // 2, 4 or 6 (the pilot values depend on it)
    Span<const int32_t> pilots;      // pilot indices in the payload block (without the training), strictly increasing, = flatnonzero(pilot_mask)
};

// Outcome of the clock grid search. Success: ESTIMATED and SKIPPED (a skipped burst has too few pilots; ppm 0 is then the answer, not a failure).
// NOT_ESTIMABLE = no grid point could be evaluated (the equaliser could not be trained at any of them): ppm 0, best -1, evaluations CLOCK_GRID_POINTS.
enum class ClockGridStatus : uint8_t { ESTIMATED, SKIPPED, NOT_ESTIMABLE };

const char* status_name(ClockGridStatus status);
bool status_succeeded(ClockGridStatus status);

struct ClockGridResult {
    ClockGridStatus status;
    double ppm;                      // the estimate (0 when skipped)
    int32_t evaluations;             // 0 when skipped (fewer than RX_SFO_MIN_PILOTS pilots), else CLOCK_GRID_POINTS
    int32_t best;                    // index of the first minimum (-1 when skipped)
    bool succeeded() const { return status_succeeded(status); }
};

// The pick of the grid search alone (rx_v1.clock_grid_search "full" after the costs): first minimum of costs[0 .. CLOCK_GRID_POINTS), parabola for an
// interior point with positive curvature. A cost that is not finite never wins; a parabola with a non-finite neighbour is not used.
ClockGridResult clock_grid_pick(Span<const double> costs);

// Smallest margins of the discrete decisions inside the 13 cost evaluations of the last finish() (diagnostics of the differential checkers, only with
// set_diagnostics(true): the tap-count selection of the 36-symbol training needs two extra PRESS evaluations per grid point). 1e9: the decision did not occur.
struct ClockGridMargins {
    double tap;     // |PRESS(1 tap) - PRESS(3 taps)| / max of the training selection
    double ramp;    // ramp spectrum argmax of the gain tracker, (peak - runner-up) / peak
};

class ClockGrid {
public:
    // max_samples: the longest matched-filter stream of a burst (samples); max_pilots: the most pilots of a burst. Errors: either below 1, no memory.
    static ErrorOr<ClockGrid> create(int32_t max_samples, int32_t max_pilots);
    ClockGrid(ClockGrid&& other);
    ~ClockGrid();
    ClockGrid(const ClockGrid&) = delete;
    ClockGrid& operator=(const ClockGrid&) = delete;
    ClockGrid& operator=(ClockGrid&&) = delete;

    // Starts a burst (also discards a burst in progress). Errors: sps < 2, bits_per_symbol not 2 / 4 / 6, more pilots than max_pilots, pilots not strictly
    // increasing or negative, half < 1. The pilot values and the training symbols are generated here (tx/pilots.h, tx/sequences.h).
    ErrorOr<void> begin(const ClockGridBurst& burst);

    // Appends a block of matched-filter samples (any size, also 0). Error (state unchanged) when the store would exceed max_samples. Before begin() it aborts in debug builds (a programming error).
    // With fewer than RX_SFO_MIN_PILOTS pilots the samples are counted and dropped.
    ErrorOr<void> advance(Span<const std::complex<float>> mf);

    // The regressor positions of every grid point lie inside the stream stored so far (rx/equalizer.h eq_positions_inside; task 0086 A1, Q-g of review
    // package 0085): true when finish() will not refuse a position. The positions derive from the received header (p0, the pilots of the length), so the
    // demodulator asks before finish() and turns false into its status PAYLOAD_POSITIONS_OUTSIDE; finish() keeps its Error for a caller that does not ask.
    // True for a skipped burst (no grid), false before begin().
    bool positions_inside() const;

    // Evaluates the grid. Before begin() it aborts in debug builds (a programming error). Errors: a regressor position outside the stream (the stream is too short for the burst). A grid point whose equaliser
    // cannot be trained gets the cost infinity (deviation from Python, which raises); when every point failed the status is NOT_ESTIMABLE (no error).
    // The costs stay readable in costs() until the next begin(). Calling finish() again repeats the evaluation (same result).
    ErrorOr<ClockGridResult> finish();

    // The CLOCK_GRID_POINTS costs of the last finish() (empty when skipped or before it).
    Span<const double> costs() const;

    void set_diagnostics(bool on) { m_diagnostics = on; }
#ifdef MODULE_STAGE_TIMING
    // Stage timing (base/stage_timing.h, debug builds only): the GRID_REG / GRID_TRAIN / GRID_TRACK entries of cost() and, through the tracker, GRID_FFT and
    // GRID_MAG. Not carried over a move: set it after create(). nullptr switches the timing off.
    void set_stage_timers(Nullable<StageTimers> timers) {
        m_timers = timers;
        m_tracker.set_stage_timers(timers, StageId::GRID_FFT, StageId::GRID_MAG);
    }
#endif
    // The margins of the last finish() (1e9 each without diagnostics: the ramp margin is always filled, the tap margin only with set_diagnostics(true)).
    ClockGridMargins margins() const { return ClockGridMargins{m_tap_margin, m_tracker.margins().ramp}; }

    int64_t sample_count() const { return m_n; }
    // The matched-filter samples stored by advance() so far (empty when the burst is skipped: fewer than RX_SFO_MIN_PILOTS pilots). Lets the caller read the
    // stream the regressors read without a second copy (task 0075 item 3b, rx/demodulator.h). Valid until the next begin().
    Span<const std::complex<float>> stream() const { return Span<const std::complex<float>>(m_mf.data(), m_skip ? 0 : m_n); }

private:
    ClockGrid(Buffer<std::complex<float>>&& mf, Buffer<int32_t>&& pilots, Buffer<std::complex<float>>&& b, Buffer<std::complex<float>>&& R,
              Buffer<double>&& pos, Buffer<std::complex<float>>&& z, Buffer<std::complex<float>>&& g, PilotTracker&& tracker, int32_t max_samples,
              int32_t max_pilots);

    ErrorOr<double> cost(double eps);

    Buffer<std::complex<float>> m_mf;        // the matched-filter stream
    Buffer<int32_t> m_pilots;
    Buffer<std::complex<float>> m_b;         // training symbols, then the pilot values (the known symbols of the press)
    Buffer<std::complex<float>> m_R;         // regressors of the training rows and the pilot rows, stride RX_NT_PAY
    Buffer<double> m_pos;                    // their positions
    Buffer<std::complex<float>> m_z;         // equaliser output at the pilots
    Buffer<std::complex<float>> m_g;         // tracked gain at the pilots
    PilotTracker m_tracker;                  // rx/tracking.h: the gain tracker (EQ.track at the pilots), reset for every grid point
    double m_costs[CLOCK_GRID_POINTS];
    bool m_have_costs;
    bool m_diagnostics;
#ifdef MODULE_STAGE_TIMING
    Nullable<StageTimers> m_timers;
#endif
    double m_tap_margin;
    int32_t m_max_samples, m_max_pilots;
    int64_t m_n;                             // samples stored (or counted)
    bool m_begun, m_skip;
    ClockGridBurst m_burst;                  // pilots span points into m_pilots
};

}  // namespace modem

#endif

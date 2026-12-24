// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/clock_grid.h"

#include <cmath>
#include <cstring>
#include <utility>

#include "base/check.h"
#include "base/string.h"
#include "modem_constants.h"
#include "rx/equalizer.h"
#include "tx/pilots.h"
#include "tx/sequences.h"

namespace modem {

typedef std::complex<float> Cf;
typedef std::complex<double> Cd;

static_assert(CLOCK_GRID_POINTS == 13, "the full grid -90 .. +90 ppm in steps of 15 has 13 points");
static_assert(EQ_MAX_COLUMNS >= RX_NT_PAY, "the equaliser takes the payload regressor columns");

const char* status_name(ClockGridStatus status) {
    switch (status) {
        case ClockGridStatus::ESTIMATED:
            return "ESTIMATED";
        case ClockGridStatus::SKIPPED:
            return "SKIPPED";
        case ClockGridStatus::NOT_ESTIMABLE:
            return "NOT_ESTIMABLE";
    }
    fatal("status_name: value outside the enum");
}

bool status_succeeded(ClockGridStatus status) {
    switch (status) {
        case ClockGridStatus::ESTIMATED:
        case ClockGridStatus::SKIPPED:
            return true;
        case ClockGridStatus::NOT_ESTIMABLE:
            return false;
    }
    fatal("status_succeeded: value outside the enum");
}

ClockGridResult clock_grid_pick(Span<const double> costs) {
    MODULE_ASSERT(costs.size() >= CLOCK_GRID_POINTS, "clock_grid_pick: too few costs");
    int32_t best = -1;
    for (int32_t i = 0; i < CLOCK_GRID_POINTS; i++) {
        if (!std::isfinite(costs[i]))
            continue;
        if (best < 0 || costs[i] < costs[best])   // first minimum (np.argmin)
            best = i;
    }
    if (best < 0)
        return ClockGridResult{ClockGridStatus::NOT_ESTIMABLE, 0.0, CLOCK_GRID_POINTS, -1};
    const double centre = -RX_SFO_RANGE_PPM + best * RX_SFO_STEP_PPM;
    double ppm = centre;
    if (best > 0 && best < CLOCK_GRID_POINTS - 1) {   // rx_v1._parab
        const double a = costs[best - 1], b = costs[best], d = costs[best + 1];
        if (std::isfinite(a) && std::isfinite(d) && a - 2.0 * b + d > 0.0)
            ppm = centre + 0.5 * (a - d) / (a - 2.0 * b + d) * RX_SFO_STEP_PPM;
    }
    return ClockGridResult{ClockGridStatus::ESTIMATED, ppm, CLOCK_GRID_POINTS, best};
}

ClockGrid::ClockGrid(Buffer<Cf>&& mf, Buffer<int32_t>&& pilots, Buffer<Cf>&& b, Buffer<Cf>&& R, Buffer<double>&& pos, Buffer<Cf>&& z, Buffer<Cf>&& g,
                     PilotTracker&& tracker, int32_t max_samples, int32_t max_pilots)
    : m_mf(std::move(mf)), m_pilots(std::move(pilots)), m_b(std::move(b)), m_R(std::move(R)), m_pos(std::move(pos)), m_z(std::move(z)), m_g(std::move(g)),
      m_tracker(std::move(tracker)), m_have_costs(false), m_diagnostics(false), m_tap_margin(1e9), m_max_samples(max_samples), m_max_pilots(max_pilots), m_n(0), m_begun(false), m_skip(false),
      m_burst{0.0, 0, 0, 0, Span<const int32_t>()} {
    for (int32_t i = 0; i < CLOCK_GRID_POINTS; i++)
        m_costs[i] = 0.0;
}

ClockGrid::ClockGrid(ClockGrid&& other)
    : m_mf(std::move(other.m_mf)), m_pilots(std::move(other.m_pilots)), m_b(std::move(other.m_b)), m_R(std::move(other.m_R)), m_pos(std::move(other.m_pos)),
      m_z(std::move(other.m_z)), m_g(std::move(other.m_g)), m_tracker(std::move(other.m_tracker)), m_have_costs(other.m_have_costs), m_diagnostics(other.m_diagnostics), m_tap_margin(other.m_tap_margin),
      m_max_samples(other.m_max_samples), m_max_pilots(other.m_max_pilots), m_n(other.m_n), m_begun(other.m_begun), m_skip(other.m_skip),
      m_burst(other.m_burst) {
    memcpy(m_costs, other.m_costs, sizeof(m_costs));
}

ClockGrid::~ClockGrid() {}

ErrorOr<ClockGrid> ClockGrid::create(int32_t max_samples, int32_t max_pilots) {
    if (max_samples < 1 || max_pilots < 1)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("ClockGrid: max_samples and max_pilots must be positive")};
    const int32_t rows = TRAIN_LEN + max_pilots;
    auto mf = Buffer<Cf>::create(max_samples);
    auto pilots = Buffer<int32_t>::create(max_pilots);
    auto b = Buffer<Cf>::create(rows);
    auto R = Buffer<Cf>::create(static_cast<ptrdiff_t>(rows) * RX_NT_PAY);
    auto pos = Buffer<double>::create(rows);
    auto z = Buffer<Cf>::create(max_pilots);
    auto g = Buffer<Cf>::create(max_pilots);
    auto tracker = PilotTracker::create(max_pilots);
    if (mf.is_error() || pilots.is_error() || b.is_error() || R.is_error() || pos.is_error() || z.is_error() || g.is_error())
        return Error{ErrorCode::OUT_OF_MEMORY, String::from_literal("ClockGrid: out of memory")};
    if (tracker.is_error())
        return tracker.error().reword(String::from_literal("ClockGrid: pilot tracker"));
    return ClockGrid(mf.release_value(), pilots.release_value(), b.release_value(), R.release_value(), pos.release_value(), z.release_value(),
                     g.release_value(), tracker.release_value(), max_samples, max_pilots);
}

ErrorOr<void> ClockGrid::begin(const ClockGridBurst& burst) {
    const int32_t npil = static_cast<int32_t>(burst.pilots.size());
    if (burst.sps < 2)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("ClockGrid::begin: sps must be at least 2")};
    if (burst.half < 1)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("ClockGrid::begin: half window must be at least 1")};
    if (burst.bits_per_symbol != 2 && burst.bits_per_symbol != 4 && burst.bits_per_symbol != 6)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("ClockGrid::begin: bits_per_symbol must be 2, 4 or 6")};
    if (npil > m_max_pilots)
        return Error{ErrorCode::ABOVE_CAPACITY, String::format("ClockGrid::begin: %d pilots above max_pilots %d", npil, m_max_pilots)};
    for (int32_t i = 0; i < npil; i++) {
        if (burst.pilots[i] < 0 || (i > 0 && burst.pilots[i] <= burst.pilots[i - 1]))
            return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("ClockGrid::begin: pilot indices must be non-negative and strictly increasing")};
    }
    m_begun = false;
    m_have_costs = false;
    m_n = 0;
    m_skip = npil < RX_SFO_MIN_PILOTS;
    if (!m_skip) {
        for (int32_t i = 0; i < npil; i++)
            m_pilots[i] = burst.pilots[i];
        TRY(frank(TRAINING_FRANK_M, m_b.slice(0, TRAIN_LEN)));
        TRY(pilot_values(burst.bits_per_symbol, m_b.slice(TRAIN_LEN, npil)));
    }
    m_burst = burst;
    m_burst.pilots = Span<const int32_t>(m_pilots.data(), m_skip ? 0 : npil);
    m_begun = true;
    return {};
}

ErrorOr<void> ClockGrid::advance(Span<const Cf> mf) {
    // impossible by construction: Demodulator::payload_stage calls begin() (and returns on its error) before the first advance(). MODULE_ASSERT is
    // enough: a release build that continues stores into m_mf under the capacity check below (m_skip and m_n start false / 0), reads nothing
    MODULE_ASSERT(m_begun, "ClockGrid::advance: begin() was not called");
    if (m_n + mf.size() > m_max_samples)
        return Error{ErrorCode::ABOVE_CAPACITY, String::format("ClockGrid::advance: %lld samples above max_samples %d", static_cast<long long>(m_n + mf.size()), m_max_samples)};
    if (!m_skip && mf.size() > 0)
        memcpy(static_cast<void*>(m_mf.data() + m_n), static_cast<const void*>(mf.data()), static_cast<size_t>(mf.size()) * sizeof(Cf));
    m_n += mf.size();
    return {};
}

// The positions of cost(eps) are p0 + step (eps) row with step > 0 (sps >= 2) and the rows 0 .. TRAIN_LEN + the last pilot, so per grid point the first
// and the last row are the extremes (IEEE addition and multiplication are monotone); the same expressions as cost(), so the answer is exact.
bool ClockGrid::positions_inside() const {
    if (!m_begun)
        return false;
    if (m_skip)
        return true;
    const int32_t npil = static_cast<int32_t>(m_burst.pilots.size());
    const int32_t last_row = TRAIN_LEN + m_pilots[npil - 1];
    for (int32_t i = 0; i < CLOCK_GRID_POINTS; i++) {
        const double eps = -RX_SFO_RANGE_PPM + i * RX_SFO_STEP_PPM;
        const double step = m_burst.sps * (1.0 + eps * 1e-6);
        const double extremes[2] = {m_burst.p0 + step * static_cast<double>(0), m_burst.p0 + step * static_cast<double>(last_row)};
        if (!eq_positions_inside(m_n, Span<const double>(extremes, 2), m_burst.sps / 2, RX_NT_PAY))
            return false;
    }
    return true;
}

Span<const double> ClockGrid::costs() const { return Span<const double>(m_costs, m_have_costs ? CLOCK_GRID_POINTS : 0); }

// Cost of one grid point: rx_v1.sample_clock.cost.
ErrorOr<double> ClockGrid::cost(double eps) {
    const int32_t npil = static_cast<int32_t>(m_burst.pilots.size());
    const int32_t rows = TRAIN_LEN + npil, stride = RX_NT_PAY;
    const double step = m_burst.sps * (1.0 + eps * 1e-6);
    for (int32_t i = 0; i < rows; i++) {
        const int32_t row = i < TRAIN_LEN ? i : TRAIN_LEN + m_pilots[i - TRAIN_LEN];
        m_pos[i] = m_burst.p0 + step * static_cast<double>(row);
    }
    STAGE_BEGIN(m_timers, StageId::GRID_REG);
    auto reg = eq_regressors(Span<const Cf>(m_mf.data(), m_n), m_pos.slice(0, rows), m_burst.sps / 2, stride, m_R.slice(0, static_cast<ptrdiff_t>(rows) * stride));
    STAGE_END(m_timers);
    if (reg.is_error())
        return reg.release_error();
    const int32_t counts[2] = {1, 3};
    Cd w[RX_NT_PAY];
    STAGE_BEGIN(m_timers, StageId::GRID_TRAIN);
    auto sel = eq_train_select(m_R.const_span(), TRAIN_LEN, stride, m_b.slice(0, TRAIN_LEN), Span<const int32_t>(counts, 2), false, Span<Cd>(w, stride));
    STAGE_END(m_timers);
    if (sel.is_error())
        return sel.release_error();
    if (!sel.value().succeeded())
        return HUGE_VAL;
    if (m_diagnostics) {   // margin of the tap-count decision: PRESS of the two candidates on the training rows
        STAGE_BEGIN(m_timers, StageId::GRID_TRAIN);
        auto p1 = eq_press(m_R.const_span(), TRAIN_LEN, stride, m_b.slice(0, TRAIN_LEN), counts[0], false);
        auto p3 = eq_press(m_R.const_span(), TRAIN_LEN, stride, m_b.slice(0, TRAIN_LEN), counts[1], false);
        STAGE_END(m_timers);
        if (!p1.is_error() && !p3.is_error() && p1.value().succeeded() && p3.value().succeeded()) {
            const double m = std::fmax(std::fabs(p1.value().press), std::fabs(p3.value().press));
            const double gap = m > 0.0 ? std::fabs(p1.value().press - p3.value().press) / m : 0.0;
            if (gap < m_tap_margin)
                m_tap_margin = gap;
        }
    }
    const Span<Cf> pil_rows = m_R.span().slice(static_cast<ptrdiff_t>(TRAIN_LEN) * stride, static_cast<ptrdiff_t>(npil) * stride);
    eq_apply(pil_rows, npil, stride, Span<const Cd>(w, stride), m_z.slice(0, npil));

    // EQ.track(zz, pil, ref, half)[pil]: the gain at the pilots, then R[n0:] / g[:, None] in place (the rows of the press matrix)
    const Span<const Cf> ref = m_b.const_span().slice(TRAIN_LEN, npil);
    STAGE_BEGIN(m_timers, StageId::GRID_TRACK);
    m_tracker.reset();
    auto added = m_tracker.advance(Span<const int32_t>(m_pilots.data(), npil), m_z.slice(0, npil), ref);
    if (added.is_error()) {
        STAGE_END(m_timers);
        return added.release_error();
    }
    auto tracked = m_tracker.track_at_pilots(m_burst.half, m_g.slice(0, npil));
    STAGE_END(m_timers);
    if (tracked.is_error())
        return tracked.release_error();
    for (int32_t i = 0; i < npil; i++) {
        const Cd g(m_g[i]);
        const Span<Cf> row = pil_rows.slice(static_cast<ptrdiff_t>(i) * stride, stride);
        for (int32_t j = 0; j < stride; j++) {
            const Cd v = Cd(row[j]) / g;
            row[j] = Cf(static_cast<float>(v.real()), static_cast<float>(v.imag()));
        }
    }
    STAGE_BEGIN(m_timers, StageId::GRID_TRAIN);
    auto pr = eq_press(m_R.const_span(), rows, stride, m_b.slice(0, rows), 3, false);
    STAGE_END(m_timers);
    if (pr.is_error())
        return pr.release_error();
    if (!pr.value().succeeded())
        return HUGE_VAL;
    return pr.value().press;
}

ErrorOr<ClockGridResult> ClockGrid::finish() {
    // impossible by construction: Demodulator::payload_stage calls begin() before finish(). MODULE_ASSERT is enough: a release build that continues
    // meets the zero-initialised burst (no pilots, sps 0), eq_regressors refuses its positions with ARGUMENT_OUT_OF_RANGE before anything is read
    MODULE_ASSERT(m_begun, "ClockGrid::finish: begin() was not called");
    m_have_costs = false;
    m_tap_margin = 1e9;
    m_tracker.clear_margins();
    if (m_skip)
        return ClockGridResult{ClockGridStatus::SKIPPED, 0.0, 0, -1};
    int32_t failed = 0;
    for (int32_t i = 0; i < CLOCK_GRID_POINTS; i++) {
        auto c = cost(-RX_SFO_RANGE_PPM + i * RX_SFO_STEP_PPM);
        if (c.is_error())
            return c.error().reword(String::format("ClockGrid: grid point %d of %d", i, CLOCK_GRID_POINTS));
        m_costs[i] = c.value();
        if (!std::isfinite(m_costs[i]))
            failed++;
    }
    m_have_costs = true;
    if (failed == CLOCK_GRID_POINTS)
        return ClockGridResult{ClockGridStatus::NOT_ESTIMABLE, 0.0, CLOCK_GRID_POINTS, -1};
    return clock_grid_pick(Span<const double>(m_costs, CLOCK_GRID_POINTS));
}

}  // namespace modem

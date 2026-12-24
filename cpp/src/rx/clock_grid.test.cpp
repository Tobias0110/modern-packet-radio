// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Unit tests of the sample-clock grid search (rx/clock_grid.h): the pick (argmin, parabola, edges, ties), a synthetic burst whose clock offset is
// recovered, the skip rule, input errors and the split invariance of advance(). The comparison with the Python costs and estimates is kind
// "clock_grid" of tests/vectors.test.cpp (cpp/tests/vectors/clock_grid.json).
#include "rx/clock_grid.h"

#include <cmath>
#include <cstring>
#include <utility>

#include "base/buffer.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "tx/pilots.h"
#include "tx/sequences.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;
typedef std::complex<double> Cd;

const double PI = 3.14159265358979323846;

uint32_t next_random(uint32_t& s) {
    s ^= s << 13;
    s ^= s >> 17;
    s ^= s << 5;
    return s;
}

double uniform(uint32_t& s) { return static_cast<double>(static_cast<int32_t>(next_random(s))) / 2147483648.0; }

// Raised cosine pulse (the matched-filter output of a root raised cosine link), x in symbols, roll-off 0.2.
double raised_cosine(double x) {
    const double a = 0.2;
    if (std::fabs(x) > 10.0)
        return 0.0;
    const double d = 1.0 - 4.0 * a * a * x * x;
    const double s = std::fabs(x) < 1e-12 ? 1.0 : std::sin(PI * x) / (PI * x);
    if (std::fabs(d) < 1e-9)
        return PI / 4.0 * (std::fabs(x) < 1e-12 ? 1.0 : s);
    return s * std::cos(PI * a * x) / d;
}

struct Burst {
    Buffer<Cf> mf;
    Buffer<int32_t> pilots;
    double p0;
    int32_t sps;
};

// Training + n_data QPSK data symbols with pilots (spacing 16, QPSK pilots), transmitted with a receiver clock error eps ppm: symbol k sits at
// p0 + sps (1 + eps 1e-6) k of the stream; noise of the given amplitude.
Burst make_burst(int32_t n_data, int32_t bps, double eps, double noise, uint32_t seed) {
    const int32_t sps = 8;
    const int32_t block = pilot_block_length(n_data, 16);
    Buffer<uint8_t> mask = assert_ok("Buffer for the pilot mask", Buffer<uint8_t>::create(block));
    assert_true("pilot_mask fills the mask", pilot_mask(n_data, 16, mask.span()).has_value());
    int32_t npil = 0;
    for (int32_t i = 0; i < block; i++)
        npil += mask[i];
    Buffer<int32_t> pil = assert_ok("Buffer of the pilot positions", Buffer<int32_t>::create(npil));
    Buffer<Cf> pv = assert_ok("Buffer of the pilot values", Buffer<Cf>::create(npil));
    assert_true("pilot_values fills the pilot values", pilot_values(bps, pv.span()).has_value());
    Buffer<Cf> sym = assert_ok("Buffer of the training and data symbols", Buffer<Cf>::create(TRAIN_LEN + block));
    assert_true("frank fills the training symbols", frank(TRAINING_FRANK_M, sym.slice(0, TRAIN_LEN)).has_value());
    uint32_t s = seed;
    const double a = std::sqrt(0.5);
    for (int32_t i = 0, j = 0; i < block; i++) {
        if (mask[i]) {
            pil[j] = i;
            sym[TRAIN_LEN + i] = pv[j++];
        } else {
            const double re = uniform(s) < 0 ? -a : a, im = uniform(s) < 0 ? -a : a;
            sym[TRAIN_LEN + i] = Cf(static_cast<float>(re), static_cast<float>(im));
        }
    }
    const int32_t margin = 12;
    const int32_t n = (margin + TRAIN_LEN + block + margin) * sps;
    Buffer<Cf> mf = assert_ok("Buffer of the matched-filter stream", Buffer<Cf>::create(n));
    const double p0 = margin * sps;
    const double step = sps * (1.0 + eps * 1e-6);
    for (int32_t k = 0; k < TRAIN_LEN + block; k++) {
        const double pos = p0 + step * k;
        const int32_t lo = static_cast<int32_t>(pos) - 10 * sps, hi = static_cast<int32_t>(pos) + 10 * sps;
        for (int32_t t = lo < 0 ? 0 : lo; t <= hi && t < n; t++) {
            const double v = raised_cosine((t - pos) / sps);
            mf[t] += Cf(static_cast<float>(v * sym[k].real()), static_cast<float>(v * sym[k].imag()));
        }
    }
    for (int32_t t = 0; t < n; t++)
        mf[t] += Cf(static_cast<float>(noise * uniform(s)), static_cast<float>(noise * uniform(s)));
    return Burst{std::move(mf), std::move(pil), p0, sps};
}

ClockGridBurst layout(const Burst& b, int32_t bps) { return ClockGridBurst{b.p0, b.sps, 4, bps, b.pilots.const_span()}; }

}  // namespace

static TestSuite clock_grid_suite("ClockGrid", [](Tester& it) {
    it("the pick takes the grid minimum with a parabola refinement, falls back to the grid value at the edges, on ties and next to non-finite costs, and reports -1 when nothing is finite", [] {
        double c[CLOCK_GRID_POINTS];
        // an exact parabola with its minimum at +21 ppm
        for (int32_t i = 0; i < CLOCK_GRID_POINTS; i++) {
            const double e = -90.0 + 15.0 * i;
            c[i] = 3.0 + 0.01 * (e - 21.0) * (e - 21.0);
        }
        ClockGridResult r = clock_grid_pick(Span<const double>(c, CLOCK_GRID_POINTS));
        expect_equals("grid index of the parabola minimum", 7, r.best);
        expect_near("ppm of the parabola minimum", 21.0, r.ppm, 1e-9);
        expect_equals("evaluations", CLOCK_GRID_POINTS, r.evaluations);
        // the minimum at the edge: no parabola
        for (int32_t i = 0; i < CLOCK_GRID_POINTS; i++)
            c[i] = 100.0 - i;
        r = clock_grid_pick(Span<const double>(c, CLOCK_GRID_POINTS));
        expect_equals("best index at the upper edge", 12, r.best);
        expect_true("at the edge the grid value +90 ppm is returned", r.ppm == 90.0);
        for (int32_t i = 0; i < CLOCK_GRID_POINTS; i++)
            c[i] = 100.0 + i;
        r = clock_grid_pick(Span<const double>(c, CLOCK_GRID_POINTS));
        expect_equals("best index at the lower edge", 0, r.best);
        expect_true("at the edge the grid value -90 ppm is returned", r.ppm == -90.0);
        // a tie: the first minimum wins; flat costs have no curvature, so the grid value is returned
        for (int32_t i = 0; i < CLOCK_GRID_POINTS; i++)
            c[i] = 5.0;
        r = clock_grid_pick(Span<const double>(c, CLOCK_GRID_POINTS));
        expect_equals("on a tie the first minimum wins", 0, r.best);
        expect_true("flat costs return the grid value -90 ppm", r.ppm == -90.0);
        c[5] = c[6] = 1.0;
        c[4] = c[7] = 4.0;
        r = clock_grid_pick(Span<const double>(c, CLOCK_GRID_POINTS));
        expect_equals("best index of two equal minima", 5, r.best);
        expect_near("ppm of the parabola through the first minimum and its unequal neighbours", -15.0 + 0.5 * (4.0 - 1.0) / (4.0 - 2.0 + 1.0) * 15.0, r.ppm, 1e-12);
        // negative curvature at the minimum is impossible for a strict minimum with equal neighbours aside; a non-finite neighbour disables the parabola
        for (int32_t i = 0; i < CLOCK_GRID_POINTS; i++)
            c[i] = 10.0 + i;
        c[0] = HUGE_VAL;
        c[1] = 2.0;
        c[2] = 3.0;
        r = clock_grid_pick(Span<const double>(c, CLOCK_GRID_POINTS));
        expect_equals("best index next to a non-finite cost", 1, r.best);
        expect_true("a non-finite neighbour disables the parabola: grid value -75 ppm", r.ppm == -75.0);
        // nothing finite
        for (int32_t i = 0; i < CLOCK_GRID_POINTS; i++)
            c[i] = HUGE_VAL;
        r = clock_grid_pick(Span<const double>(c, CLOCK_GRID_POINTS));
        expect_equals("no finite cost gives best -1", -1, r.best);
    });
    it("the clock offset of a synthetic burst is recovered within 8 ppm", [] {
        const double eps_list[3] = {60.0, -45.0, 0.0};
        for (int32_t k = 0; k < 3; k++) {
            Burst b = make_burst(2000, 2, eps_list[k], 0.02, 777u + static_cast<uint32_t>(k));
            ClockGrid grid = assert_ok("ClockGrid for the burst", ClockGrid::create(static_cast<int32_t>(b.mf.size()), static_cast<int32_t>(b.pilots.size())));
            expect_true("begin() accepts the burst layout", grid.begin(layout(b, 2)).has_value());
            expect_true("advance() accepts the matched-filter stream", grid.advance(b.mf.const_span()).has_value());
            auto r = grid.finish();
            assert_true("finish() returns a result", r.has_value());
            expect_equals("evaluations", CLOCK_GRID_POINTS, r.value().evaluations);
            expect_equals("number of costs", CLOCK_GRID_POINTS, grid.costs().size());
            expect_near("estimated clock offset in ppm", eps_list[k], r.value().ppm, 8.0);
        }
    });
    it("any split of the input into blocks gives the same estimate and costs as one call", [] {
        Burst b = make_burst(900, 2, 33.0, 0.05, 4242u);
        const int32_t total = static_cast<int32_t>(b.mf.size());
        ClockGrid grid = assert_ok("ClockGrid for the burst", ClockGrid::create(total, static_cast<int32_t>(b.pilots.size())));
        expect_true("begin() accepts the burst layout", grid.begin(layout(b, 2)).has_value());
        expect_true("advance() accepts the whole stream", grid.advance(b.mf.const_span()).has_value());
        auto whole = grid.finish();
        assert_true("finish() of the single call returns a result", whole.has_value());
        double want[CLOCK_GRID_POINTS];
        for (int32_t i = 0; i < CLOCK_GRID_POINTS; i++)
            want[i] = grid.costs()[i];
        for (int32_t mode = 0; mode < 3; mode++) {   // 1-sample blocks, random blocks (two seeds)
            expect_true("begin() accepts the burst layout again", grid.begin(layout(b, 2)).has_value());
            uint32_t s = 99u + static_cast<uint32_t>(mode);
            for (int32_t at = 0; at < total;) {
                int32_t n = mode == 0 ? 1 : static_cast<int32_t>(next_random(s) % 700u);
                if (n > total - at)
                    n = total - at;
                expect_true("advance() accepts a block", grid.advance(b.mf.slice(at, n)).has_value());
                at += n;
            }
            auto r = grid.finish();
            assert_true("finish() of the split run returns a result", r.has_value());
            expect_true("the ppm estimate equals that of the single call bit for bit", memcmp(&r.value().ppm, &whole.value().ppm, sizeof(double)) == 0);
            expect_equals("best index equals that of the single call", whole.value().best, r.value().best);
            expect_true("the costs equal those of the single call bit for bit", memcmp(want, grid.costs().data(), sizeof(want)) == 0);
        }
    });
    it("every clock grid status has its name and the success flag of the design", [] {
        const ClockGridStatus all[] = {ClockGridStatus::ESTIMATED, ClockGridStatus::SKIPPED, ClockGridStatus::NOT_ESTIMABLE};
        const char* const names[] = {"ESTIMATED", "SKIPPED", "NOT_ESTIMABLE"};
        const bool success[] = {true, true, false};
        for (int32_t i = 0; i < 3; i++) {
            expect_true("the name of the status", strcmp(names[i], status_name(all[i])) == 0);
            expect_true("the success flag of the status", status_succeeded(all[i]) == success[i]);
        }
    });
    it("a burst whose stream is silent cannot be estimated: status NOT_ESTIMABLE with 0 ppm and best -1, no error", [] {
        Burst c = make_burst(600, 2, 0.0, 0.02, 6u);   // 41 pilots
        for (ptrdiff_t i = 0; i < c.mf.size(); i++)
            c.mf[i] = Cf(0.0f, 0.0f);   // no centre-tap gain at any grid point
        ClockGrid grid = assert_ok("ClockGrid for the silent burst", ClockGrid::create(static_cast<int32_t>(c.mf.size()), static_cast<int32_t>(c.pilots.size())));
        expect_true("begin() accepts the layout", grid.begin(layout(c, 2)).has_value());
        expect_true("advance() accepts the samples", grid.advance(c.mf.const_span()).has_value());
        auto r = grid.finish();
        assert_true("finish() returns a result, not an error", r.has_value());
        expect_true("the status is NOT_ESTIMABLE", r.value().status == ClockGridStatus::NOT_ESTIMABLE && !r.value().succeeded());
        expect_true("ppm is 0 and best is -1", r.value().ppm == 0.0 && r.value().best == -1);
        expect_equals("evaluations", CLOCK_GRID_POINTS, r.value().evaluations);
        const ClockGridResult pick = clock_grid_pick(Span<const double>(grid.costs().data(), CLOCK_GRID_POINTS));
        expect_true("the pick of all-infinite costs is NOT_ESTIMABLE too", pick.status == ClockGridStatus::NOT_ESTIMABLE);
    });
    it("a burst with too few pilots is skipped with 0 ppm, and wrong sizes and layouts are errors", [] {
        // fewer than RX_SFO_MIN_PILOTS pilots: 0 ppm, no evaluation, the samples are dropped (and need no room)
        Burst b = make_burst(400, 2, 50.0, 0.02, 5u);   // 28 pilots
        expect_true("the burst has fewer than RX_SFO_MIN_PILOTS pilots", b.pilots.size() < RX_SFO_MIN_PILOTS);
        ClockGrid grid = assert_ok("ClockGrid with room for 8 samples", ClockGrid::create(8, 40));
        expect_true("begin() accepts the burst layout", grid.begin(layout(b, 2)).has_value());
        expect_true("advance() accepts samples although the burst is skipped", grid.advance(b.mf.slice(0, 5)).has_value());
        auto r = grid.finish();
        assert_true("finish() returns a result", r.has_value());
        expect_true("a skipped burst has the status SKIPPED, which counts as success", r.value().status == ClockGridStatus::SKIPPED && r.value().succeeded());
        expect_true("a skipped burst gives 0 ppm", r.value().ppm == 0.0);
        expect_equals("a skipped burst has no evaluation", 0, r.value().evaluations);
        expect_equals("a skipped burst has best index -1", -1, r.value().best);
        expect_equals("a skipped burst has no costs", 0, grid.costs().size());
        // order and size errors
        expect_true("create() with 0 samples is an error", ClockGrid::create(0, 10).is_error());
        expect_true("create() with 0 pilots is an error", ClockGrid::create(10, 0).is_error());
        Burst c = make_burst(600, 2, 0.0, 0.02, 6u);   // 41 pilots
        ClockGrid g2 = assert_ok("ClockGrid for the second burst", ClockGrid::create(static_cast<int32_t>(c.mf.size()), static_cast<int32_t>(c.pilots.size())));
        ClockGridBurst l = layout(c, 2);
        l.sps = 1;
        expect_true("begin() with 1 sample per symbol is an error", g2.begin(l).is_error());
        l = layout(c, 2);
        l.bits_per_symbol = 3;
        expect_true("begin() with 3 bits per symbol is an error", g2.begin(l).is_error());
        l = layout(c, 2);
        l.half = 0;
        expect_true("begin() with half = 0 is an error", g2.begin(l).is_error());
        ClockGrid small = assert_ok("ClockGrid with room for 10 pilots", ClockGrid::create(100, 10));
        expect_true("begin() with more pilots than the capacity is an error", small.begin(layout(c, 2)).is_error());                      // more pilots than max_pilots
        expect_true("begin() accepts the burst layout", g2.begin(layout(c, 2)).has_value());
        expect_true("advance() accepts samples up to 300 short of the capacity", g2.advance(c.mf.slice(0, c.mf.size() - 300)).has_value());
        expect_true("advance() beyond the capacity is an error", g2.advance(c.mf.slice(0, 301)).is_error());      // beyond max_samples, state unchanged
        expect_equals("the failed advance() leaves the sample count unchanged", c.mf.size() - 300, g2.sample_count());
        expect_true("finish() before the last regressor position is an error", g2.finish().is_error());                                    // the stream ends before the last regressor position
        Buffer<int32_t> bad = assert_ok("Buffer of 40 pilot positions", Buffer<int32_t>::create(40));
        for (int32_t i = 0; i < 40; i++)
            bad[i] = 3 * i;
        bad[20] = bad[19];
        ClockGrid g3 = assert_ok("ClockGrid with room for 40 pilots", ClockGrid::create(100, 40));
        expect_true("begin() with pilot positions that do not strictly increase is an error", g3.begin(ClockGridBurst{0.0, 8, 4, 2, bad.const_span()}).is_error());   // not strictly increasing
    });
    it("advance() or finish() before begin() abort in debug builds (a programming error)", [] {
        Burst b = make_burst(400, 2, 50.0, 0.02, 5u);
        ClockGrid fresh = assert_ok("ClockGrid with room for 100 samples", ClockGrid::create(100, 40));
        assert_aborts("advance() before begin()", "ClockGrid::advance: begin() was not called", [&] { (void)fresh.advance(b.mf.slice(0, 5)).is_error(); });
        assert_aborts("finish() before begin()", "ClockGrid::finish: begin() was not called", [&] { (void)fresh.finish().is_error(); });
    }).tag("debug");
});

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/dc_remover.h"

#include <cmath>
#include <complex>

#include "base/buffer.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;
typedef std::complex<double> Cd;

// a stream of the constant c in blocks of `block` samples from `first` on, n samples: subtract, accumulate (no blanker), commit with the frontier `lag` behind
void feed_constant(DcRemover& dc, Cf c, int64_t first, int64_t n, int32_t block, int64_t lag, Buffer<Cf>& scratch) {
    for (int64_t a = first; a < first + n; a += block) {
        const int64_t m = first + n - a < block ? first + n - a : block;
        for (int64_t i = 0; i < m; i++)
            scratch[i] = c;
        dc.subtract(scratch.span().slice(0, m), a);
        dc.accumulate(scratch.const_span().slice(0, m), a);
        dc.commit(a + m - lag);
    }
}

}  // namespace

static TestSuite dc_remover_suite("DcRemover", [](Tester& it) {
    it("start-up: the first chunk's mean is subtracted from the next chunk on", [] {
        DcRemover dc = assert_ok("DcRemover::create()", DcRemover::create());
        Buffer<Cf> x = assert_ok("stream", Buffer<Cf>::create(8 * DC_CHUNK));
        const Cf c(0.003f, -0.002f);
        for (ptrdiff_t i = 0; i < x.size(); i++)
            x[i] = c;
        dc.subtract(x.span(), 0);   // no accumulate, no commit: the start-up estimate alone
        expect_true("the first chunk is not corrected (no estimate yet)", x[DC_CHUNK - 1] == c);
        expect_true("from the second chunk on the output is 0", std::abs(Cd(x[DC_CHUNK])) < 1e-9);
        expect_true("estimate = c", std::abs(dc.estimate() - Cd(c)) < 1e-9);
    });
    it("start-up: a burst at the stream start does not pull the estimate (the quietest chunk's mean is taken)", [] {
        DcRemover dc = assert_ok("DcRemover::create()", DcRemover::create());
        Buffer<Cf> x = assert_ok("stream", Buffer<Cf>::create(12 * DC_CHUNK));
        const Cf line(0.01f, 0.004f);
        for (ptrdiff_t i = 0; i < x.size(); i++) {   // the line, an alternating +-0.01 "noise", and in the first 3 chunks a "burst" of 0.3 with a mean of 0.05
            const float s = (i % 2 == 0) ? 1.0f : -1.0f;
            x[i] = line + Cf(0.01f * s, -0.01f * s) + (i < 3 * DC_CHUNK ? Cf(0.05f + 0.3f * s, 0.3f * s) : Cf(0.0f, 0.0f));
        }
        dc.subtract(x.span(), 0);
        expect_true("estimate = the line", std::abs(dc.estimate() - Cd(line)) < 1e-6);
    });
    it("a range that exclude() marks is not folded: a burst of another mean leaves the estimate where it was", [] {
        DcRemover dc = assert_ok("DcRemover::create()", DcRemover::create());
        Buffer<Cf> s = assert_ok("scratch", Buffer<Cf>::create(4096));
        const Cf idle(0.002f, 0.001f), burst(0.5f, -0.3f);
        feed_constant(dc, idle, 0, 200 * DC_CHUNK, 3000, 26 * DC_CHUNK, s);
        const Cd before = dc.estimate();
        expect_true("converged on the idle mean", std::abs(before - Cd(idle)) < 1e-7);
        dc.exclude(200 * DC_CHUNK, 300 * DC_CHUNK);
        feed_constant(dc, burst, 200 * DC_CHUNK, 100 * DC_CHUNK, 3000, 26 * DC_CHUNK, s);
        feed_constant(dc, idle, 300 * DC_CHUNK, 100 * DC_CHUNK, 3000, 26 * DC_CHUNK, s);
        expect_true("the burst did not move the estimate", std::abs(dc.estimate() - Cd(idle)) < 1e-6);
        expect_true("skipped chunks counted", dc.stats().skipped >= 100);
        expect_equals("no late exclusion", static_cast<int64_t>(0), dc.stats().late);
    });
    it("a blanked (zeroed) sample counts as equal to the estimate", [] {
        DcRemover dc = assert_ok("DcRemover::create()", DcRemover::create());
        Buffer<Cf> s = assert_ok("scratch", Buffer<Cf>::create(4096));
        const Cf c(0.004f, 0.0f);
        feed_constant(dc, c, 0, 100 * DC_CHUNK, 2048, 26 * DC_CHUNK, s);
        const Cd before = dc.estimate();
        // a strong impulse the blanker zeroes: subtract sees it, accumulate gets zeros
        for (int32_t i = 0; i < DC_CHUNK; i++)
            s[i] = c + Cf(0.9f, 0.9f);
        dc.subtract(s.span().slice(0, DC_CHUNK), 100 * DC_CHUNK);
        for (int32_t i = 0; i < DC_CHUNK; i++)
            s[i] = Cf(0.0f, 0.0f);
        dc.accumulate(s.const_span().slice(0, DC_CHUNK), 100 * DC_CHUNK);
        dc.commit(101 * DC_CHUNK);
        expect_true("the zeroed chunk moved the estimate by less than 1e-9", std::abs(dc.estimate() - before) < 1e-9);
    });
    it("after a step the estimate follows with the time constant DC_TAU_CHUNKS (the exponential phase)", [] {
        DcRemover dc = assert_ok("DcRemover::create()", DcRemover::create());
        Buffer<Cf> s = assert_ok("scratch", Buffer<Cf>::create(DC_CHUNK));
        const Cf a(0.001f, 0.0f), b(0.002f, 0.0f);
        feed_constant(dc, a, 0, 2 * static_cast<int64_t>(DC_TAU_CHUNKS) * DC_CHUNK, DC_CHUNK, 0, s);   // past the plain-mean phase
        feed_constant(dc, b, 2 * static_cast<int64_t>(DC_TAU_CHUNKS) * DC_CHUNK, static_cast<int64_t>(DC_TAU_CHUNKS) * DC_CHUNK, DC_CHUNK, 0, s);
        const double left = (0.002 - dc.estimate().real()) / 0.001;   // (1 - 1 / K)^K, about exp(-1)
        expect_near("residual share of the step after K chunks", std::pow(1.0 - 1.0 / DC_TAU_CHUNKS, DC_TAU_CHUNKS), left, 1e-6);
    });
    it("a frontier held back longer than the ring drops the oldest chunks unfolded, the stream goes on", [] {
        DcRemover dc = assert_ok("DcRemover::create()", DcRemover::create());
        Buffer<Cf> s = assert_ok("scratch", Buffer<Cf>::create(DC_CHUNK));
        for (int64_t k = 0; k < DC_RING + 100; k++) {
            for (int32_t i = 0; i < DC_CHUNK; i++)
                s[i] = Cf(0.001f, 0.0f);
            dc.subtract(s.span(), k * DC_CHUNK);
            dc.accumulate(s.const_span(), k * DC_CHUNK);
            dc.commit(0);
        }
        expect_equals("dropped chunks", static_cast<int64_t>(100), dc.stats().dropped);
        dc.commit((DC_RING + 100) * static_cast<int64_t>(DC_CHUNK));
        expect_equals("the rest is folded", static_cast<int64_t>(DC_RING), dc.stats().folded);
    });
#ifdef MODULE_DEBUG
    it("subtract() and accumulate() abort when the samples are not contiguous (call order)", [] {
        DcRemover dc = assert_ok("DcRemover::create()", DcRemover::create());
        Buffer<Cf> s = assert_ok("scratch", Buffer<Cf>::create(16));
        s.fill_zero();
        dc.subtract(s.span(), 0);
        assert_aborts("subtract with a gap", "DcRemover::subtract: not contiguous", [&] { dc.subtract(s.span(), 100); });
        assert_aborts("accumulate ahead of subtract", "DcRemover::accumulate: not contiguous or ahead", [&] { dc.accumulate(s.const_span(), 8); });
    });
#endif
});

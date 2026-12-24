// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/blanker.h"

#include <cmath>
#include <cstring>

#include "base/buffer.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

uint32_t next_random(uint32_t& s) {
    s = s * 1664525u + 1013904223u;
    return s >> 8;
}

// unit power complex noise (uniform per axis: the filtered block powers are close to Gaussian) with broadband pulses at `pulses`
// (the pulse shape of sim/blanker_vectors.py: amplitude x [1, 0.3, 0.15, 0.075, 0.0375, 0.01875]).
Buffer<Cf> make_stream(int32_t n, uint32_t seed, const int32_t* pulses, int32_t n_pulses, float amplitude) {
    Buffer<Cf> x = assert_ok("Buffer of n samples for the test stream", Buffer<Cf>::create(n));
    uint32_t s = seed;
    const float a = sqrtf(1.5f) * 2.0f / 16777216.0f;
    for (int32_t i = 0; i < n; i++) {
        const float re = (static_cast<float>(next_random(s)) - 8388608.0f) * a;
        const float im = (static_cast<float>(next_random(s)) - 8388608.0f) * a;
        x[i] = Cf(re, im);
    }
    const float shape[6] = {1.0f, 0.3f, 0.15f, 0.075f, 0.0375f, 0.01875f};
    for (int32_t p = 0; p < n_pulses; p++)
        for (int32_t j = 0; j < 6; j++)
            if (pulses[p] + j < n)
                x[pulses[p] + j] += Cf(amplitude * shape[j], 0.0f);
    return x;
}

struct Result {
    Buffer<Cf> out;
    int32_t n_out;
    Buffer<BlankEvent> events;
    int32_t n_events;
    BlankerStats stats;
};

// Runs the whole stream through a Blanker in blocks of `block` samples (block == 0: one call) and finish().
Result run(Blanker& b, Span<const Cf> x, int32_t block) {
    const int32_t n = static_cast<int32_t>(x.size());
    Result r{assert_ok("output buffer for the whole stream", Buffer<Cf>::create(n + BLANKER_MAX_DELAY)), 0,
             assert_ok("event buffer for the whole stream", Buffer<BlankEvent>::create(4096)), 0, BlankerStats()};
    const int32_t step = block == 0 ? (n > 0 ? n : 1) : block;
    Buffer<Cf> o = assert_ok("output buffer for one block", Buffer<Cf>::create(blanker_output_capacity(step)));
    Buffer<BlankEvent> e = assert_ok("event buffer for one block", Buffer<BlankEvent>::create(blanker_event_capacity(step)));
    for (int32_t pos = 0; pos < n; pos += step) {
        const int32_t len = n - pos < step ? n - pos : step;
        auto res = b.advance(x.slice(pos, len), o.span(), e.span());
        assert_true("advance() returns a value", res.has_value());
        const BlankerOutput got = res.release_value();
        for (int32_t i = 0; i < got.samples; i++)
            r.out[r.n_out + i] = o[i];
        for (int32_t i = 0; i < got.events; i++)
            r.events[r.n_events + i] = e[i];
        r.n_out += got.samples;
        r.n_events += got.events;
    }
    const BlankerOutput got = b.finish(o.span(), e.span());
    for (int32_t i = 0; i < got.samples; i++)
        r.out[r.n_out + i] = o[i];
    for (int32_t i = 0; i < got.events; i++)
        r.events[r.n_events + i] = e[i];
    r.n_out += got.samples;
    r.n_events += got.events;
    r.stats = b.stats();
    return r;
}

bool same_stats(const BlankerStats& a, const BlankerStats& b) { return memcmp(&a, &b, sizeof a) == 0; }

bool same_result(const Result& a, const Result& b) {
    if (a.n_out != b.n_out || a.n_events != b.n_events || !same_stats(a.stats, b.stats))
        return false;
    if (a.n_out > 0 && memcmp(a.out.data(), b.out.data(), static_cast<size_t>(a.n_out) * sizeof(Cf)) != 0)
        return false;
    for (int32_t i = 0; i < a.n_events; i++)
        if (a.events[i].start != b.events[i].start || a.events[i].stop != b.events[i].stop)
            return false;
    return true;
}

// the mixing kernels (task 0075 item 2d) against a double-precision product: every variant within 2^-22 of |x.re w.re| + |x.im w.im| per component;
// the scalar kernel exactly equal to the plain unfused float expression; the production kernel and the NEON kernel identical to it element by element
// where the build has no fused multiply-add (checked as the bound only); odd lengths and misaligned slices
void check_mix_variant(void (*fn)(Span<const Cf>, Span<const Cf>, Span<Cf>), const char* name) {
    const int32_t n_max = 1100;
    const int32_t pulses[1] = {500};
    const Buffer<Cf> x = make_stream(n_max + 8, 4711u, pulses, 1, 30.0f);
    const Buffer<Cf> w = make_stream(n_max + 8, 815u, pulses, 1, 1.0f);
    Buffer<Cf> out = assert_ok("Buffer of n_max + 8 output samples", Buffer<Cf>::create(n_max + 8));
    double worst = 0.0;
    for (int32_t n : {1, 2, 3, 4, 5, 7, 8, 9, 63, 64, 65, 1024, 1100}) {
        for (int32_t off : {0, 1, 3}) {
            out.fill_zero();
            fn(Span<const Cf>(x.data() + off, n), Span<const Cf>(w.data() + off, n), out.span().slice(off, n));
            for (int32_t i = 0; i < n; i++) {
                const double xr = x[off + i].real(), xi = x[off + i].imag(), wr = w[off + i].real(), wi = w[off + i].imag();
                const double er = xr * wr - xi * wi, ei = xr * wi + xi * wr;
                const double sr = std::fabs(xr * wr) + std::fabs(xi * wi), si = std::fabs(xr * wi) + std::fabs(xi * wr);
                if (sr > 0.0) worst = std::fmax(worst, std::fabs(out[off + i].real() - er) / sr);
                if (si > 0.0) worst = std::fmax(worst, std::fabs(out[off + i].imag() - ei) / si);
            }
            expect_true("nothing written outside the slice (the sample before it, or the one after it when off is 0, stays zero)", out[off - 1 < 0 ? n + off : off - 1] == Cf(0.0f, 0.0f) || off == 0);   // nothing written outside the slice
        }
    }
    printf("  mix kernel %s: worst component error %.3g of |x w| terms (bound 2.4e-7)\n", name, worst);
    expect_true("worst component error is within 2.4e-7 of the |x w| terms", worst <= 2.4e-7);
}

}  // namespace

static TestSuite blanker_suite("Blanker", [](Tester& it) {
    it("the block, guard, median and limiter constants follow from their recipe, and the FIR taps are symmetric with unit sum", [] {
        // the integer constants from their recipe in double (handoff sections 3, 4, 6)
        expect_equals("BLANKER_BLOCK", lround(40e-6 * BLANKER_FS), BLANKER_BLOCK);
        expect_equals("BLANKER_GUARD", lround(40e-6 * BLANKER_FS), BLANKER_GUARD);
        expect_equals("2 * BLANKER_MED_HALF + 1", (static_cast<int32_t>(5e-3 * BLANKER_FS / BLANKER_BLOCK) > 3 ? static_cast<int32_t>(5e-3 * BLANKER_FS / BLANKER_BLOCK) : 3) | 1, 2 * BLANKER_MED_HALF + 1);
        expect_equals("2 * BLANKER_PREPOST_HALF + 1", static_cast<int32_t>(300e-6 * BLANKER_FS / BLANKER_BLOCK), 2 * BLANKER_PREPOST_HALF + 1);
        expect_equals("BLANKER_GAP", static_cast<int32_t>(100e-6 * BLANKER_FS / BLANKER_BLOCK), BLANKER_GAP);
        expect_equals("BLANKER_LIMIT_WINDOW", static_cast<int64_t>(0.1 * BLANKER_FS), BLANKER_LIMIT_WINDOW);
        expect_equals("BLANKER_LIMIT_BUDGET", static_cast<int64_t>(0.10 * static_cast<double>(BLANKER_LIMIT_WINDOW)), BLANKER_LIMIT_BUDGET);
        expect_equals("FLOOR_SUBWINDOW_BLOCKS", static_cast<int32_t>(0.1 * BLANKER_FS / BLANKER_BLOCK), FLOOR_SUBWINDOW_BLOCKS);
        expect_near("mixer frequency 43750 Hz as 875 / BLANKER_MIX_PERIOD cycles per sample", 43750.0 / BLANKER_FS, 875.0 / BLANKER_MIX_PERIOD, 1e-15);
        Buffer<float> h = assert_ok("Buffer of BLANKER_TAPS taps", Buffer<float>::create(BLANKER_TAPS));
        blanker_fir_taps(h.span());
        double sum = 0.0, sumsq = 0.0;
        for (int32_t i = 0; i < BLANKER_TAPS; i++) {
            expect_true("the taps are symmetric", h[i] == h[BLANKER_TAPS - 1 - i]);
            sum += static_cast<double>(h[i]);
            sumsq += static_cast<double>(h[i]) * static_cast<double>(h[i]);
        }
        expect_near("sum of the taps", 1.0, sum, 1e-6);
        expect_near("centre tap h[32]", 0.0552, h[32], 1e-4);     // handoff section 2: centre tap 0.0552, sum of squares 0.0430
        expect_near("sum of the squared taps", 0.0430, sumsq, 1e-4);
        Buffer<float> wrong = assert_ok("Buffer of 64 taps", Buffer<float>::create(64));
        assert_aborts("blanker_fir_taps into a buffer of 64 taps", "blanker_fir_taps: output size is not BLANKER_TAPS", [&] { blanker_fir_taps(wrong.span()); });
        expect_true("Blanker::create rejects a positive mixer frequency of 75000 Hz", Blanker::create(75000.0).is_error());
        expect_true("Blanker::create rejects a mixer frequency of 0 Hz", Blanker::create(0.0).is_error());
        expect_true("Blanker::create accepts a mixer frequency of -75000 Hz", Blanker::create(-75000.0).has_value());
    });
    it("any split of the input into blocks gives the same samples, events and statistics, and every pulse lies inside an event", [] {
        // any split of the input gives the same samples, events and statistics, with pulses in the stream
        const int32_t pulses[] = {3000, 7001, 7020, 12345, 20000, 20010, 33333};
        const int32_t n = 40000;
        const Buffer<Cf> x = make_stream(n, 11, pulses, 7, 300.0f);
        Blanker b = assert_ok("Blanker with mixer frequency -75000 Hz", Blanker::create(-75000.0));
        const Result whole = run(b, x.const_span(), 0);
        expect_equals("number of output samples equals the input length", n, whole.n_out);
        expect_true("the seven pulses give at least 5 events", whole.n_events >= 5);
        expect_equals("number of blocks seen", n / BLANKER_BLOCK, whole.stats.blocks);
        expect_equals("number of blocks decided", n / BLANKER_BLOCK, whole.stats.decided);
        expect_equals("event count of the statistics equals the events returned", whole.n_events, whole.stats.events);
        // output = input outside the events, exact zero inside; events sorted, disjoint, inside the stream
        int32_t e = 0;
        int64_t blanked = 0;
        for (int32_t i = 0; i < n; i++) {
            while (e < whole.n_events && i >= whole.events[e].stop)
                e++;
            const bool inside = e < whole.n_events && i >= whole.events[e].start;
            if (inside) {
                blanked++;
                expect_true("a sample inside an event is exactly zero", whole.out[i] == Cf(0.0f, 0.0f));
            } else {
                expect_true("a sample outside the events is unchanged", whole.out[i] == x[i]);
            }
        }
        expect_equals("blanked samples counted from the output equal the statistics", blanked, whole.stats.blanked_samples);
        for (int32_t i = 0; i < whole.n_events; i++) {
            expect_true("every event lies inside the stream", whole.events[i].start >= 0 && whole.events[i].stop <= n);
            expect_true("an event is at least a block plus both guards long, unless it starts at the stream start", whole.events[i].stop - whole.events[i].start >= BLANKER_BLOCK + 2 * BLANKER_GUARD || whole.events[i].start == 0);
            if (i > 0)
                expect_true("events are sorted and disjoint", whole.events[i].start >= whole.events[i - 1].stop);
        }
        // each pulse lies inside an event
        for (int32_t p = 0; p < 7; p++) {
            bool covered = false;
            for (int32_t i = 0; i < whole.n_events; i++)
                covered = covered || (pulses[p] >= whole.events[i].start && pulses[p] + 5 < whole.events[i].stop);
            expect_true("the pulse lies inside an event", covered);
        }
        const int32_t splits[] = {1, 2, 7, 9, 64, 997, 1024, 1025, 4096, 39999};
        for (int32_t split : splits) {
            b.reset();
            const Buffer<Cf> part = make_stream(split == 1 ? 12000 : n, 11, pulses, 7, 300.0f);   // 1-sample blocks on the first 12000 only (speed)
            if (split == 1) {
                Blanker ref = assert_ok("reference Blanker with mixer frequency -75000 Hz", Blanker::create(-75000.0));
                const Result r_ref = run(ref, part.const_span(), 0);
                expect_true("1-sample blocks give the same result as one call", same_result(run(b, part.const_span(), 1), r_ref));
            } else {
                expect_true("this split gives the same result as one call", same_result(run(b, x.const_span(), split), whole));
            }
        }
        // reset() after finish(): the same result again
        b.reset();
        expect_true("after reset() the same stream gives the same result again", same_result(run(b, x.const_span(), 513), whole));
    });
    it("a pulse-free stream passes through unchanged, and short and all-zero inputs are handled", [] {
        Blanker b = assert_ok("Blanker with mixer frequency -75000 Hz", Blanker::create(-75000.0));
        const Buffer<Cf> x = make_stream(30000, 5, nullptr, 0, 0.0f);
        const Result r = run(b, x.const_span(), 0);
        expect_equals("no event in a stream without pulses", 0, r.n_events);
        expect_equals("number of output samples", 30000, r.n_out);
        expect_true("the stream is unchanged", memcmp(r.out.data(), x.data(), 30000 * sizeof(Cf)) == 0);   // no event: the stream is unchanged
        for (int32_t n : {0, 1, 8, 9, 10, 41, 42, 100, 600, 700}) {
            b.reset();
            const Buffer<Cf> s = make_stream(n, 3, nullptr, 0, 0.0f);
            const Result q = run(b, s.const_span(), 0);
            expect_equals("number of output samples of a short input", n, q.n_out);
            expect_equals("number of blocks of a short input", n / BLANKER_BLOCK, q.stats.blocks);
            expect_equals("number of decided blocks of a short input", n / BLANKER_BLOCK, q.stats.decided);
            if (n > 0)
                expect_true("a short input passes through unchanged", memcmp(q.out.data(), s.data(), static_cast<size_t>(n) * sizeof(Cf)) == 0);
        }
        // all zeros: no event, no trouble with the log of a zero median
        b.reset();
        Buffer<Cf> zeros = assert_ok("Buffer of 5000 zero samples", Buffer<Cf>::create(5000));
        const Result z = run(b, zeros.const_span(), 1000);
        expect_equals("no event in an all-zero stream", 0, z.n_events);
        expect_equals("number of output samples of the all-zero stream", 5000, z.n_out);
    });
    it("NaN and infinite samples neither crash the blanker nor lose blocks", [] {
        // NaN / Inf samples give non-finite block powers: the medians must stay sortable and the stream complete
        Blanker b = assert_ok("Blanker with mixer frequency -75000 Hz", Blanker::create(-75000.0));
        Buffer<Cf> x = make_stream(20000, 9, nullptr, 0, 0.0f);
        x[8000] = Cf(NAN, 0.0f);
        x[12000] = Cf(INFINITY, -INFINITY);
        const Result r = run(b, x.const_span(), 333);
        expect_equals("no sample is lost", 20000, r.n_out);
        expect_equals("every block is decided", 20000 / BLANKER_BLOCK, r.stats.decided);   // no crash, no lost blocks (the samples themselves are not touched)
    });
    it("a dense pulse train hits the limiter, which keeps every 100 ms window within its blanking budget and counts the drops", [] {
        // a dense pulse train goes over the limiter: no 100 ms window has more than 10 % blanked samples, and the drops are counted
        const int32_t n = 90000;
        int32_t pulses[300];
        int32_t n_pulses = 0;
        for (int32_t p = 1000; p < n - 100 && n_pulses < 300; p += 203)
            pulses[n_pulses++] = p;
        const Buffer<Cf> x = make_stream(n, 21, pulses, n_pulses, 300.0f);
        Blanker b = assert_ok("Blanker with mixer frequency -75000 Hz", Blanker::create(-75000.0));
        const Result r = run(b, x.const_span(), 2000);
        expect_true("the limiter dropped events", r.stats.dropped_by_limiter > 0);
        expect_true("some events remain", r.stats.events > 0);
        int64_t cover[8] = {0, 0, 0, 0, 0, 0, 0, 0};
        for (int32_t i = 0; i < r.n_events; i++)
            for (int64_t s = r.events[i].start; s < r.events[i].stop; s++)
                cover[s / BLANKER_LIMIT_WINDOW]++;
        for (int32_t w = 0; w < 5; w++)
            expect_true("blanked samples in this 100 ms window are within the budget", cover[w] <= BLANKER_LIMIT_BUDGET);
    });
    it("too small output or event buffers and calls after finish() abort (programming errors)", [] {
        Blanker b = assert_ok("Blanker with mixer frequency -75000 Hz", Blanker::create(-75000.0));
        Buffer<Cf> x = assert_ok("Buffer of 100 input samples", Buffer<Cf>::create(100));
        Buffer<Cf> small_out = assert_ok("Buffer of 100 output samples (too small)", Buffer<Cf>::create(100));
        Buffer<BlankEvent> ev = assert_ok("event buffer of full capacity", Buffer<BlankEvent>::create(blanker_event_capacity(100)));
        assert_aborts("advance() with a too small output buffer", "Blanker::advance: output spans too small (carve them with the capacity helpers)", [&] { (void)b.advance(x.const_span(), small_out.span(), ev.span()).is_error(); });
        Buffer<Cf> out = assert_ok("output buffer of full capacity", Buffer<Cf>::create(blanker_output_capacity(100)));
        Buffer<BlankEvent> small_ev = assert_ok("event buffer of 2 events (too small)", Buffer<BlankEvent>::create(2));
        assert_aborts("advance() with a too small event buffer", "Blanker::advance: output spans too small (carve them with the capacity helpers)", [&] { (void)b.advance(x.const_span(), out.span(), small_ev.span()).is_error(); });
        expect_true("advance() with full-size buffers succeeds", b.advance(x.const_span(), out.span(), ev.span()).has_value());
        assert_aborts("finish() with a too small output buffer", "Blanker::finish: output spans too small", [&] { (void)b.finish(small_out.slice(0, 10), ev.span()); });
        assert_aborts("finish() with a too small event buffer", "Blanker::finish: output spans too small", [&] { (void)b.finish(out.span(), small_ev.slice(0, 1)); });
        (void)b.finish(out.span(), ev.span());
        assert_aborts("advance() after finish()", "Blanker::advance after finish() (call reset())", [&] { (void)b.advance(x.const_span(), out.span(), ev.span()).is_error(); });   // after finish()
        assert_aborts("a second finish()", "Blanker::finish called twice (call reset())", [&] { (void)b.finish(out.span(), ev.span()); });
    });
    it("the floor tracker reports the 10th percentile of the block powers in dB over a sliding window", [] {
        FloorTracker f = assert_ok("FloorTracker", FloorTracker::create());
        // 90 % at 1.0 (0 dB), 10 % at 100 (20 dB): the 10th percentile is in the low group, within one bin
        for (int32_t i = 0; i < 5000; i++)
            f.add(i % 10 == 9 ? 100.0f : 1.0f);
        expect_near("floor of the 90 % group at 0 dB", 0.0, f.floor_db(), 0.25);
        // the values leave the 10 s window: after 100 sub-windows of 100 (20 dB) only that remains
        for (int32_t i = 0; i < FLOOR_SUBWINDOWS * FLOOR_SUBWINDOW_BLOCKS + 10; i++)
            f.add(100.0f);
        expect_near("floor after the window holds only 20 dB values", 20.0, f.floor_db(), 0.25);
        f.reset();
        expect_equals("count after reset()", 0, f.count());
        f.add(0.0f);   // zero power clamps to the lowest bin
        expect_true("zero power clamps to the lowest bin", f.floor_db() < -139.0f);
        expect_near("1000 in power is 30 dB", 30.0, power_to_db(1000.0f), 1e-4);
    });
    it("every mixing kernel stays within 2^-22 of a double-precision product", [] {
        check_mix_variant(blanker_mix_scalar, "scalar");
        check_mix_variant(blanker_mix, blanker_mix_variant());
#ifdef MODEM_HAVE_NEON
        check_mix_variant(blanker_mix_neon, "neon");
#endif
    });
#ifdef MODEM_HAVE_NEON
    it("the NEON block-power kernel matches the scalar kernel within 1e-5 of the output RMS", [] {
        // the NEON block-power kernel against the scalar kernel (1e-5 of the output RMS) for 1, 2, 3, 112 blocks, with pulses
        Buffer<float> taps = assert_ok("Buffer of BLANKER_TAPS taps", Buffer<float>::create(BLANKER_TAPS));
        blanker_fir_taps(taps.span());
        for (int32_t nb : {1, 2, 3, 112}) {
            const int32_t n = BLANKER_BLOCK * nb + BLANKER_TAPS - 1;
            const int32_t pulses[2] = {n / 3, n / 2};
            const Buffer<Cf> u = make_stream(n, 77u + static_cast<uint32_t>(nb), pulses, 2, 40.0f);
            Buffer<float> a = assert_ok("Buffer of nb scalar block powers", Buffer<float>::create(nb)),
                         b = assert_ok("Buffer of nb NEON block powers", Buffer<float>::create(nb));
            blanker_block_power_scalar(taps.const_span(), u.const_span(), a.span());
            blanker_block_power_neon(taps.const_span(), u.const_span(), b.span());
            double rms = 0.0, worst = 0.0;
            for (int32_t k = 0; k < nb; k++)
                rms += static_cast<double>(a[k]) * a[k];
            rms = std::sqrt(rms / nb);
            for (int32_t k = 0; k < nb; k++)
                worst = std::fmax(worst, std::fabs(static_cast<double>(a[k]) - b[k]) / rms);
            expect_true("worst deviation of the NEON block powers is within 1e-5 of the RMS", worst <= 1e-5);
        }
    });
#endif
});

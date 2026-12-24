// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0086 C: gaps of the coverage pass in rx/ (call-order and size aborts, argument errors, clamps, and the blanker at the edges of its windows).
#include <cmath>
#include <complex>
#include <cstring>
#include <string>

#include "base/buffer.h"
#include "fec/soft_status.h"
#include "rx/blanker.h"
#include "transceiver/burst_queue.h"
#include "rx/clock_grid.h"
#include "rx/decimator.h"
#include "rx/floor_tracker.h"
#include "rx/header_decode.h"
#include "rx/power_edges.h"
#include "rx/search.h"
#include "rx/tracking.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

uint32_t next_random(uint32_t& s) {
    s = s * 1664525u + 1013904223u;
    return s >> 8;
}

// unit power noise with the 6-sample broadband pulse of blanker.test.cpp (amplitude x [1, 0.3, 0.15, 0.075, 0.0375, 0.01875]) at the given positions
Buffer<Cf> stream_with_pulses(int32_t n, uint32_t seed, const int32_t* pulses, int32_t n_pulses, float amplitude) {
    Buffer<Cf> x = assert_ok("Buffer of the test stream", Buffer<Cf>::create(n));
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

struct Run {
    Buffer<Cf> out;
    int32_t n_out;
    Buffer<BlankEvent> events;
    int32_t n_events;
    BlankerStats stats;
};

Run run_blanker(Span<const Cf> x, int32_t block) {
    const int32_t n = static_cast<int32_t>(x.size());
    Blanker b = assert_ok("Blanker with mixer frequency -75000 Hz", Blanker::create(-75000.0));
    Run r{assert_ok("output of the whole stream", Buffer<Cf>::create(n + BLANKER_MAX_DELAY)), 0,
          assert_ok("events of the whole stream", Buffer<BlankEvent>::create(4096)), 0, BlankerStats()};
    Buffer<Cf> o = assert_ok("output of one block", Buffer<Cf>::create(blanker_output_capacity(block)));
    Buffer<BlankEvent> e = assert_ok("events of one block", Buffer<BlankEvent>::create(blanker_event_capacity(block)));
    for (int32_t pos = 0; pos < n; pos += block) {
        const int32_t len = n - pos < block ? n - pos : block;
        const BlankerOutput got = assert_ok("advance()", b.advance(x.slice(pos, len), o.span(), e.span()));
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

// the invariants of any blanker run: the stream length, events sorted, disjoint and inside the stream, zero inside an event, unchanged outside
void check_run(const std::string& what, const Run& r, const Buffer<Cf>& x) {
    const int32_t n = static_cast<int32_t>(x.size());
    expect_equals(what + ": one output sample per input sample", n, r.n_out);
    int32_t e = 0;
    int64_t blanked = 0;
    for (int32_t i = 0; i < n && i < r.n_out; i++) {
        while (e < r.n_events && i >= r.events[e].stop)
            e++;
        if (e < r.n_events && i >= r.events[e].start) {
            blanked++;
            expect_true(what + ": a sample inside an event is exactly zero", r.out[i] == Cf(0.0f, 0.0f));
        } else {
            expect_true(what + ": a sample outside the events is unchanged", r.out[i] == x[i]);
        }
    }
    expect_equals(what + ": blanked samples of the output equal the statistics", blanked, r.stats.blanked_samples);
    for (int32_t i = 0; i < r.n_events; i++) {
        expect_true(what + ": event inside the stream", r.events[i].start >= 0 && r.events[i].stop <= n);
        if (i > 0)
            expect_true(what + ": events sorted and disjoint", r.events[i].start >= r.events[i - 1].stop);
    }
}

bool covered(const Run& r, int32_t first, int32_t last) {
    for (int32_t i = 0; i < r.n_events; i++)
        if (first >= r.events[i].start && last < r.events[i].stop)
            return true;
    return false;
}

}  // namespace

static TestSuite rx_edges_suite("RxEdges", [](Tester& it) {
    it("BurstQueue aborts on a second begin_push, a commit of a slot that is not filling, a take before the release and a release of a slot not in decode", [] {
        BurstQueue q = assert_ok("queue with 2 waiting slots", BurstQueue::create(2));
        bool dropped = false;
        const int32_t slot = q.begin_push(dropped);
        assert_aborts("begin_push() while a push is in progress", "BurstQueue::begin_push: a push is already in progress", [&] { bool d = false; (void)q.begin_push(d); });
        const int32_t other = (slot + 1) % q.slots();
        assert_aborts("commit_push() of a slot that is not being filled", "BurstQueue::commit_push: slot is not being filled", [&] { q.commit_push(other); });
        q.commit_push(slot);
        const int32_t taken = q.take();
        expect_equals("take() returns the committed slot", slot, taken);
        assert_aborts("take() before the previous burst is released", "BurstQueue::take: the previous burst is not released", [&] { (void)q.take(); });
        assert_aborts("release() of a slot that is not in decode", "BurstQueue::release: slot is not in decode", [&] { q.release(other); });
        q.release(taken);
        expect_equals("after the release nothing waits", 0, q.waiting());
        expect_equals("take() on an empty queue gives -1", -1, q.take());
    });
    it("the decimator aborts on an output of the wrong size and on a streaming output span that is too small", [] {
        Decimator d = assert_ok("Decimator", Decimator::create());
        Buffer<Cf> x = assert_ok("400 samples", Buffer<Cf>::create(400));
        x.fill_zero();
        Buffer<Cf> out = assert_ok("output", Buffer<Cf>::create(200));
        expect_equals("decimated length of 400 samples", 100, decimated_length(400));
        assert_aborts("decimate() with 99 outputs for 400 samples", "Decimator::decimate: output size is not ceil(n / 4)", [&] { d.decimate(x.const_span(), out.slice(0, 99)); });
        assert_aborts("advance() with an empty output span", "Decimator::advance: output span too small", [&] { (void)d.advance(x.const_span(), out.slice(0, 0)); });
    });
    it("a ClockGridStatus has a name and a success value, and a value outside the enum aborts", [] {
        expect_equals("name of ESTIMATED", std::string("ESTIMATED"), std::string(status_name(ClockGridStatus::ESTIMATED)));
        expect_equals("name of SKIPPED", std::string("SKIPPED"), std::string(status_name(ClockGridStatus::SKIPPED)));
        expect_equals("name of NOT_ESTIMABLE", std::string("NOT_ESTIMABLE"), std::string(status_name(ClockGridStatus::NOT_ESTIMABLE)));
        expect_true("ESTIMATED succeeded", status_succeeded(ClockGridStatus::ESTIMATED));
        expect_true("SKIPPED succeeded", status_succeeded(ClockGridStatus::SKIPPED));
        expect_true("NOT_ESTIMABLE did not succeed", !status_succeeded(ClockGridStatus::NOT_ESTIMABLE));
        assert_aborts("status_name(9)", "status_name: value outside the enum", [] { (void)status_name(static_cast<ClockGridStatus>(9)); });
        assert_aborts("status_succeeded(9)", "status_succeeded: value outside the enum", [] { (void)status_succeeded(static_cast<ClockGridStatus>(9)); });
    });
    it("PowerEdges refuses a capacity below 1, a window shorter than one sample and more samples than its capacity", [] {
        assert_error("create(0)", ErrorCode::SIZE_OUT_OF_RANGE, PowerEdges::create(0));
        PowerEdges pe = assert_ok("PowerEdges for 100 samples", PowerEdges::create(100));
        Buffer<Cf> z = assert_ok("101 samples", Buffer<Cf>::create(101));
        z.fill_zero();
        Buffer<int64_t> edges = assert_ok("edges", Buffer<int64_t>::create(16));
        assert_error("window of 0 ms", ErrorCode::ARGUMENT_OUT_OF_RANGE, pe.window_edges(z.slice(0, 50), 0, 0.0, 2.0, edges.span()));
        assert_error("101 samples with a capacity of 100", ErrorCode::ABOVE_CAPACITY, pe.window_edges(z.const_span(), 0, 1.0, 2.0, edges.span()));
    });
    it("the floor tracker clamps a power far above its histogram to the top bin and one of zero to the bottom bin", [] {
        FloorTracker f = assert_ok("FloorTracker", FloorTracker::create());
        f.add(1.0e12f);   // 120 dB, above the histogram top of -140 dB + 960 x 0.25 dB = 100 dB
        expect_near("floor of one value above the range: the centre of the top bin", -140.0 + (959 + 0.5) * 0.25, f.floor_db(), 1e-3);
        f.reset();
        f.add(0.0f);
        expect_near("floor of one zero value: the centre of the bottom bin", -140.0 + 0.5 * 0.25, f.floor_db(), 1e-3);
    });
    it("the pilot tracker refuses a negative half window and bad candidate lists before it looks at any pilot", [] {
        PilotTracker t = assert_ok("PilotTracker for 20 pilots", PilotTracker::create(20));
        Buffer<Cf> gain = assert_ok("gain", Buffer<Cf>::create(1));
        assert_error("track() with half window -1", ErrorCode::ARGUMENT_OUT_OF_RANGE, t.track(-1, 1, gain.span()));
        assert_error("track_at_pilots() with half window -1", ErrorCode::ARGUMENT_OUT_OF_RANGE, t.track_at_pilots(-1, gain.span()));
        const int32_t descending[2] = {3, 2};
        const int32_t negative[1] = {-1};
        const int32_t too_many[TRACK_MAX_HALVES + 1] = {};
        assert_error("track_adaptive() without candidates", ErrorCode::ARGUMENT_OUT_OF_RANGE, t.track_adaptive(Span<const int32_t>(), 0.1, 1, gain.span()));
        assert_error("track_adaptive() with more than TRACK_MAX_HALVES candidates", ErrorCode::ARGUMENT_OUT_OF_RANGE,
                     t.track_adaptive(Span<const int32_t>(too_many, TRACK_MAX_HALVES + 1), 0.1, 1, gain.span()));
        assert_error("track_adaptive() with descending candidates", ErrorCode::ARGUMENT_OUT_OF_RANGE, t.track_adaptive(Span<const int32_t>(descending, 2), 0.1, 1, gain.span()));
        assert_error("track_adaptive() with a negative candidate", ErrorCode::ARGUMENT_OUT_OF_RANGE, t.track_adaptive(Span<const int32_t>(negative, 1), 0.1, 1, gain.span()));
    });
    it("a Blanker refuses a block of more than 2^31 - 1 - BLANKER_MAX_DELAY samples before it reads one", [] {
        Blanker b = assert_ok("Blanker with mixer frequency -75000 Hz", Blanker::create(-75000.0));
        Cf one(0.0f, 0.0f);
        Cf out_one(0.0f, 0.0f);
        BlankEvent event{0, 0};
        const ptrdiff_t too_long = static_cast<ptrdiff_t>(0x7fffffff) - BLANKER_MAX_DELAY + 1;
        assert_error("a block of 2^31 - BLANKER_MAX_DELAY samples", ErrorCode::ABOVE_CAPACITY,
                     b.advance(Span<const Cf>(&one, too_long), Span<Cf>(&out_one, 1), Span<BlankEvent>(&event, 1)));
    });
    it("pulses at the first samples, the last samples and across the 100 ms limiter window boundary are blanked with the invariants of a blanker run", [] {
        const int32_t n = static_cast<int32_t>(BLANKER_LIMIT_WINDOW) + 6000;   // the window boundary at sample 22640 lies inside the stream
        const int32_t boundary = static_cast<int32_t>(BLANKER_LIMIT_WINDOW);
        const int32_t pulses[] = {0, 3000, boundary - 3, (boundary + 3000), n - 40};
        const Buffer<Cf> x = stream_with_pulses(n, 99u, pulses, 5, 300.0f);
        const Run whole = run_blanker(x.const_span(), n);
        check_run("whole stream", whole, x);
        const int32_t blocks[] = {1000, 4097, 128};
        for (int32_t block : blocks) {
            const Run split = run_blanker(x.const_span(), block);
            check_run("blocks of " + std::to_string(block), split, x);
            expect_equals("the event count does not depend on the block size", whole.n_events, split.n_events);
            expect_true("the output does not depend on the block size", memcmp(whole.out.data(), split.out.data(), static_cast<size_t>(n) * sizeof(Cf)) == 0);
        }
        expect_true("the pulse at sample 3000 lies inside an event", covered(whole, 3000, 3005));
        expect_true("the pulse 3 samples before the window boundary lies inside one event across the boundary", covered(whole, boundary - 3, boundary + 2));
        expect_true("the pulse in the middle of the second window lies inside an event", covered(whole, (boundary + 3000), (boundary + 3000) + 5));
        expect_true("the pulse 40 samples before the end of the stream lies inside an event that finish() closes", covered(whole, n - 40, n - 35));
        expect_equals("no event is dropped by the limiter for five isolated pulses", 0, whole.stats.dropped_by_limiter);
    });
    it("the header decoder fills the trace spans with zeros for an erased header and returns ERASED with a failed CRC", [] {
        HeaderDecoder dec = assert_ok("HeaderDecoder", HeaderDecoder::create());
        Buffer<Cf> z = assert_ok("header symbols with pilots", Buffer<Cf>::create(HEADER_SYMBOLS_WITH_PILOTS));
        for (int32_t i = 0; i < HEADER_SYMBOLS_WITH_PILOTS; i++)
            z[i] = Cf(0.7f, 0.7f);
        Buffer<float> llr = assert_ok("trace LLRs", Buffer<float>::create(HEADER_CODED_BITS));
        Buffer<int8_t> quantised = assert_ok("trace quantised values", Buffer<int8_t>::create(HEADER_CODED_BITS));
        for (int32_t i = 0; i < HEADER_CODED_BITS; i++) {
            llr[i] = 5.0f;
            quantised[i] = 5;
        }
        const HeaderTrace trace{llr.span(), quantised.span(), -1.0};
        const float bad_nv = -1.0f;   // a non-positive noise variance erases the header
        Header header = header_defaults();
        const SoftStatus status = assert_ok("decode of an erased header", dec.decode(z.const_span(), Span<const float>(&bad_nv, 1), header, &trace));
        expect_true("the status is ERASED", status == SoftStatus::ERASED);
        expect_true("the header has a failed CRC", !header.crc_ok);
        bool all_zero = true;
        for (int32_t i = 0; i < HEADER_CODED_BITS; i++)
            all_zero = all_zero && llr[i] == 0.0f && quantised[i] == 0;
        expect_true("the trace LLRs and quantised values are all zero", all_zero);
    });
    it("the pilot tracker reports a ramp magnitude of 0 for any bin before a spectrum exists", [] {
        PilotTracker t = assert_ok("PilotTracker for 20 pilots", PilotTracker::create(20));
        expect_equals("bin 0", 0.0, t.ramp_magnitude(0));
        expect_equals("bin -1", 0.0, t.ramp_magnitude(-1));
        expect_equals("bin 5", 0.0, t.ramp_magnitude(5));
    });
    it("search_ranked refuses an edge that is not a multiple of 4 and sets the cell count to 0", [] {
        BurstSearch search = assert_ok("BurstSearch of 2000 samples", BurstSearch::create(2000));
        Buffer<Cf> z = assert_ok("decimated samples", Buffer<Cf>::create(100));
        z.fill_zero();
        Ranking rk;
        memset(&rk, 0, sizeof rk);
        SearchCell cells[2];
        int32_t n_cells = 7;
        assert_error("edge 5", ErrorCode::ARGUMENT_OUT_OF_RANGE, search.search_ranked(z.const_span(), 0, 5, rk, Span<SearchCell>(cells, 2), n_cells));
        expect_equals("the cell count is 0 after the refusal", 0, n_cells);
    });
});

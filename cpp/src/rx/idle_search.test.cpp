// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/idle_search.h"

#include <cmath>
#include <cstring>

#include "base/buffer.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "tx/pulse.h"
#include "tx/sequences.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

int32_t count_of(ErrorOr<DetectResult>&& result) {
    expect_true("result.has_value()", result.has_value());
    return result.has_value() ? result.value().count : 0;
}

int32_t count_of(ErrorOr<WindowEdges>&& result) {
    expect_true("result.has_value()", result.has_value());
    return result.has_value() ? result.value().count : 0;
}

void fill_noise(Span<Cf> x, uint32_t seed, float amp) {
    uint32_t s = seed;
    for (ptrdiff_t i = 0; i < x.size(); i++) {
        s = s * 1664525u + 1013904223u;
        const float re = static_cast<float>(static_cast<int32_t>(s)) / 2147483648.0f;
        s = s * 1664525u + 1013904223u;
        x[i] = Cf(re * amp, amp * static_cast<float>(static_cast<int32_t>(s)) / 2147483648.0f);
    }
}

// loud preamble burst on noise: the power edge exists (the preamble alone is 560 samples, the window 452)
void add_preamble(Span<Cf> z, int32_t first, float amp) {
    Buffer<Cf> pre = assert_ok("Buffer of the preamble symbols", Buffer<Cf>::create(PREAMBLE_LEN));
    assert_true("frank(8, pre.span()).has_value()", frank(8, pre.span()).has_value());
    Buffer<float> h = assert_ok("Buffer of 129 RRC taps", Buffer<float>::create(129));
    assert_true("rrc_taps(RRC_ALPHA, 8, RRC_SPAN, 0.0, h.span()).has_value()", rrc_taps(RRC_ALPHA, 8, RRC_SPAN, 0.0, h.span()).has_value());
    for (int32_t k = 0; k < PREAMBLE_LEN; k++)
        for (int32_t u = 0; u < 129; u++) {
            const int32_t idx = first + 8 * k + u - 64;
            if (idx >= 0 && idx < z.size())
                z[idx] += amp * h[u] * pre[k];
        }
}

}  // namespace

static TestSuite idle_search_suite("IdleSearch", [](Tester& it) {
    it("silence finds nothing, the gate Off equals the plain burst search and the gates B and D keep the burst", [] {
        const int32_t n = 9000;
        Buffer<Cf> z = assert_ok("Buffer of n samples", Buffer<Cf>::create(n));
        IdleSearch idle = assert_ok("IdleSearch with the gate B", IdleSearch::create(n, IdleGateKind::B));
        Buffer<SearchCandidate> out = assert_ok("Buffer of 8 candidates", Buffer<SearchCandidate>::create(8));
        auto d = idle.detect(z.const_span(), 0, out.span());
        expect_true("d.has_value() && d.value().count == 0", d.has_value() && d.value().count == 0);
        expect_true("silence drops nothing", d.has_value() && !d.value().dropped());
        expect_equals("idle.counters().edges", 0, idle.counters().edges);
        // gate off = BurstSearch::detect, on noise with edges (steps of amplitude) and with a burst
        fill_noise(z.span(), 21, 0.5f);
        for (int32_t i = 3000; i < 5200; i++)
            z[i] *= 3.0f;
        add_preamble(z.span(), 6600, 4.0f);
        BurstSearch plain = assert_ok("BurstSearch (ungated reference)", BurstSearch::create(n));
        Buffer<SearchCandidate> ref = assert_ok("Buffer of 8 candidates", Buffer<SearchCandidate>::create(8));
        const int32_t n_ref = count_of(plain.detect(z.const_span(), 0, ref.span()));
        idle.set_gate(IdleGateKind::Off);
        idle.reset_counters();
        const int32_t n_off = count_of(idle.detect(z.const_span(), 0, out.span()));
        expect_equals("n_off", n_ref, n_off);
        expect_true("n_ref >= 1", n_ref >= 1);
        for (int32_t i = 0; i < n_ref && i < n_off; i++) {
            expect_equals("out[i].edge", ref[i].edge, out[i].edge);
            expect_equals("out[i].n_cells", ref[i].n_cells, out[i].n_cells);
            for (int32_t k = 0; k < ref[i].n_cells; k++) {
                expect_equals("out[i].cells[k].n0", ref[i].cells[k].n0, out[i].cells[k].n0);
                expect_true("out[i].cells[k].rho == ref[i].cells[k].rho", out[i].cells[k].rho == ref[i].cells[k].rho);
                expect_true("out[i].cells[k].cfo_hz == ref[i].cells[k].cfo_hz", out[i].cells[k].cfo_hz == ref[i].cells[k].cfo_hz);
            }
        }
        expect_equals("idle.counters().gate_evaluations", 0, idle.counters().gate_evaluations);
        expect_equals("with the gate off every ranked edge is searched", idle.counters().ranked, idle.counters().searches);
        // gates B and D: the burst is still found (stat of a clean burst is near 1), searches never exceed the ungated ones
        const int64_t searches_off = idle.counters().searches;
        const IdleGateKind kinds[] = {IdleGateKind::B, IdleGateKind::D};
        for (IdleGateKind kind : kinds) {
            idle.set_gate(kind);
            idle.reset_counters();
            const int32_t n_g = count_of(idle.detect(z.const_span(), 0, out.span()));
            expect_equals("n_g", n_ref, n_g);
            expect_true("idle.counters().searches <= searches_off", idle.counters().searches <= searches_off);
            expect_equals("idle.counters().gate_evaluations", idle.counters().gate_passes + (idle.counters().ranked - idle.counters().searches), idle.counters().gate_evaluations);
            if (n_g == n_ref && n_g > 0) {
                expect_equals("out[n_g - 1].cells[0].n0", ref[n_ref - 1].cells[0].n0, out[n_g - 1].cells[0].n0);
                expect_true("out[n_g - 1].cells[0].rho == ref[n_ref - 1].cells[0].rho", out[n_g - 1].cells[0].rho == ref[n_ref - 1].cells[0].rho);   // the search after the gate is the same code on the same data
            }
        }
    });
    it("an output list or edge list that is too small drops the surplus, counts it and reports no error", [] {
        const int32_t n = 9000;
        Buffer<Cf> z = assert_ok("Buffer of n samples", Buffer<Cf>::create(n));
        fill_noise(z.span(), 21, 0.5f);
        for (int32_t i = 3000; i < 5200; i++)
            z[i] *= 3.0f;
        add_preamble(z.span(), 6600, 4.0f);
        IdleSearch idle = assert_ok("IdleSearch with the gate Off", IdleSearch::create(n, IdleGateKind::Off));
        Buffer<SearchCandidate> out = assert_ok("Buffer of 8 candidates", Buffer<SearchCandidate>::create(8));
        const DetectResult full = assert_ok("detect with room", idle.detect(z.const_span(), 0, out.span()));
        expect_true("the burst is found", full.count >= 1);
        expect_equals("nothing is dropped with room", 0, full.candidates_dropped + full.edges_dropped);
        idle.reset_counters();
        const DetectResult none = assert_ok("detect without room for a candidate", idle.detect(z.const_span(), 0, out.span().slice(0, 0)));
        expect_equals("no candidate is written", 0, none.count);
        expect_true("every candidate that was found is counted as dropped", none.candidates_dropped >= full.count);
        expect_true("dropped() is true", none.dropped());
        expect_equals("the counter of dropped candidates", none.candidates_dropped, idle.counters().candidates_dropped);
        Buffer<int64_t> edges = assert_ok("Buffer of 40 edges", Buffer<int64_t>::create(40));
        const WindowEdges all = assert_ok("window_edges with room", idle.search().window_edges(z.const_span(), 0, edges.span()));
        expect_true("the stream has edges", all.count >= 1);
        const WindowEdges cut = assert_ok("window_edges with room for one edge", idle.search().window_edges(z.const_span(), 0, edges.span().slice(0, 1)));
        expect_equals("one edge is written", 1, cut.count);
        expect_equals("the surplus edges are counted", all.count - 1, cut.dropped);
    });
    it("the gate drops a noise edge, passes a burst edge and lets edges near the stream end through", [] {
        // the gate decision of one edge: noise edge below the threshold is dropped, a burst edge passes, near the ends the edge is let through
        const int32_t n = 9000;
        Buffer<Cf> z = assert_ok("Buffer of n samples", Buffer<Cf>::create(n));
        fill_noise(z.span(), 4, 0.5f);
        add_preamble(z.span(), 6600, 4.0f);
        IdleSearch idle = assert_ok("IdleSearch with the gate B", IdleSearch::create(n, IdleGateKind::B));
        Buffer<int64_t> edges = assert_ok("Buffer of 40 edges", Buffer<int64_t>::create(40));
        const int32_t n_edges = count_of(idle.search().window_edges(z.const_span(), 0, edges.span()));
        expect_true("n_edges >= 1", n_edges >= 1);
        SearchCell cells[SEARCH_MAX_CELLS];
        int32_t nc = 0;
        IdleEdgeInfo info;
        bool found_burst = false;
        for (int32_t i = 0; i < n_edges; i++) {
            auto r = idle.search_edge(z.const_span(), 0, edges[i], Span<SearchCell>(cells, SEARCH_MAX_CELLS), nc, info);
            expect_true("r.has_value()", r.has_value());
            expect_true("info.threshold == IDLE_GATE_THRESHOLD_B", info.threshold == IDLE_GATE_THRESHOLD_B);
            if (info.ranked && info.has_stat) {
                expect_true("info.gated == (info.stat < IDLE_GATE_THRESHOLD_B)", info.gated == (info.stat < IDLE_GATE_THRESHOLD_B));
                expect_true("!info.gated || (r.has_value() && !r.value())", !info.gated || (r.has_value() && !r.value()));   // gated: None
                if (!info.gated && nc > 0 && cells[0].rho > 0.5)
                    found_burst = true;
            }
        }
        expect_true("found_burst", found_burst);
        // an edge near the stream start: no ranking (None), no counter change for the gate
        idle.reset_counters();
        auto none = idle.search_edge(z.const_span(), 0, 4 * 100, Span<SearchCell>(cells, SEARCH_MAX_CELLS), nc, info);
        expect_true("none.has_value() && !none.value()", none.has_value() && !none.value());
        expect_true("!info.ranked && !info.has_stat", !info.ranked && !info.has_stat);
        // edge that is not a multiple of 4
        expect_true("idle.search_edge(z.const_span(), 0, 4 * 2000 + 2, Span<SearchCell>(cells, SEARCH_MAX_CELLS), nc, info).is_error()", idle.search_edge(z.const_span(), 0, 4 * 2000 + 2, Span<SearchCell>(cells, SEARCH_MAX_CELLS), nc, info).is_error());
        // between the ranking limit (512 samples behind the edge) and the gate's (c + 1049 = e + 1113 samples): the gate lets the edge through
        Buffer<Cf> shortz = assert_ok("Buffer of 3600 samples", Buffer<Cf>::create(3600));
        fill_noise(shortz.span(), 5, 0.5f);
        idle.reset_counters();
        auto cut = idle.search_edge(shortz.const_span(), 0, 4 * 3000, Span<SearchCell>(cells, SEARCH_MAX_CELLS), nc, info);   // e = 3000: 600 samples left (>= 512): ranked; gate needs 3000 + 64 + 545 > 3600
        assert_true("cut.has_value()", cut.has_value());
        expect_true("info.ranked && !info.has_stat && !info.gated", info.ranked && !info.has_stat && !info.gated);
        expect_equals("idle.counters().searches", 1, idle.counters().searches);
        expect_true("!cut.value() || nc == 0", !cut.value() || nc == 0);   // the full search has no map either: None
    });
    it("NaN and infinite samples give a result or an error and never a crash", [] {
        const int32_t n = 6000;
        Buffer<Cf> z = assert_ok("Buffer of n samples", Buffer<Cf>::create(n));
        for (int32_t i = 0; i < n; i++)
            z[i] = (i % 97 == 0) ? Cf(NAN, 1.0f) : (i % 89 == 0 ? Cf(INFINITY, 0.0f) : Cf(0.3f, -0.2f));
        IdleSearch idle = assert_ok("IdleSearch with the gate B", IdleSearch::create(n, IdleGateKind::B));
        Buffer<SearchCandidate> out = assert_ok("Buffer of 16 candidates", Buffer<SearchCandidate>::create(16));
        auto d = idle.detect(z.const_span(), 0, out.span());
        expect_true("d.has_value() || d.is_error()", d.has_value() || d.is_error());
        expect_true("IdleSearch::create(2000, IdleGateKind::Off).has_value()", IdleSearch::create(2000, IdleGateKind::Off).has_value());
    });
});

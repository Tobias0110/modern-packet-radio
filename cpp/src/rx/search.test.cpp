// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/search.h"

#include <cmath>
#include <utility>

#include "base/buffer.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

SearchCandidate candidate(int64_t edge, int64_t n0, double rho) {
    SearchCandidate c;
    c.edge = edge;
    c.n_cells = 1;
    c.cells[0].n0 = n0;
    c.cells[0].cfo_hz = 0.0;
    c.cells[0].rho = rho;
    return c;
}

}  // namespace

static TestSuite search_suite("Search", [](Tester& it) {
    it("a candidate close to the last one replaces it only with a higher rho", [] {
        // rx_v1_search.detect merge rule: a candidate within 2048 samples of the previous one replaces it only with a higher rho
        SearchCandidate store[4];
        Span<SearchCandidate> list(store, 4);
        int32_t n = BurstSearch::merge_candidate(list, 0, candidate(1, 10000, 0.5));
        expect_equals("number of candidates", 1, n);
        n = BurstSearch::merge_candidate(list, n, candidate(2, 11000, 0.4));   // close, lower: dropped
        expect_equals("number of candidates", 1, n);
        expect_equals("list[0].edge", 1, list[0].edge);
        n = BurstSearch::merge_candidate(list, n, candidate(3, 11500, 0.5));   // close, equal: the previous stays (>=)
        expect_equals("number of candidates", 1, n);
        expect_equals("list[0].edge", 1, list[0].edge);
        n = BurstSearch::merge_candidate(list, n, candidate(4, 11999, 0.6));   // close, higher: replaces
        expect_equals("number of candidates", 1, n);
        expect_equals("list[0].edge", 4, list[0].edge);
        n = BurstSearch::merge_candidate(list, n, candidate(5, 11999 + 2048, 0.1));   // distance exactly 2048: a new candidate
        expect_equals("number of candidates", 2, n);
        n = BurstSearch::merge_candidate(list, n, candidate(6, 11999 - 100, 0.9));   // compared with the LAST entry only (distance 2148)
        expect_equals("number of candidates", 3, n);
        n = BurstSearch::merge_candidate(list, n, candidate(7, 11999 - 100 + 2047, 0.95));   // 2047 from the last: replaces it
        expect_equals("number of candidates", 3, n);
        expect_equals("list[2].edge", 7, list[2].edge);
    });
    it("bad edges and over-long input are refused, silence finds nothing and the band weights sum to one", [] {
        BurstSearch search = assert_ok("BurstSearch of 2000 samples", BurstSearch::create(2000));
        Buffer<Cf> z = assert_ok("Buffer of 2000 samples", Buffer<Cf>::create(2000));
        SearchCell cells[SEARCH_MAX_CELLS];
        int32_t n = 0;
        expect_true("search.search_edge(z.const_span(), 0, 1002, Span<SearchCell>(cells, SEARCH_MAX_CELLS), n).is_error()", search.search_edge(z.const_span(), 0, 1002, Span<SearchCell>(cells, SEARCH_MAX_CELLS), n).is_error());   // not a multiple of 4
        auto none = search.search_edge(z.const_span(), 0, 400, Span<SearchCell>(cells, SEARCH_MAX_CELLS), n);          // too close to the stream start: None
        expect_true("none.has_value() && !none.value()", none.has_value() && !none.value());
        Buffer<Cf> too_long = assert_ok("Buffer of 2001 samples", Buffer<Cf>::create(2001));
        Buffer<int64_t> edges = assert_ok("Buffer of 8 edges", Buffer<int64_t>::create(8));
        expect_true("search.window_edges(too_long.const_span(), 0, edges.span()).is_error()", search.window_edges(too_long.const_span(), 0, edges.span()).is_error());
        // silence: no edges, no candidates (the epsilon floor keeps 0 / 0 away)
        Buffer<SearchCandidate> out = assert_ok("Buffer of 4 candidates", Buffer<SearchCandidate>::create(4));
        auto d = search.detect(z.const_span(), 0, out.span());
        expect_true("d.has_value() && d.value().count == 0 && !d.value().dropped()", d.has_value() && d.value().count == 0 && !d.value().dropped());
        // band weights are normalised
        for (int32_t h = 0; h < SEARCH_HYPS; h++) {
            double sum = 0.0;
            for (int32_t k = 0; k < SEARCH_NPSD; k++)
                sum += search.band_weights()[h * SEARCH_NPSD + k];
            expect_near("band weights of the hypothesis sum to one", 1.0, sum, 1e-5);
        }
    });
    it("NaN and infinite samples give a result or an error and never a crash", [] {
        // NaN and infinite samples must not crash or hang (hostile input, porting guide 8, item 5 (hardening)); the result is unspecified but bounded
        BurstSearch search = assert_ok("BurstSearch of 4000 samples", BurstSearch::create(4000));
        Buffer<Cf> z = assert_ok("Buffer of 4000 samples", Buffer<Cf>::create(4000));
        for (int32_t i = 0; i < 4000; i++)
            z[i] = (i % 97 == 0) ? Cf(NAN, 1.0f) : (i % 89 == 0 ? Cf(INFINITY, 0.0f) : Cf(0.3f, -0.2f));
        Buffer<SearchCandidate> out = assert_ok("Buffer of 16 candidates", Buffer<SearchCandidate>::create(16));
        auto d = search.detect(z.const_span(), 0, out.span());
        expect_true("d.has_value() || d.is_error()", d.has_value() || d.is_error());
    });
    it("hypotheses writes up to three indices and a smaller output span is a programming error", [] {
        Ranking rk;
        for (int32_t k = 0; k < SEARCH_HYPS; k++) {
            rk.order[k] = k;
            rk.score[k] = 1.0 - 0.1 * k;
        }
        rk.band = 5;
        int32_t out[3] = {-1, -1, -1};
        expect_equals("number of hypotheses", 3, BurstSearch::hypotheses(rk, Span<int32_t>(out, 3)));
        expect_equals("first", 0, out[0]);
        expect_equals("second", 1, out[1]);
        expect_equals("band", 5, out[2]);
        int32_t small[2] = {0, 0};
        assert_aborts("hypotheses into a span of 2", "BurstSearch::hypotheses: output span smaller than 3", [&] { (void)BurstSearch::hypotheses(rk, Span<int32_t>(small, 2)); });
    });
});

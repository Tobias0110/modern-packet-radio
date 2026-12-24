// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// kind "clock_grid" of cpp/tests/vectors/clock_grid.json (tools/gen_cpp_clock_vectors.py, task 0075 item 3b). Test code only.
#include "clock_grid_vectors.h"

#include <cmath>
#include <complex>
#include <cstdio>
#include <cstring>

#include "base/buffer.h"
#include "modem_constants.h"
#include "rx/clock_grid.h"
#include "test_framework.h"
#include "../tools/tie_rule.h"

using namespace test_framework;

namespace modem_test {

using modem::Buffer;
using modem::ClockGrid;
using modem::ClockGridBurst;
using modem::ClockGridResult;
using modem::Span;
typedef std::complex<float> Cf;

namespace {

const double COST_BOUND = 1e-5;       // relative
const double PPM_BOUND = 0.05;        // without a tie
const double PPM_TIE_BOUND = 7.5;     // half a grid step with a tie
const double COST_TIE_EXTRA = 2e-6;   // float32 error of the costs (measured worst 2e-6 relative): added to the 1e-6 of the tie rule
const double REAL_BOUND = 0.5;        // stage vectors (bursts.json rx_tolerances sfo_ppm)

double rel(double a, double b) {
    const double m = std::fmax(std::fabs(a), std::fabs(b));
    return m > 0.0 ? std::fabs(a - b) / m : 0.0;
}

// Runs one burst through begin / advance (blocks of `block` samples, 0 = one call) / finish.
bool run(ClockGrid& grid, const ClockGridBurst& burst, Buffer<Cf>& stream, int32_t block, ClockGridResult& out) {
    if (grid.begin(burst).is_error())
        return false;
    const int32_t n = static_cast<int32_t>(stream.size());
    if (block == 0)
        block = n > 0 ? n : 1;
    for (int32_t at = 0; at < n; at += block) {
        const int32_t k = (n - at < block) ? n - at : block;
        if (grid.advance(stream.slice(at, k)).is_error())
            return false;
    }
    auto r = grid.finish();
    if (r.is_error()) {
        fprintf(stderr, "    clock_grid finish: %s\n", r.error().message().chars());
        return false;
    }
    out = r.value();
    return true;
}

}  // namespace

void check_clock_grid(const JsonValue& root, const char* path) {
    const char* slash = strrchr(path, '/');   // the side file sits next to the json
    const int32_t dir_length = slash == nullptr ? 0 : static_cast<int32_t>(slash - path + 1);
    const auto blob = assert_ok("read the side file of the vector file",
                                read_file(String::format("%.*s%s", dir_length, path, root.get("file").as_string().chars()).chars(), false));
    const uint8_t* raw = blob.data();
    const int32_t n_blob = static_cast<int32_t>(blob.size() / 2);   // int16 values

    const JsonValue cases = root.get("cases");
    int32_t max_samples = 1, max_pilots = 1;
    for (int32_t i = 0; i < cases.count(); i++) {
        const JsonValue c = cases.at(i);
        max_samples = c.get("count").as_int() > max_samples ? c.get("count").as_int() : max_samples;
        max_pilots = c.get("pilots").count() > max_pilots ? c.get("pilots").count() : max_pilots;
    }
    ClockGrid grid = assert_ok("ClockGrid", ClockGrid::create(max_samples, max_pilots));

    double worst_cost = 0.0, worst_ppm = 0.0, worst_ppm_tie = 0.0, worst_pick = 0.0, worst_real = 0.0;
    long n_cases = 0, n_skipped = 0, n_exact_best = 0;
    modem_tool::TieCounter ties;
    for (int32_t i = 0; i < cases.count(); i++) {
        const JsonValue c = cases.at(i);
        const int32_t npil = c.get("pilots").count();
        Buffer<int32_t> pil = assert_ok("Buffer for the pilot positions", Buffer<int32_t>::create(npil > 0 ? npil : 1));
        for (int32_t k = 0; k < npil; k++)
            pil[k] = c.get("pilots").at(k).as_int();
        const ClockGridBurst burst{c.get("p0").as_number(), static_cast<int32_t>(c.get("sps").as_int()), static_cast<int32_t>(c.get("half").as_int()),
                                   static_cast<int32_t>(c.get("bits_per_symbol").as_int()), Span<const int32_t>(pil.data(), npil)};
        const int32_t count = c.get("count").as_int(), offset = c.get("offset").as_int();
        const float scale = static_cast<float>(c.get("scale").as_number());
        expect_true("the side file holds the samples of the case", 2 * (offset + count) <= n_blob);
        Buffer<Cf> stream = assert_ok("Buffer for the samples of the case", Buffer<Cf>::create(count > 0 ? count : 1));
        for (int32_t k = 0; k < count && 2 * (offset + count) <= n_blob; k++) {
            int16_t q[2];
            memcpy(q, raw + 4 * static_cast<ptrdiff_t>(offset + k), 4);   // little-endian host (x86, ARM)
            stream[k] = Cf(static_cast<float>(q[0]) * scale, static_cast<float>(q[1]) * scale);
        }
        ClockGridResult got = {modem::ClockGridStatus::SKIPPED, 0.0, 0, 0};
        expect_true("the burst runs through begin, advance and finish in one call", run(grid, burst, stream, 0, got));
        n_cases++;
        const double want_ppm = c.get("ppm").as_number();
        if (c.get("evaluations").as_int() == 0) {   // the skip rule
            expect_equals("evaluations of a burst with too few pilots", 0, got.evaluations);
            expect_true("ppm of a burst with too few pilots is 0", got.ppm == 0.0);
            expect_equals("best grid point of a burst with too few pilots", -1, got.best);
            expect_equals("number of costs of a burst with too few pilots", 0, grid.costs().size());
            n_skipped++;
            continue;
        }
        // the costs and the pick
        double py_costs[modem::CLOCK_GRID_POINTS];
        const JsonValue pc = c.get("costs");
        assert_equals("the vector holds one cost per grid point", modem::CLOCK_GRID_POINTS, pc.count());
        for (int32_t k = 0; k < modem::CLOCK_GRID_POINTS; k++)
            py_costs[k] = pc.at(k).as_number();
        assert_equals("number of costs of the grid", modem::CLOCK_GRID_POINTS, grid.costs().size());
        for (int32_t k = 0; k < modem::CLOCK_GRID_POINTS; k++) {
            const double r = rel(grid.costs()[k], py_costs[k]);
            expect_true("cost of the grid point agrees with the Python cost within the bound", r <= COST_BOUND);
            worst_cost = std::fmax(worst_cost, r);
        }
        const ClockGridResult pick = modem::clock_grid_pick(Span<const double>(py_costs, modem::CLOCK_GRID_POINTS));
        expect_equals("grid point picked from the Python costs", c.get("best").as_int(), pick.best);
        expect_near("ppm picked from the Python costs", want_ppm, pick.ppm, 1e-6);   // the Python value is stored with 9 digits
        worst_pick = std::fmax(worst_pick, std::fabs(pick.ppm - want_ppm));
        expect_equals("evaluations of a burst with enough pilots", modem::CLOCK_GRID_POINTS, got.evaluations);
        const bool same = modem_tool::classify_clock_grid_argmin(got.best, c.get("best").as_int(), Span<const double>(py_costs, modem::CLOCK_GRID_POINTS), COST_TIE_EXTRA, ties);
        if (got.best == c.get("best").as_int())
            n_exact_best++;
        expect_true("the argmin is the Python argmin or a tie within the rule", same);
        const double err = std::fabs(got.ppm - want_ppm);
        if (got.best == c.get("best").as_int()) {
            expect_true("ppm agrees with the Python ppm within the bound", err <= PPM_BOUND);
            worst_ppm = std::fmax(worst_ppm, err);
        } else {
            expect_true("ppm of an argmin tie is within half a grid step of the Python ppm", err <= PPM_TIE_BOUND);
            worst_ppm_tie = std::fmax(worst_ppm_tie, err);
        }
        if (c.get("group").as_string().equals(String::from_literal("real"))) {
            const double e = std::fabs(got.ppm - c.get("stored_ppm").as_number());
            expect_true("ppm of the real burst is within the stored bound of the stored ppm", e <= c.get("stored_bound").as_number());
            expect_true("ppm of the real burst is within REAL_BOUND of the stored ppm", e <= REAL_BOUND);
            worst_real = std::fmax(worst_real, e);
        }
        // splits: 1000-sample blocks (all cases), 1-sample blocks (the real burst and the first synthetic case)
        ClockGridResult split = {modem::ClockGridStatus::SKIPPED, 0.0, 0, 0};
        double whole[modem::CLOCK_GRID_POINTS];
        for (int32_t k = 0; k < modem::CLOCK_GRID_POINTS; k++)
            whole[k] = grid.costs()[k];
        expect_true("the burst runs in blocks of 1000 samples", run(grid, burst, stream, 1000, split));
        expect_true("a split run gives the same ppm and best grid point", memcmp(&split.ppm, &got.ppm, sizeof(double)) == 0 && split.best == got.best);
        expect_true("a split run gives the same costs", memcmp(whole, grid.costs().data(), sizeof(whole)) == 0);
        if (count <= 2500) {
            expect_true("the burst runs in blocks of 1 sample", run(grid, burst, stream, 1, split));
            expect_true("a split run gives the same ppm and best grid point", memcmp(&split.ppm, &got.ppm, sizeof(double)) == 0 && split.best == got.best);
            expect_true("a split run gives the same costs", memcmp(whole, grid.costs().data(), sizeof(whole)) == 0);
        }
    }
    {   // the rule itself on synthetic costs: a neighbour within the bound is a tie, a distant one or a jump by 2 is a FAIL
        modem_tool::TieCounter t;
        double c[modem::CLOCK_GRID_POINTS];
        for (int32_t k = 0; k < modem::CLOCK_GRID_POINTS; k++)
            c[k] = 10.0 + k;
        c[4] = 1.0;
        c[5] = 1.0 + 1e-7;
        expect_true("a neighbour within the bound is a tie", modem_tool::classify_clock_grid_argmin(5, 4, Span<const double>(c, modem::CLOCK_GRID_POINTS), COST_TIE_EXTRA, t));
        expect_true("the same argmin is no problem", modem_tool::classify_clock_grid_argmin(4, 4, Span<const double>(c, modem::CLOCK_GRID_POINTS), COST_TIE_EXTRA, t));
        expect_true("a distant neighbour is a failure", !modem_tool::classify_clock_grid_argmin(3, 4, Span<const double>(c, modem::CLOCK_GRID_POINTS), COST_TIE_EXTRA, t));
        expect_true("a jump by 2 grid points is a failure", !modem_tool::classify_clock_grid_argmin(6, 4, Span<const double>(c, modem::CLOCK_GRID_POINTS), COST_TIE_EXTRA, t));
        expect_equals("number of ties counted by the rule", 1, t.ties);
        expect_equals("number of failures counted by the rule", 2, t.fails);
    }
    printf("    %s clock_grid: %ld cases (%ld skipped for fewer than %d pilots); costs %.2e relative (bound %.0e); pick on the Python costs %.1e ppm; estimate %.3e ppm "
           "(bound %.2f), %.3f ppm in the %ld argmin ties (bound %.1f); real burst %.4f ppm from the stored value (bound %.1f); argmin identical in %ld, ties (cpp/tools/tie_rule.h "
           "clock_grid_argmin) %ld (max relative %.2e), failures %ld; splits 1000 and 1 identical\n",
           path, n_cases, n_skipped, RX_SFO_MIN_PILOTS, worst_cost, COST_BOUND, worst_pick, worst_ppm, PPM_BOUND, worst_ppm_tie, ties.ties, PPM_TIE_BOUND, worst_real,
           REAL_BOUND, n_exact_best, ties.ties, ties.max_rel, ties.fails);
}

}  // namespace modem_test

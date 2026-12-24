// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Unit tests of the V3b equaliser (rx/v3b.h) and of its place in the demodulator (task 0091 V): statuses, aborts, a hand-made burst whose taps vary linearly in
// time (recovered), a burst without pilots, a non-finite input (the demodulator tests of V3b off and on are in rx/demodulator.test.cpp). The comparison with the Python numbers is kind "v3b" of tests/vectors.test.cpp (cpp/tests/vectors/v3b.json).
#include "rx/v3b.h"

#include <cmath>
#include <cstring>
#include <limits>

#include "base/buffer.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "tx/sequences.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;
typedef std::complex<double> Cd;

const int32_t STRIDE = 9;

uint32_t next_random(uint32_t& s) {
    s ^= s << 13;
    s ^= s >> 17;
    s ^= s << 5;
    return s;
}

double uniform(uint32_t& s) { return static_cast<double>(static_cast<int32_t>(next_random(s))) / 2147483648.0; }

// A burst of `block` payload rows with pilots every 16 rows: the regressors are random, the received value is the regressor times a tap vector that moves linearly
// from w_begin to w_end over the burst (noiseless), the known symbols are what the taps would have to produce.
struct Synthetic {
    Synthetic(int32_t block_rows, int32_t pilot_count)
        : block(block_rows), npil(pilot_count), R(assert_ok("rows", Buffer<Cf>::create(static_cast<ptrdiff_t>(TRAIN_LEN + block_rows) * STRIDE))),
          known(assert_ok("known rows", Buffer<Cf>::create(static_cast<ptrdiff_t>(TRAIN_LEN + pilot_count) * STRIDE))),
          training(assert_ok("training", Buffer<Cf>::create(TRAIN_LEN))), ref(assert_ok("ref", Buffer<Cf>::create(pilot_count > 0 ? pilot_count : 1))),
          pil(assert_ok("pil", Buffer<int32_t>::create(pilot_count > 0 ? pilot_count : 1))), wref(assert_ok("wref", Buffer<Cd>::create(STRIDE))),
          truth(assert_ok("truth", Buffer<Cd>::create(block_rows))) {}
    int32_t block, npil;
    Buffer<Cf> R, known, training, ref;
    Buffer<int32_t> pil;
    Buffer<Cd> wref, truth;
};

void fill(Synthetic& b, uint32_t seed, double drift) {
    uint32_t s = seed;
    for (ptrdiff_t i = 0; i < b.R.size(); i++)
        b.R[i] = Cf(static_cast<float>(uniform(s)), static_cast<float>(uniform(s)));
    const int32_t rows = TRAIN_LEN + b.block;
    // taps at row i: w0 + drift (i / rows) w1 on every column (a gain that moves)
    auto taps = [&](int32_t i, int32_t c) { return Cd(0.3 / (1.0 + c), 0.1) + drift * (static_cast<double>(i) / rows) * Cd(0.05, -0.05) / (1.0 + c); };
    auto received = [&](int32_t i) {
        Cd z(0.0, 0.0);
        for (int32_t c = 0; c < STRIDE; c++)
            z += Cd(b.R[static_cast<ptrdiff_t>(i) * STRIDE + c].real(), b.R[static_cast<ptrdiff_t>(i) * STRIDE + c].imag()) * taps(i, c);
        return z;
    };
    // the known symbols are the unit-gain symbols: the regressors' product with the taps IS the symbol, so the "equaliser" is the identity of the channel
    for (int32_t i = 0; i < TRAIN_LEN; i++) {
        const Cd z = received(i);
        b.training[i] = Cf(static_cast<float>(z.real()), static_cast<float>(z.imag()));
    }
    int32_t k = 0;
    for (int32_t i = 0; i < b.block && k < b.npil; i += 16) {
        b.pil[k] = i;
        const Cd z = received(TRAIN_LEN + i);
        b.ref[k] = Cf(static_cast<float>(z.real()), static_cast<float>(z.imag()));
        k++;
    }
    for (int32_t i = 0; i < TRAIN_LEN; i++)
        std::memcpy(b.known.data() + static_cast<ptrdiff_t>(i) * STRIDE, b.R.data() + static_cast<ptrdiff_t>(i) * STRIDE, STRIDE * sizeof(Cf));
    for (int32_t j = 0; j < b.npil; j++)
        std::memcpy(b.known.data() + static_cast<ptrdiff_t>(TRAIN_LEN + j) * STRIDE, b.R.data() + static_cast<ptrdiff_t>(TRAIN_LEN + b.pil[j]) * STRIDE, STRIDE * sizeof(Cf));
    for (int32_t c = 0; c < STRIDE; c++)
        b.wref[c] = taps(rows / 2, c);
    for (int32_t i = 0; i < b.block; i++)
        b.truth[i] = received(TRAIN_LEN + i);
}

V3bInput input_of(const Synthetic& b, double rho, double nv_train = 0.01) {
    return V3bInput{b.known.const_span(), STRIDE, STRIDE, b.pil.const_span().slice(0, b.npil), b.training.const_span(), b.ref.const_span().slice(0, b.npil), b.wref.const_span(), nv_train, rho, 28300.0};
}

}  // namespace

static TestSuite v3b_suite("V3b", [](Tester& it) {
    it("V3bStatus has a name and a success value, and a value outside the enum aborts", [] {
        expect_true("SOLVED succeeds", status_succeeded(V3bStatus::SOLVED));
        expect_true("NOT_SOLVABLE does not", !status_succeeded(V3bStatus::NOT_SOLVABLE));
        expect_true("name SOLVED", strcmp(status_name(V3bStatus::SOLVED), "SOLVED") == 0);
        expect_true("name NOT_SOLVABLE", strcmp(status_name(V3bStatus::NOT_SOLVABLE), "NOT_SOLVABLE") == 0);
        assert_aborts("status_name of a value outside the enum", "status_name: value outside the enum", [] { (void)status_name(static_cast<V3bStatus>(7)); });
        assert_aborts("status_succeeded of a value outside the enum", "status_succeeded: value outside the enum", [] { (void)status_succeeded(static_cast<V3bStatus>(7)); });
    });
    it("a taps drift that is linear in time is recovered: the taps follow the channel between the pilots and the equalised symbols are the transmitted ones", [] {
        Synthetic b(4000, 250);   // 141 ms: the 10 ms windows (+-283 symbols, about 35 pilots) are short against the drift
        fill(b, 4711u, 8.0);   // the taps move by 8 x (0.05, -0.05) / (1 + column) over the burst: the middle taps are off by up to 4 x that at the ends
        V3bEqualizer eq = assert_ok("V3bEqualizer", V3bEqualizer::create(300));
        const V3bResult r = eq.solve(input_of(b, 0.0, 1e-6));   // a small training noise estimate: a weak ridge
        assert_true("solve succeeds", r.succeeded());
        expect_equals("updates", 251, eq.updates());
        // the regressor rows ARE the equaliser input: with the true taps the output is the "received" value, and V3b has to find those taps from the pilots alone
        Buffer<Cf> z = assert_ok("z", Buffer<Cf>::create(b.block));
        eq.apply(b.R.const_span().slice(static_cast<ptrdiff_t>(TRAIN_LEN) * STRIDE, static_cast<ptrdiff_t>(b.block) * STRIDE), 0, b.block, z.span());
        double worst = 0.0, scale = 0.0;
        const int32_t edge = 400;   // a window at the burst's end is cut and one-sided: the interior is the test
        for (int32_t i = edge; i < b.block - edge; i++) {
            worst = std::fmax(worst, std::abs(Cd(z[i].real(), z[i].imag()) - b.truth[i]));
            scale = std::fmax(scale, std::abs(b.truth[i]));
        }
        // the static taps (the prior: the middle of the drift) against V3b: the same rows with the burst-average taps only
        double static_worst = 0.0;
        for (int32_t i = edge; i < b.block - edge; i++) {
            Cd zs(0.0, 0.0);
            for (int32_t c = 0; c < STRIDE; c++) {
                const Cf rc = b.R[static_cast<ptrdiff_t>(TRAIN_LEN + i) * STRIDE + c];
                zs += Cd(rc.real(), rc.imag()) * b.wref[c];
            }
            static_worst = std::fmax(static_worst, std::abs(zs - b.truth[i]));
        }
        // 36 + 30 known rows for 9 taps and a ridge towards the prior: V3b follows the drift, the static taps do not (less than half the error)
        expect_true("V3b error below half the error of the static taps", worst < 0.5 * static_worst);
        expect_true("... and below 10 % of the largest symbol", worst < 0.10 * scale);
        expect_true("the estimate of the chosen window is finite and the window index valid", std::isfinite(r.nv) && r.window >= 0 && r.window < V3B_WINDOW_COUNT);
        printf("    drift burst: window %d (%.0f ms), error %.3g of the largest symbol (static taps %.3g), nv %.3g\n", r.window, r.half_ms, worst / scale, static_worst / scale, r.nv);
    });
    it("a burst without pilots has one update and its taps everywhere; fewer than V3B_MIN_PILOTS pilots take the training estimate and the shortest window", [] {
        V3bEqualizer eq = assert_ok("V3bEqualizer", V3bEqualizer::create(64));
        for (int32_t npil = 0; npil < V3B_MIN_PILOTS; npil += 5) {
            Synthetic b(100, npil);
            fill(b, 99u + npil, 0.0);
            const V3bResult r = eq.solve(input_of(b, 0.01));
            assert_true("solve succeeds", r.succeeded());
            expect_equals("updates = pilots + 1", npil + 1, eq.updates());
            expect_true("the estimate is the training estimate", r.nv == 0.01);
            expect_equals("the shortest window wins when all estimates are equal", 0, r.window);
            Buffer<Cf> z = assert_ok("z", Buffer<Cf>::create(b.block));
            eq.apply(b.R.const_span().slice(static_cast<ptrdiff_t>(TRAIN_LEN) * STRIDE, static_cast<ptrdiff_t>(b.block) * STRIDE), 0, b.block, z.span());
            for (int32_t i = 0; i < b.block; i++)
                assert_true("the output is finite", std::isfinite(z[i].real()) && std::isfinite(z[i].imag()));
        }
    });
    it("a non-finite regressor gives NOT_SOLVABLE, not an abort", [] {
        Synthetic b(200, 12);
        fill(b, 5u, 0.0);
        b.known[10 * STRIDE + 4] = Cf(std::numeric_limits<float>::quiet_NaN(), 0.0f);
        V3bEqualizer eq = assert_ok("V3bEqualizer", V3bEqualizer::create(64));
        const V3bResult r = eq.solve(input_of(b, 0.0));
        expect_true("status NOT_SOLVABLE", r.status == V3bStatus::NOT_SOLVABLE);
        expect_true("not succeeded", !r.succeeded());
        expect_equals("no window", -1, r.window);
    });
    it("a geometry that does not fit aborts with its text (create, solve, apply, window_sums)", [] {
        expect_true("create(0) is an error", !V3bEqualizer::create(0).has_value());
        Synthetic b(200, 12);
        fill(b, 6u, 0.0);
        V3bEqualizer small = assert_ok("V3bEqualizer for 8 pilots", V3bEqualizer::create(8));
        assert_aborts("more pilots than the instance", "pilot count or column count outside the instance", [&] { (void)small.solve(input_of(b, 0.0)); });
        V3bEqualizer eq = assert_ok("V3bEqualizer", V3bEqualizer::create(64));
        assert_aborts("taps above the stride", "pilot count or column count outside the instance", [&] {
            V3bInput in = input_of(b, 0.0);
            in.taps = 10;
            (void)eq.solve(in);
        });
        assert_aborts("rows too short", "an input span is shorter than the burst geometry", [&] {
            V3bInput in = input_of(b, 0.0);
            in.rows = in.rows.slice(0, in.rows.size() - 1);
            (void)eq.solve(in);
        });
        assert_aborts("pilots not increasing", "pilot positions must increase", [&] {
            b.pil[3] = b.pil[2];
            (void)eq.solve(input_of(b, 0.0));
        });
        fill(b, 6u, 0.0);
        assert_true("a valid solve", eq.solve(input_of(b, 0.0)).succeeded());
        Buffer<Cf> z = assert_ok("z", Buffer<Cf>::create(10));
        assert_aborts("apply with a z span that is too short", "a span is shorter than the rows asked for", [&] {
            eq.apply(b.R.const_span().slice(0, 10 * STRIDE), 0, 10, z.span().slice(0, 9));
        });
        assert_aborts("apply with regressors that are too short", "a span is shorter than the rows asked for", [&] {
            eq.apply(b.R.const_span().slice(0, 9 * STRIDE), 0, 10, z.span());
        });
        Cd A[V3B_PACKED_MAX], bb[V3B_MAX_COLUMNS];
        int32_t lo = 0, hi = 0;
        assert_aborts("window_sums into spans that are too short", "output spans too short", [&] { eq.window_sums(1, lo, hi, Span<Cd>(A, 3), Span<Cd>(bb, V3B_MAX_COLUMNS)); });
    });
});

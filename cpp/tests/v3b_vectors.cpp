// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// kind "v3b" of cpp/tests/vectors/v3b.json (tools/gen_cpp_v3b_vectors.py, task 0090 R2; checker task 0091 V.1). Test code only.
#include "v3b_vectors.h"

#include <cmath>
#include <complex>
#include <cstdio>
#include <cstring>

#include "base/buffer.h"
#include "base/frame_geometry.h"
#include "modem_constants.h"
#include "rx/v3b.h"
#include "test_framework.h"
#include "tx/sequences.h"

using namespace test_framework;

namespace modem_test {

using modem::Buffer;
using modem::Span;
using modem::V3bEqualizer;
using modem::V3bInput;
using modem::V3bResult;
typedef std::complex<float> Cf;
typedef std::complex<double> Cd;

namespace {

const double SCORE_BOUND = 1e-6;    // error estimates and nv, relative
const double TAP_BOUND = 1e-6;      // taps, relative to the largest tap of the update set
const double SUM_BOUND = 1e-6;      // A and b of the single solves, relative to the largest entry
const double Z_BOUND = 1e-5;        // equalised symbols, relative to the RMS of the stored values

struct Worst {
    double score = 0.0, nv = 0.0, taps = 0.0, sums = 0.0, leverage = 0.0, z = 0.0;
    long cases = 0, updates = 0, solves = 0;
};

double rel(double a, double b) {
    const double m = std::fmax(std::fabs(a), std::fabs(b));
    return m > 0.0 ? std::fabs(a - b) / m : 0.0;
}

Cd flat_at(const JsonValue& list, int32_t i) { return Cd(list.at(2 * i).as_number(), list.at(2 * i + 1).as_number()); }

Buffer<Cf> hex_floats(const JsonValue& v, int32_t count) {
    Buffer<Cf> out = assert_ok("Buffer for the complex values", Buffer<Cf>::create(count));
    const Buffer<uint8_t> bytes = assert_ok("hex string of the complex values", hex_to_bytes(v.as_string()));
    assert_equals("8 bytes per complex float32 value", static_cast<ptrdiff_t>(count) * 8, bytes.size());
    std::memcpy(out.data(), bytes.data(), static_cast<size_t>(count) * 8);   // little-endian float32 re, im
    return out;
}

void check_case(const JsonValue& c, V3bEqualizer& eq, Worst& worst) {
    const int32_t n_data = static_cast<int32_t>(c.get("n_data").as_int()), spacing = static_cast<int32_t>(c.get("spacing").as_int());
    const int32_t n = static_cast<int32_t>(c.get("n").as_int()), taps = static_cast<int32_t>(c.get("taps").as_int()), stride = static_cast<int32_t>(c.get("ntaps_regressors").as_int());
    const int32_t npil = static_cast<int32_t>(c.get("pilots").as_int());
    const int32_t block = modem::pilot_block_length(n_data, spacing);
    assert_equals("rows of the burst = training + block", TRAIN_LEN + block, n);
    worst.cases++;
    // the constants of the file equal the port's
    expect_true("kappa of the file equals V3B_KAPPA", c.get("kappa").as_number() == modem::V3B_KAPPA);
    const JsonValue windows = c.get("windows_ms");
    assert_equals("the file lists the candidate windows of the port", modem::V3B_WINDOW_COUNT, windows.count());
    for (int32_t i = 0; i < windows.count(); i++)
        expect_true("window of the file equals V3B_WINDOWS_MS", windows.at(i).as_number() == modem::V3B_WINDOWS_MS[i]);
    // inputs
    const Buffer<Cf> R = hex_floats(c.get("R_hex"), n * stride), wref_f = hex_floats(c.get("wref_hex"), stride), ref = hex_floats(c.get("ref_hex"), npil);
    Buffer<Cf> training = assert_ok("Buffer for the training symbols", Buffer<Cf>::create(TRAIN_LEN));
    assert_no_error("training symbols", modem::frank(TRAINING_FRANK_M, training.span()));
    Buffer<Cd> wref = assert_ok("Buffer for wref", Buffer<Cd>::create(stride));
    for (int32_t j = 0; j < stride; j++)
        wref[j] = Cd(wref_f[j].real(), wref_f[j].imag());
    Buffer<int32_t> pil = assert_ok("Buffer for the pilots", Buffer<int32_t>::create(npil));
    int32_t found = 0;
    for (int32_t i = 0; i < block; i++) {
        if (modem::is_pilot_position(i, n_data, spacing))
            pil[found++] = i;
    }
    assert_equals("pilot positions of the layout", npil, found);
    Buffer<Cf> rows = assert_ok("Buffer for the known rows", Buffer<Cf>::create(static_cast<ptrdiff_t>(TRAIN_LEN + npil) * stride));
    for (int32_t j = 0; j < TRAIN_LEN + npil; j++) {
        const int32_t row = j < TRAIN_LEN ? j : TRAIN_LEN + pil[j - TRAIN_LEN];
        std::memcpy(rows.data() + static_cast<ptrdiff_t>(j) * stride, R.data() + static_cast<ptrdiff_t>(row) * stride, static_cast<size_t>(stride) * sizeof(Cf));
    }
    const V3bInput input{rows.const_span(), stride, taps, pil.const_span().slice(0, npil), training.const_span(), ref.const_span(), wref.const_span(),
                         c.get("nv_train").as_number(), c.get("rho").as_number(), c.get("rate_sym").as_number()};
    const V3bResult got = eq.solve(input);
    assert_true("solve succeeds", got.succeeded());
    // the chosen window and the estimates
    const double chosen_ms = c.get("chosen_ms").as_number();
    expect_true("the chosen window is the stored one", got.half_ms == chosen_ms);
    const JsonValue scores = c.get("scores");
    assert_equals("one score per window", modem::V3B_WINDOW_COUNT, scores.count());
    for (int32_t w = 0; w < modem::V3B_WINDOW_COUNT; w++) {
        const double e = rel(got.scores[w], scores.at(w).as_number());
        expect_true("error estimate of the window agrees with the stored value", e <= SCORE_BOUND);
        worst.score = std::fmax(worst.score, e);
    }
    const double e_nv = rel(got.nv, c.get("nv").as_number());
    expect_true("nv of the chosen window agrees with the stored value", e_nv <= SCORE_BOUND);
    worst.nv = std::fmax(worst.nv, e_nv);
    // the taps at every update
    assert_equals("updates = pilots + 1", npil + 1, eq.updates());
    assert_equals("columns = taps", taps, eq.columns());
    const Buffer<Cf> W = hex_floats(c.get("W_hex"), (npil + 1) * taps);
    const Span<const Cd> taps_got = eq.taps();
    for (int32_t k = 0; k <= npil; k++) {
        double largest = 0.0, err = 0.0;
        for (int32_t j = 0; j < taps; j++) {
            const Cd want(W[k * taps + j].real(), W[k * taps + j].imag());
            largest = std::fmax(largest, std::abs(want));
            err = std::fmax(err, std::abs(taps_got[k * taps + j] - want));
        }
        expect_true("taps of the update agree with the stored taps (of the largest tap)", err <= TAP_BOUND * largest);
        worst.taps = std::fmax(worst.taps, largest > 0.0 ? err / largest : 0.0);
        worst.updates++;
    }
    // the equalised payload symbols
    const Buffer<Cf> z_want = hex_floats(c.get("z_hex"), block);
    Buffer<Cf> z = assert_ok("Buffer for z", Buffer<Cf>::create(block));
    eq.apply(R.const_span().slice(static_cast<ptrdiff_t>(TRAIN_LEN) * stride, static_cast<ptrdiff_t>(block) * stride), 0, block, z.span());
    double rms = 0.0, zerr = 0.0;
    for (int32_t i = 0; i < block; i++)
        rms += std::norm(Cd(z_want[i].real(), z_want[i].imag()));
    rms = std::sqrt(rms / block);
    for (int32_t i = 0; i < block; i++)
        zerr = std::fmax(zerr, std::abs(Cd(z[i].real(), z[i].imag()) - Cd(z_want[i].real(), z_want[i].imag())));
    expect_true("equalised symbols agree with the stored ones (of the RMS)", zerr <= Z_BOUND * rms);
    worst.z = std::fmax(worst.z, zerr / rms);
    // block split invariance of apply: two halves give the same symbols exactly
    Buffer<Cf> z2 = assert_ok("Buffer for z (split)", Buffer<Cf>::create(block));
    const int32_t cut = block / 3;
    eq.apply(R.const_span().slice(static_cast<ptrdiff_t>(TRAIN_LEN) * stride, static_cast<ptrdiff_t>(cut) * stride), 0, cut, z2.span().slice(0, cut));
    eq.apply(R.const_span().slice(static_cast<ptrdiff_t>(TRAIN_LEN + cut) * stride, static_cast<ptrdiff_t>(block - cut) * stride), cut, block - cut, z2.span().slice(cut, block - cut));
    expect_true("apply in two blocks gives the same symbols as in one", std::memcmp(z.data(), z2.data(), static_cast<size_t>(block) * sizeof(Cf)) == 0);
    // the single window solves: the sums over the known rows of the chosen window, the leverage and the taps
    const JsonValue solves = c.get("solves");
    for (int32_t s = 0; s < solves.count(); s++) {
        const JsonValue sv = solves.at(s);
        const int32_t k = static_cast<int32_t>(sv.get("k").as_int());
        int32_t lo = -1, hi = -1;
        Cd A[modem::V3B_PACKED_MAX], b[modem::V3B_MAX_COLUMNS];
        eq.window_sums(k, lo, hi, Span<Cd>(A, modem::V3B_PACKED_MAX), Span<Cd>(b, modem::V3B_MAX_COLUMNS));
        expect_equals("known rows of the window: first", static_cast<int32_t>(sv.get("lo").as_int()), lo);
        expect_equals("known rows of the window: one past the last", static_cast<int32_t>(sv.get("hi").as_int()), hi);
        const JsonValue Aj = sv.get("A"), bj = sv.get("b");
        double amax = 0.0, aerr = 0.0, bmax = 0.0, berr = 0.0;
        for (int32_t a = 0; a < taps; a++) {
            for (int32_t cc = 0; cc <= a; cc++) {
                const Cd want = flat_at(Aj, a * taps + cc);
                amax = std::fmax(amax, std::abs(want));
                aerr = std::fmax(aerr, std::abs(A[a * (a + 1) / 2 + cc] - want));
            }
            bmax = std::fmax(bmax, std::abs(flat_at(bj, a)));
            berr = std::fmax(berr, std::abs(b[a] - flat_at(bj, a)));
        }
        expect_true("normal matrix of the window agrees (of the largest entry)", aerr <= SUM_BOUND * amax);
        expect_true("right-hand side of the window agrees (of the largest entry)", berr <= SUM_BOUND * bmax);
        worst.sums = std::fmax(worst.sums, std::fmax(aerr / amax, berr / bmax));
        if (k >= 1) {   // update 0 has no pilot row (the stored h of the training update is the leverage of training row 18, not used)
            const double e = rel(eq.leverage()[k], sv.get("h").as_number());
            expect_true("leverage of the pilot's own row agrees with the stored value", e <= SCORE_BOUND);
            worst.leverage = std::fmax(worst.leverage, e);
        }
        worst.solves++;
    }
}

}  // namespace

void check_v3b(const JsonValue& root, const char* path) {
    Worst worst;
    const JsonValue cases = root.get("cases");
    expect_true("the vector file has a list of cases", cases.is_valid());
    assert_equals("the file's training length", TRAIN_LEN, static_cast<int32_t>(root.get("train_len").as_int()));
    V3bEqualizer eq = assert_ok("V3bEqualizer", V3bEqualizer::create(64));
    for (int32_t i = 0; i < cases.count(); i++)
        check_case(cases.at(i), eq, worst);
    printf("  %s v3b: %ld cases, %ld updates, %ld single solves: error estimates %.3g, nv %.3g, taps %.3g (of the largest tap), sums %.3g, leverage %.3g, z %.3g (of the RMS)\n", path,
           worst.cases, worst.updates, worst.solves, worst.score, worst.nv, worst.taps, worst.sums, worst.leverage, worst.z);
}

}  // namespace modem_test

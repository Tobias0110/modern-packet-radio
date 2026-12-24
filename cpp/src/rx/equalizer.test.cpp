// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Unit tests of the equaliser (analysis/rx_v1_eq.py): structure and recovery on synthetic channels; the comparison with the Python values is
// kind "equalizer" of tests/vectors.test.cpp (cpp/tests/vectors/equalizer.json and sim/vectors/stages/rx_stages.json).
#include "rx/equalizer.h"

#include <cmath>
#include <cstring>
#include <utility>

#include "base/buffer.h"
#include "modem_constants.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;
typedef std::complex<double> Cd;

double uniform(uint32_t& s) {
    s ^= s << 13;
    s ^= s >> 17;
    s ^= s << 5;
    return static_cast<double>(static_cast<int32_t>(s)) / 2147483648.0;
}

// QPSK symbols and a regressor matrix with `ntap` channel columns (centre column 4) of gain h[j] plus noise of the given amplitude
struct Problem {
    Buffer<Cf> R;
    Buffer<Cf> b;
};

Problem make_problem(int32_t rows, const Cd* h, int32_t first_col, int32_t ntap, double noise, uint32_t seed) {
    uint32_t s = seed;
    const double a = std::sqrt(0.5);
    Buffer<Cf> R = assert_ok("Buffer of the regressor matrix", Buffer<Cf>::create(rows * 9));
    Buffer<Cf> b = assert_ok("Buffer of the training symbols", Buffer<Cf>::create(rows));
    for (int32_t i = 0; i < rows; i++) {
        const double re = uniform(s) < 0 ? -a : a, im = uniform(s) < 0 ? -a : a;
        const Cd sym(re, im);
        b[i] = Cf(static_cast<float>(re), static_cast<float>(im));
        for (int32_t c = 0; c < 9; c++) {
            Cd v(0.0, 0.0);
            if (c >= first_col && c < first_col + ntap)
                v = sym * h[c - first_col];
            const double nr = uniform(s), ni = uniform(s);
            v += noise * Cd(nr, ni);
            R[i * 9 + c] = Cf(static_cast<float>(v.real()), static_cast<float>(v.imag()));
        }
    }
    return Problem{std::move(R), std::move(b)};
}

}  // namespace

static TestSuite equalizer_suite("Equalizer", [](Tester& it) {
    it("Lagrange interpolation reproduces a cubic polynomial and returns the node value at a node", [] {
        // a cubic polynomial with complex coefficients is reproduced exactly (up to float32)
        Buffer<Cf> m = assert_ok("Buffer of 20 polynomial samples", Buffer<Cf>::create(20));
        const Cd c0(0.3, -0.2), c1(0.1, 0.4), c2(-0.05, 0.02), c3(0.01, -0.03);
        for (int32_t i = 0; i < 20; i++) {
            const double x = i;
            const Cd v = c0 + c1 * x + c2 * x * x + c3 * x * x * x;
            m[i] = Cf(static_cast<float>(v.real()), static_cast<float>(v.imag()));
        }
        const double positions[] = {1.0, 1.25, 7.5, 12.999, 16.9, 16.99999};   // up to len - 3 = 17 (exclusive)
        for (double x : positions) {
            const Cd v = c0 + c1 * x + c2 * x * x + c3 * x * x * x;
            const Cf got = lagrange_at(m.const_span(), x);
            expect_true("the interpolated value is within 1e-4 relative of the polynomial", std::abs(Cd(got.real(), got.imag()) - v) < 1e-4 * std::abs(v) + 1e-6);
        }
        const Cf at_node = lagrange_at(m.const_span(), 5.0);
        expect_true("at a node the sample itself is returned", at_node == m[5]);
    });
    it("the regressor matrix holds the interpolated samples, and positions outside the valid range or not finite are errors", [] {
        Buffer<Cf> m = assert_ok("Buffer of 100 samples", Buffer<Cf>::create(100));
        uint32_t s = 5;
        for (int32_t i = 0; i < 100; i++) {
            const float re = static_cast<float>(uniform(s)), im = static_cast<float>(uniform(s));
            m[i] = Cf(re, im);
        }
        const double pos[3] = {30.25, 40.5, 50.0};
        Buffer<Cf> R = assert_ok("Buffer of 3 x 9 regressors", Buffer<Cf>::create(3 * 9));
        auto ok = eq_regressors(m.const_span(), Span<const double>(pos, 3), 4, 9, R.span());
        assert_true("eq_regressors fills the matrix", ok.has_value());
        for (int32_t i = 0; i < 3; i++)
            for (int32_t j = 0; j < 9; j++)
                expect_true("each regressor is the Lagrange value at its position", R[i * 9 + j] == lagrange_at(m.const_span(), pos[i] + (j - 4) * 4));
        const double low[1] = {16.0};   // 16 - 16 = 0 < 1
        expect_true("a position too close to the start is an error", eq_regressors(m.const_span(), Span<const double>(low, 1), 4, 9, R.span()).is_error());
        const double high[1] = {90.0};  // 90 + 16 = 106
        expect_true("a position too close to the end is an error", eq_regressors(m.const_span(), Span<const double>(high, 1), 4, 9, R.span()).is_error());
        const double bad[1] = {NAN};
        expect_true("a NaN position is an error", eq_regressors(m.const_span(), Span<const double>(bad, 1), 4, 9, R.span()).is_error());
        const double edge[2] = {5.0, 97.0};   // 97 + 0 = 97 = len - 3: allowed with ntaps 1; 98 is not
        expect_true("positions at the edge of the valid range are accepted", eq_regressors(m.const_span(), Span<const double>(edge, 2), 4, 1, R.span()).has_value());
        const double past[1] = {98.0};
        expect_true("a position one past the edge is an error", eq_regressors(m.const_span(), Span<const double>(past, 1), 4, 1, R.span()).is_error());
    });
    it("eq_positions_inside is false exactly when eq_regressors refuses a position (task 0086 A1, Q-g: the condition the demodulator turns into a status)", [] {
        Buffer<Cf> m = assert_ok("Buffer of 100 samples", Buffer<Cf>::create(100));
        for (int32_t i = 0; i < 100; i++)
            m[i] = Cf(static_cast<float>(i), 0.0f);
        Buffer<Cf> R = assert_ok("Buffer of 9 regressors", Buffer<Cf>::create(9));
        // single positions around both edges, with 9 taps at step 4 (reach 16) and with 1 tap, and non-finite values
        const double probes[] = {16.0, 17.0, 16.999, 81.0, 81.999, 82.0, 83.0, -5.0, 1.0, 0.999, 97.0, 97.999, 98.0, NAN, INFINITY, -INFINITY};
        const int32_t taps[] = {9, 1};
        int32_t inside = 0, outside = 0;
        for (int32_t nt : taps) {
            for (double x : probes) {
                const bool predicate = eq_positions_inside(m.size(), Span<const double>(&x, 1), 4, nt);
                const bool refused = eq_regressors(m.const_span(), Span<const double>(&x, 1), 4, nt, R.span()).is_error();
                expect_true("eq_positions_inside agrees with eq_regressors", predicate == !refused);
                (predicate ? inside : outside)++;
            }
        }
        expect_true("both answers occur among the probes", inside > 0 && outside > 0);
        // a set: one position outside makes the whole set outside
        const double set[3] = {30.0, 40.0, 95.0};
        expect_true("a set with one position outside the reach is outside", !eq_positions_inside(m.size(), Span<const double>(set, 3), 4, 9));
        expect_true("... and the first two alone are inside", eq_positions_inside(m.size(), Span<const double>(set, 2), 4, 9));
        expect_true("no taps: inside", eq_positions_inside(m.size(), Span<const double>(set, 3), 4, 0));
        expect_true("no positions: inside", eq_positions_inside(m.size(), Span<const double>(), 4, 9));
    });
    it("training recovers the channel taps of a synthetic channel", [] {
        const Cd h[3] = {Cd(0.2, 0.1), Cd(0.9, -0.3), Cd(0.3, 0.05)};
        Problem pr = make_problem(200, h, 3, 3, 0.01, 11);
        Cd w[9];
        auto fit = eq_train(pr.R.const_span(), 200, 9, 3, 3, false, pr.b.const_span(), Span<Cd>(w, 9));
        assert_true("eq_train returns a fit", fit.has_value());
        Buffer<Cf> z = assert_ok("Buffer of 200 equalised symbols", Buffer<Cf>::create(200));
        Cd full[9];
        for (int32_t j = 0; j < 9; j++)
            full[j] = j >= 3 && j < 6 ? w[j - 3] : Cd(0.0, 0.0);
        const Cd off = eq_apply(pr.R.const_span(), 200, 9, Span<const Cd>(full, 9), z.span());
        expect_true("apply without a constant regressor returns a zero offset", off == Cd(0.0, 0.0));
        double err = 0.0;
        for (int32_t i = 0; i < 200; i++)
            err += std::norm(Cd(z[i].real(), z[i].imag()) - Cd(pr.b[i].real(), pr.b[i].imag()));
        err /= 200.0;
        expect_true("mean squared error of the equalised symbols is below 1e-3", err < 1e-3);
        expect_true("the noise variance estimate is positive and below 1e-3", fit.value().nv > 0.0 && fit.value().nv < 1e-3);
        expect_true("PRESS is not negative", fit.value().press >= 0.0);
    });
    it("the tap-count selection picks the right channel length and its PRESS equals eq_press", [] {
        // a single tap + noise: the one-tap candidate wins; a 5-tap channel needs 5
        const Cd one[1] = {Cd(0.8, 0.3)};
        Problem p1 = make_problem(300, one, 4, 1, 0.02, 21);
        Cd w[10];
        auto sel1 = eq_train_select(p1.R.const_span(), 300, 9, p1.b.const_span(), Span<const int32_t>(), false, Span<Cd>(w, 9));
        assert_true("eq_train_select returns a selection for the one-tap channel", sel1.has_value());
        expect_equals("selected tap count of the one-tap channel", 1, sel1.value().taps);
        expect_true("no constant regressor is selected", !sel1.value().constant);
        expect_true("the centre tap is not zero", w[4] != Cd(0.0, 0.0));
        expect_true("the taps next to the centre are zero", w[3] == Cd(0.0, 0.0) && w[5] == Cd(0.0, 0.0));
        const Cd five[5] = {Cd(0.2, 0.05), Cd(0.45, -0.2), Cd(0.9, 0.1), Cd(0.5, 0.2), Cd(0.25, -0.1)};
        Problem p5 = make_problem(300, five, 2, 5, 0.005, 22);
        auto sel5 = eq_train_select(p5.R.const_span(), 300, 9, p5.b.const_span(), Span<const int32_t>(), false, Span<Cd>(w, 9));
        assert_true("eq_train_select returns a selection for the 5-tap channel", sel5.has_value());
        expect_equals("selected tap count of the 5-tap channel", 5, sel5.value().taps);
        for (int32_t j = 0; j < 2; j++)
            expect_true("taps before the channel are zero", w[j] == Cd(0.0, 0.0));
        expect_true("the first channel tap is not zero", w[2] != Cd(0.0, 0.0));
        // the PRESS of the winner equals eq_press of its tap count; (1, 3) restricts; counts larger than the columns are skipped
        auto press5 = eq_press(p5.R.const_span(), 300, 9, p5.b.const_span(), 5, false);
        assert_true("eq_press returns a PRESS", press5.has_value() && press5.value().succeeded());
        expect_near("PRESS of the selected candidate equals eq_press of 5 taps", press5.value().press, sel5.value().press, 1e-9 * sel5.value().press);
        const int32_t only[2] = {1, 3};
        auto sel3 = eq_train_select(p5.R.const_span(), 300, 9, p5.b.const_span(), Span<const int32_t>(only, 2), false, Span<Cd>(w, 9));
        expect_true("a restriction to 1 and 3 taps selects 3 taps", sel3.has_value() && sel3.value().taps == 3);
        const int32_t too_wide[2] = {11, 3};
        auto sel_w = eq_train_select(p5.R.const_span(), 300, 9, p5.b.const_span(), Span<const int32_t>(too_wide, 2), false, Span<Cd>(w, 9));
        expect_true("a candidate wider than the columns is skipped and 3 taps are selected", sel_w.has_value() && sel_w.value().taps == 3);
    });
    it("an offset in every row selects the constant regressor, and clean data does not", [] {
        // an offset in every row: the constant regressor wins and is recovered, apply returns it
        const Cd one[1] = {Cd(1.0, 0.0)};
        Problem pr = make_problem(200, one, 4, 1, 0.01, 31);
        for (int32_t i = 0; i < 200; i++)
            for (int32_t c = 0; c < 9; c++)
                pr.R[i * 9 + c] += Cf(0.3f, -0.2f);
        Cd w[10];
        auto sel = eq_train_select(pr.R.const_span(), 200, 9, pr.b.const_span(), Span<const int32_t>(), true, Span<Cd>(w, 10));
        assert_true("eq_train_select returns a selection with the offset", sel.has_value());
        expect_true("the constant regressor is selected", sel.value().constant);
        Buffer<Cf> z = assert_ok("Buffer of 200 equalised symbols", Buffer<Cf>::create(200));
        const Cd off = eq_apply(pr.R.const_span(), 200, 9, Span<const Cd>(w, 10), z.span());
        expect_true("apply returns the constant weight as the offset", off == w[9]);
        expect_true("the recovered offset is not zero", std::abs(off) > 0.0);
        // no offset in the data: the constant regressor loses (PRESS times 1.1)
        Problem clean = make_problem(200, one, 4, 1, 0.01, 32);
        auto sel2 = eq_train_select(clean.R.const_span(), 200, 9, clean.b.const_span(), Span<const int32_t>(), true, Span<Cd>(w, 10));
        expect_true("without an offset in the data the constant regressor is not selected and its weight is zero", sel2.has_value() && !sel2.value().constant && w[9] == Cd(0.0, 0.0));
    });
    it("every equaliser status has its name and the success flag of the design", [] {
        const EqStatus all[] = {EqStatus::TRAINED, EqStatus::NOT_TRAINABLE};
        const char* const names[] = {"TRAINED", "NOT_TRAINABLE"};
        const bool success[] = {true, false};
        for (int32_t i = 0; i < 2; i++) {
            expect_true("the name of the status", strcmp(names[i], status_name(all[i])) == 0);
            expect_true("the success flag of the status", status_succeeded(all[i]) == success[i]);
        }
        const EqFit fit = {EqStatus::TRAINED, 1.0, 2.0};
        expect_true("a trained fit has succeeded()", fit.succeeded());
        const EqPress press = {EqStatus::NOT_TRAINABLE, 0.0};
        expect_true("a press that is not trainable has no success", !press.succeeded());
    });
    it("data that cannot be trained (zero training symbols, zero regressors) give the status NOT_TRAINABLE with zero values and untouched weights, not an error", [] {
        const Cd one[1] = {Cd(1.0, 0.0)};
        Problem pr = make_problem(50, one, 4, 1, 0.01, 43);
        Cd w[10];
        for (int32_t i = 0; i < 10; i++)
            w[i] = Cd(7.0, -7.0);
        Buffer<Cf> zeros = assert_ok("Buffer of 50 zero training symbols", Buffer<Cf>::create(50));
        for (int32_t i = 0; i < 50; i++)
            zeros[i] = Cf(0.0f, 0.0f);
        Buffer<Cf> zr = assert_ok("Buffer of 50 x 9 zero regressors", Buffer<Cf>::create(50 * 9));
        for (int32_t i = 0; i < 50 * 9; i++)
            zr[i] = Cf(0.0f, 0.0f);
        const EqFit fit = assert_ok("eq_train with zero regressors", eq_train(zr.const_span(), 50, 9, 3, 3, false, pr.b.const_span(), Span<Cd>(w, 9)));
        expect_true("zero regressors are not trainable", fit.status == EqStatus::NOT_TRAINABLE && !fit.succeeded());
        expect_true("the values of a failed fit are zero", fit.nv == 0.0 && fit.press == 0.0);
        expect_true("the weights of a failed fit are untouched", w[0] == Cd(7.0, -7.0) && w[8] == Cd(7.0, -7.0));
        const EqFit fit_b = assert_ok("eq_train with zero training symbols", eq_train(pr.R.const_span(), 50, 9, 3, 3, false, zeros.const_span(), Span<Cd>(w, 9)));
        expect_true("zero training symbols are not trainable", !fit_b.succeeded());
        const EqSelection sel = assert_ok("eq_train_select with zero regressors", eq_train_select(zr.const_span(), 50, 9, pr.b.const_span(), Span<const int32_t>(), false, Span<Cd>(w, 9)));
        expect_true("no candidate can be trained", sel.status == EqStatus::NOT_TRAINABLE && !sel.succeeded());
        expect_true("the values of a failed selection are zero", sel.nv == 0.0 && sel.press == 0.0 && sel.taps == 0 && !sel.constant);
        expect_true("the weights of a failed selection are untouched", w[0] == Cd(7.0, -7.0) && w[8] == Cd(7.0, -7.0));
        const EqSelection sel_b = assert_ok("eq_train_select with zero training symbols", eq_train_select(pr.R.const_span(), 50, 9, zeros.const_span(), Span<const int32_t>(), false, Span<Cd>(w, 9)));
        expect_true("zero training symbols give no candidate", !sel_b.succeeded());
        const EqPress pr0 = assert_ok("eq_press with zero regressors", eq_press(zr.const_span(), 50, 9, pr.b.const_span(), 3, false));
        expect_true("eq_press of zero regressors is not trainable", pr0.status == EqStatus::NOT_TRAINABLE && pr0.press == 0.0);
        const EqPress pr1 = assert_ok("eq_press of good data", eq_press(pr.R.const_span(), 50, 9, pr.b.const_span(), 3, false));
        expect_true("eq_press of good data succeeds", pr1.succeeded() && pr1.press > 0.0);
    });
    it("degenerate inputs (no rows, bad window, too many taps) are errors", [] {
        const Cd one[1] = {Cd(1.0, 0.0)};
        Problem pr = make_problem(50, one, 4, 1, 0.01, 41);
        Cd w[10];
        expect_true("zero rows are an error", eq_train_select(pr.R.const_span(), 0, 9, pr.b.const_span(), Span<const int32_t>(), false, Span<Cd>(w, 9)).is_error());    // no rows
        expect_true("a tap window outside the columns is an error", eq_train(pr.R.const_span(), 50, 9, 7, 3, false, pr.b.const_span(), Span<Cd>(w, 10)).is_error());                          // window outside the columns
        expect_true("eq_press with more taps than columns is an error", eq_press(pr.R.const_span(), 50, 9, pr.b.const_span(), 11, false).is_error());
    });
    it("a weights span that is too short aborts (a programming error)", [] {
        const Cd one[1] = {Cd(1.0, 0.0)};
        Problem pr = make_problem(50, one, 4, 1, 0.01, 41);
        Cd w[10];
        assert_aborts("eq_train_select with 5 weights for 9 columns", "eq_train_select: weight buffer too small", [&] { (void)eq_train_select(pr.R.const_span(), 50, 9, pr.b.const_span(), Span<const int32_t>(), false, Span<Cd>(w, 5)).is_error(); });
        assert_aborts("eq_train_select with try_constant and 9 weights for 9 columns", "eq_train_select: weight buffer too small", [&] { (void)eq_train_select(pr.R.const_span(), 50, 9, pr.b.const_span(), Span<const int32_t>(), true, Span<Cd>(w, 9)).is_error(); });
        assert_aborts("eq_train with 2 weights for 3 columns", "eq_train: weight buffer too small", [&] { (void)eq_train(pr.R.const_span(), 50, 9, 3, 3, false, pr.b.const_span(), Span<Cd>(w, 2)).is_error(); });
    });
});

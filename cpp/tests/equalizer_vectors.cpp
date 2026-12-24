// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// kind "equalizer" of cpp/tests/vectors/equalizer.json (tools/gen_cpp_rx_vectors.py build_equalizer, task 0075 item 3b). Test code only.
#include "equalizer_vectors.h"

#include <cmath>
#include <complex>
#include <cstdio>
#include <cstring>

#include "base/buffer.h"
#include "modem_constants.h"
#include "rx/equalizer.h"
#include "test_framework.h"

using namespace test_framework;

namespace modem_test {

using modem::Buffer;
using modem::Span;
typedef std::complex<float> Cf;
typedef std::complex<double> Cd;

namespace {

const double WEIGHT_BOUND = 1e-5;   // of the largest weight
const double VALUE_BOUND = 1e-5;    // nv and PRESS, relative
const double TIE_REL = 1e-6;        // float32 tie rule (answers page section 7, cpp/tools/tie_rule.h)
const double REGRESSOR_BOUND = 1e-6;   // of the RMS of the stored values (float32 output)

struct Worst {
    double weights = 0.0, nv = 0.0, press = 0.0;
    double candidate_press = 0.0, candidate_nv = 0.0, lagrange = 0.0;
    long ties = 0, fails = 0;
    double max_tie_rel = 0.0;
    long cases = 0, candidates = 0;
};

double rel(double a, double b) {
    const double m = std::fmax(std::fabs(a), std::fabs(b));
    return m > 0.0 ? std::fabs(a - b) / m : 0.0;
}

Cd pair_at(const JsonValue& list, int32_t i) {   // list of [re, im]
    const JsonValue p = list.at(i);
    return Cd(p.at(0).as_number(), p.at(1).as_number());
}

Cd flat_at(const JsonValue& list, int32_t i) {   // interleaved re, im
    return Cd(list.at(2 * i).as_number(), list.at(2 * i + 1).as_number());
}

Cf to_cf(Cd v) { return Cf(static_cast<float>(v.real()), static_cast<float>(v.imag())); }

Buffer<Cf> hex_floats(const JsonValue& v, int32_t count) {
    Buffer<Cf> out = assert_ok("Buffer for the complex values", Buffer<Cf>::create(count));
    const Buffer<uint8_t> bytes = assert_ok("hex string of the complex values", modem_test::hex_to_bytes(v.as_string()));
    assert_equals("8 bytes per complex float32 value", static_cast<ptrdiff_t>(count) * 8, bytes.size());
    std::memcpy(out.data(), bytes.data(), static_cast<size_t>(count) * 8);   // little-endian float32 re, im
    return out;
}

// the stored case of sim/vectors/stages/rx_stages.json `lagrange`
void check_stored_lagrange(const JsonValue& c, Worst& w) {
    const JsonValue m = c.get("m"), pos = c.get("pos"), values = c.get("values");
    expect_true("the stored lagrange case has m, pos and values", m.is_valid() && pos.is_valid() && values.is_valid());
    Buffer<Cf> mf = assert_ok("Buffer for the Lagrange samples", Buffer<Cf>::create(m.count()));
    for (int32_t i = 0; i < m.count(); i++)
        mf[i] = to_cf(pair_at(m, i));
    double rms = 0.0;
    for (int32_t i = 0; i < values.count(); i++)
        rms += std::norm(pair_at(values, i));
    rms = std::sqrt(rms / values.count());
    for (int32_t i = 0; i < pos.count(); i++) {
        const Cf got = modem::lagrange_at(mf.const_span(), pos.at(i).as_number());
        const double e = std::abs(Cd(got.real(), got.imag()) - pair_at(values, i)) / rms;
        expect_true("lagrange_at agrees with the stored value within the bound (relative to the RMS)", e <= REGRESSOR_BOUND);
        w.lagrange = std::fmax(w.lagrange, e);
    }
}

// the stored case of rx_stages.json `equalizer` (36 x 9, double inputs rounded to float32 here)
void check_stored_equalizer(const JsonValue& e, Worst& worst) {
    const JsonValue bj = e.get("b"), Rj = e.get("R");
    expect_true("the stored equalizer case has b and R", bj.is_valid() && Rj.is_valid());
    const int32_t n = bj.count(), p = 9;
    assert_equals("R has n x p values", n * p, Rj.count());
    expect_near("regularisation factor kappa", e.get("kappa").as_number(), EQ_KAPPA, 0.0);
    const JsonValue tc = e.get("tap_counts");
    expect_equals("number of tap counts", tc.count(), EQ_TAP_COUNTS_COUNT);
    for (int32_t i = 0; i < tc.count() && i < static_cast<int32_t>(EQ_TAP_COUNTS_COUNT); i++)
        expect_equals("tap count i", tc.at(i).as_int(), EQ_TAP_COUNTS[i]);
    Buffer<Cf> b = assert_ok("Buffer for b", Buffer<Cf>::create(n)), R = assert_ok("Buffer for R", Buffer<Cf>::create(n * p));
    for (int32_t i = 0; i < n; i++)
        b[i] = to_cf(pair_at(bj, i));
    for (int32_t i = 0; i < n * p; i++)
        R[i] = to_cf(pair_at(Rj, i));
    const char* names[2] = {"train_select_1_3", "train_select_all"};
    for (int32_t k = 0; k < 2; k++) {
        const JsonValue t = e.get(names[k]);
        const int32_t counts_a[2] = {1, 3};
        Cd w[10];
        auto sel = modem::eq_train_select(R.const_span(), n, p, b.const_span(), k == 0 ? Span<const int32_t>(counts_a, 2) : Span<const int32_t>(), false,
                                          Span<Cd>(w, p));
        assert_true("eq_train_select succeeds", sel.has_value());
        expect_equals("selected number of taps", t.get("taps").as_int(), sel.value().taps);
        double wmax = 0.0, werr = 0.0;
        for (int32_t j = 0; j < p; j++)
            wmax = std::fmax(wmax, std::abs(pair_at(t.get("w"), j)));
        for (int32_t j = 0; j < p; j++)
            werr = std::fmax(werr, std::abs(w[j] - pair_at(t.get("w"), j)));
        expect_true("weights agree with the stored weights within the bound (of the largest weight)", werr <= WEIGHT_BOUND * wmax);
        expect_true("noise variance agrees with the stored value within the bound", rel(sel.value().nv, t.get("nv").as_number()) <= VALUE_BOUND);
        worst.weights = std::fmax(worst.weights, werr / wmax);
        worst.nv = std::fmax(worst.nv, rel(sel.value().nv, t.get("nv").as_number()));
    }
    const JsonValue t3 = e.get("train_3_centre_columns");
    Cd w3[3];
    auto fit = modem::eq_train(R.const_span(), n, p, 3, 3, false, b.const_span(), Span<Cd>(w3, 3));
    assert_true("eq_train succeeds", fit.has_value());
    {
        expect_true("PRESS of the 3 centre columns agrees with the stored value within the bound", rel(fit.value().press, t3.get("press").as_number()) <= VALUE_BOUND);
        expect_true("noise variance of the 3 centre columns agrees with the stored value within the bound", rel(fit.value().nv, t3.get("nv").as_number()) <= VALUE_BOUND);
        worst.press = std::fmax(worst.press, rel(fit.value().press, t3.get("press").as_number()));
        worst.nv = std::fmax(worst.nv, rel(fit.value().nv, t3.get("nv").as_number()));
    }
    for (int32_t taps = 3; taps <= 5; taps += 2) {
        auto pr = modem::eq_press(R.const_span(), n, p, b.const_span(), taps, false);
        assert_true("eq_press succeeds", pr.has_value() && pr.value().succeeded());
        const double want = e.get(taps == 3 ? "press_3" : "press_5").as_number();
        {
            expect_true("PRESS agrees with the stored value within the bound", rel(pr.value().press, want) <= VALUE_BOUND);
            worst.press = std::fmax(worst.press, rel(pr.value().press, want));
        }
    }
}

// xorshift32 stream of tools/gen_cpp_rx_vectors.py xorshift_complex
Buffer<Cf> xorshift_stream(uint32_t seed, int32_t n) {
    Buffer<Cf> x = assert_ok("Buffer for the xorshift stream", Buffer<Cf>::create(n));
    uint32_t s = seed;
    auto draw = [&s]() {
        s ^= s << 13;
        s ^= s >> 17;
        s ^= s << 5;
        return static_cast<float>(static_cast<double>(static_cast<int32_t>(s)) / 2147483648.0);
    };
    for (int32_t i = 0; i < n; i++) {
        const float re = draw();
        const float im = draw();
        x[i] = Cf(re, im);
    }
    return x;
}

double check_regressors(const JsonValue& list) {
    double worst = 0.0;
    for (int32_t k = 0; k < list.count(); k++) {
        const JsonValue c = list.at(k);
        const int32_t n_m = static_cast<int32_t>(c.get("n_m").as_int()), count = static_cast<int32_t>(c.get("count").as_int());
        const int32_t step = static_cast<int32_t>(c.get("step").as_int()), ntaps = static_cast<int32_t>(c.get("ntaps").as_int());
        const double p0 = c.get("p0").as_number(), spacing = c.get("spacing").as_number();
        Buffer<Cf> m = xorshift_stream(static_cast<uint32_t>(c.get("seed").as_int()), n_m);
        Buffer<double> pos = assert_ok("Buffer for the positions", Buffer<double>::create(count));
        for (int32_t i = 0; i < count; i++)
            pos[i] = p0 + spacing * static_cast<double>(i);
        Buffer<Cf> R = assert_ok("Buffer for the regressors", Buffer<Cf>::create(static_cast<ptrdiff_t>(count) * ntaps));
        assert_no_error("eq_regressors", modem::eq_regressors(m.const_span(), pos.const_span(), step, ntaps, R.span()));
        const JsonValue rows = c.get("rows"), values = c.get("values");
        double rms = 0.0;
        for (int32_t i = 0; i < values.count(); i++)
            rms += values.at(i).as_number() * values.at(i).as_number();
        rms = std::sqrt(rms / (values.count() / 2));
        for (int32_t r = 0; r < rows.count(); r++)
            for (int32_t j = 0; j < ntaps; j++) {
                const int32_t row = static_cast<int32_t>(rows.at(r).as_int());
                const Cd want = flat_at(values, r * ntaps + j);
                const Cf got = R[row * ntaps + j];
                const double e = std::abs(Cd(got.real(), got.imag()) - want) / rms;
                expect_true("regressor agrees with the stored value within the bound (relative to the RMS)", e <= REGRESSOR_BOUND);
                worst = std::fmax(worst, e);
            }
    }
    return worst;
}

void check_case(const JsonValue& c, Worst& worst) {
    const int32_t n = static_cast<int32_t>(c.get("rows").as_int()), p = 9;
    const bool with_const = c.get("const").as_bool();
    Buffer<Cf> R = hex_floats(c.get("R_hex"), n * p), b = hex_floats(c.get("b_hex"), n);
    const JsonValue cl = c.get("counts");
    Buffer<int32_t> counts = assert_ok("Buffer for the tap counts", Buffer<int32_t>::create(cl.count() > 0 ? cl.count() : 1));
    for (int32_t i = 0; i < cl.count(); i++)
        counts[i] = static_cast<int32_t>(cl.at(i).as_int());
    const Span<const int32_t> count_span(counts.data(), cl.count());
    worst.cases++;

    // every candidate on its own: PRESS (with the constant factor) and nv
    const JsonValue cands = c.get("candidates");
    for (int32_t i = 0; i < cands.count(); i++) {
        const JsonValue cd = cands.at(i);
        const int32_t taps = static_cast<int32_t>(cd.get("taps").as_int());
        const bool k = cd.get("const").as_bool();
        Cd w[10];
        auto fit = modem::eq_train(R.const_span(), n, p, p / 2 - taps / 2, taps, k, b.const_span(), Span<Cd>(w, 10));
        assert_true("eq_train of the candidate succeeds", fit.has_value());
        const double press = fit.value().press * (k ? 1.0 + EQ_CONST_TOL : 1.0);
        expect_true("PRESS of the candidate agrees with the stored value within the bound", rel(press, cd.get("press").as_number()) <= VALUE_BOUND);
        expect_true("noise variance of the candidate agrees with the stored value within the bound", rel(fit.value().nv, cd.get("nv").as_number()) <= VALUE_BOUND);
        worst.candidate_press = std::fmax(worst.candidate_press, rel(press, cd.get("press").as_number()));
        worst.candidate_nv = std::fmax(worst.candidate_nv, rel(fit.value().nv, cd.get("nv").as_number()));
        worst.candidates++;
        if (!k) {
            auto pr = modem::eq_press(R.const_span(), n, p, b.const_span(), taps, false);
            expect_true("eq_press gives exactly the PRESS of eq_train", pr.has_value() && pr.value().press == fit.value().press);
        }
    }

    // the selection
    Cd w[10];
    auto sel = modem::eq_train_select(R.const_span(), n, p, b.const_span(), count_span, with_const, Span<Cd>(w, with_const ? p + 1 : p));
    assert_true("eq_train_select succeeds", sel.has_value());
    const int32_t py_taps = static_cast<int32_t>(c.get("taps").as_int());
    const bool py_const = c.get("constant").as_bool();
    if (sel.value().taps != py_taps || sel.value().constant != py_const) {
        // a different decision: a tie only when the two candidates' PRESS (from Python) differ by less than the float32 resolution
        double p_py = -1.0, p_cpp = -1.0;
        for (int32_t i = 0; i < cands.count(); i++) {
            const JsonValue cd = cands.at(i);
            const int32_t t = static_cast<int32_t>(cd.get("taps").as_int());
            const bool k = cd.get("const").as_bool();
            if (t == py_taps && k == py_const)
                p_py = cd.get("press").as_number();
            if (t == sel.value().taps && k == sel.value().constant)
                p_cpp = cd.get("press").as_number();
        }
        const double r = rel(p_py, p_cpp);
        if (p_py > 0.0 && p_cpp > 0.0 && r < TIE_REL) {
            worst.ties++;
            worst.max_tie_rel = std::fmax(worst.max_tie_rel, r);
            printf("    tie (float32 rule): %s: C++ %d taps%s, Python %d taps%s, PRESS differ by %.3g relative\n", c.get("name").as_string().chars(),
                   sel.value().taps, sel.value().constant ? " + const" : "", py_taps, py_const ? " + const" : "", r);
        } else {
            worst.fails++;
            fprintf(stderr, "  FAIL %s: C++ chose %d taps%s, Python %d taps%s (PRESS relative difference %.3g)\n", c.get("name").as_string().chars(),
                    sel.value().taps, sel.value().constant ? " + const" : "", py_taps, py_const ? " + const" : "", r);
            expect_true("the selection differs from Python and is no tie", false);
        }
        return;
    }
    const JsonValue wj = c.get("w");
    double wmax = 0.0, werr = 0.0;
    const int32_t nw = with_const ? p + 1 : p;
    assert_equals("the stored weights are nw complex values", 2 * nw, wj.count());
    for (int32_t j = 0; j < nw; j++) {
        wmax = std::fmax(wmax, std::abs(flat_at(wj, j)));
        werr = std::fmax(werr, std::abs(w[j] - flat_at(wj, j)));
    }
    expect_true("weights agree with the stored weights within the bound (of the largest weight)", werr <= WEIGHT_BOUND * wmax);
    expect_true("noise variance agrees with the stored value within the bound", rel(sel.value().nv, c.get("nv").as_number()) <= VALUE_BOUND);
    expect_true("PRESS agrees with the stored value within the bound", rel(sel.value().press, c.get("press").as_number()) <= VALUE_BOUND);
    worst.weights = std::fmax(worst.weights, werr / wmax);
    worst.nv = std::fmax(worst.nv, rel(sel.value().nv, c.get("nv").as_number()));
    worst.press = std::fmax(worst.press, rel(sel.value().press, c.get("press").as_number()));
    // apply with the chosen weights reproduces R w (the offset weight is returned)
    Buffer<Cf> z = assert_ok("Buffer for the equalised values", Buffer<Cf>::create(n));
    const Cd off = modem::eq_apply(R.const_span(), n, p, Span<const Cd>(w, nw), z.span());
    expect_true("eq_apply returns the offset weight (zero without a constant)", with_const ? off == w[p] : off == Cd(0.0, 0.0));
    Cd s(0.0, 0.0);
    for (int32_t j = 0; j < p; j++)
        s += Cd(R[(n - 1) * p + j].real(), R[(n - 1) * p + j].imag()) * w[j];
    expect_true("the last equalised value is the sum of the last row times the weights", std::abs(Cd(z[n - 1].real(), z[n - 1].imag()) - s) <= 1e-6 * (std::abs(s) + 1e-3));
}

}  // namespace

void check_equalizer(const JsonValue& root, const char* path) {
    Worst worst;
    const JsonValue stored = root.get("stored");
    assert_true("the vector file names the stored stage vectors", stored.is_valid());
    {
        const JsonDocument d = assert_ok("parse the stored stage vectors", JsonDocument::parse_file(stored.as_string().chars()));
        check_stored_lagrange(d.root().get("lagrange"), worst);
        check_stored_equalizer(d.root().get("equalizer"), worst);
    }
    const double reg = check_regressors(root.get("regressors"));
    const JsonValue cases = root.get("cases");
    expect_true("the vector file has a list of cases", cases.is_valid());
    for (int32_t i = 0; i < cases.count(); i++)
        check_case(cases.at(i), worst);
    printf("  %s equalizer: %ld cases, %ld candidates: weights %.3g (of the largest weight), nv %.3g, PRESS %.3g relative (selection), candidates PRESS %.3g nv %.3g;"
           " lagrange %.3g, regressors %.3g of the RMS; ties %ld (max relative %.3g), selection failures %ld\n",
           path, worst.cases, worst.candidates, worst.weights, worst.nv, worst.press, worst.candidate_press, worst.candidate_nv, worst.lagrange, reg, worst.ties,
           worst.max_tie_rel, worst.fails);
}

}  // namespace modem_test

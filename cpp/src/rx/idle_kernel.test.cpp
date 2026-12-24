// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/idle_kernel.h"

#include <cmath>
#include <cstring>

#include "base/buffer.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

Buffer<Cf> noise(int32_t n, uint32_t seed) {
    Buffer<Cf> x = assert_ok("Buffer of n samples", Buffer<Cf>::create(n));
    uint32_t s = seed;
    for (int32_t i = 0; i < n; i++) {
        s = s * 1664525u + 1013904223u;
        const float re = static_cast<float>(static_cast<int32_t>(s)) / 2147483648.0f;
        s = s * 1664525u + 1013904223u;
        x[i] = Cf(re, static_cast<float>(static_cast<int32_t>(s)) / 2147483648.0f);
    }
    return x;
}

#ifdef MODEM_HAVE_NEON
double rel_rms_difference(const Cf* a, const Cf* b, int32_t n) {
    double rms = 0.0, worst = 0.0;
    for (int32_t j = 0; j < n; j++)
        rms += static_cast<double>(std::norm(a[j]));
    rms = std::sqrt(rms / n);
    for (int32_t j = 0; j < n; j++)
        worst = std::fmax(worst, static_cast<double>(std::abs(a[j] - b[j])) / rms);
    return worst;
}

#endif

}  // namespace

static TestSuite idle_kernel_suite("IdleKernel", [](Tester& it) {
    it("the FIR kernel matches the definition and the production kernel matches the scalar one", [] {
        // the production kernel of this build must agree with the scalar reference to 1e-5 of the output RMS (identical for the scalar variant)
        const int32_t taps_n = 125, step = 4, count = 40;
        const Buffer<Cf> x = noise(step * (count - 1) + taps_n, 3);
        Buffer<float> h = assert_ok("Buffer of taps", Buffer<float>::create(taps_n));
        for (int32_t u = 0; u < taps_n; u++)
            h[u] = std::sin(0.1f * static_cast<float>(u)) / static_cast<float>(u + 1);
        Buffer<Cf> a = assert_ok("Buffer a of count outputs", Buffer<Cf>::create(count)), b = assert_ok("Buffer b of count outputs", Buffer<Cf>::create(count));
        idle_fir_scalar(h.const_span(), x.const_span(), step, a.span());
        idle_fir(h.const_span(), x.const_span(), step, b.span());
        double rms = 0.0, worst = 0.0;
        for (int32_t j = 0; j < count; j++) {
            double re = 0.0, im = 0.0;
            for (int32_t u = 0; u < taps_n; u++) {
                re += static_cast<double>(h[u]) * static_cast<double>(x[step * j + u].real());
                im += static_cast<double>(h[u]) * static_cast<double>(x[step * j + u].imag());
            }
            expect_near("scalar FIR real part against the definition", re, a[j].real(), 1e-5);
            expect_near("scalar FIR imaginary part against the definition", im, a[j].imag(), 1e-5);
            rms += static_cast<double>(std::norm(a[j]));
        }
        rms = std::sqrt(rms / count);
        for (int32_t j = 0; j < count; j++)
            worst = std::fmax(worst, static_cast<double>(std::abs(a[j] - b[j])) / rms);
        expect_true("worst <= 1e-5", worst <= 1e-5);
    });
    it("the gate row is the product of samples and pattern with its energy, and the max norm skips NaN", [] {
        const Buffer<Cf> m = noise(130, 9), p = noise(64, 10);
        Buffer<Cf> row_a = assert_ok("Buffer row_a of 64", Buffer<Cf>::create(64)), row_b = assert_ok("Buffer row_b of 64", Buffer<Cf>::create(64));
        const float ea = idle_gate_row_scalar(m.const_span(), 2, p.const_span(), row_a.span());
        const float eb = idle_gate_row(m.const_span(), 2, p.const_span(), row_b.span());
        double energy = 0.0;
        for (int32_t k = 0; k < 64; k++) {
            energy += static_cast<double>(std::norm(m[2 * k]));
            const Cf want = m[2 * k] * p[k];
            expect_near("row_a[k].real()", want.real(), row_a[k].real(), 1e-6);
            expect_near("row_a[k].imag()", want.imag(), row_a[k].imag(), 1e-6);
            expect_near("row_b[k].real()", row_a[k].real(), row_b[k].real(), 1e-6);
        }
        expect_near("ea", energy, ea, 1e-4);
        expect_near("eb", ea, eb, 1e-4);
        Buffer<Cf> v = assert_ok("Buffer of 5 samples", Buffer<Cf>::create(5));
        v[1] = Cf(3.0f, 4.0f);
        v[2] = Cf(NAN, 1.0f);   // never compares greater: skipped
        v[3] = Cf(1.0f, 1.0f);
        expect_near("idle_max_norm_scalar(v.data(), 5)", 25.0, idle_max_norm_scalar(v.const_span()), 1e-6);
        expect_near("idle_max_norm(v.data(), 5)", 25.0, idle_max_norm(v.const_span()), 1e-6);
    });
    it("window sums equal the direct sums and silence gives zeros", [] {
        const int32_t n = 700, w = 100;
        const Buffer<Cf> x = noise(n, 12);
        Buffer<double> s = assert_ok("Buffer s of window sums", Buffer<double>::create(n - w + 1)), t = assert_ok("Buffer t of window sums", Buffer<double>::create(n - w + 1));
        idle_window_sums_scalar(x.const_span(), w, s.span());
        idle_window_sums(x.const_span(), w, t.span());
        for (int32_t i = 0; i <= n - w; i++) {
            double direct = 0.0;
            for (int32_t j = 0; j < w; j++)
                direct += static_cast<double>(x[i + j].real()) * x[i + j].real() + static_cast<double>(x[i + j].imag()) * x[i + j].imag();
            expect_near("s[i]", direct, s[i], 1e-10 * (1.0 + direct));
            expect_true("t[i] == s[i] || std::fabs(t[i] - s[i]) <= 1e-10 * (1.0 + direct)", t[i] == s[i] || std::fabs(t[i] - s[i]) <= 1e-10 * (1.0 + direct));
        }
        // silence gives zeros (the running sums are clamped at 0)
        Buffer<Cf> zeros = assert_ok("Buffer of 300 zeros", Buffer<Cf>::create(300));
        Buffer<double> z = assert_ok("Buffer of 201 sums", Buffer<double>::create(201));
        idle_window_sums(zeros.const_span(), 100, z.span());
        for (int32_t i = 0; i <= 200; i++)
            expect_true("z[i] == 0.0", z[i] == 0.0);
    });
#ifdef MODEM_HAVE_NEON
    it("the NEON FIR matches the scalar FIR for odd and even tap counts and for edge output counts", [] {
        // NEON kernels against the scalar ones: random inputs, odd and even tap counts, counts around the 8-output blocks, steps 1 and 4
        const int32_t tap_counts[] = {1, 2, 3, 4, 63, 64, 125, 129, 256};
        const int32_t counts[] = {1, 2, 7, 8, 9, 15, 16, 17, 40, 367};
        const int32_t steps[] = {1, 4};
        uint32_t seed = 100;
        for (int32_t nt : tap_counts)
            for (int32_t count : counts)
                for (int32_t step : steps) {
                    const Buffer<Cf> x = noise(step * (count - 1) + nt, seed++);
                    Buffer<float> h = assert_ok("Buffer of nt taps", Buffer<float>::create(nt));
                    for (int32_t u = 0; u < nt; u++)
                        h[u] = std::cos(0.37f * static_cast<float>(u)) / static_cast<float>(1 + u % 17);
                    Buffer<Cf> a = assert_ok("Buffer a of count outputs", Buffer<Cf>::create(count)), b = assert_ok("Buffer b of count outputs", Buffer<Cf>::create(count));
                    idle_fir_scalar(h.const_span(), x.const_span(), step, a.span());
                    idle_fir_neon(h.const_span(), x.const_span(), step, b.span());
                    expect_true("rel_rms_difference(a.data(), b.data(), count) <= 1e-5", rel_rms_difference(a.data(), b.data(), count) <= 1e-5);
                }
    });
#endif
});

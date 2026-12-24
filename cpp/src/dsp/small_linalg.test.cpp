// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "dsp/small_linalg.h"

#include <cmath>

#include "base/matrix.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<double> Cd;

double uniform(uint32_t& s) {
    s ^= s << 13;
    s ^= s >> 17;
    s ^= s << 5;
    return static_cast<double>(static_cast<int32_t>(s)) / 2147483648.0;
}

// A = B^H B + diag (Hermitian positive definite), B with p + 2 rows
void make_pd(int32_t p, uint32_t seed, double diag, Cd* a) {
    uint32_t s = seed;
    Cd b[(LINALG_MAX_DIM + 2) * LINALG_MAX_DIM];
    for (int32_t i = 0; i < (p + 2) * p; i++) {
        const double re = uniform(s), im = uniform(s);
        b[i] = Cd(re, im);
    }
    for (int32_t j = 0; j < p; j++)
        for (int32_t k = 0; k < p; k++) {
            Cd v(j == k ? diag : 0.0, 0.0);
            for (int32_t i = 0; i < p + 2; i++)
                v += std::conj(b[i * p + j]) * b[i * p + k];
            a[j * p + k] = v;
        }
}

}  // namespace

static TestSuite small_linalg_suite("SmallLinalg", [](Tester& it) {
    it("the Cholesky inverse is Hermitian and inverts the matrix and the solve reproduces the right-hand side", [] {
        for (int32_t p = 1; p <= 10; p++) {
            Cd a[100], l[100], inv[100], col[10], x[10], rhs[10];
            make_pd(p, 1000 + p, 0.5, a);
            for (int32_t i = 0; i < p * p; i++)
                l[i] = a[i];
            expect_true("Cholesky factorisation of a positive definite matrix succeeds", cholesky_factor(MatrixSpan<Cd>(l, p, p, p)));
            cholesky_inverse(MatrixSpan<const Cd>(l, p, p, p), MatrixSpan<Cd>(inv, p, p, p), Span<Cd>(col, p));
            double worst = 0.0;
            for (int32_t j = 0; j < p; j++)
                for (int32_t k = 0; k < p; k++) {
                    Cd s(0.0, 0.0);
                    for (int32_t m = 0; m < p; m++)
                        s += a[j * p + m] * inv[m * p + k];
                    worst = std::fmax(worst, std::abs(s - Cd(j == k ? 1.0 : 0.0, 0.0)));
                    worst = std::fmax(worst, std::abs(inv[j * p + k] - std::conj(inv[k * p + j])));   // Hermitian
                }
            expect_true("A times its inverse is the identity and the inverse is Hermitian (within 1e-11)", worst < 1e-11);
            uint32_t s = 77 + p;
            for (int32_t i = 0; i < p; i++) {
                const double re = uniform(s), im = uniform(s);
                rhs[i] = x[i] = Cd(re, im);
            }
            cholesky_solve(MatrixSpan<const Cd>(l, p, p, p), Span<Cd>(x, p));
            for (int32_t j = 0; j < p; j++) {
                Cd r(0.0, 0.0);
                for (int32_t k = 0; k < p; k++)
                    r += a[j * p + k] * x[k];
                expect_true("A times the solution reproduces the right-hand side (within 1e-11)", std::abs(r - rhs[j]) < 1e-11);
            }
        }
    });
    it("indefinite, zero, singular and NaN matrices fail the Cholesky factorisation", [] {
        Cd a[4] = {Cd(1, 0), Cd(0, 0), Cd(2, 0), Cd(1, 0)};   // [[1, 2], [2, 1]]: indefinite
        expect_true("an indefinite matrix fails", !cholesky_factor(MatrixSpan<Cd>(a, 2, 2, 2)));
        Cd z[4] = {Cd(0, 0), Cd(0, 0), Cd(0, 0), Cd(0, 0)};
        expect_true("a zero matrix fails", !cholesky_factor(MatrixSpan<Cd>(z, 2, 2, 2)));
        Cd s[4] = {Cd(1, 0), Cd(0, 0), Cd(1, 0), Cd(1, 0)};   // [[1, 1], [1, 1]]: singular
        expect_true("a singular matrix fails", !cholesky_factor(MatrixSpan<Cd>(s, 2, 2, 2)));
        Cd n[1] = {Cd(NAN, 0)};
        expect_true("a NaN matrix fails", !cholesky_factor(MatrixSpan<Cd>(n, 1, 1, 1)));
    });
});

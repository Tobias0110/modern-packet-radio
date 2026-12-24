// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// std::complex<float> multiply with and without -fcx-limited-range (without: library call __mulsc3 for NaN handling).
// Built twice by build.sh; the variant name comes from -DVARIANT. A hand-written multiply is the reference.
#include <complex>
#include "bench.h"

#ifndef VARIANT
#define VARIANT "unknown"
#endif

constexpr int N = 4096;
static std::complex<float> za[N], zb[N], zc[N];
static std::complex<double> da[N], db[N], dc[N];
static float ar[N], ai[N], br[N], bi[N], cr[N], ci[N];

int main() {
    bench::Rng r;
    for (int i = 0; i < N; i++) {
        za[i] = {r.uni(), r.uni()}; zb[i] = {r.uni(), r.uni()};
        da[i] = {r.uni(), r.uni()}; db[i] = {r.uni(), r.uni()};
        ar[i] = za[i].real(); ai[i] = za[i].imag(); br[i] = zb[i].real(); bi[i] = zb[i].imag();
    }
    auto s1 = bench::measure([&] { for (int i = 0; i < N; i++) zc[i] = za[i] * zb[i]; bench::sink(zc); }, 40, 100);
    bench::emit("cmul", VARIANT, "std_complex_float", s1, N, "cmul");
    auto s2 = bench::measure([&] { for (int i = 0; i < N; i++) dc[i] = da[i] * db[i]; bench::sink(dc); }, 40, 100);
    bench::emit("cmul", VARIANT, "std_complex_double", s2, N, "cmul");
    auto s3 = bench::measure([&] {
        for (int i = 0; i < N; i++) { cr[i] = ar[i] * br[i] - ai[i] * bi[i]; ci[i] = ar[i] * bi[i] + ai[i] * br[i]; }
        bench::sink(cr);
    }, 40, 100);
    bench::emit("cmul", VARIANT, "manual_float", s3, N, "cmul");
    // the product must agree with the manual version (finite inputs)
    double e = 0;
    for (int i = 0; i < N; i++) e += std::fabs(zc[i].real() - cr[i]);
    bench::emit_value("cmul", VARIANT, "agree_with_manual", e < 1e-2 ? 1 : 0, "flag");
    return 0;
}

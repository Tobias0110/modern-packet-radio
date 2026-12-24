// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Eigen-based against plain kernel (review 2 should-fix: Eigen on 256-512 MB). The SAME file is compiled twice
// by build.sh (-DUSE_EIGEN or not); build.sh records compile time and peak memory (/usr/bin/time -v);
// this program records the runtime. Kernel: the equalizer training step, normal equations of a
// 64 x 15 complex regressor matrix (A = X^H X + lambda I, b = X^H y) followed by a Cholesky solve.
#include <cmath>
#include "bench.h"
#include "kernels.h"
#ifdef USE_EIGEN
#include <Eigen/Dense>
#endif

constexpr int R = 64, N = 15;
static float Xre[R * N], Xim[R * N], yre[R], yim[R];

#ifdef USE_EIGEN
static void kernel(float* out_re, float* out_im) {
    using M = Eigen::Matrix<std::complex<float>, R, N, Eigen::RowMajor>;
    Eigen::Map<const Eigen::Matrix<float, R, N, Eigen::RowMajor>> xr(Xre), xi(Xim);
    M X = xr.cast<std::complex<float>>() + std::complex<float>(0, 1) * xi.cast<std::complex<float>>();
    Eigen::Matrix<std::complex<float>, R, 1> y;
    for (int i = 0; i < R; i++) y(i) = {yre[i], yim[i]};
    Eigen::Matrix<std::complex<float>, N, N> A = X.adjoint() * X;
    A.diagonal().array() += 0.1f;
    Eigen::Matrix<std::complex<float>, N, 1> b = X.adjoint() * y;
    Eigen::Matrix<std::complex<float>, N, 1> w = A.llt().solve(b);
    for (int i = 0; i < N; i++) { out_re[i] = w(i).real(); out_im[i] = w(i).imag(); }
}
#else
static void kernel(float* out_re, float* out_im) {
    static float Are[N * N], Aim[N * N];
    for (int i = 0; i < N; i++)
        for (int j = 0; j <= i; j++) {
            float sr = 0, si = 0;
            for (int k = 0; k < R; k++) {  // conj(X[k,i]) X[k,j]
                float ar = Xre[k * N + i], ai = -Xim[k * N + i], br = Xre[k * N + j], bi = Xim[k * N + j];
                sr += ar * br - ai * bi;
                si += ar * bi + ai * br;
            }
            Are[i * N + j] = sr + (i == j ? 0.1f : 0.f);
            Aim[i * N + j] = si;
        }
    for (int i = 0; i < N; i++) {
        float sr = 0, si = 0;
        for (int k = 0; k < R; k++) {
            float ar = Xre[k * N + i], ai = -Xim[k * N + i];
            sr += ar * yre[k] - ai * yim[k];
            si += ar * yim[k] + ai * yre[k];
        }
        out_re[i] = sr;
        out_im[i] = si;
    }
    kern::chol_solve<float, N>(Are, Aim, out_re, out_im);
}
#endif

int main() {
    bench::Rng r;
    for (int i = 0; i < R * N; i++) { Xre[i] = r.uni(); Xim[i] = r.uni(); }
    for (int i = 0; i < R; i++) { yre[i] = r.uni(); yim[i] = r.uni(); }
    static float wr[N], wi[N];
#ifdef USE_EIGEN
    const char* v = "eigen";
#else
    const char* v = "plain";
#endif
#ifdef USE_EIGEN
    // Test-only allocation check (task 0054 item 5b): build.sh adds -DEIGEN_RUNTIME_NO_MALLOC for this variant, so an
    // Eigen heap allocation inside the processing section aborts with an assertion. Production code does not use this.
    auto s = bench::measure([&] {
        Eigen::internal::set_is_malloc_allowed(false);
        kernel(wr, wi);
        Eigen::internal::set_is_malloc_allowed(true);
        bench::sink(wr);
    }, 40, 500);
#else
    auto s = bench::measure([&] { kernel(wr, wi); bench::sink(wr); }, 40, 500);
#endif
    bench::emit("eigen_vs_plain", v, "train_64x15", s, 1, "trainings");
    // checksum so that the two variants can be compared by the parser / by eye
    double cs = 0;
    for (int i = 0; i < N; i++) cs += wr[i] + 2 * wi[i];
    bench::emit_value("eigen_vs_plain", v, "checksum", cs, "sum");
    return 0;
}

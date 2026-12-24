// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Complex 9x9 Cholesky plus solve (equalizer training), double against float; and the
// complex multiply-accumulate rate, double against float (is the double penalty on the A7 as large as feared?).
#include <cmath>
#include "bench.h"
#include "kernels.h"

template <class T, int N>
static void solve_bench(const char* name) {
    static T A0re[N * N], A0im[N * N], b0re[N], b0im[N];
    static T Are[N * N], Aim[N * N], bre[N], bim[N];
    bench::Rng r;
    static T Bre[2 * N * N], Bim[2 * N * N];
    for (int i = 0; i < 2 * N * N; i++) { Bre[i] = T(r.uni()); Bim[i] = T(r.uni()); }
    // A = B^H B + I with B (2N x N)
    for (int i = 0; i < N; i++)
        for (int j = 0; j < N; j++) {
            T sr = 0, si = 0;
            for (int k = 0; k < 2 * N; k++) {  // conj(B[k,i]) * B[k,j]
                T ar = Bre[k * N + i], ai = -Bim[k * N + i], br = Bre[k * N + j], bi = Bim[k * N + j];
                sr += ar * br - ai * bi;
                si += ar * bi + ai * br;
            }
            A0re[i * N + j] = sr + (i == j ? T(1) : T(0));
            A0im[i * N + j] = si;
        }
    for (int i = 0; i < N; i++) { b0re[i] = T(r.uni()); b0im[i] = T(r.uni()); }
    bool ok = true;
    auto s = bench::measure([&] {
        std::memcpy(Are, A0re, sizeof Are); std::memcpy(Aim, A0im, sizeof Aim);
        std::memcpy(bre, b0re, sizeof bre); std::memcpy(bim, b0im, sizeof bim);
        ok = kern::chol_solve<T, N>(Are, Aim, bre, bim);
        bench::sink(bre);
    }, 40, 2000);
    bench::emit("linalg", name, "chol_solve_9x9", s, 1, "solves");
    // residual check: A x = b
    double res = 0;
    for (int i = 0; i < N; i++) {
        double sr = 0, si = 0;
        for (int j = 0; j < N; j++) {
            double ar = A0re[i * N + j], ai = A0im[i * N + j];
            sr += ar * bre[j] - ai * bim[j];
            si += ar * bim[j] + ai * bre[j];
        }
        res = std::fmax(res, std::fabs(sr - b0re[i]) + std::fabs(si - b0im[i]));
    }
    bench::emit_value("linalg", name, "residual", ok ? res : 1e9, "abs");
}

// complex MAC, in-L1 arrays (4096 elements)
template <class T>
static void mac_bench(const char* name) {
    constexpr int M = 4096;
    static T ar[M], ai[M], br[M], bi[M];
    bench::Rng r;
    for (int i = 0; i < M; i++) { ar[i] = T(r.uni()); ai[i] = T(r.uni()); br[i] = T(r.uni()); bi[i] = T(r.uni()); }
    T accr = 0, acci = 0;
    auto s = bench::measure([&] {
        T sr = 0, si = 0;
        for (int i = 0; i < M; i++) {
            sr += ar[i] * br[i] - ai[i] * bi[i];
            si += ar[i] * bi[i] + ai[i] * br[i];
        }
        accr += sr; acci += si;
        bench::sink(&accr);
    }, 40, 200);
    bench::emit("linalg", name, "complex_mac_L1", s, M, "cmac");
    bench::sink(&acci);
}

int main() {
    solve_bench<double, 9>("chol9_f64");
    solve_bench<float, 9>("chol9_f32");
    mac_bench<double>("cmac_f64");
    mac_bench<float>("cmac_f32");
    return 0;
}

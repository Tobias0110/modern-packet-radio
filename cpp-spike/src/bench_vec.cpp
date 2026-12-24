// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Auto-vectorisation claim (review item 4): float dot product and complex FIR, built twice
// (with and without -ffast-math, see build.sh). disasm_check.sh counts the q-register vmla.f32 / vfma.f32.
#include "bench.h"
#include "kernels.h"

extern "C" {
float dot_f32(const float* a, const float* b, int n);
void cfir_f32(const float* xr, const float* xi, float* yr, float* yi, int n, const float* hr,
              const float* hi, int ntaps);
}

float dot_f32(const float* a, const float* b, int n) {
    float s = 0;
    for (int i = 0; i < n; i++) s += a[i] * b[i];
    return s;
}

void cfir_f32(const float* xr, const float* xi, float* yr, float* yi, int n, const float* hr,
              const float* hi, int ntaps) {
    for (int i = 0; i < n; i++) {
        float ar = 0, ai = 0;
        for (int k = 0; k < ntaps; k++) {
            ar += hr[k] * xr[i + k] - hi[k] * xi[i + k];
            ai += hr[k] * xi[i + k] + hi[k] * xr[i + k];
        }
        yr[i] = ar;
        yi[i] = ai;
    }
}

#ifndef VARIANT
#define VARIANT "unknown"
#endif

constexpr int N = 4096;
static float a[N], b[N], xr[N + 80], xi[N + 80], yr[N], yi[N], hr[65], hi[65];

int main() {
    bench::Rng r;
    for (int i = 0; i < N; i++) { a[i] = r.uni(); b[i] = r.uni(); }
    for (int i = 0; i < N + 80; i++) { xr[i] = r.uni(); xi[i] = r.uni(); }
    for (int k = 0; k < 65; k++) { hr[k] = r.uni() * 0.1f; hi[k] = r.uni() * 0.1f; }
    float acc = 0;
    auto s1 = bench::measure([&] { acc += dot_f32(a, b, N); bench::sink(&acc); }, 40, 500);
    bench::emit("vec", VARIANT, "dot4096_f32", s1, N, "mac");
    auto s2 = bench::measure([&] { cfir_f32(xr, xi, yr, yi, 1024, hr, hi, 65); bench::sink(yr); }, 30, 3);
    bench::emit("vec", VARIANT, "cfir65_f32", s2, 1024, "samples");
    return 0;
}

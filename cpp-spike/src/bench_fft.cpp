// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// FFT benchmark: naive radix-2 against PFFFT (if HAVE_PFFFT), complex float, 256 and 1024 points.
#include <cmath>
#include "bench.h"
#include "kernels.h"
#ifdef HAVE_PFFFT
extern "C" {
#include "pffft.h"
}
#endif

template <int N>
static void run_naive() {
    static kern::Fft<N> fft;
    static kern::cf in[N], out[N];
    bench::Rng r;
    for (int i = 0; i < N; i++) in[i] = {r.uni(), r.uni()};
    auto s = bench::measure([&] { fft.run(in, out); bench::sink(out); }, 60, 2000 / (N / 256));
    char p[32];
    std::snprintf(p, sizeof p, "n%d", N);
    bench::emit("fft", "naive_radix2", p, s, 1, "transforms");
    // correctness: single tone lands in the right bin
    for (int i = 0; i < N; i++)
        in[i] = {float(std::cos(2 * 3.14159265358979 * 5 * i / N)),
                 float(std::sin(2 * 3.14159265358979 * 5 * i / N))};
    fft.run(in, out);
    bench::emit_value("fft", "naive_radix2", p, std::fabs(out[5].re) > 0.9f * N ? 1 : 0, "tone_bin_ok");
}

#ifdef HAVE_PFFFT
template <int N>
static void run_pffft() {
    PFFFT_Setup* setup = pffft_new_setup(N, PFFFT_COMPLEX);
    float* in = (float*)pffft_aligned_malloc(sizeof(float) * 2 * N);
    float* out = (float*)pffft_aligned_malloc(sizeof(float) * 2 * N);
    float* work = (float*)pffft_aligned_malloc(sizeof(float) * 2 * N);
    bench::Rng r;
    for (int i = 0; i < 2 * N; i++) in[i] = r.uni();
    auto s = bench::measure(
        [&] { pffft_transform_ordered(setup, in, out, work, PFFFT_FORWARD); bench::sink(out); },
        60, 2000 / (N / 256));
    char p[32];
    std::snprintf(p, sizeof p, "n%d", N);
    bench::emit("fft", "pffft", p, s, 1, "transforms");
    for (int i = 0; i < N; i++) {
        in[2 * i] = float(std::cos(2 * 3.14159265358979 * 5 * i / N));
        in[2 * i + 1] = float(std::sin(2 * 3.14159265358979 * 5 * i / N));
    }
    pffft_transform_ordered(setup, in, out, work, PFFFT_FORWARD);
    bench::emit_value("fft", "pffft", p, std::fabs(out[10]) > 0.9f * N ? 1 : 0, "tone_bin_ok");
    pffft_aligned_free(in);
    pffft_aligned_free(out);
    pffft_aligned_free(work);
    pffft_destroy_setup(setup);
}
#endif

int main() {
    run_naive<256>();
    run_naive<1024>();
#ifdef HAVE_PFFFT
    run_pffft<256>();
    run_pffft<1024>();
#else
    bench::emit_value("fft", "pffft", "n1024", 0, "not_built");
#endif
    return 0;
}

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0075 item 2b: timing of the RX rate adapter (cpp/src/dsp/rate_adapter.h) per second of input at the device rates 192, 150 and 200 kS/s.
//   rate_adapter_bench [--reps K] [--seconds S] [--block N]
// For each rate: S seconds (default 1) of xorshift noise at the device rate go through RateAdapter::advance() in blocks of N (default 4096), median of K passes (default 21, after one
// warm-up pass). Reported: ms of CPU per second of INPUT at the device rate (divided by 1000: fraction of one core), the same per second of OUTPUT (226.4 kS/s), and the kernel
// alone (scalar, NEON where the build has it, production) on the same data, so that the 10 % rule of task 0074 item 4d can be applied to the adapter. One "RESULT {...}" JSON line per rate.
// Build here (cpp/build.py release, or cross --simd neon), run on the board by the owner's procedure (docs/nanopi-board-procedure.md: idle board, governor performance, temperature and
// frequency before and after, a throttled run is discarded). Nothing is transmitted, no hardware is used.
#include <algorithm>
#include <complex>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>

#include "base/buffer.h"
#include "base/func_pointer.h"
#include "dsp/rate_adapter.h"
#include "dsp/rate_adapter_kernel.h"
#include "must.h"

using namespace modem;

namespace {

typedef std::complex<float> Cf;

double now_seconds() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<double>(ts.tv_sec) + 1e-9 * static_cast<double>(ts.tv_nsec);
}

double median_of(Span<double> v) {
    const int32_t n = static_cast<int32_t>(v.size());
    std::sort(v.data(), v.data() + n);
    return n % 2 == 1 ? v[n / 2] : 0.5 * (v[n / 2 - 1] + v[n / 2]);
}

Buffer<Cf> noise_stream(int32_t n, uint32_t seed) {
    Buffer<Cf> x = must(Buffer<Cf>::create(n));
    uint32_t s = seed;
    auto draw = [&s]() {
        s ^= s << 13;
        s ^= s >> 17;
        s ^= s << 5;
        return static_cast<float>(static_cast<int32_t>(s)) / 2147483648.0f;
    };
    for (int32_t i = 0; i < n; i++) {
        const float re = draw();
        const float im = draw();
        x[i] = Cf(re, im);
    }
    return x;
}

using FirFn = FuncPointer<void(Span<const float>, int32_t, int32_t, int32_t, Span<const Cf>, Span<Cf>)>;

// the kernel alone over `count` outputs (one second of output), ms
double time_kernel_ms(FirFn f, const RateAdapter& a, const Buffer<Cf>& padded, int32_t count, Buffer<Cf>& out, int32_t reps, float& sink) {
    Buffer<double> v = must(Buffer<double>::create(reps));
    for (int32_t r = -1; r < reps; r++) {
        const double t0 = now_seconds();
        f(a.table(), a.up(), a.down(), 0, padded.const_span(), out.span().slice(0, count));
        const double dt = now_seconds() - t0;
        sink += out[count / 2].real();
        if (r >= 0)
            v[r] = dt * 1e3;
    }
    return median_of(v.span().slice(0, reps));
}

int run(int32_t io, double seconds, int32_t block, int32_t reps) {
    RateAdapter a = must(RateAdapter::create(io, block));
    const int32_t n_in = static_cast<int32_t>(seconds * io);
    const Buffer<Cf> x = noise_stream(n_in, 4242u + static_cast<uint32_t>(io));
    Buffer<Cf> out = must(Buffer<Cf>::create(a.block_capacity(block)));
    float sink = 0.0f;
    Buffer<double> v = must(Buffer<double>::create(reps));
    int64_t n_out = 0;
    for (int32_t r = -1; r < reps; r++) {
        a.reset();
        const double t0 = now_seconds();
        for (int32_t pos = 0; pos < n_in; pos += block) {
            const int32_t len = std::min(block, n_in - pos);
            auto got = a.advance(Span<const Cf>(x.data() + pos, len), out.span());
            if (got.is_error()) {
                fprintf(stderr, "rate_adapter_bench: advance failed\n");
                return 1;
            }
            sink += out[0].real();
        }
        const double dt = now_seconds() - t0;
        n_out = a.output_count();
        if (r >= 0)
            v[r] = dt * 1e3;
    }
    const double ms = median_of(v.span().slice(0, reps));
    const double per_in = ms / seconds;
    const double out_seconds = static_cast<double>(n_out) / 226400.0;
    // the kernel alone, one second of output (zero history in front of the input is irrelevant for the timing)
    const int32_t count = 226400;
    const int32_t padded_n = static_cast<int32_t>((static_cast<int64_t>(count) * a.down()) / a.up()) + 16;
    const Buffer<Cf> padded = noise_stream(padded_n, 99u);
    Buffer<Cf> kout = must(Buffer<Cf>::create(count));
    const double sc = time_kernel_ms(rate_adapter_fir_scalar, a, padded, count, kout, reps, sink);
#ifdef MODEM_HAVE_NEON
    const double ne = time_kernel_ms(rate_adapter_fir_neon, a, padded, count, kout, reps, sink);
#else
    const double ne = -1.0;
#endif
    const double pr = time_kernel_ms(rate_adapter_fir, a, padded, count, kout, reps, sink);
    printf("%7d Hz  L/M %3d/%3d  advance(): %7.3f ms per s of input, %7.3f ms per s of output (= core fraction x 1000)  | kernel per s of output: scalar %7.3f, neon %s, production %7.3f ms (%s)\n", io,
           a.up(), a.down(), per_in, ms / out_seconds, sc, ne > 0.0 ? "see RESULT" : "     -", pr, rate_adapter_kernel_variant());
    printf("RESULT {\"op\": \"rate_adapter\", \"io_rate_hz\": %d, \"l\": %d, \"m\": %d, \"block\": %d, \"seconds\": %.3f, \"advance_ms_per_s_input\": %.4f, \"advance_ms_per_s_output\": %.4f, "
           "\"core_fraction\": %.5f, \"kernel_scalar_ms_per_s_output\": %.4f, \"kernel_neon_ms_per_s_output\": %.4f, \"kernel_production_ms_per_s_output\": %.4f, \"reps\": %d, \"kernel\": \"%s\"}\n",
           io, a.up(), a.down(), block, seconds, per_in, ms / out_seconds, ms / out_seconds / 1e3, sc, ne, pr, reps, rate_adapter_kernel_variant());
    if (sink == 12345.678f)   // keeps the results observable
        return 1;
    return 0;
}

}  // namespace

int main(int argc, char** argv) {
    int32_t reps = 21, block = 4096;
    double seconds = 1.0;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--reps") == 0 && i + 1 < argc)
            reps = atoi(argv[++i]);
        else if (strcmp(argv[i], "--seconds") == 0 && i + 1 < argc)
            seconds = atof(argv[++i]);
        else if (strcmp(argv[i], "--block") == 0 && i + 1 < argc)
            block = atoi(argv[++i]);
        else {
            fprintf(stderr, "usage: rate_adapter_bench [--reps K] [--seconds S] [--block N]\n");
            return 2;
        }
    }
    if (reps < 1 || block < 1 || seconds <= 0.0) {
        fprintf(stderr, "rate_adapter_bench: reps, block and seconds must be positive\n");
        return 2;
    }
    printf("rate adapter bench: kernel %s; median of %d passes (+ warm-up), blocks of %d\n", rate_adapter_kernel_variant(), reps, block);
    int rc = 0;
    const int32_t rates[3] = {192000, 150000, 200000};
    for (int32_t io : rates)
        rc |= run(io, seconds, block, reps);
    return rc;
}

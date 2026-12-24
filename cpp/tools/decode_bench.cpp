// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0075 item 3b: timing of the payload decode chain (cpp/src/rx/payload_decode.h) per codeword and mode.
//   decode_bench [--reps K] [--bytes B]
// For each of the 11 modes one codeword of B bytes on the air (default 500 = MAX_CW_BYTES, 4000 info bits) of xorshift noise symbols goes through the soft demapper alone and through
// decode_codeword() (demap + quantise + deinterleave + depuncture + Viterbi); median of K passes (default 21, after a warm-up). Reported in ms per codeword; the rest (quantise, deinterleave with its permutation, depuncture, Viterbi) is the
// difference. The Viterbi kernel is the production one of the build. One "RESULT {...}" JSON line per mode. Build here (cpp/build.py release, or cross --simd neon); the board run follows
// docs/nanopi-board-procedure.md. Nothing is transmitted, no hardware is used.
#include <algorithm>
#include <complex>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>

#include "base/buffer.h"
#include "fec/puncture.h"
#include "frame/payload.h"
#include "modem_constants.h"
#include "rx/demap.h"
#include "rx/payload_decode.h"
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

}  // namespace

int main(int argc, char** argv) {
    int32_t reps = 21, bytes = MAX_CW_BYTES;
    for (int i = 1; i + 1 < argc; i += 2) {
        if (strcmp(argv[i], "--reps") == 0)
            reps = atoi(argv[i + 1]);
        else if (strcmp(argv[i], "--bytes") == 0)
            bytes = atoi(argv[i + 1]);
        else {
            fprintf(stderr, "usage: decode_bench [--reps K] [--bytes B]\n");
            return 2;
        }
    }
    if (reps < 1 || bytes < 5 || bytes > MAX_CW_BYTES) {
        fprintf(stderr, "decode_bench: reps >= 1 and 5 <= bytes <= %d\n", MAX_CW_BYTES);
        return 2;
    }
    auto decoder_or = PayloadDecoder::create();
    if (decoder_or.is_error()) {
        fprintf(stderr, "%s\n", decoder_or.error().message().chars());
        return 1;
    }
    PayloadDecoder decoder = decoder_or.release_value();
    Buffer<double> times_demap = must(Buffer<double>::create(reps));
    Buffer<double> times_total = must(Buffer<double>::create(reps));
    printf("%-10s %8s %8s %14s %14s %14s\n", "mode", "symbols", "info", "demap [ms]", "decode [ms]", "rest [ms]");
    for (int32_t mode = 0; mode < N_MODES; mode++) {
        const int32_t k = 8 * bytes;
        const int32_t n = must(n_symbols(k, mode));
        Buffer<Cf> y = must(Buffer<Cf>::create(n));
        uint32_t s = 7500u + static_cast<uint32_t>(mode);
        for (int32_t i = 0; i < n; i++) {
            s ^= s << 13; s ^= s >> 17; s ^= s << 5;
            const float re = static_cast<float>(static_cast<int32_t>(s)) / 2147483648.0f;
            s ^= s << 13; s ^= s >> 17; s ^= s << 5;
            y[i] = Cf(re, static_cast<float>(static_cast<int32_t>(s)) / 2147483648.0f);
        }
        const float nv = 0.1f;
        Buffer<float> llr = must(Buffer<float>::create(n * MODE_BITS_PER_SYMBOL[mode]));
        Buffer<uint8_t> bits = must(Buffer<uint8_t>::create(k));
        for (int32_t pass = -1; pass < reps; pass++) {   // pass -1 warms up
            double t0 = now_seconds();
            if (soft_demap(y.const_span(), Span<const float>(&nv, 1), MODE_BITS_PER_SYMBOL[mode], llr.span()).is_error())
                return 1;
            double t1 = now_seconds();
            if (decoder.decode_codeword(y.const_span(), Span<const float>(&nv, 1), mode, bits.span()).is_error())
                return 1;
            double t2 = now_seconds();
            if (pass >= 0) {
                times_demap[pass] = t1 - t0;
                times_total[pass] = t2 - t1;
            }
        }
        const double demap_ms = 1e3 * median_of(times_demap.span().slice(0, reps)), total_ms = 1e3 * median_of(times_total.span().slice(0, reps));
        printf("%-10s %8d %8d %14.3f %14.3f %14.3f\n", MODE_NAME[mode], n, k, demap_ms, total_ms, total_ms - demap_ms);
        printf("RESULT {\"mode\": %d, \"bytes\": %d, \"symbols\": %d, \"demap_ms\": %.4f, \"decode_ms\": %.4f}\n", mode, bytes, n, demap_ms, total_ms);
    }
    return 0;
}

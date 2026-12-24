// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0075 item 3b: timing of the sample-clock grid search (cpp/src/rx/clock_grid.h, stage 17) per burst.
//   clock_grid_bench [--reps K]
// For pilot counts typical of payloads at pilot spacing 16 (31 = the smallest searched burst, 141 = 256 B QPSK 1/2, 790 = 4096 B 16-QAM 3/4, 4560 = 7936 B QPSK 1/2) a burst of
// xorshift noise (the cost does not depend on the data) goes through begin / advance / finish; median and minimum of K passes (default 11, after one warm-up) in ms, per pass
// and per grid point (13). advance() alone (the copy) is reported separately. One "RESULT {...}" JSON line per size. Nothing is transmitted, no hardware is used.
#include <algorithm>
#include <complex>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>

#include "base/buffer.h"
#include "rx/clock_grid.h"
#include "tx/pilots.h"
#include "must.h"

using namespace modem;

namespace {

typedef std::complex<float> Cf;

double now_seconds() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<double>(ts.tv_sec) + 1e-9 * static_cast<double>(ts.tv_nsec);
}

}  // namespace

int main(int argc, char** argv) {
    int32_t reps = 11;
    for (int i = 1; i + 1 < argc; i++) {
        if (strcmp(argv[i], "--reps") == 0)
            reps = atoi(argv[i + 1]);
    }
    const int32_t sizes[4] = {31, 141, 790, 4560};
    const int32_t sps = 8;
    for (int32_t s = 0; s < 4; s++) {
        const int32_t n_pilots_wanted = sizes[s];
        const int32_t n_data = (n_pilots_wanted - 1) * 15;
        const int32_t block = pilot_block_length(n_data, 16);
        Buffer<uint8_t> mask = must(Buffer<uint8_t>::create(block));
        if (pilot_mask(n_data, 16, mask.span()).is_error())
            return 1;
        int32_t npil = 0;
        for (int32_t i = 0; i < block; i++)
            npil += mask[i];
        Buffer<int32_t> pil = must(Buffer<int32_t>::create(npil));
        for (int32_t i = 0, j = 0; i < block; i++) {
            if (mask[i])
                pil[j++] = i;
        }
        const int32_t margin = 12, n = (margin + TRAIN_LEN + block + margin) * sps;
        Buffer<Cf> mf = must(Buffer<Cf>::create(n));
        uint32_t x = 12345u + static_cast<uint32_t>(s);
        for (int32_t i = 0; i < n; i++) {
            float v[2];
            for (int k = 0; k < 2; k++) {
                x ^= x << 13;
                x ^= x >> 17;
                x ^= x << 5;
                v[k] = static_cast<float>(static_cast<int32_t>(x)) / 2147483648.0f;
            }
            mf[i] = Cf(v[0], v[1]);
        }
        ClockGrid grid = must(ClockGrid::create(n, npil));
        const ClockGridBurst burst{static_cast<double>(margin * sps), sps, 8, 2, Span<const int32_t>(pil.data(), npil)};
        Buffer<double> total = must(Buffer<double>::create(reps));
        Buffer<double> copy = must(Buffer<double>::create(reps));
        double ppm = 0.0;
        for (int32_t r = -1; r < reps; r++) {
            const double t0 = now_seconds();
            if (grid.begin(burst).is_error() || grid.advance(mf.const_span()).is_error())
                return 1;
            const double t1 = now_seconds();
            auto result = grid.finish();
            const double t2 = now_seconds();
            if (result.has_value())
                ppm = result.value().ppm;
            if (r >= 0) {
                total[r] = t2 - t0;
                copy[r] = t1 - t0;
            }
        }
        std::sort(total.data(), total.data() + reps);
        std::sort(copy.data(), copy.data() + reps);
        printf("pilots %5d  symbols %6d  samples %7d: median %8.3f ms  min %8.3f ms  (%.3f ms per grid point), begin + advance %.3f ms  [ppm %.2f]\n", npil, TRAIN_LEN + block, n,
               1e3 * total[reps / 2], 1e3 * total[0], 1e3 * total[reps / 2] / CLOCK_GRID_POINTS, 1e3 * copy[reps / 2], ppm);
        printf("RESULT {\"pilots\": %d, \"symbols\": %d, \"samples\": %d, \"median_ms\": %.4f, \"min_ms\": %.4f, \"copy_ms\": %.4f}\n", npil, TRAIN_LEN + block, n,
               1e3 * total[reps / 2], 1e3 * total[0], 1e3 * copy[reps / 2]);
    }
    return 0;
}

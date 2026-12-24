// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0072 item 5f(iii): time to build one burst (frame v1 TX chain, header fields + user bytes -> complex baseband samples) for each of the
// 11 modes, against the burst air time. Build here, run on the board by the owner's procedure (cross build: cpp/build.py cross --simd neon;
// nothing is transmitted, no hardware is used).
//   tx_bench [--bytes N] [--rate R] [--reps K] [--mode M]
//     --bytes  user bytes per burst (default 7936 = MAX_USER_BYTES, the reference burst of docs/cpp-port/performance-budget.json)
//     --rate   payload symbol-rate index 0 / 1 / 2 = 28.3 / 14.15 / 7.08 ksym/s (default 0)
//     --reps   repetitions per mode; the median is reported (default 21)
//     --mode   only this ladder mode (default: all 11)
// Per mode: median and minimum of build_burst (the whole chain: scrambler, CRC, encoder, puncture, interleave, QAM map, pilots, shaping,
// ramps) in ms, the burst air time (samples / FS) in ms, the ratio build / air time, and the median of the RRC shaping of the payload
// segment alone (shape_add), the part a NEON kernel would replace. One "RESULT {...}" JSON line per mode. Exit code 1 on an error.
// The criterion of the board budget is the TX instance share of one core at 100 % occupancy: ratio = build time / air time (0.099 core, task 0063).
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <utility>

#include "base/buffer.h"
#include "modem_constants.h"
#include "tx/burst.h"
#include "tx_inputs.h"
#include "must.h"

using namespace modem;

namespace {

typedef std::complex<float> Cf;

double now_seconds() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<double>(ts.tv_sec) + 1e-9 * static_cast<double>(ts.tv_nsec);
}

double median(Buffer<double>& values, int32_t n) {
    std::sort(values.data(), values.data() + n);
    return n % 2 == 1 ? values[n / 2] : 0.5 * (values[n / 2 - 1] + values[n / 2]);
}

}  // namespace

int main(int argc, char** argv) {
    int32_t n_user = MAX_USER_BYTES;
    int32_t rate = 0;
    int32_t reps = 21;
    int32_t only_mode = -1;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--bytes") == 0 && i + 1 < argc) n_user = atoi(argv[++i]);
        else if (strcmp(argv[i], "--rate") == 0 && i + 1 < argc) rate = atoi(argv[++i]);
        else if (strcmp(argv[i], "--reps") == 0 && i + 1 < argc) reps = atoi(argv[++i]);
        else if (strcmp(argv[i], "--mode") == 0 && i + 1 < argc) only_mode = atoi(argv[++i]);
        else {
            fprintf(stderr, "usage: tx_bench [--bytes N] [--rate 0|1|2] [--reps K] [--mode M]\n");
            return 2;
        }
    }
    if (n_user < 1 || n_user > MAX_USER_BYTES || rate < 0 || rate > 2 || reps < 1 || only_mode < -1 || only_mode >= N_MODES) {
        fprintf(stderr, "tx_bench: bytes 1..%d, rate 0..2, reps >= 1, mode 0..%d\n", MAX_USER_BYTES, N_MODES - 1);
        return 2;
    }
    auto builder_or = BurstBuilder::create(n_user, KAISER_BETA);
    if (builder_or.is_error()) {
        fprintf(stderr, "tx_bench: %s\n", builder_or.error().message().chars());
        return 1;
    }
    BurstBuilder builder = builder_or.release_value();
    Buffer<uint8_t> user = must(Buffer<uint8_t>::create(n_user));
    modem_test::fill_user_gen(20261117u, user.span());
    Buffer<Cf> out = must(Buffer<Cf>::create(must(builder.max_burst_length())));
    Buffer<double> times = must(Buffer<double>::create(reps));
    Buffer<double> shape_times = must(Buffer<double>::create(reps));
    Header header = header_defaults();
    header.type = TYPE_DATA;
    const uint8_t call[6] = {'O', 'E', '3', 'T', 'E', 'C'};
    if (header_set_source(header, Span<const uint8_t>(call, 6)).is_error())
        return 1;
    // symbols and taps for the stand-alone shaping timing
    Buffer<Cf> symbols = must(Buffer<Cf>::create(out.size() / PAYLOAD_SPS[rate] + 1));
    for (ptrdiff_t i = 0; i < symbols.size(); i++)
        symbols[i] = Cf(static_cast<float>((i % 7) - 3), static_cast<float>((i % 5) - 2));
    Buffer<float> taps = must(Buffer<float>::create(rrc_tap_count(PAYLOAD_SPS[rate], RRC_SPAN)));
    if (rrc_taps(RRC_ALPHA, PAYLOAD_SPS[rate], RRC_SPAN, KAISER_BETA, taps.span()).is_error())
        return 1;
    printf("tx_bench: %d user bytes, payload rate %d (%d samples per symbol), %d repetitions, median of build_burst\n", n_user, rate, PAYLOAD_SPS[rate], reps);
    printf("%-10s %9s %9s %10s %9s %9s %11s\n", "mode", "symbols", "median ms", "minimum ms", "air ms", "ratio", "shaping ms");
    for (int32_t mode = 0; mode < N_MODES; mode++) {
        if (only_mode >= 0 && mode != only_mode)
            continue;
        const int32_t n_samples = must(builder.burst_length(true, mode, rate, n_user));
        BurstInfo info{};
        for (int32_t rep = -1; rep < reps; rep++) {   // repetition -1 warms the caches and is not counted
            header.seq = static_cast<uint16_t>(mode);
            const double t0 = now_seconds();
            auto built = builder.build_burst(header, true, mode, rate, user.const_span(), burst_render_defaults(), out.slice(0, n_samples));
            const double t1 = now_seconds();
            if (built.is_error()) {
                fprintf(stderr, "tx_bench: mode %d: %s\n", mode, built.error().message().chars());
                return 1;
            }
            info = built.release_value();
            if (rep >= 0)
                times[rep] = t1 - t0;
        }
        const int32_t n_symbols = TRAIN_LEN + info.n_payload;
        for (int32_t rep = -1; rep < reps; rep++) {
            for (ptrdiff_t i = 0; i < out.size(); i++)
                out[i] = Cf(0.0f, 0.0f);
            const double t0 = now_seconds();
            auto shaped = shape_add(symbols.slice(0, n_symbols), PAYLOAD_SPS[rate], taps.const_span(), out.slice(0, n_symbols * PAYLOAD_SPS[rate] + taps.size() - 1));
            const double t1 = now_seconds();
            if (shaped.is_error())
                return 1;
            if (rep >= 0)
                shape_times[rep] = t1 - t0;
        }
        double minimum = times[0];
        for (int32_t i = 1; i < reps; i++)
            minimum = std::min(minimum, times[i]);
        const double med = median(times, reps);
        const double shaping = median(shape_times, reps);
        const double air = 1e3 * static_cast<double>(n_samples) / FS;
        printf("%-10d %9d %9.3f %10.3f %9.2f %9.4f %11.3f\n", mode, n_symbols, 1e3 * med, 1e3 * minimum, air, 1e3 * med / air, 1e3 * shaping);
        printf("RESULT {\"mode\": %d, \"bytes\": %d, \"rate\": %d, \"symbols\": %d, \"median_ms\": %.4f, \"min_ms\": %.4f, \"air_ms\": %.3f, \"ratio\": %.5f, \"shaping_median_ms\": %.4f, \"reps\": %d}\n",
               mode, n_user, rate, n_symbols, 1e3 * med, 1e3 * minimum, air, 1e3 * med / air, 1e3 * shaping, reps);
    }
    return 0;
}

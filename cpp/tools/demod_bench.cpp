// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0075 item 3b (for item 3e): time of Demodulator::demodulate (the demodulator core: refine, header stage, header decode, payload stage with the clock grid and
// the batch payload decode, SINR figures) for one burst per mode, against the burst air time. The burst is made by the C++ TX (BurstBuilder), put into noise
// at about 35 dB Es/N0 with a carrier offset of 2000 Hz; the candidate is the cell the search would give. Nothing is transmitted, no hardware is used.
// Task 0076 item 3: with --stages (only in a build with -DMODULE_STAGE_TIMING: cpp/build.py ... --define MODULE_STAGE_TIMING) the stage timers of the
// demodulator core (base/stage_timing.h) are read: per mode the split of the call that took the median time, in ms and as a share of the call (the exclusive
// entries add up to the call), the number of entries per stage, and the cost of one timer pair measured on this machine.
//   demod_bench [--bytes N] [--rate R] [--reps K] [--mode M] [--header-only] [--stages]
//     --bytes  user bytes per burst (default 7936 = MAX_USER_BYTES)
//     --rate   payload symbol-rate index 0 / 1 / 2 = 28.3 / 14.15 / 7.08 ksym/s (default 0)
//     --reps   repetitions per mode; the median is reported (default 5)
//     --mode   only this ladder mode (default: all 11)
//     --header-only  time a header-only (ACK) burst instead (the base cost of a candidate)
//     --stages  stage split per mode (timing build only); the RESULT line gets "stages_ms" and "entries" objects
// One "RESULT {...}" JSON line per mode. Exit code 1 on an error or a burst that does not decode.
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>

#include "base/buffer.h"
#include "modem_constants.h"
#include "base/stage_timing.h"
#include "rx/demodulator.h"
#include "rx/search.h"
#include "tx/burst.h"
#include "tx_inputs.h"
#include "must.h"
#include "v3b_env.h"

using namespace modem;

namespace {

typedef std::complex<float> Cf;

double now_seconds() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<double>(ts.tv_sec) + 1e-9 * static_cast<double>(ts.tv_nsec);
}

#ifdef MODULE_STAGE_TIMING
uint64_t clock_ns() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<uint64_t>(ts.tv_sec) * 1000000000ull + static_cast<uint64_t>(ts.tv_nsec);
}

// Cost of one begin() + end() pair (two clock reads and the bookkeeping), measured with the real clock; the minimum of several batches.
double timer_pair_ns() {
    StageTimers t;
    t.reset();
    t.set_clock(clock_ns);
    t.start_call();
    double best = 1e18;
    const int32_t pairs = 20000;
    for (int32_t batch = 0; batch < 9; batch++) {
        const uint64_t a = clock_ns();
        for (int32_t i = 0; i < pairs; i++) {
            t.begin(StageId::REFINE);
            t.end();
        }
        const uint64_t b = clock_ns();
        best = std::fmin(best, static_cast<double>(b - a) / pairs);
    }
    t.end_call();
    return best;
}
#endif

double median(Buffer<double>& values, int32_t n) {
    std::sort(values.data(), values.data() + n);
    return n % 2 == 1 ? values[n / 2] : 0.5 * (values[n / 2 - 1] + values[n / 2]);
}

double gaussian(uint32_t& s) {
    double sum = 0.0;
    for (int k = 0; k < 12; k++) {
        s ^= s << 13;
        s ^= s >> 17;
        s ^= s << 5;
        sum += static_cast<double>(s) / 4294967296.0;
    }
    return sum - 6.0;
}

}  // namespace

int main(int argc, char** argv) {
    int32_t n_user = MAX_USER_BYTES, rate = 0, reps = 5, only_mode = -1;
    bool header_only = false, stages = false;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--bytes") == 0 && i + 1 < argc) n_user = atoi(argv[++i]);
        else if (strcmp(argv[i], "--rate") == 0 && i + 1 < argc) rate = atoi(argv[++i]);
        else if (strcmp(argv[i], "--reps") == 0 && i + 1 < argc) reps = atoi(argv[++i]);
        else if (strcmp(argv[i], "--mode") == 0 && i + 1 < argc) only_mode = atoi(argv[++i]);
        else if (strcmp(argv[i], "--header-only") == 0) header_only = true;
        else if (strcmp(argv[i], "--stages") == 0) stages = true;
        else {
            fprintf(stderr, "usage: demod_bench [--bytes N] [--rate 0|1|2] [--reps K] [--mode M] [--header-only] [--stages]\n");
            return 2;
        }
    }
    if (n_user < 1 || n_user > MAX_USER_BYTES || rate < 0 || rate > 2 || reps < 1 || only_mode < -1 || only_mode >= N_MODES) {
        fprintf(stderr, "demod_bench: bytes 1..%d, rate 0..2, reps >= 1, mode 0..%d\n", MAX_USER_BYTES, N_MODES - 1);
        return 2;
    }
#ifndef MODULE_STAGE_TIMING
    if (stages) {
        fprintf(stderr, "demod_bench: --stages needs the timing build: cpp/build.py release --define MODULE_STAGE_TIMING --build-dir <own dir> (the product build has no timers)\n");
        return 2;
    }
#else
    double pair_ns = 0.0;
    if (stages) {
        pair_ns = timer_pair_ns();
        printf("stage timers: clock_gettime(CLOCK_MONOTONIC), one begin+end pair costs %.1f ns on this machine (minimum of 9 batches)\n", pair_ns);
    }
#endif
    auto builder_or = BurstBuilder::create(n_user, KAISER_BETA);
    if (builder_or.is_error()) {
        fprintf(stderr, "demod_bench: %s\n", builder_or.error().message().chars());
        return 1;
    }
    BurstBuilder builder = builder_or.release_value();
    // the instance must hold the longest payload segment of this run: 7936 B at 7.08 ksym/s QPSK 1/2 is 9.7 s, the default instance holds 3 s
    const int32_t longest = must(builder.max_burst_length());
    const int32_t need = longest + 4 * RX_PAD;
    auto demod_or = Demodulator::create(need < DEMOD_DEFAULT_PAYLOAD_SAMPLES ? DEMOD_DEFAULT_PAYLOAD_SAMPLES : need);
    if (demod_or.is_error()) {
        fprintf(stderr, "demod_bench: %s\n", demod_or.error().message().chars());
        return 1;
    }
    Demodulator demod = demod_or.release_value();
    modem_tool::v3b_from_environment(demod);   // MODEM_V3B = 0 | 1
    Buffer<uint8_t> user = must(Buffer<uint8_t>::create(n_user));
    modem_test::fill_user_gen(20261120u, user.span());
    const int32_t lead = 4000, tail = 4000;
    Buffer<Cf> burst = must(Buffer<Cf>::create(longest));
    Buffer<Cf> y = must(Buffer<Cf>::create(longest + lead + tail));
    Buffer<double> times = must(Buffer<double>::create(reps));
#ifdef MODULE_STAGE_TIMING
    if (stages)
        demod.stage_timers().set_clock(clock_ns);
    Buffer<uint64_t> stage_ns = must(Buffer<uint64_t>::create(static_cast<ptrdiff_t>(reps) * (STAGE_COUNT + 1)));   // per repetition: the stages, then the call
    Buffer<uint64_t> stage_entries = must(Buffer<uint64_t>::create(static_cast<ptrdiff_t>(reps) * STAGE_COUNT));
#endif
    Header header = header_defaults();
    header.type = TYPE_DATA;
    const uint8_t call[6] = {'O', 'E', '3', 'T', 'E', 'C'};
    if (header_set_source(header, Span<const uint8_t>(call, 6)).is_error())
        return 1;
    const double cfo = 2000.0;
    const double sigma = std::sqrt(0.5 / 3162.0 / 2.0);   // 35 dB below the payload symbol energy (0.5), per component
    printf("demod_bench: %s%d user bytes, payload rate %d (%d samples per symbol), %d repetitions, median of demodulate\n", header_only ? "header only, " : "", n_user, rate,
           PAYLOAD_SPS[rate], reps);
    printf("%-6s %9s %10s %10s %9s %8s %6s\n", "mode", "symbols", "median ms", "minimum ms", "air ms", "ratio", "ok");
    int failures = 0;
    for (int32_t mode = 0; mode < N_MODES; mode++) {
        if ((only_mode >= 0 && mode != only_mode) || (header_only && mode > 0))
            continue;
        const int32_t n_samples = must(builder.burst_length(!header_only, mode, rate, n_user));
        header.seq = static_cast<uint16_t>(0x1234 + mode);
        auto built = builder.build_burst(header, !header_only, mode, rate, user.const_span(), burst_render_defaults(), burst.slice(0, n_samples));
        if (built.is_error()) {
            fprintf(stderr, "demod_bench: mode %d: %s\n", mode, built.error().message().chars());
            return 1;
        }
        const BurstInfo info = built.release_value();
        uint32_t seed = 987654321u + static_cast<uint32_t>(mode);
        const int32_t total = lead + n_samples + tail;
        for (int32_t i = 0; i < total; i++) {
            Cf v(0.0f, 0.0f);
            if (i >= lead && i < lead + n_samples) {
                const double ang = 2.0 * 3.14159265358979323846 * cfo * i / FS;
                const Cf s = burst[i - lead];
                v = Cf(static_cast<float>(s.real() * std::cos(ang) - s.imag() * std::sin(ang)), static_cast<float>(s.real() * std::sin(ang) + s.imag() * std::cos(ang)));
            }
            y[i] = v + Cf(static_cast<float>(sigma * gaussian(seed)), static_cast<float>(sigma * gaussian(seed)));
        }
        SearchCandidate cand;
        memset(static_cast<void*>(&cand), 0, sizeof(cand));
        cand.n_cells = 1;
        cand.cells[0].n0 = lead + info.preamble_peak;   // the preamble peak, a multiple of 4
        cand.cells[0].cfo_hz = cfo;
        cand.cells[0].rho = 1.0;
        bool decoded = false;
        for (int32_t rep = -1; rep < reps; rep++) {   // repetition -1 warms the caches and is not counted
#ifdef MODULE_STAGE_TIMING
            demod.stage_timers().reset();
#endif
            const double t0 = now_seconds();
            auto r = demod.demodulate(y.const_span().slice(0, total), 0, cand);
            const double t1 = now_seconds();
            if (r.is_error()) {
                fprintf(stderr, "demod_bench: mode %d: %s\n", mode, r.error().message().chars());
                return 1;
            }
            decoded = header_only ? r.value().status == DemodStatus::HEADER_ONLY
                                  : (r.value().status == DemodStatus::PAYLOAD_DECODED && r.value().payload_ok && memcmp(demod.user().data(), user.data(), static_cast<size_t>(n_user)) == 0);
            if (rep >= 0)
                times[rep] = t1 - t0;
#ifdef MODULE_STAGE_TIMING
            if (rep >= 0 && stages) {
                for (int32_t k = 0; k < STAGE_COUNT; k++) {
                    stage_ns[static_cast<ptrdiff_t>(rep) * (STAGE_COUNT + 1) + k] = demod.stage_timers().ns(static_cast<StageId>(k));
                    stage_entries[static_cast<ptrdiff_t>(rep) * STAGE_COUNT + k] = demod.stage_timers().entries(static_cast<StageId>(k));
                }
                stage_ns[static_cast<ptrdiff_t>(rep) * (STAGE_COUNT + 1) + STAGE_COUNT] = demod.stage_timers().call_ns();
            }
#endif
        }
#ifdef MODULE_STAGE_TIMING
        int32_t median_rep = 0;   // the repetition whose call took the median time (the upper middle one for an even count): its split is printed, so the shares add up to 100 %
        if (stages) {
            Buffer<int32_t> order = must(Buffer<int32_t>::create(reps));
            for (int32_t i = 0; i < reps; i++) {   // insertion sort of the repetition numbers by the call time of the timers
                int32_t j = i;
                while (j > 0 && stage_ns[static_cast<ptrdiff_t>(order[j - 1]) * (STAGE_COUNT + 1) + STAGE_COUNT] > stage_ns[static_cast<ptrdiff_t>(i) * (STAGE_COUNT + 1) + STAGE_COUNT]) {
                    order[j] = order[j - 1];
                    j--;
                }
                order[j] = i;
            }
            median_rep = order[reps / 2];
        }
#endif
        double minimum = times[0];
        for (int32_t i = 1; i < reps; i++)
            minimum = std::min(minimum, times[i]);
        const double med = median(times, reps);
        const double air = 1e3 * static_cast<double>(n_samples) / FS;
        const int32_t n_symbols = TRAIN_LEN + info.n_payload;
        printf("%-6d %9d %10.3f %10.3f %9.2f %8.4f %6s\n", mode, header_only ? 0 : n_symbols, 1e3 * med, 1e3 * minimum, air, 1e3 * med / air, decoded ? "yes" : "NO");
        printf("RESULT {\"mode\": %d, \"bytes\": %d, \"rate\": %d, \"header_only\": %d, \"symbols\": %d, \"median_ms\": %.4f, \"min_ms\": %.4f, \"air_ms\": %.3f, \"ratio\": %.5f, \"decoded\": %d, \"reps\": %d}\n",
               mode, n_user, rate, header_only ? 1 : 0, header_only ? 0 : n_symbols, 1e3 * med, 1e3 * minimum, air, 1e3 * med / air, decoded ? 1 : 0, reps);
#ifdef MODULE_STAGE_TIMING
        if (stages) {
            const Span<const uint64_t> ns = stage_ns.const_span().slice(static_cast<ptrdiff_t>(median_rep) * (STAGE_COUNT + 1), STAGE_COUNT + 1);
            const Span<const uint64_t> ent = stage_entries.const_span().slice(static_cast<ptrdiff_t>(median_rep) * STAGE_COUNT, STAGE_COUNT);
            const double call_ms = 1e-6 * static_cast<double>(ns[STAGE_COUNT]);
            uint64_t pairs = 0;
            for (int32_t k = 1; k < STAGE_COUNT; k++)
                pairs += ent[k];
            printf("  stage split of the median call (%.3f ms by the timers; the entries are exclusive and add up to it):\n", call_ms);
            printf("  %-26s %10s %8s %9s\n", "stage", "ms", "share", "entries");
            double sum_ms = 0.0, sum_share = 0.0;
            for (int32_t k = 0; k < STAGE_COUNT; k++) {
                const double ms = 1e-6 * static_cast<double>(ns[k]);
                sum_ms += ms;
                sum_share += 100.0 * ms / call_ms;
                printf("  %-26s %10.3f %7.2f%% %9llu\n", StageTimers::name(static_cast<StageId>(k)), ms, 100.0 * ms / call_ms, static_cast<unsigned long long>(ent[k]));
            }
            const double grid_ms = 1e-6 * static_cast<double>(ns[static_cast<int32_t>(StageId::GRID_REG)] + ns[static_cast<int32_t>(StageId::GRID_TRAIN)] + ns[static_cast<int32_t>(StageId::GRID_TRACK)] +
                                                              ns[static_cast<int32_t>(StageId::GRID_FFT)] + ns[static_cast<int32_t>(StageId::GRID_MAG)] + ns[static_cast<int32_t>(StageId::GRID_REST)]);
            const double ovh_ms = 1e-6 * pair_ns * static_cast<double>(pairs);
            printf("  %-26s %10.3f %7.2f%%\n", "sum", sum_ms, sum_share);
            printf("  clock grid in all (GRID_*) %10.3f %7.2f%%; timer overhead about %llu pairs x %.1f ns = %.3f ms (%.2f%% of the call)\n", grid_ms, 100.0 * grid_ms / call_ms,
                   static_cast<unsigned long long>(pairs), pair_ns, ovh_ms, 100.0 * ovh_ms / call_ms);
            printf("RESULT {\"mode\": %d, \"bytes\": %d, \"rate\": %d, \"stages\": 1, \"call_ms\": %.4f, \"pairs\": %llu, \"pair_ns\": %.1f, \"stages_ms\": {", mode, n_user, rate, call_ms,
                   static_cast<unsigned long long>(pairs), pair_ns);
            for (int32_t k = 0; k < STAGE_COUNT; k++)
                printf("%s\"%s\": %.4f", k == 0 ? "" : ", ", StageTimers::name(static_cast<StageId>(k)), 1e-6 * static_cast<double>(ns[k]));
            printf("}, \"entries\": {");
            for (int32_t k = 0; k < STAGE_COUNT; k++)
                printf("%s\"%s\": %llu", k == 0 ? "" : ", ", StageTimers::name(static_cast<StageId>(k)), static_cast<unsigned long long>(ent[k]));
            printf("}}\n");
        }
#endif
        if (!decoded)
            failures++;
    }
    return failures == 0 ? 0 : 1;
}

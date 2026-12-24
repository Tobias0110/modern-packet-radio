// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0074 item 4c: timing of the impulse blanker (rx/blanker.*): ms of CPU time per second of 226.4 kS/s input, on xorshift noise and on
// the stored input of sim/vectors/blanker/ (looped). Build here; the board run is made by the owner's procedure (idle board, governor
// performance, temperature and frequency before and after); nothing is transmitted, no hardware is used. Run from the repository root.
//   blanker_bench [--seconds S] [--reps K] [--block N] [--file PATH]
//     --seconds S  seconds of input per repetition (default 4), --reps K repetitions (default 7, median and minimum), --block N samples per
//     advance() call (default 4096), --file PATH the stored input (default sim/vectors/blanker/input.cf32).
//   Task 0075 item 2d: after each input a substage split is printed (always): mix + ring copy, block power kernel, the 125- and 7-block running medians,
//   the floor (power_to_db + FloorTracker::add) and the release copy, each timed on its own at the call sizes of Blanker (chunks of 1024) with the same
//   functions the blanker calls (the Blanker itself is not changed and has no hook); "rest" = total - sum of the parts (hit rule, group / limiter, the
//   u memmove, push_block bookkeeping, timer overhead of the repetition loop). Mix: scalar, NEON (if built) and production variant.
//   Reports per input: blanker total (kernel + medians + floor + decisions + delay line), the kernel alone (filter and block power), the
//   events found per second. One "RESULT {...}" JSON line per input. CPU time: clock_gettime(CLOCK_PROCESS_CPUTIME_ID).
#include <algorithm>
#include <cmath>
#include <complex>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>

#include "base/buffer.h"
#include "base/func_pointer.h"
#include "rx/blanker.h"
#include "rx/floor_tracker.h"
#include "rx/running_median.h"
#include "vector_reader.h"
#include "must.h"

using namespace modem;

namespace {

typedef std::complex<float> Cf;

double cpu_seconds() {
    timespec ts;
    clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &ts);
    return static_cast<double>(ts.tv_sec) + 1e-9 * static_cast<double>(ts.tv_nsec);
}

double median_of(Span<double> v) {
    const int32_t n = static_cast<int32_t>(v.size());
    std::sort(v.data(), v.data() + n);
    return n % 2 == 1 ? v[n / 2] : 0.5 * (v[n / 2 - 1] + v[n / 2]);
}

Buffer<Cf> noise(int32_t n) {
    Buffer<Cf> x = must(Buffer<Cf>::create(n));
    uint32_t s = 2463534242u;
    const float a = sqrtf(1.5f) / 2147483648.0f;
    for (int32_t i = 0; i < n; i++) {
        s ^= s << 13; s ^= s >> 17; s ^= s << 5;
        const float re = static_cast<float>(static_cast<int32_t>(s)) * a;
        s ^= s << 13; s ^= s >> 17; s ^= s << 5;
        x[i] = Cf(re, static_cast<float>(static_cast<int32_t>(s)) * a);
    }
    return x;
}

struct Timing {
    double total_ms_per_s;
    double kernel_ms_per_s;
    int64_t events;
    int64_t blanked;
    double seconds;
};

void print_split(const Buffer<Cf>& x, double seconds, int32_t reps, double total_ms, const char* name);

Timing time_input(const Buffer<Cf>& x, int32_t block, double seconds, int32_t reps, const char* name) {
    const int32_t n_total = static_cast<int32_t>(seconds * BLANKER_FS);
    Buffer<Cf> out = must(Buffer<Cf>::create(blanker_output_capacity(block)));
    Buffer<BlankEvent> ev = must(Buffer<BlankEvent>::create(blanker_event_capacity(block)));
    Blanker b = must(Blanker::create(BLANKER_CHANNEL_OFFSET_HZ));
    Buffer<double> totals = must(Buffer<double>::create(reps));
    int64_t events = 0, blanked = 0;
    for (int32_t r = 0; r < reps; r++) {
        b.reset();
        const double t0 = cpu_seconds();
        int32_t pos = 0, src = 0;
        while (pos < n_total) {
            const int32_t len = std::min(std::min(block, n_total - pos), static_cast<int32_t>(x.size()) - src);
            auto got = b.advance(Span<const Cf>(x.data() + src, len), out.span(), ev.span());
            if (got.is_error()) {
                fprintf(stderr, "%s\n", got.error().message().chars());
                exit(1);
            }
            pos += len;
            src += len;
            if (src >= x.size())
                src = 0;
        }
        totals[r] = (cpu_seconds() - t0) * 1000.0 / seconds;
        events = b.stats().events;
        blanked = b.stats().blanked_samples;
    }
    // the kernel alone: filter and block power of the same amount of input (mixed signal = the input here, same operation count)
    const int32_t blocks = 112;   // 1008 outputs per call
    Buffer<float> taps = must(Buffer<float>::create(BLANKER_TAPS));
    (void)blanker_fir_taps(taps.span());
    Buffer<Cf> u = must(Buffer<Cf>::create(BLANKER_BLOCK * blocks + BLANKER_TAPS - 1));
    for (ptrdiff_t i = 0; i < u.size(); i++)
        u[i] = x[static_cast<int32_t>(i) % static_cast<int32_t>(x.size())];
    Buffer<float> pw = must(Buffer<float>::create(blocks));
    Buffer<double> kern = must(Buffer<double>::create(reps));
    const int32_t calls = static_cast<int32_t>(seconds * BLANKER_FS / (BLANKER_BLOCK * blocks));
    float sink = 0.0f;
    for (int32_t r = 0; r < reps; r++) {
        const double t0 = cpu_seconds();
        for (int32_t c = 0; c < calls; c++) {
            blanker_block_power(taps.const_span(), u.const_span(), pw.span());
            sink += pw[c % blocks];
        }
        kern[r] = (cpu_seconds() - t0) * 1000.0 / seconds;
    }
    Timing t;
    t.total_ms_per_s = median_of(totals.span().slice(0, reps));
    t.kernel_ms_per_s = median_of(kern.span().slice(0, reps));
    t.events = events;
    t.blanked = blanked;
    t.seconds = seconds;
    printf("  %-8s median %.2f ms/s (min %.2f), kernel %.2f ms/s, %.1f events/s, %.4f of the samples blanked (sink %g)\n", name,
           t.total_ms_per_s, totals[0], t.kernel_ms_per_s, static_cast<double>(events) / seconds,
           static_cast<double>(blanked) / (seconds * BLANKER_FS), static_cast<double>(sink));
    print_split(x, seconds, reps, t.total_ms_per_s, name);
    return t;
}


// Substage split: the parts of Blanker::advance timed alone on the stream x (looped), ms of CPU time per second of input, minimum and median of reps.
using MixFn = FuncPointer<void(Span<const Cf>, Span<const Cf>, Span<Cf>)>;

template <typename F>
double time_part(int32_t reps, double seconds, F&& f) {
    Buffer<double> v = must(Buffer<double>::create(reps));
    for (int32_t r = -1; r < reps; r++) {   // r = -1: warm-up
        const double t0 = cpu_seconds();
        f();
        if (r >= 0)
            v[r] = (cpu_seconds() - t0) * 1000.0 / seconds;
    }
    return median_of(v.span().slice(0, reps));
}

void print_split(const Buffer<Cf>& x, double seconds, int32_t reps, double total_ms, const char* name) {
    const int32_t n_total = static_cast<int32_t>(seconds * BLANKER_FS);
    const int32_t chunks = n_total / BLANKER_CHUNK;
    Buffer<float> taps = must(Buffer<float>::create(BLANKER_TAPS));
    (void)blanker_fir_taps(taps.span());
    // the mixing table
    Buffer<Cf> table = must(Buffer<Cf>::create(BLANKER_MIX_PERIOD));
    for (int32_t n = 0; n < BLANKER_MIX_PERIOD; n++) {
        const double a = 2.0 * 3.14159265358979323846 * static_cast<double>((875 * n) % BLANKER_MIX_PERIOD) / BLANKER_MIX_PERIOD;
        table[n] = Cf(static_cast<float>(cos(a)), static_cast<float>(sin(a)));
    }
    Buffer<Cf> ring = must(Buffer<Cf>::create(BLANKER_RING));
    Buffer<Cf> u = must(Buffer<Cf>::create(1280));
    Buffer<Cf> out = must(Buffer<Cf>::create(BLANKER_RING));
    float sink = 0.0f;
    // mix + raw ring copy as run_chunk does it (chunks of 1024, one kernel call per run of the table)
    auto mix_part = [&](MixFn fn, bool copy) {
        return time_part(reps, seconds, [&]() {
            int32_t phase = 0, src = 0;
            int64_t n_in = 0;
            for (int32_t c = 0; c < chunks; c++) {
                const int32_t n = BLANKER_CHUNK;
                if (src + n > x.size())
                    src = 0;
                if (copy) {
                    const int32_t rp = static_cast<int32_t>(n_in & (BLANKER_RING - 1));
                    const int32_t first = std::min(n, BLANKER_RING - rp);
                    memcpy(static_cast<void*>(ring.data() + rp), static_cast<const void*>(x.data() + src), static_cast<size_t>(first) * sizeof(Cf));
                    memcpy(static_cast<void*>(ring.data()), static_cast<const void*>(x.data() + src + first), static_cast<size_t>(n - first) * sizeof(Cf));
                }
                int32_t done = 0;
                while (done < n) {
                    const int32_t len = std::min(n - done, BLANKER_MIX_PERIOD - phase);
                    fn(Span<const Cf>(x.data() + src + done, len), table.const_span().slice(phase, len), u.span().slice(72 + done, len));
                    done += len;
                    phase = phase + len == BLANKER_MIX_PERIOD ? 0 : phase + len;
                }
                n_in += n;
                src += n;
                sink += u[100].real();
            }
        });
    };
    const double mix_sc = mix_part(blanker_mix_scalar, false);
    const double mix_prod = mix_part(blanker_mix, false);
#ifdef MODEM_HAVE_NEON
    const double mix_ne = mix_part(blanker_mix_neon, false);
#else
    const double mix_ne = -1.0;
#endif
    const double mix_copy = mix_part(blanker_mix, true);
    const double ring_copy = mix_copy - mix_prod;
    // block powers of the whole second (same values the medians and the floor see)
    const int32_t nb = n_total / BLANKER_BLOCK - 8;
    Buffer<Cf> mixed = must(Buffer<Cf>::create(static_cast<ptrdiff_t>(nb) * BLANKER_BLOCK + BLANKER_TAPS - 1));
    for (ptrdiff_t i = 0; i < mixed.size(); i++)
        mixed[i] = x[static_cast<int32_t>(i) % static_cast<int32_t>(x.size())] * table[static_cast<int32_t>(i) % BLANKER_MIX_PERIOD];
    Buffer<float> pw = must(Buffer<float>::create(nb));
    const int32_t per = 112;
    const double kern = time_part(reps, seconds, [&]() {
        for (int32_t b = 0; b + per <= nb; b += per)
            blanker_block_power(taps.const_span(), Span<const Cf>(mixed.data() + static_cast<ptrdiff_t>(b) * BLANKER_BLOCK, per * BLANKER_BLOCK + BLANKER_TAPS - 1),
                                pw.span().slice(b, per));
    }) * (static_cast<double>(n_total) / BLANKER_BLOCK) / static_cast<double>(nb / per * per);   // scaled to blocks per second of input
    for (int32_t b = nb / per * per; b < nb; b++)
        pw[b] = pw[b % per];
    // medians: 125 and 7 blocks
    RunningMedian med = must(RunningMedian::create(BLANKER_MED_HALF));
    RunningMedian pre = must(RunningMedian::create(BLANKER_PREPOST_HALF));
    Buffer<float> meds = must(Buffer<float>::create(nb));
    const double scale = static_cast<double>(n_total) / BLANKER_BLOCK / nb;   // blocks per second of input / blocks timed
    const double t125 = time_part(reps, seconds, [&]() {
        med.reset();
        float m;
        int32_t k = 0;
        for (int32_t b = 0; b < nb; b++)
            if (med.push(pw[b], m))
                meds[k++] = m;
    }) * scale;
    const double t7 = time_part(reps, seconds, [&]() {
        pre.reset();
        float m;
        for (int32_t b = 0; b < nb; b++)
            if (pre.push(pw[b], m))
                sink += m;
    }) * scale;
    // floor: 10 log10 of the local median (occupancy test) and the histogram add of the same value
    FloorTracker fl = must(FloorTracker::create());
    const double tfl = time_part(reps, seconds, [&]() {
        fl.reset();
        for (int32_t k = 0; k < nb - 125; k++) {
            sink += power_to_db(meds[k]);
            fl.add(meds[k]);
        }
    }) * scale;
    // release: ring -> out in the pieces the blanker releases (about one chunk per call)
    const double trel = time_part(reps, seconds, [&]() {
        int64_t released = 0;
        for (int32_t c = 0; c < chunks; c++) {
            const int32_t pos = static_cast<int32_t>(released & (BLANKER_RING - 1));
            const int32_t first = std::min(BLANKER_CHUNK, BLANKER_RING - pos);
            memcpy(static_cast<void*>(out.data()), static_cast<const void*>(ring.data() + pos), static_cast<size_t>(first) * sizeof(Cf));
            memcpy(static_cast<void*>(out.data() + first), static_cast<const void*>(ring.data()), static_cast<size_t>(BLANKER_CHUNK - first) * sizeof(Cf));
            released += BLANKER_CHUNK;
            sink += out[7].real();
        }
    });
    const double parts = mix_copy + kern + t125 + t7 + tfl + trel;
    printf("  split %-6s ms per s of input: mix scalar %.2f / production(%s) %.2f", name, mix_sc, blanker_mix_variant(), mix_prod);
    if (mix_ne > 0.0)
        printf(" / neon %.2f", mix_ne);
    printf("; ring copy in %.2f; block power %.2f (%s); median125 %.2f; median7 %.2f; floor (log10 + histogram) %.2f; release copy %.2f; rest %.2f; total %.2f (sink %g)\n",
           ring_copy, kern, blanker_block_power_variant(), t125, t7, tfl, trel, total_ms - parts, total_ms, static_cast<double>(sink));
    printf("RESULT {\"tool\":\"blanker_split\",\"input\":\"%s\",\"mix_scalar\":%.3f,\"mix_neon\":%.3f,\"mix_production\":%.3f,\"ring_copy\":%.3f,\"block_power\":%.3f,"
           "\"median125\":%.3f,\"median7\":%.3f,\"floor\":%.3f,\"release\":%.3f,\"rest\":%.3f,\"total\":%.3f}\n",
           name, mix_sc, mix_ne, mix_prod, ring_copy, kern, t125, t7, tfl, trel, total_ms - parts, total_ms);
}

}  // namespace

int main(int argc, char** argv) {
    double seconds = 4.0;
    int32_t reps = 7, block = 4096;
    const char* file = "sim/vectors/blanker/input.cf32";
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--seconds") && i + 1 < argc) seconds = atof(argv[++i]);
        else if (!strcmp(argv[i], "--reps") && i + 1 < argc) reps = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--block") && i + 1 < argc) block = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--file") && i + 1 < argc) file = argv[++i];
        else {
            fprintf(stderr, "usage: blanker_bench [--seconds S] [--reps K] [--block N] [--file PATH]\n");
            return 2;
        }
    }
    if (reps < 1 || block < 1 || seconds <= 0.0 || block > 100000) {
        fprintf(stderr, "blanker_bench: bad arguments\n");
        return 2;
    }
    printf("blanker_bench: kernel %s, %.1f s per repetition, %d repetitions, blocks of %d\n", blanker_block_power_variant(), seconds, reps, block);
    const Buffer<Cf> n = noise(static_cast<int32_t>(BLANKER_FS));
    const Timing tn = time_input(n, block, seconds, reps, "noise");
    auto stored = modem_test::read_cf32(file);
    if (stored.is_error()) {
        fprintf(stderr, "%s\n", stored.error().message().chars());
        return 1;
    }
    const Buffer<Cf> s = stored.release_value();
    const Timing ts = time_input(s, block, seconds, reps, "stored");
    printf("RESULT {\"tool\":\"blanker_bench\",\"kernel\":\"%s\",\"noise_ms_per_s\":%.3f,\"stored_ms_per_s\":%.3f,\"kernel_ms_per_s\":%.3f,"
           "\"noise_events\":%lld,\"stored_events\":%lld}\n",
           blanker_block_power_variant(), tn.total_ms_per_s, ts.total_ms_per_s, tn.kernel_ms_per_s, static_cast<long long>(tn.events),
           static_cast<long long>(ts.events));
    return 0;
}

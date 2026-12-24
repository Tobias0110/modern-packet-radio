// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Throwaway spike code (task 0035). Not production code, does not follow the style guide.
// Timing harness: median / min / p90 over several runs, one JSON line per measurement on stdout.
#pragma once
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>

namespace bench {

inline double now_s() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return double(ts.tv_sec) + 1e-9 * double(ts.tv_nsec);
}

inline bool quick() {
    const char* q = std::getenv("BENCH_QUICK");
    return q && q[0] == '1';
}

inline const char* mode() {
    const char* m = std::getenv("BENCH_MODE");
    return m ? m : "single";
}

struct Stats {
    double median = 0, min = 0, p90 = 0;
    int runs = 0;
};

// runs: number of timed samples; inner: calls per sample. Returns seconds per call.
template <class F>
Stats measure(F&& f, int runs, int inner) {
    if (quick()) runs = std::max(3, runs / 5);
    static double samples[512];  // no dynamic memory in the timed loop
    if (runs > 512) runs = 512;
    f();  // warm-up
    for (int r = 0; r < runs; r++) {
        double t0 = now_s();
        for (int i = 0; i < inner; i++) f();
        samples[r] = (now_s() - t0) / inner;
    }
    std::sort(samples, samples + runs);
    Stats s;
    s.runs = runs;
    s.min = samples[0];
    s.median = samples[runs / 2];
    s.p90 = samples[std::min(runs - 1, (runs * 9) / 10)];
    return s;
}

// work: amount of work per call (samples, steps, ...), work_unit: its name; rate = work / median.
inline void emit(const char* bench, const char* variant, const char* param, const Stats& s,
                 double work, const char* work_unit) {
    std::printf(
        "{\"bench\":\"%s\",\"variant\":\"%s\",\"param\":\"%s\",\"mode\":\"%s\",\"median_s\":%.9g,"
        "\"min_s\":%.9g,\"p90_s\":%.9g,\"runs\":%d,\"work\":%.9g,\"work_unit\":\"%s\","
        "\"rate\":%.9g}\n",
        bench, variant, param, mode(), s.median, s.min, s.p90, s.runs, work, work_unit,
        work / s.median);
    std::fflush(stdout);
}

// a plain value (correctness flag, count, ...)
inline void emit_value(const char* bench, const char* variant, const char* param, double v,
                       const char* unit) {
    std::printf(
        "{\"bench\":\"%s\",\"variant\":\"%s\",\"param\":\"%s\",\"mode\":\"%s\",\"value\":%.9g,"
        "\"unit\":\"%s\"}\n",
        bench, variant, param, mode(), v, unit);
    std::fflush(stdout);
}

inline void sink(const void* p) {
    asm volatile("" : : "g"(p) : "memory");  // compiler barrier: the data is considered used
}

// small deterministic generator (xorshift32): no <random>, no allocation
struct Rng {
    unsigned s = 2463534242u;
    unsigned next() {
        s ^= s << 13;
        s ^= s >> 17;
        s ^= s << 5;
        return s;
    }
    float uni() { return float(next() >> 8) * (1.0f / 16777216.0f) - 0.5f; }
};

}  // namespace bench

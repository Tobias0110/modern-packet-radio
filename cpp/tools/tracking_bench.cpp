// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0075 item 3b stage 15: timing of the pilot tracker (cpp/src/rx/tracking.h) per call.
//   tracking_bench [--reps K]
// A header block (14 pilots: header_track = static + local model and the noise) and payload blocks of 55 .. 9085 pilots (payload_track with the six candidate half windows,
// track with one half window, track_at_pilots) on xorshift noise pilots; median of K passes (default 21, after a warm-up), ms per call. The gain over all symbols is
// included for the full-length calls. One "RESULT {...}" JSON line per size. Build here (cpp/build.py release, or cross --simd neon); the board run follows
// docs/nanopi-board-procedure.md. Nothing is transmitted, no hardware is used.
#include <algorithm>
#include <cmath>
#include <complex>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>

#include "base/buffer.h"
#include "modem_constants.h"
#include "rx/tracking.h"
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

double uniform(uint32_t& s) {
    s ^= s << 13;
    s ^= s >> 17;
    s ^= s << 5;
    return static_cast<double>(static_cast<int32_t>(s)) / 2147483648.0;
}

}  // namespace

int main(int argc, char** argv) {
    int32_t reps = 21;
    for (int i = 1; i + 1 < argc; i += 2) {
        if (strcmp(argv[i], "--reps") == 0)
            reps = atoi(argv[i + 1]);
        else {
            fprintf(stderr, "usage: tracking_bench [--reps K]\n");
            return 2;
        }
    }
    if (reps < 1) {
        fprintf(stderr, "tracking_bench: reps >= 1\n");
        return 2;
    }
    const int32_t sizes[6] = {14, 55, 201, 641, 2667, 9085};   // pilots; 14 = the header block
    auto made = PilotTracker::create(9085);
    if (made.is_error()) {
        fprintf(stderr, "%s\n", made.error().message().chars());
        return 1;
    }
    PilotTracker tracker = made.release_value();
    Buffer<double> t_a = must(Buffer<double>::create(reps)), t_b = must(Buffer<double>::create(reps)), t_c = must(Buffer<double>::create(reps));
    for (int32_t k = 0; k < 6; k++) {
        const int32_t m = sizes[k];
        const int32_t spacing = k == 0 ? 16 : (k == 5 ? 8 : 16);
        const int32_t n = (m - 1) * spacing + 1;
        Buffer<int32_t> pos = must(Buffer<int32_t>::create(m));
        Buffer<Cf> z = must(Buffer<Cf>::create(m)), ref = must(Buffer<Cf>::create(m)), gain = must(Buffer<Cf>::create(n));
        Buffer<Cf> at_pilots = must(Buffer<Cf>::create(m));
        uint32_t s = 12345u + static_cast<uint32_t>(k);
        for (int32_t i = 0; i < m; i++) {
            pos[i] = i * spacing;
            const double sign = uniform(s) < 0 ? -1.0 : 1.0;
            ref[i] = Cf(static_cast<float>(0.7071 * sign), static_cast<float>(0.7071 * sign));
            const std::complex<double> g = std::polar(1.0, 0.3 + 0.004 * pos[i]);
            const std::complex<double> v = g * std::complex<double>(ref[i].real(), ref[i].imag()) + std::complex<double>(0.1 * uniform(s), 0.1 * uniform(s));
            z[i] = Cf(static_cast<float>(v.real()), static_cast<float>(v.imag()));
        }
        tracker.reset();
        if (tracker.advance(Span<const int32_t>(pos.data(), m), Span<const Cf>(z.data(), m), Span<const Cf>(ref.data(), m)).is_error())
            return 1;
        for (int32_t pass = -1; pass < reps; pass++) {   // pass -1: warm-up
            double t0 = now_seconds();
            if (k == 0) {
                if (tracker.header_track(0.01, n, gain.span()).is_error())
                    return 1;
            } else if (tracker.payload_track(12, 0.01, n, gain.span()).is_error()) {
                return 1;
            }
            double t1 = now_seconds();
            if (tracker.track(4, n, gain.span()).is_error())
                return 1;
            double t2 = now_seconds();
            if (tracker.track_at_pilots(4, at_pilots.span()).is_error())
                return 1;
            double t3 = now_seconds();
            if (pass >= 0) {
                t_a[pass] = t1 - t0;
                t_b[pass] = t2 - t1;
                t_c[pass] = t3 - t2;
            }
        }
        printf("pilots %5d (nfft %6d): %s %.4f ms, track(4) %.4f ms, track_at_pilots(4) %.4f ms\n", m, tracker.info().ramp_nfft, k == 0 ? "header_track" : "payload_track",
               1e3 * median_of(t_a.span().slice(0, reps)), 1e3 * median_of(t_b.span().slice(0, reps)), 1e3 * median_of(t_c.span().slice(0, reps)));
        printf("RESULT {\"pilots\":%d,\"symbols\":%d,\"%s_ms\":%.5f,\"track_ms\":%.5f,\"track_at_pilots_ms\":%.5f}\n", m, n, k == 0 ? "header_track" : "payload_track",
               1e3 * median_of(t_a.span().slice(0, reps)), 1e3 * median_of(t_b.span().slice(0, reps)), 1e3 * median_of(t_c.span().slice(0, reps)));
    }
    return 0;
}

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0070 item 5c: board check and speed of the Viterbi kernels (cross build: cpp/build.py cross --simd neon, which contains the
// scalar, vext and neon kernels; the production kernel is neon there).
//   viterbi_bench --check N [--part I --parts P] [--seed S]   bit-exact check of vext / neon / decode_codeword against the scalar
//                                                               kernel on N random codewords (K as viterbi_stress), part I of P
//   viterbi_bench --speed [--seconds T]                        M trellis steps/s per variant, K = 4000 (4006 steps), noisy input,
//                                                               kernel + traceback (as the spike figure 2.41 for hand NEON), and
//                                                               decode_codeword (depuncturing + production kernel + traceback)
// Output: readable lines and one JSON line per result ("RESULT {...}"). Exit code 1 on any mismatch.
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <utility>

#include "base/buffer.h"
#include "base/func_pointer.h"
#include "fec/puncture.h"
#include "fec/viterbi.h"
#include "modem_constants.h"
#include "viterbi_inputs.h"
#include "must.h"

using namespace modem;
using modem_test::TestRng;

namespace {

constexpr int32_t K_MAX = MAX_CW_BYTES * 8;
constexpr int32_t STEPS_MAX = K_MAX + CONV_TAIL;

using AcsKernel = FuncPointer<void(const ViterbiTables&, Span<const int8_t>, Span<uint64_t>, Span<uint16_t>)>;

struct Variant {
    const char* name;
    AcsKernel kernel;
};

const Variant VARIANTS[] = {
    {"scalar", viterbi_acs_scalar},
#ifdef MODEM_HAVE_VEXT
    {"vext", viterbi_acs_vext},
#endif
#ifdef MODEM_HAVE_NEON
    {"neon", viterbi_acs_neon},
#endif
};
constexpr int32_t N_VARIANTS = static_cast<int32_t>(sizeof VARIANTS / sizeof VARIANTS[0]);

double now_seconds() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<double>(ts.tv_sec) + 1e-9 * static_cast<double>(ts.tv_nsec);
}

int run_check(ViterbiDecoder& decoder, int64_t codewords, int32_t part, int32_t parts, uint64_t seed) {
    Buffer<int8_t> kept = must(Buffer<int8_t>::create(2 * STEPS_MAX));
    Buffer<int8_t> full = must(Buffer<int8_t>::create(2 * STEPS_MAX));
    Buffer<uint64_t> want = must(Buffer<uint64_t>::create(STEPS_MAX));
    Buffer<uint64_t> got = must(Buffer<uint64_t>::create(STEPS_MAX));
    Buffer<uint16_t> want_metrics = must(Buffer<uint16_t>::create(VITERBI_STATES));
    Buffer<uint16_t> got_metrics = must(Buffer<uint16_t>::create(VITERBI_STATES));
    Buffer<uint8_t> want_bits = must(Buffer<uint8_t>::create(K_MAX));
    Buffer<uint8_t> got_bits = must(Buffer<uint8_t>::create(K_MAX));
    int64_t mismatches[N_VARIANTS + 1];
    for (int32_t v = 0; v <= N_VARIANTS; v++)
        mismatches[v] = 0;
    TestRng rng = {seed * 0x9E3779B97F4A7C15ULL + static_cast<uint64_t>(part) + 1};
    int64_t done = 0;
    int64_t steps_total = 0;
    const double t0 = now_seconds();
    for (int64_t w = part; w < codewords; w += parts) {
        const int32_t mode = rng.below(N_MODES);
        const PuncturePattern pattern = must(puncture_pattern(mode));
        const int32_t k = rng.below(10) == 0 ? 1 + rng.below(K_MAX) : 1 + rng.below(500);
        const int32_t steps = k + CONV_TAIL;
        const int32_t n_kept = coded_bits(k, pattern);
        fill_soft(rng, rng.below(modem_test::SOFT_CLASSES), kept.slice(0, n_kept));
        depuncture_soft(kept.slice(0, n_kept), pattern, full.slice(0, 2 * steps));
        const Span<const int8_t> soft = full.slice(0, 2 * steps);
        viterbi_acs_scalar(decoder.tables(), soft, want.slice(0, steps), want_metrics.span());
        viterbi_traceback(want.slice(0, steps), want_bits.slice(0, k));
        const size_t decision_bytes = sizeof(uint64_t) * static_cast<size_t>(steps);
        for (int32_t v = 1; v < N_VARIANTS; v++) {
            VARIANTS[v].kernel(decoder.tables(), soft, got.slice(0, steps), got_metrics.span());
            if (memcmp(got.data(), want.data(), decision_bytes) != 0 ||
                memcmp(got_metrics.data(), want_metrics.data(), sizeof(uint16_t) * VITERBI_STATES) != 0)
                mismatches[v]++;
        }
        auto r = decoder.decode_codeword_traced(kept.slice(0, n_kept), mode, got_bits.slice(0, k), got.slice(0, steps),
                                                got_metrics.span());
        if (!r.has_value() || memcmp(got.data(), want.data(), decision_bytes) != 0 ||
            memcmp(got_bits.data(), want_bits.data(), static_cast<size_t>(k)) != 0 ||
            memcmp(got_metrics.data(), want_metrics.data(), sizeof(uint16_t) * VITERBI_STATES) != 0)
            mismatches[N_VARIANTS]++;
        done++;
        steps_total += steps;
    }
    int64_t bad = 0;
    printf("check part %d/%d: %lld codewords, %lld steps, %.1f s; mismatches against scalar:", part, parts,
           static_cast<long long>(done), static_cast<long long>(steps_total), now_seconds() - t0);
    for (int32_t v = 1; v < N_VARIANTS; v++) {
        printf(" %s %lld", VARIANTS[v].name, static_cast<long long>(mismatches[v]));
        bad += mismatches[v];
    }
    printf(" decode_codeword(%s) %lld\n", viterbi_acs_variant(), static_cast<long long>(mismatches[N_VARIANTS]));
    bad += mismatches[N_VARIANTS];
    printf("RESULT {\"check_part\": %d, \"parts\": %d, \"codewords\": %lld, \"steps\": %lld, \"mismatches\": %lld}\n", part, parts,
           static_cast<long long>(done), static_cast<long long>(steps_total), static_cast<long long>(bad));
    return bad == 0 ? 0 : 1;
}

void run_speed(ViterbiDecoder& decoder, double seconds) {
    constexpr int32_t INPUTS = 16;
    const PuncturePattern pattern = must(puncture_pattern(0));
    const int32_t n_kept = coded_bits(K_MAX, pattern);
    Buffer<int8_t> kept = must(Buffer<int8_t>::create(INPUTS * n_kept));
    Buffer<int8_t> full = must(Buffer<int8_t>::create(INPUTS * 2 * STEPS_MAX));
    Buffer<uint64_t> decisions = must(Buffer<uint64_t>::create(STEPS_MAX));
    Buffer<uint16_t> metrics = must(Buffer<uint16_t>::create(VITERBI_STATES));
    Buffer<uint8_t> bits = must(Buffer<uint8_t>::create(K_MAX));
    TestRng rng = {0x5EEDULL};
    fill_soft(rng, 5, kept.span());
    for (int32_t i = 0; i < INPUTS; i++)
        depuncture_soft(kept.slice(i * n_kept, n_kept), pattern, full.slice(i * 2 * STEPS_MAX, 2 * STEPS_MAX));
    uint32_t checksum = 0;
    for (int32_t v = 0; v <= N_VARIANTS; v++) {
        const bool whole = v == N_VARIANTS;
        const char* name = whole ? "decode_codeword" : VARIANTS[v].name;
        int64_t codewords = 0;
        const double t0 = now_seconds();
        double t = t0;
        while (t - t0 < seconds) {
            for (int32_t i = 0; i < INPUTS; i++) {
                if (whole) {
                    auto r = decoder.decode_codeword(kept.slice(i * n_kept, n_kept), 0, bits.span());
                    if (!r.has_value())
                        fatal("decode_codeword failed");
                } else {
                    VARIANTS[v].kernel(decoder.tables(), full.slice(i * 2 * STEPS_MAX, 2 * STEPS_MAX), decisions.span(),
                                       metrics.span());
                    viterbi_traceback(decisions.const_span(), bits.span());
                }
                checksum += bits[i];
            }
            codewords += INPUTS;
            t = now_seconds();
        }
        const double msteps = static_cast<double>(codewords) * STEPS_MAX / (t - t0) / 1e6;
        printf("speed %-16s %8.3f M steps/s  (%lld codewords of %d steps in %.2f s)%s\n", name, msteps, static_cast<long long>(codewords),
               STEPS_MAX, t - t0, whole ? "" : "");
        printf("RESULT {\"speed\": \"%s\", \"production\": \"%s\", \"msteps_per_s\": %.4f, \"codewords\": %lld, \"seconds\": %.3f}\n", name,
               viterbi_acs_variant(), msteps, static_cast<long long>(codewords), t - t0);
        fflush(stdout);
    }
    printf("checksum %u\n", checksum);
}

}  // namespace

int main(int argc, char** argv) {
    int64_t check = 0;
    bool speed = false;
    double seconds = 5.0;
    int32_t part = 0;
    int32_t parts = 1;
    uint64_t seed = 70053;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--check") == 0 && i + 1 < argc) check = atoll(argv[++i]);
        else if (strcmp(argv[i], "--speed") == 0) speed = true;
        else if (strcmp(argv[i], "--seconds") == 0 && i + 1 < argc) seconds = atof(argv[++i]);
        else if (strcmp(argv[i], "--part") == 0 && i + 1 < argc) part = atoi(argv[++i]);
        else if (strcmp(argv[i], "--parts") == 0 && i + 1 < argc) parts = atoi(argv[++i]);
        else if (strcmp(argv[i], "--seed") == 0 && i + 1 < argc) seed = strtoull(argv[++i], nullptr, 10);
        else {
            fprintf(stderr, "usage: viterbi_bench [--check N [--part I --parts P] [--seed S]] [--speed [--seconds T]]\n");
            return 2;
        }
    }
    if (parts < 1 || part < 0 || part >= parts || (check == 0 && !speed)) {
        fprintf(stderr, "viterbi_bench: give --check N and / or --speed\n");
        return 2;
    }
    printf("viterbi_bench: variants");
    for (int32_t v = 0; v < N_VARIANTS; v++)
        printf(" %s", VARIANTS[v].name);
    printf("; production kernel %s\n", viterbi_acs_variant());
    auto made = ViterbiDecoder::create(K_MAX);
    if (made.is_error()) {
        fprintf(stderr, "%s\n", made.error().message().chars());
        return 1;
    }
    ViterbiDecoder decoder = made.release_value();
    int rc = 0;
    if (check > 0)
        rc = run_check(decoder, check, part, parts, seed);
    if (speed)
        run_speed(decoder, seconds);
    return rc;
}

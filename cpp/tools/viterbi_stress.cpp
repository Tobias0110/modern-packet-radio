// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0070 item 5b: random-input stress run of the Viterbi decoder, meant for the ASan / UBSan build (cpp/build.py build).
// Per mode: random K (90 % in 1..500, 10 % in 1..4000), random soft values of the classes of tests/viterbi_inputs.h; for each
// codeword decode_codeword_traced (production kernel, kept values) against the scalar kernel and the vext kernel (when built)
// on the depunctured stream: decisions, final metrics and bits bit-exact. Every 1000th codeword also exercises the error paths.
//   viterbi_stress --codewords-per-mode N [--modes 0,1,..] [--seed S]
// Prints one line per mode and a summary; exit code 1 on any mismatch.
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <utility>

#include "base/buffer.h"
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

// equal elements, bit for bit (the memcmp is the C call)
template <typename T> bool same(Span<const T> a, Span<const T> b) {
    if (a.size() != b.size())
        fatal("viterbi_stress: same() on spans of different lengths");
    return memcmp(a.data(), b.data(), sizeof(T) * static_cast<size_t>(a.size())) == 0;
}

}  // namespace

int main(int argc, char** argv) {
    int64_t per_mode = 1000;
    uint64_t seed = 70052;
    bool use_mode[N_MODES];
    for (int32_t m = 0; m < N_MODES; m++)
        use_mode[m] = true;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--codewords-per-mode") == 0 && i + 1 < argc) {
            per_mode = atoll(argv[++i]);
        } else if (strcmp(argv[i], "--seed") == 0 && i + 1 < argc) {
            seed = strtoull(argv[++i], nullptr, 10);
        } else if (strcmp(argv[i], "--modes") == 0 && i + 1 < argc) {
            for (int32_t m = 0; m < N_MODES; m++)
                use_mode[m] = false;
            for (const char* p = argv[++i]; *p != '\0';) {
                char* end = nullptr;
                const long m = strtol(p, &end, 10);
                if (end == p || m < 0 || m >= N_MODES) {
                    fprintf(stderr, "viterbi_stress: bad --modes\n");
                    return 2;
                }
                use_mode[m] = true;
                p = *end == ',' ? end + 1 : end;
            }
        } else {
            fprintf(stderr, "usage: viterbi_stress --codewords-per-mode N [--modes 0,1,..] [--seed S]\n");
            return 2;
        }
    }
    auto made = ViterbiDecoder::create(K_MAX);
    if (made.is_error()) {
        fprintf(stderr, "%s\n", made.error().message().chars());
        return 1;
    }
    ViterbiDecoder decoder = made.release_value();
    Buffer<int8_t> kept = must(Buffer<int8_t>::create(2 * STEPS_MAX));   // aborts if out of memory
    Buffer<int8_t> full = must(Buffer<int8_t>::create(2 * STEPS_MAX));   // aborts if out of memory
    Buffer<uint64_t> got_decisions = must(Buffer<uint64_t>::create(STEPS_MAX));   // aborts if out of memory
    Buffer<uint64_t> want_decisions = must(Buffer<uint64_t>::create(STEPS_MAX));   // aborts if out of memory
    Buffer<uint16_t> got_metrics = must(Buffer<uint16_t>::create(VITERBI_STATES));   // aborts if out of memory
    Buffer<uint16_t> want_metrics = must(Buffer<uint16_t>::create(VITERBI_STATES));   // aborts if out of memory
    Buffer<uint8_t> got_bits = must(Buffer<uint8_t>::create(K_MAX));   // aborts if out of memory
    Buffer<uint8_t> want_bits = must(Buffer<uint8_t>::create(K_MAX));   // aborts if out of memory
    printf("viterbi_stress: production kernel %s, %lld codewords per mode, seed %llu\n", viterbi_acs_variant(),
           static_cast<long long>(per_mode), static_cast<unsigned long long>(seed));
    int64_t total = 0;
    int64_t total_bad = 0;
    int64_t total_steps = 0;
    const clock_t t0 = clock();
    for (int32_t mode = 0; mode < N_MODES; mode++) {
        if (!use_mode[mode])
            continue;
        TestRng rng = {seed * 0x9E3779B97F4A7C15ULL + static_cast<uint64_t>(mode) + 1};
        const PuncturePattern pattern = must(puncture_pattern(mode));
        int64_t bad = 0;
        int64_t error_paths = 0;
        for (int64_t w = 0; w < per_mode; w++) {
            const int32_t k = rng.below(10) == 0 ? 1 + rng.below(K_MAX) : 1 + rng.below(500);
            const int32_t steps = k + CONV_TAIL;
            const int32_t n_kept = coded_bits(k, pattern);
            fill_soft(rng, rng.below(modem_test::SOFT_CLASSES), kept.slice(0, n_kept));
            auto r = decoder.decode_codeword_traced(kept.slice(0, n_kept), mode, got_bits.slice(0, k),
                                                    got_decisions.slice(0, steps), got_metrics.span());
            if (!r.has_value())
                fatal("decode_codeword_traced failed on a valid input");
            depuncture_soft(kept.slice(0, n_kept), pattern, full.slice(0, 2 * steps));
            viterbi_acs_scalar(decoder.tables(), full.slice(0, 2 * steps), want_decisions.slice(0, steps),
                               want_metrics.span());
            viterbi_traceback(want_decisions.slice(0, steps), want_bits.slice(0, k));
            bool ok = same(got_decisions.const_span().slice(0, steps), want_decisions.const_span().slice(0, steps)) &&
                      same(got_metrics.const_span(), want_metrics.const_span()) &&
                      same(got_bits.const_span().slice(0, k), want_bits.const_span().slice(0, k));
#ifdef MODEM_HAVE_VEXT
            viterbi_acs_vext(decoder.tables(), full.slice(0, 2 * steps), got_decisions.slice(0, steps), got_metrics.span());
            ok = ok && same(got_decisions.const_span().slice(0, steps), want_decisions.const_span().slice(0, steps)) &&
                 same(got_metrics.const_span(), want_metrics.const_span());
#endif
#ifdef MODEM_HAVE_NEON
            viterbi_acs_neon(decoder.tables(), full.slice(0, 2 * steps), got_decisions.slice(0, steps), got_metrics.span());
            ok = ok && same(got_decisions.const_span().slice(0, steps), want_decisions.const_span().slice(0, steps)) &&
                 same(got_metrics.const_span(), want_metrics.const_span());
#endif
            if (!ok) {
                if (bad < 5)
                    fprintf(stderr, "  MISMATCH mode %d codeword %lld K %d\n", mode, static_cast<long long>(w), k);
                bad++;
            }
            if (w % 1000 == 0) {   // error paths: one soft value too many / too few, mode out of range
                const bool e1 = decoder.decode_codeword(kept.slice(0, n_kept + 1), mode, got_bits.slice(0, k)).is_error();
                const bool e2 = n_kept < 1 || decoder.decode_codeword(kept.slice(0, n_kept - 1), mode, got_bits.slice(0, k)).is_error();
                const bool e3 = decoder.decode_codeword(kept.slice(0, n_kept), N_MODES + mode, got_bits.slice(0, k)).is_error();
                if (!(e1 && e2 && e3))
                    bad++;
                error_paths++;
            }
            total_steps += steps;
        }
        printf("  mode %2d %-11s %lld codewords, %lld error-path checks, mismatches %lld\n", mode, MODE_NAME[mode],
               static_cast<long long>(per_mode), static_cast<long long>(error_paths), static_cast<long long>(bad));
        fflush(stdout);
        total += per_mode;
        total_bad += bad;
    }
    const double seconds = static_cast<double>(clock() - t0) / CLOCKS_PER_SEC;
    printf("viterbi_stress: %lld codewords, %lld trellis steps, %.1f s CPU, mismatches %lld: %s\n", static_cast<long long>(total),
           static_cast<long long>(total_steps), seconds, static_cast<long long>(total_bad), total_bad == 0 ? "PASS" : "FAIL");
    return total_bad == 0 ? 0 : 1;
}

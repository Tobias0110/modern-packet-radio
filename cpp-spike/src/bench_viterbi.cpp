// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Viterbi K=7 (133,171), 64 states, soft input: trellis steps per second, float and int16 metrics.
// ADR 0017 requires about 133 k steps/s at the highest rate.
#include "bench.h"
#include "kernels.h"
#include <cstring>
#include <cstdio>

constexpr int NB = 4000;  // information bits of one 500-byte codeword (incl. 6 tail bits)
static uint8_t bits[NB], dec_bits[NB];
static int8_t llr[2 * NB];
static uint64_t dec[NB];

int main(int argc, char** argv) {
    const bool check_only = argc > 1 && std::strcmp(argv[1], "--check") == 0;  // task 0062 item 4c
    static kern::ViterbiTables T;
    bench::Rng r;
    for (int i = 0; i < NB; i++) bits[i] = (i < NB - 6) ? (r.next() & 1) : 0;
    kern::viterbi_encode(bits, NB, llr, 64);
    // flip about 3 % of the values to make the decoder work
    for (int i = 0; i < 2 * NB; i++)
        if ((r.next() & 31) == 0) llr[i] = int8_t(-llr[i] / 2);

    auto check = [&](const char* name) {
        int err = 0;
        for (int i = 0; i < NB; i++) err += bits[i] != dec_bits[i];
        bench::emit_value("viterbi", name, "bit_errors_of_4000", err, "bits");
    };
    if (!check_only) {
        auto s = bench::measure([&] { kern::viterbi_f32(T, llr, NB, dec, dec_bits); bench::sink(dec_bits); }, 40, 5);
        bench::emit("viterbi", "f32_scalar", "k7_64states", s, NB, "steps");
        check("f32_scalar");
    }
    if (!check_only) {
        auto s = bench::measure([&] { kern::viterbi_i16(T, llr, NB, dec, dec_bits); bench::sink(dec_bits); }, 40, 5);
        bench::emit("viterbi", "i16_scalar", "k7_64states", s, NB, "steps");
        check("i16_scalar");
    }
#ifdef HAVE_VITERBI_NEON
    {
        static kern::ViterbiNeonTables NT(T);
        // bit-exact check against the scalar int16 kernel (task 0061 item 2b): 1000 random blocks, random
        // lengths 1..4000, random LLRs in [-127, 127] (encoded data plus noise of random strength, and pure noise);
        // same decoded bits, same decisions, same final path metrics, same best state.
        static uint8_t b2[NB], o1[NB], o2[NB];
        static int8_t l2[2 * NB];
        static uint64_t d1[NB], d2[NB];
        int16_t pm1[kern::VS], pm2[kern::VS];
        int mism = 0;
        for (int blk = 0; blk < 1000; blk++) {
            int n = 1 + int(r.next() % NB);
            for (int i = 0; i < n; i++) b2[i] = r.next() & 1;
            int amp = 1 + int(r.next() % 127);
            kern::viterbi_encode(b2, n, l2, amp);
            int noise = int(r.next() % 256);
            for (int i = 0; i < 2 * n; i++) {
                int v = l2[i] + (blk % 4 == 3 ? int(r.next() % 255) - 127 : (noise ? int(r.next() % (noise + 1)) - noise / 2 : 0));
                l2[i] = int8_t(v > 127 ? 127 : (v < -127 ? -127 : v));
            }
            int be1 = kern::viterbi_i16(T, l2, n, d1, o1, pm1);
            int be2 = kern::viterbi_i16_neon(T, NT, l2, n, d2, o2, pm2);
            bool ok = be1 == be2 && std::memcmp(o1, o2, n) == 0 && std::memcmp(d1, d2, 8 * size_t(n)) == 0 &&
                      std::memcmp(pm1, pm2, sizeof pm1) == 0;
            mism += !ok;
        }
        bench::emit_value("viterbi", "i16_neon", "bitexact_mismatch_of_1000", mism, "blocks");
        if (check_only) {
            std::fprintf(stderr, "viterbi_i16_neon bit-exact check: %d mismatches of 1000: %s\n", mism, mism ? "FAIL" : "OK");
            return mism ? 1 : 0;
        }
        auto s = bench::measure([&] { kern::viterbi_i16_neon(T, NT, llr, NB, dec, dec_bits); bench::sink(dec_bits); }, 40, 5);
        bench::emit("viterbi", "i16_neon", "k7_64states", s, NB, "steps");
        check("i16_neon");
    }
#endif
    if (check_only) {
        std::fprintf(stderr, "viterbi --check: no NEON kernel in this build (HAVE_VITERBI_NEON undefined)\n");
        return 2;
    }
    return 0;
}

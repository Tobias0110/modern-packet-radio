// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "fec/viterbi.h"

#include <cstring>
#include <utility>

#include "base/buffer.h"
#include "fec/puncture.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "vector_reader.h"
#include "viterbi_inputs.h"

using namespace modem;
using namespace test_framework;
using modem_test::fill_soft;
using modem_test::TestRng;

namespace {

typedef void (*AcsKernel)(const ViterbiTables&, Span<const int8_t>, Span<uint64_t>, Span<uint16_t>);

struct KernelVariant {
    const char* name;
    AcsKernel kernel;
};

// The fast variants of this build (MODEM_HAVE_* are set by cpp/build.py from MODEM_SIMD).
const KernelVariant FAST_VARIANTS[] = {
#ifdef MODEM_HAVE_VEXT
    {"vext", viterbi_acs_vext},
#endif
#ifdef MODEM_HAVE_NEON
    {"neon", viterbi_acs_neon},
#endif
    {"production", viterbi_acs},
};

Buffer<int8_t> int8_buffer(ptrdiff_t n) {
    auto b = Buffer<int8_t>::create(n);
    if (b.is_error())
        fatal("test: out of memory");
    return b.release_value();
}

Buffer<uint64_t> word_buffer(ptrdiff_t n) {
    auto b = Buffer<uint64_t>::create(n);
    if (b.is_error())
        fatal("test: out of memory");
    return b.release_value();
}

Buffer<uint16_t> metric_buffer() {
    auto b = Buffer<uint16_t>::create(VITERBI_STATES);
    if (b.is_error())
        fatal("test: out of memory");
    return b.release_value();
}

}  // namespace

static TestSuite viterbi_suite("Viterbi", [](Tester& it) {
    it("the production kernel is the variant the build selected, not a silent scalar fallback", [] {
        // a build must not fall back to the scalar kernel silently (proposal-for-matthias-20261109.md, tests)
        const char* expected = MODEM_SIMD_ID == 0 ? "scalar" : (MODEM_SIMD_ID == 1 ? "vext" : "neon");
        expect_true("production kernel name equals the variant of MODEM_SIMD_ID", strcmp(viterbi_acs_variant(), expected) == 0);
        printf("    production kernel: %s\n", viterbi_acs_variant());
    });
    it("the trellis output tables equal the Python vectors", [] {
        auto doc_or = modem_test::JsonDocument::parse_file("cpp/tests/vectors/viterbi_codewords.json");
        assert_true("cpp/tests/vectors/viterbi_codewords.json parses", doc_or.has_value());
        const modem_test::JsonDocument doc = doc_or.release_value();
        ViterbiTables tables;
        viterbi_tables(tables);
        const modem_test::JsonValue out0 = doc.root().get("trellis").get("out0");
        const modem_test::JsonValue out1 = doc.root().get("trellis").get("out1");
        expect_equals("number of trellis states in the vector file", VITERBI_STATES, out0.count());
        for (int32_t ns = 0; ns < VITERBI_STATES; ns++) {
            expect_equals("output 0 of state ns", out0.at(ns).as_int(), tables.out0[ns]);
            expect_equals("output 1 of state ns", out1.at(ns).as_int(), tables.out1[ns]);
        }
    });
    it("every fast kernel is bit exact with the scalar kernel on decisions and metrics", [] {
        ViterbiTables tables;
        viterbi_tables(tables);
        const int32_t max_steps = 4006;
        Buffer<int8_t> soft = int8_buffer(2 * max_steps);
        Buffer<uint64_t> want = word_buffer(max_steps);
        Buffer<uint64_t> got = word_buffer(max_steps);
        Buffer<uint16_t> want_metrics = metric_buffer();
        Buffer<uint16_t> got_metrics = metric_buffer();
        TestRng rng = {0x0070000400000001ULL};
        int32_t mismatches = 0;
        const int32_t blocks = 1000;
        for (int32_t block = 0; block < blocks; block++) {
            const int32_t steps = block % 100 == 0 ? max_steps : 1 + rng.below(600);
            Span<int8_t> s = soft.slice(0, 2 * steps);
            fill_soft(rng, block % modem_test::SOFT_CLASSES, s);
            viterbi_acs_scalar(tables, s, want.slice(0, steps), want_metrics.span());
            for (const KernelVariant& v : FAST_VARIANTS) {
                got.fill_zero();
                v.kernel(tables, s, got.slice(0, steps), got_metrics.span());
                const bool same = memcmp(want.data(), got.data(), sizeof(uint64_t) * static_cast<size_t>(steps)) == 0 &&
                                  memcmp(want_metrics.data(), got_metrics.data(), sizeof(uint16_t) * VITERBI_STATES) == 0;
                if (!same) {
                    if (mismatches < 5)
                        fprintf(stderr, "    %s differs from scalar: block %d, %d steps\n", v.name, block, steps);
                    mismatches++;
                }
            }
        }
        expect_equals("blocks where a fast kernel differs from scalar", 0, mismatches);
        printf("    %d blocks x %d fast variants against the scalar kernel\n", blocks,
               static_cast<int32_t>(sizeof FAST_VARIANTS / sizeof FAST_VARIANTS[0]));
    });
    it("an all-zero input decodes to zeros and every tie takes predecessor 0", [] {
        ViterbiTables tables;
        viterbi_tables(tables);
        Buffer<int8_t> soft = int8_buffer(2 * 20);
        Buffer<uint64_t> decisions = word_buffer(20);
        Buffer<uint16_t> metrics = metric_buffer();
        viterbi_acs_scalar(tables, soft.const_span(), decisions.span(), metrics.span());
        // all-zero input: every comparison of reachable states ties, so the survivor comes from P0 (strict tie rule)
        expect_equals("path metric of state 0 after an all-zero input", 0, metrics[0]);
        Buffer<uint8_t> bits = assert_ok("Buffer<uint8_t> of 14 elements", Buffer<uint8_t>::create(14));
        viterbi_traceback(decisions.const_span(), bits.span());
        for (int32_t i = 0; i < 14; i++)
            expect_equals("decoded bit i of an all-zero input", 0, bits[i]);
    });
    it("decode_codeword rejects invalid modes and codeword sizes", [] {
        expect_true("a decoder for 0 information bits is an error", ViterbiDecoder::create(0).is_error());
        expect_true("a decoder above the maximum codeword size is an error", ViterbiDecoder::create(MAX_CW_BYTES * 8 + 1).is_error());
        auto made = ViterbiDecoder::create(64);
        assert_true("a decoder for 64 information bits is created", made.has_value());
        ViterbiDecoder decoder = made.release_value();
        Buffer<int8_t> soft = int8_buffer(200);
        Buffer<uint8_t> bits = assert_ok("Buffer<uint8_t> of 65 elements", Buffer<uint8_t>::create(65));
        expect_true("64 bits at rate 1/2 with 140 soft values succeed", decoder.decode_codeword(soft.slice(0, 140), 0, bits.slice(0, 64)).has_value());
        expect_true("mode 11 is an error", decoder.decode_codeword(soft.slice(0, 140), 11, bits.slice(0, 64)).is_error());   // mode
        expect_true("mode -1 is an error", decoder.decode_codeword(soft.slice(0, 140), -1, bits.slice(0, 64)).is_error());
        expect_true("64 bits at rate 2/3 with 105 soft values succeed", decoder.decode_codeword(soft.slice(0, 105), 1, bits.slice(0, 64)).has_value());  // rate 2/3
        expect_true("65 bits above the decoder maximum of 64 is an error", decoder.decode_codeword(soft.slice(0, 142), 0, bits.span()).is_error());         // K above max
        expect_true("0 information bits is an error", decoder.decode_codeword(soft.slice(0, 12), 0, bits.slice(0, 0)).is_error());     // K = 0
        Buffer<uint64_t> decisions = word_buffer(70);
        Buffer<uint16_t> metrics = metric_buffer();
        expect_true("the traced decode with a sufficient decision buffer succeeds", decoder.decode_codeword_traced(soft.slice(0, 140), 0, bits.slice(0, 64), decisions.span(), metrics.span())
                  .has_value());
    });
    it("a wrong count of soft values or a too short trace buffer aborts (a programming error)", [] {
        auto made = ViterbiDecoder::create(64);
        assert_true("a decoder for 64 information bits is created", made.has_value());
        ViterbiDecoder decoder = made.release_value();
        Buffer<int8_t> soft = int8_buffer(200);
        Buffer<uint8_t> bits = assert_ok("Buffer<uint8_t> of 65 elements", Buffer<uint8_t>::create(65));
        Buffer<uint64_t> decisions = word_buffer(70);
        Buffer<uint16_t> metrics = metric_buffer();
        assert_aborts("139 soft values instead of 140", "ViterbiDecoder: soft value count differs from coded_bits(k, mode)", [&] { (void)decoder.decode_codeword(soft.slice(0, 139), 0, bits.slice(0, 64)).is_error(); });   // soft count
        assert_aborts("the traced decode with a decision buffer one word too short", "ViterbiDecoder: trace buffers of the wrong size", [&] {
            (void)decoder.decode_codeword_traced(soft.slice(0, 140), 0, bits.slice(0, 64), decisions.slice(0, 69), metrics.span()).is_error();
        });
        assert_aborts("the traced decode with a metrics buffer one entry too short", "ViterbiDecoder: trace buffers of the wrong size", [&] {
            (void)decoder.decode_codeword_traced(soft.slice(0, 140), 0, bits.slice(0, 64), decisions.slice(0, 70), metrics.slice(0, VITERBI_STATES - 1)).is_error();
        });
    });
    it("decoding punctured values equals the scalar kernel on the depunctured stream in every mode", [] {
        // decode_codeword_traced on kept values == scalar kernel on the depunctured stream, for every mode
        auto made = ViterbiDecoder::create(300);
        assert_true("a decoder for 300 information bits is created", made.has_value());
        ViterbiDecoder decoder = made.release_value();
        TestRng rng = {12345};
        Buffer<int8_t> kept = int8_buffer(2 * 306);
        Buffer<int8_t> full = int8_buffer(2 * 306);
        Buffer<uint64_t> got = word_buffer(306);
        Buffer<uint64_t> want = word_buffer(306);
        Buffer<uint16_t> got_metrics = metric_buffer();
        Buffer<uint16_t> want_metrics = metric_buffer();
        Buffer<uint8_t> bits = assert_ok("Buffer<uint8_t> of 300 elements", Buffer<uint8_t>::create(300));
        Buffer<uint8_t> want_bits = assert_ok("Buffer<uint8_t> of 300 elements", Buffer<uint8_t>::create(300));
        for (int32_t trial = 0; trial < 110; trial++) {
            const int32_t mode = trial % N_MODES;
            const int32_t k = 1 + rng.below(300);
            const PuncturePattern p = assert_ok("puncture pattern of the mode", puncture_pattern(mode));
            const int32_t n_kept = coded_bits(k, p);
            fill_soft(rng, trial % 5, kept.slice(0, n_kept));
            auto r = decoder.decode_codeword_traced(kept.slice(0, n_kept), mode, bits.slice(0, k), got.slice(0, k + 6),
                                                    got_metrics.span());
            expect_true("the traced decode of the punctured values succeeds", r.has_value());
            depuncture_soft(kept.slice(0, n_kept), p, full.slice(0, 2 * (k + 6)));
            viterbi_acs_scalar(decoder.tables(), full.slice(0, 2 * (k + 6)), want.slice(0, k + 6), want_metrics.span());
            viterbi_traceback(want.slice(0, k + 6), want_bits.slice(0, k));
            expect_true("decision words equal those of the scalar kernel", memcmp(got.data(), want.data(), sizeof(uint64_t) * static_cast<size_t>(k + 6)) == 0);
            expect_true("final path metrics equal those of the scalar kernel", memcmp(got_metrics.data(), want_metrics.data(), sizeof(uint16_t) * VITERBI_STATES) == 0);
            expect_true("decoded bits equal those of the scalar kernel and traceback", memcmp(bits.data(), want_bits.data(), static_cast<size_t>(k)) == 0);
        }
    });
});

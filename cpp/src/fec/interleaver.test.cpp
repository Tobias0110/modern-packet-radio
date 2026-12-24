// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "fec/interleaver.h"

#include "base/buffer.h"
#include "sha256.h"
#include "test_framework.h"
#include "vector_reader.h"
#include "viterbi_inputs.h"

using namespace modem;
using namespace test_framework;

namespace {

Buffer<int32_t> permutation_of(int32_t n) {
    Buffer<int32_t> perm = assert_ok("Buffer<int32_t> of n elements", Buffer<int32_t>::create(n));
    expect_true("interleaver_permutation of n succeeds", interleaver_permutation(perm.span()).has_value());
    return perm;
}

}  // namespace

static TestSuite interleaver_suite("Interleaver", [](Tester& it) {
    it("the SHA-256 helper reproduces the FIPS 180-4 example digests", [] {
        // FIPS 180-4 examples: "abc" and the empty message, and a message that needs two padding blocks (56 bytes)
        const uint8_t abc[3] = {'a', 'b', 'c'};
        expect_true("SHA-256 of \"abc\"", modem_test::sha256_hex(Span<const uint8_t>(abc, 3)).equals(String::from_literal("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")));
        expect_true("SHA-256 of the empty message", modem_test::sha256_hex(Span<const uint8_t>()).equals(String::from_literal("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")));
        const char* long_text = "abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq";
        expect_true("SHA-256 of the 56-byte message (two padding blocks)", modem_test::sha256_hex(Span<const uint8_t>(reinterpret_cast<const uint8_t*>(long_text), 56)).equals(String::from_literal("248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1")));
    });
    it("the permutation matches the Python vectors of sim/interleaver_vectors.json", [] {
        // sim/interleaver_vectors.json (ADR 0018): first 16 entries and sha256 of the permutation as big-endian uint16
        auto doc_or = modem_test::JsonDocument::parse_file("sim/interleaver_vectors.json");
        assert_true("sim/interleaver_vectors.json parses", doc_or.has_value());
        const modem_test::JsonDocument doc = doc_or.release_value();
        const modem_test::JsonValue vectors = doc.root().get("vectors");
        expect_true("at least 7 vector lengths in the file", vectors.count() >= 7);
        for (int32_t v = 0; v < vectors.count(); v++) {
            const String key = vectors.member_key(v);
            const int32_t n = atoi(key.chars());
            const modem_test::JsonValue entry = vectors.member_value(v);
            const Buffer<int32_t> perm = permutation_of(n);
            const modem_test::JsonValue first = entry.get("first16");
            for (int32_t i = 0; i < first.count(); i++)
                expect_equals("permutation entry i among the first 16", first.at(i).as_int(), perm[i]);
            Buffer<uint8_t> be = assert_ok("Buffer<uint8_t> of 2 * n elements", Buffer<uint8_t>::create(2 * n));
            for (int32_t i = 0; i < n; i++) {
                be[2 * i] = static_cast<uint8_t>(perm[i] >> 8);
                be[2 * i + 1] = static_cast<uint8_t>(perm[i] & 0xFF);
            }
            const String digest = modem_test::sha256_hex(be.const_span());
            const bool ok = digest.equals(entry.get("sha256_uint16_be").as_string());
            if (!ok)
                fprintf(stderr, "  interleaver n = %d: digest differs from sim/interleaver_vectors.json\n", n);
            expect_true("sha256 of the permutation equals the vector file digest", ok);
        }
    });
    it("the permutation of any length is a bijection", [] {
        modem_test::TestRng rng{70002};
        Buffer<uint8_t> seen = assert_ok("Buffer<uint8_t> of 8012 elements", Buffer<uint8_t>::create(8012));
        for (int32_t trial = 0; trial < 200; trial++) {
            const int32_t n = trial < 8 ? trial + 1 : 1 + rng.below(8012);
            const Buffer<int32_t> perm = permutation_of(n);
            seen.fill_zero();
            for (int32_t i = 0; i < n; i++) {
                expect_true("every permutation entry is in 0..n-1", perm[i] >= 0 && perm[i] < n);
                seen[perm[i]] = 1;
            }
            int32_t distinct = 0;
            for (int32_t i = 0; i < n; i++)
                distinct += seen[i];
            expect_equals("number of distinct permutation entries equals n", n, distinct);
        }
    });
    it("interleaving follows the permutation and deinterleaving gives back the input", [] {
        modem_test::TestRng rng{70003};
        Interleaver interleaver = assert_ok("Interleaver of 8012", Interleaver::create(8012));
        Buffer<uint8_t> bits = assert_ok("Buffer<uint8_t> of 8012 elements", Buffer<uint8_t>::create(8012));
        Buffer<uint8_t> tx = assert_ok("Buffer<uint8_t> of 8012 elements", Buffer<uint8_t>::create(8012));
        Buffer<int8_t> soft = assert_ok("Buffer<int8_t> of 8012 elements", Buffer<int8_t>::create(8012));
        Buffer<int8_t> back = assert_ok("Buffer<int8_t> of 8012 elements", Buffer<int8_t>::create(8012));
        for (int32_t trial = 0; trial < 100; trial++) {
            const int32_t n = 1 + rng.below(8012);
            for (int32_t i = 0; i < n; i++)
                bits[i] = static_cast<uint8_t>(rng.next() & 1);
            expect_true("interleaving n bits succeeds", interleaver.interleave_bits(bits.slice(0, n), tx.slice(0, n)).has_value());
            // tx[k] = coded[p[k]]
            const Buffer<int32_t> perm = permutation_of(n);
            bool same = true;
            for (int32_t k = 0; k < n; k++)
                same = same && tx[k] == bits[perm[k]];
            expect_true("tx[k] equals the bit at permutation entry k", same);
            // deinterleave of the interleaved values gives the original values (one object, different n each call: no state)
            for (int32_t i = 0; i < n; i++)
                soft[i] = tx[i] != 0 ? 127 : -128;
            expect_true("deinterleaving n soft values succeeds", interleaver.deinterleave_soft(soft.slice(0, n), back.slice(0, n)).has_value());
            for (int32_t i = 0; i < n; i++)
                same = same && (back[i] == 127) == (bits[i] != 0);
            expect_true("deinterleaved soft values keep the sign of the original bits", same);
        }
    });
    it("sizes above the maximum, empty or an empty permutation are errors", [] {
        expect_true("an interleaver for 0 bits is an error", Interleaver::create(0).is_error());
        Interleaver interleaver = assert_ok("Interleaver of 16", Interleaver::create(16));
        Buffer<uint8_t> in = assert_ok("Buffer<uint8_t> of 17 elements", Buffer<uint8_t>::create(17));
        Buffer<uint8_t> out = assert_ok("Buffer<uint8_t> of 17 elements", Buffer<uint8_t>::create(17));
        expect_true("17 bits above the maximum of 16 is an error", interleaver.interleave_bits(in.slice(0, 17), out.slice(0, 17)).is_error());   // above max_bits
        expect_true("0 bits is an error", interleaver.interleave_bits(in.slice(0, 0), out.slice(0, 0)).is_error());     // empty
        expect_true("the maximum of 16 bits succeeds", interleaver.interleave_bits(in.slice(0, 16), out.slice(0, 16)).has_value());
        Buffer<int32_t> none = assert_ok("Buffer<int32_t> of 0 elements", Buffer<int32_t>::create(0));
        expect_true("a permutation into an empty buffer is an error", interleaver_permutation(none.span()).is_error());
    });
    it("input and output of different sizes abort (a programming error)", [] {
        Interleaver interleaver = assert_ok("Interleaver of 16", Interleaver::create(16));
        Buffer<uint8_t> in = assert_ok("Buffer<uint8_t> of 17 elements", Buffer<uint8_t>::create(17));
        Buffer<uint8_t> out = assert_ok("Buffer<uint8_t> of 17 elements", Buffer<uint8_t>::create(17));
        assert_aborts("interleave_bits of 8 bits into 9", "Interleaver: output size differs from the input size", [&] { (void)interleaver.interleave_bits(in.slice(0, 8), out.slice(0, 9)).is_error(); });
        Buffer<int8_t> soft = assert_ok("Buffer<int8_t> of 16 elements", Buffer<int8_t>::create(16));
        Buffer<int8_t> back = assert_ok("Buffer<int8_t> of 16 elements", Buffer<int8_t>::create(16));
        assert_aborts("deinterleave_soft of 8 values into 9", "Interleaver: output size differs from the input size", [&] { (void)interleaver.deinterleave_soft(soft.slice(0, 8), back.slice(0, 9)).is_error(); });
    });
});

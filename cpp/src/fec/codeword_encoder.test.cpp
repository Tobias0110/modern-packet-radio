// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "fec/codeword_encoder.h"

#include "base/buffer.h"
#include "fec/interleaver.h"
#include "fec/puncture.h"
#include "fec/viterbi.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "viterbi_inputs.h"

using namespace modem;
using namespace test_framework;

static TestSuite codeword_encoder_suite("CodewordEncoder", [](Tester& it) {
    it("an encoded codeword decodes back to the information bits in all 11 modes", [] {
        // Encode -> noiseless soft values (+-127, bit 0 = +127) -> deinterleave -> Viterbi must return the info bits, for all 11 modes
        // and random K (rule 1: the same objects are used for every codeword, nothing is carried over).
        modem_test::TestRng rng{70002};
        CodewordEncoder encoder = assert_ok("CodewordEncoder of 4000", CodewordEncoder::create(4000));
        ViterbiDecoder decoder = assert_ok("ViterbiDecoder of 4000", ViterbiDecoder::create(4000));
        Interleaver interleaver = assert_ok("Interleaver of 8012", Interleaver::create(8012));
        Buffer<uint8_t> info = assert_ok("Buffer<uint8_t> of 4000 elements", Buffer<uint8_t>::create(4000));
        Buffer<uint8_t> tx = assert_ok("Buffer<uint8_t> of 8012 elements", Buffer<uint8_t>::create(8012));
        Buffer<int8_t> soft = assert_ok("Buffer<int8_t> of 8012 elements", Buffer<int8_t>::create(8012));
        Buffer<int8_t> kept = assert_ok("Buffer<int8_t> of 8012 elements", Buffer<int8_t>::create(8012));
        Buffer<uint8_t> bits = assert_ok("Buffer<uint8_t> of 4000 elements", Buffer<uint8_t>::create(4000));
        for (int32_t trial = 0; trial < 330; trial++) {
            const int32_t mode = trial % N_MODES;
            const int32_t k = trial < 22 ? trial / 2 + 1 : 1 + rng.below(trial < 320 ? 300 : 4000);
            for (int32_t i = 0; i < k; i++)
                info[i] = static_cast<uint8_t>(rng.next() & 1);
            const PuncturePattern pattern = assert_ok("puncture pattern of mode mode", puncture_pattern(mode));
            const int32_t n_tx = coded_bits(k, pattern);
            expect_true("encoding a codeword of K bits succeeds", encoder.encode_codeword(info.slice(0, k), mode, tx.slice(0, n_tx)).has_value());
            for (int32_t i = 0; i < n_tx; i++)
                soft[i] = tx[i] != 0 ? -127 : 127;
            expect_true("deinterleaving the soft values succeeds", interleaver.deinterleave_soft(soft.slice(0, n_tx), kept.slice(0, n_tx)).has_value());
            expect_true("decoding the codeword succeeds", decoder.decode_codeword(kept.slice(0, n_tx), mode, bits.slice(0, k)).has_value());
            bool same = true;
            for (int32_t i = 0; i < k; i++)
                same = same && bits[i] == info[i];
            if (!same)
                fprintf(stderr, "  mode %d, K %d: decoded bits differ from the info bits\n", mode, k);
            expect_true("decoded bits equal the information bits", same);
        }
    });
    it("invalid sizes, modes and output lengths are errors", [] {
        expect_true("an encoder for 0 information bits is an error", CodewordEncoder::create(0).is_error());
        expect_true("an encoder above the maximum codeword size is an error", CodewordEncoder::create(MAX_CW_BYTES * 8 + 1).is_error());
        CodewordEncoder encoder = assert_ok("CodewordEncoder of 100", CodewordEncoder::create(100));
        Buffer<uint8_t> info = assert_ok("Buffer<uint8_t> of 101 elements", Buffer<uint8_t>::create(101));
        Buffer<uint8_t> out = assert_ok("Buffer<uint8_t> of 300 elements", Buffer<uint8_t>::create(300));
        const int32_t n_tx = coded_bits(100, assert_ok("puncture pattern of mode 0", puncture_pattern(0)));
        expect_equals("coded bits of 100 information bits in mode 0", 212, n_tx);
        expect_true("encoding 100 information bits in mode 0 succeeds", encoder.encode_codeword(info.slice(0, 100), 0, out.slice(0, n_tx)).has_value());
        expect_true("more information bits than the encoder was made for is an error", encoder.encode_codeword(info.slice(0, 101), 0, out.slice(0, 214)).is_error());   // K above max_info_bits
        expect_true("zero information bits is an error", encoder.encode_codeword(info.slice(0, 0), 0, out.slice(0, 0)).is_error());
        expect_true("mode 11 does not exist and is an error", encoder.encode_codeword(info.slice(0, 100), 11, out.slice(0, n_tx)).is_error());   // mode
    });
    it("an output of the wrong size aborts (a programming error)", [] {
        CodewordEncoder encoder = assert_ok("CodewordEncoder of 100", CodewordEncoder::create(100));
        Buffer<uint8_t> info = assert_ok("Buffer<uint8_t> of 101 elements", Buffer<uint8_t>::create(101));
        Buffer<uint8_t> out = assert_ok("Buffer<uint8_t> of 300 elements", Buffer<uint8_t>::create(300));
        const int32_t n_tx = coded_bits(100, assert_ok("puncture pattern of mode 0", puncture_pattern(0)));
        assert_aborts("an output one bit too short", "CodewordEncoder: output size differs from coded_bits(k, mode)", [&] { (void)encoder.encode_codeword(info.slice(0, 100), 0, out.slice(0, n_tx - 1)).is_error(); });
    });
});

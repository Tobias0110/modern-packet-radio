// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "fec/conv_encoder.h"

#include "base/buffer.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "viterbi_inputs.h"

using namespace modem;
using namespace test_framework;

// Independent form of modem/fec.py conv_encode: the full convolution of the zero-tailed input with the generator taps
// (np.convolve(b, taps)[:n] & 1), taps[d] = (g >> (6 - d)) & 1 acting on u[t - d].
static void reference_encode(const uint8_t* info, int32_t k, uint8_t* coded) {
    const int32_t n = k + CONV_TAIL;
    for (int32_t j = 0; j < 2; j++)
        for (int32_t t = 0; t < n; t++) {
            int32_t sum = 0;
            for (int32_t d = 0; d < CONV_K; d++)
                if (t - d >= 0 && t - d < k)
                    sum += static_cast<int32_t>((CONV_G[j] >> (6 - d)) & 1) * info[t - d];
            coded[2 * t + j] = static_cast<uint8_t>(sum & 1);
        }
}

static TestSuite conv_encoder_suite("ConvEncoder", [](Tester& it) {
    it("a single one at the input gives the two generator polynomials", [] {
        // input 1 0 0 0 0 0 0: the impulse response, A = 133 octal = 1 0 1 1 0 1 1, B = 171 octal = 1 1 1 1 0 0 1
        Buffer<uint8_t> info = assert_ok("Buffer<uint8_t> of 1 elements", Buffer<uint8_t>::create(1));
        info[0] = 1;
        Buffer<uint8_t> coded = assert_ok("Buffer<uint8_t> of 14 elements", Buffer<uint8_t>::create(14));
        expect_true("encoding a single one succeeds", conv_encode(info.const_span(), coded.span()).has_value());
        const uint8_t want_a[7] = {1, 0, 1, 1, 0, 1, 1};
        const uint8_t want_b[7] = {1, 1, 1, 1, 0, 0, 1};
        for (int32_t t = 0; t < 7; t++) {
            expect_equals("output A at time t is the impulse response of 133 octal", want_a[t], coded[2 * t]);
            expect_equals("output B at time t is the impulse response of 171 octal", want_b[t], coded[2 * t + 1]);
        }
    });
    it("random inputs are encoded like the independent convolution form", [] {
        modem_test::TestRng rng{70002};
        Buffer<uint8_t> info = assert_ok("Buffer<uint8_t> of 4000 elements", Buffer<uint8_t>::create(4000));
        Buffer<uint8_t> coded = assert_ok("Buffer<uint8_t> of 2 * 4006 elements", Buffer<uint8_t>::create(2 * 4006));
        Buffer<uint8_t> want = assert_ok("Buffer<uint8_t> of 2 * 4006 elements", Buffer<uint8_t>::create(2 * 4006));
        for (int32_t trial = 0; trial < 300; trial++) {
            const int32_t k = trial < 10 ? trial + 1 : 1 + rng.below(trial < 290 ? 400 : 4000);
            for (int32_t i = 0; i < k; i++)
                info[i] = static_cast<uint8_t>(rng.next() & 1);
            expect_true("encoding K bits succeeds", conv_encode(info.slice(0, k), coded.slice(0, 2 * (k + 6))).has_value());
            reference_encode(info.data(), k, want.data());
            bool same = true;
            for (int32_t i = 0; i < 2 * (k + 6); i++)
                same = same && coded[i] == want[i];
            expect_true("coded bits equal the reference convolution", same);
        }
    });
    it("an empty input or a bit value above 1 is an error", [] {
        Buffer<uint8_t> info = assert_ok("Buffer<uint8_t> of 4 elements", Buffer<uint8_t>::create(4));
        Buffer<uint8_t> coded = assert_ok("Buffer<uint8_t> of 20 elements", Buffer<uint8_t>::create(20));
        expect_true("an input of zero bits is an error", conv_encode(info.slice(0, 0), coded.slice(0, 12)).is_error());   // K = 0
        info[2] = 3;
        expect_true("an input bit value above 1 is an error", conv_encode(info.const_span(), coded.slice(0, 20)).is_error());             // bit above 1
    });
    it("an output of the wrong size aborts (a programming error)", [] {
        Buffer<uint8_t> info = assert_ok("Buffer<uint8_t> of 4 elements", Buffer<uint8_t>::create(4));
        Buffer<uint8_t> coded = assert_ok("Buffer<uint8_t> of 20 elements", Buffer<uint8_t>::create(20));
        assert_aborts("4 info bits into 19 coded bits", "conv_encode: output size is not 2 * (k + CONV_TAIL)", [&] { (void)conv_encode(info.const_span(), coded.slice(0, 19)).is_error(); });   // 2 (4 + 6) = 20 needed
    });
});

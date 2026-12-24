// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/decimator.h"

#include <cmath>
#include <utility>

#include "base/buffer.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

Buffer<Cf> noise(int32_t n, uint32_t seed) {
    Buffer<Cf> x = assert_ok("Buffer of n noise samples", Buffer<Cf>::create(n));
    uint32_t s = seed;
    for (int32_t i = 0; i < n; i++) {
        s = s * 1664525u + 1013904223u;
        const float re = static_cast<float>(static_cast<int32_t>(s)) / 2147483648.0f;
        s = s * 1664525u + 1013904223u;
        x[i] = Cf(re, static_cast<float>(static_cast<int32_t>(s)) / 2147483648.0f);
    }
    return x;
}

}  // namespace

static TestSuite decimator_suite("Decimator", [](Tester& it) {
    it("the decimator taps are symmetric with unit sum, and a buffer of the wrong length aborts", [] {
        Buffer<float> h = assert_ok("Buffer of DECIMATOR_TAPS taps", Buffer<float>::create(DECIMATOR_TAPS));
        decimator_taps(h.span());
        double sum = 0.0;
        for (int32_t i = 0; i < DECIMATOR_TAPS; i++) {
            sum += static_cast<double>(h[i]);
            expect_true("the taps are symmetric", h[i] == h[DECIMATOR_TAPS - 1 - i]);   // symmetric
        }
        expect_near("sum of the taps", 1.0, sum, 1e-6);
        Buffer<float> wrong = assert_ok("Buffer of 80 taps", Buffer<float>::create(80));
        assert_aborts("decimator_taps into a buffer of 80 taps", "decimator_taps: output size is not DECIMATOR_TAPS", [&] { decimator_taps(wrong.span()); });
    });
    it("any split of the input gives the same samples as the whole-array form, also after reset()", [] {
        // any split of the input gives the same samples as the whole-array form (as far as they are complete), also after reset()
        Decimator dec = assert_ok("Decimator", Decimator::create());
        const int32_t n = 1001;
        const Buffer<Cf> x = noise(n, 5);
        Buffer<Cf> whole = assert_ok("Buffer for the whole-array output", Buffer<Cf>::create(decimated_length(n)));
        dec.decimate(x.const_span(), whole.span());
        const int32_t splits[][3] = {{1000, 1, 0}, {1, 1000, 0}, {97, 311, 593}, {4, 4, 993}, {3, 5, 7}, {500, 501, 0}};
        for (const auto& split : splits) {
            dec.reset();
            Buffer<Cf> out = assert_ok("Buffer for the block-wise output", Buffer<Cf>::create(decimated_length(n) + 4));
            int32_t produced = 0, pos = 0;
            for (int32_t part = 0; pos < n; part++) {
                int32_t len = part < 3 ? split[part] : n - pos;
                if (len == 0 || pos + len > n || part >= 3)
                    len = n - pos;
                produced += dec.advance(Span<const Cf>(x.data() + pos, len), out.span().slice(produced, out.size() - produced));
                pos += len;
            }
            expect_equals("input samples counted", n, dec.input_count());
            expect_equals("output samples counted", produced, dec.output_count());
            expect_equals("number of complete outputs", (n - 1 - DECIMATOR_DELAY) / 4 + 1, produced);   // outputs with 4 m + 40 <= n - 1
            for (int32_t m = 0; m < produced; m++)
                expect_true("block-wise output equals the whole-array output", out[m] == whole[m]);
        }
    });
    it("a short input gives the decimated length and no complete output yet", [] {
        Decimator dec = assert_ok("Decimator", Decimator::create());
        Buffer<Cf> x = assert_ok("Buffer of 5 input samples", Buffer<Cf>::create(5));
        Buffer<Cf> z = assert_ok("Buffer for the decimated length of 5 samples", Buffer<Cf>::create(decimated_length(5)));
        x[0] = Cf(1.0f, 0.0f);
        dec.decimate(x.const_span(), z.span());
        expect_equals("decimated length of 5 samples", 2, z.size());
        Buffer<Cf> none = assert_ok("Buffer of 4 output samples", Buffer<Cf>::create(4));
        expect_equals("no output is complete yet", 0, dec.advance(x.const_span(), none.span()));   // 4 m + 40 > n - 1: nothing complete yet
    });
});

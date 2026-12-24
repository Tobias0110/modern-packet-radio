// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/fused_filter.h"

#include <cmath>
#include <cstring>

#include "base/buffer.h"
#include "modem_constants.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

int32_t count_of(ErrorOr<int32_t>&& result) {
    assert_true("the filter call returns a count", result.has_value());
    return result.value();
}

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

static TestSuite fused_filter_suite("FusedFilter", [](Tester& it) {
    it("the fused filter taps are the symmetric float channel filter taps with unit DC gain", [] {
        FusedFilter f = assert_ok("FusedFilter for blocks of up to 100 samples", FusedFilter::create(100));
        expect_equals("number of taps", FUSED_TAPS, f.taps().size());
        double sum = 0.0;
        for (int32_t u = 0; u < FUSED_TAPS; u++) {
            sum += static_cast<double>(f.taps()[u]);
            expect_true("the taps are symmetric (linear phase)", f.taps()[u] == f.taps()[FUSED_TAPS - 1 - u]);   // linear phase
            expect_true("the taps are the channel filter taps in float", f.taps()[u] == static_cast<float>(CHANNEL_FILTER_TAPS_F64[u]));
        }
        expect_near("sum of the taps (unit DC gain)", 1.0, sum, 1e-3);   // unit DC gain (ripple 0.0055 dB)
        expect_true("a maximum block of 0 samples is an error", FusedFilter::create(0).is_error());
    });
    it("the output equals the filter definition evaluated in double precision", [] {
        // z[m] = sum_k h[k] x[4 m + 62 - k], zeros outside, in double: the definition, independent of the kernel
        const int32_t n = 1001;
        const Buffer<Cf> x = noise(n, 11);
        FusedFilter f = assert_ok("FusedFilter for blocks of up to 256 samples", FusedFilter::create(256));
        Buffer<Cf> z = assert_ok("Buffer for the whole-array output", Buffer<Cf>::create(fused_length(n)));
        assert_true("filter() of the whole array succeeds", f.filter(x.const_span(), z.span()).has_value());
        expect_equals("fused length of 1001 samples", 251, z.size());
        double rms = 0.0;
        for (int32_t m = 0; m < z.size(); m++)
            rms += static_cast<double>(std::norm(z[m]));
        rms = std::sqrt(rms / static_cast<double>(z.size()));
        double worst = 0.0;
        for (int32_t m = 0; m < z.size(); m++) {
            double re = 0.0, im = 0.0;
            for (int32_t k = 0; k < FUSED_TAPS; k++) {
                const int32_t idx = 4 * m + FUSED_DELAY - k;
                if (idx < 0 || idx >= n)
                    continue;
                re += CHANNEL_FILTER_TAPS_F64[k] * static_cast<double>(x[idx].real());
                im += CHANNEL_FILTER_TAPS_F64[k] * static_cast<double>(x[idx].imag());
            }
            worst = std::fmax(worst, std::hypot(re - static_cast<double>(z[m].real()), im - static_cast<double>(z[m].imag())) / rms);
        }
        expect_true("worst deviation from the definition is below 1e-5 of the output RMS", worst < 1e-5);
    });
    it("an impulse gives the filter taps at every 4th output position", [] {
        // an impulse gives the taps at every 4th position (alignment: y[n] = sum_k h[k] x[n + 62 - k], impulse at input 100: y[n] = h[n - 38])
        const int32_t n = 300;
        Buffer<Cf> x = assert_ok("Buffer of the impulse input", Buffer<Cf>::create(n));
        x[100] = Cf(1.0f, -2.0f);
        FusedFilter f = assert_ok("FusedFilter for blocks of up to 64 samples", FusedFilter::create(64));
        Buffer<Cf> z = assert_ok("Buffer for the whole-array output", Buffer<Cf>::create(fused_length(n)));
        assert_true("filter() of the impulse succeeds", f.filter(x.const_span(), z.span()).has_value());
        for (int32_t m = 0; m < z.size(); m++) {
            const int32_t k = 4 * m + FUSED_DELAY - 100;   // tap index
            const float h = (k >= 0 && k < FUSED_TAPS) ? static_cast<float>(CHANNEL_FILTER_TAPS_F64[k]) : 0.0f;
            expect_near("real part of the output equals the tap", h, z[m].real(), 1e-7);
            expect_near("imaginary part of the output equals the tap times -2", -2.0f * h, z[m].imag(), 1e-7);
        }
    });
    it("any split of the input, an empty block and a reset() give bit-identical outputs", [] {
        // any split of the input gives bit-identical outputs (1-sample blocks included)
        const int32_t n = 1237;
        const Buffer<Cf> x = noise(n, 5);
        FusedFilter ref = assert_ok("reference FusedFilter for blocks of up to 512 samples", FusedFilter::create(512));
        Buffer<Cf> whole = assert_ok("Buffer for the whole-array output", Buffer<Cf>::create(fused_length(n)));
        assert_true("filter() of the whole array succeeds", ref.filter(x.const_span(), whole.span()).has_value());
        const int32_t block_sizes[] = {1, 2, 3, 4, 5, 7, 61, 62, 63, 124, 125, 126, 333, 512};
        for (int32_t block : block_sizes) {
            FusedFilter f = assert_ok("FusedFilter for blocks of up to 512 samples", FusedFilter::create(512));
            Buffer<Cf> out = assert_ok("Buffer for the block-wise output", Buffer<Cf>::create(fused_length(n) + 20));
            int32_t produced = 0;
            for (int32_t pos = 0; pos < n; pos += block) {
                const int32_t len = n - pos < block ? n - pos : block;
                auto got = f.advance(Span<const Cf>(x.data() + pos, len), out.span().slice(produced, out.size() - produced));
                assert_true("advance() returns a count", got.has_value());
                produced += got.value();
            }
            expect_equals("input samples counted", n, f.input_count());
            expect_equals("number of outputs before finish()", (n - 1 - FUSED_DELAY) / 4 + 1, produced);   // outputs with 4 m + 62 <= n - 1
            produced += f.finish(out.span().slice(produced, out.size() - produced));
            expect_equals("block-wise output length equals the whole-array length", whole.size(), produced);
            expect_equals("output samples counted", whole.size(), f.output_count());
            expect_true("the block-wise output equals the whole-array output bit for bit", memcmp(out.data(), whole.data(), sizeof(Cf) * static_cast<size_t>(whole.size())) == 0);
        }
        // blocks of mixed sizes, also an empty block, after reset()
        FusedFilter f = assert_ok("FusedFilter for blocks of up to 512 samples", FusedFilter::create(512));
        const int32_t mix[] = {17, 0, 300, 1, 1, 90, 400, 2, 5, 421};
        for (int32_t pass = 0; pass < 2; pass++) {
            f.reset();
            Buffer<Cf> out = assert_ok("Buffer for the mixed-block output", Buffer<Cf>::create(fused_length(n) + 20));
            int32_t produced = 0, pos = 0;
            for (int32_t len : mix) {
                if (pos + len > n)
                    len = n - pos;
                produced += count_of(f.advance(Span<const Cf>(x.data() + pos, len), out.span().slice(produced, out.size() - produced)));
                pos += len;
            }
            produced += f.finish(out.span().slice(produced, out.size() - produced));
            expect_equals("all input samples were fed", n, pos);
            expect_equals("mixed-block output length equals the whole-array length", whole.size(), produced);
            expect_true("the mixed-block output equals the whole-array output bit for bit", memcmp(out.data(), whole.data(), sizeof(Cf) * static_cast<size_t>(whole.size())) == 0);
        }
    });
    it("short streams give the expected outputs, and and a too large block is an error", [] {
        FusedFilter f = assert_ok("FusedFilter for blocks of up to 16 samples", FusedFilter::create(16));
        Buffer<Cf> x = assert_ok("Buffer of 5 input samples", Buffer<Cf>::create(5));
        x[0] = Cf(1.0f, 0.0f);
        Buffer<Cf> z = assert_ok("Buffer for the fused length of 5 samples", Buffer<Cf>::create(fused_length(5)));
        expect_equals("fused length of 5 samples", 2, z.size());
        expect_true("filter() of 5 samples succeeds", f.filter(x.const_span(), z.span()).has_value());
        expect_near("first output is tap 62 times the first sample", CHANNEL_FILTER_TAPS_F64[FUSED_DELAY], z[0].real(), 1e-7);   // z[0] = h[62] x[0]
        // empty stream: no outputs
        Buffer<Cf> none = assert_ok("Buffer of 4 output samples", Buffer<Cf>::create(4));
        f.reset();
        expect_equals("an empty stream gives no outputs", 0, f.finish(none.span()));
        // stream shorter than the delay: nothing complete before finish
        f.reset();
        expect_equals("a stream shorter than the delay gives no complete output", 0, count_of(f.advance(x.const_span(), none.span())));
        // error: block above max_block
        Buffer<Cf> big = assert_ok("Buffer of 17 samples (above the maximum block)", Buffer<Cf>::create(17));
        Buffer<Cf> out = assert_ok("Buffer of 40 output samples", Buffer<Cf>::create(40));
        expect_true("a block above the maximum block is an error", f.advance(big.const_span(), out.span()).is_error());
        FusedFilter g = assert_ok("FusedFilter for blocks of up to 200 samples", FusedFilter::create(200));
        Buffer<Cf> block = assert_ok("Buffer of a 100-sample block", Buffer<Cf>::create(100));
        expect_equals("outputs complete after the 100-sample block", 10, count_of(g.advance(block.const_span(), out.span())));
    });
    it("a too small output span or a wrong whole-array output size aborts (a programming error)", [] {
        FusedFilter f = assert_ok("FusedFilter for blocks of up to 200 samples", FusedFilter::create(200));
        Buffer<Cf> block = assert_ok("Buffer of a 100-sample block", Buffer<Cf>::create(100));
        Buffer<Cf> none = assert_ok("Buffer of 4 output samples", Buffer<Cf>::create(4));
        // 10 outputs complete (4 m + 62 <= 99), room for 1
        assert_aborts("advance() with room for 1 of 10 outputs", "FusedFilter::advance: output span too small (carve it with fused_block_capacity)", [&] { (void)f.advance(block.const_span(), none.span().slice(0, 1)).is_error(); });
        FusedFilter h = assert_ok("FusedFilter for blocks of up to 200 samples", FusedFilter::create(200));
        Buffer<Cf> big_out = assert_ok("Buffer of 40 output samples", Buffer<Cf>::create(40));
        expect_equals("outputs complete after the 100-sample block", 10, count_of(h.advance(block.const_span(), big_out.span())));
        assert_aborts("finish() after 100 samples with room for 1 output", "FusedFilter::finish: output span too small", [&] { (void)h.finish(none.span().slice(0, 1)); });   // 15 outputs are still owed
        Buffer<Cf> x = assert_ok("Buffer of 5 input samples", Buffer<Cf>::create(5));
        assert_aborts("filter() of 5 samples into 4 output samples", "FusedFilter::filter: output size is not ceil(n / 4)", [&] { (void)f.filter(x.const_span(), none.span()).is_error(); });   // fused_length(5) = 2
    });
});

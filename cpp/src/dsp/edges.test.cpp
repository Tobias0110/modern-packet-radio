// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0086 C: gaps of the coverage pass in dsp/ (FFT argument checks and memory accounting, rate adapter at the 150 kS/s ratio 566 / 375).
#include <complex>

#include "base/buffer.h"
#include "dsp/fft.h"
#include "dsp/rate_adapter.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {
typedef std::complex<float> Cf;
}

static TestSuite dsp_edges_suite("DspEdges", [](Tester& it) {
    it("an Fft aborts on spans of the wrong size, with the text of its check", [] {
        Fft fft = assert_ok("Fft of 64 points", Fft::create(64));
        Buffer<Cf> good = assert_ok("64 samples", Buffer<Cf>::create(64));
        Buffer<Cf> longer = assert_ok("65 samples", Buffer<Cf>::create(65));
        assert_aborts("forward() with a short input", "Fft::forward: span size is not the transform size", [&] { fft.forward(good.slice(0, 63), good.span()); });
        assert_aborts("forward() with a long output", "Fft::forward: span size is not the transform size", [&] { fft.forward(good.const_span(), longer.span()); });
        assert_aborts("inverse() with a short input", "Fft::inverse: span size is not the transform size", [&] { fft.inverse(good.slice(0, 63), good.span()); });
        assert_aborts("inverse() with a long output", "Fft::inverse: span size is not the transform size", [&] { fft.inverse(good.const_span(), longer.span()); });
        assert_aborts("forward_zero_padded() with an input longer than the transform", "Fft::forward_zero_padded: input longer than the transform or output of the wrong size", [&] { fft.forward_zero_padded(longer.const_span(), good.span()); });
        assert_aborts("forward_zero_padded() with a short output", "Fft::forward_zero_padded: input longer than the transform or output of the wrong size", [&] { fft.forward_zero_padded(good.slice(0, 8), good.slice(0, 32)); });
        assert_aborts("forward_zero_padded() in place with a short input", "Fft::forward_zero_padded: in place needs a full-size input", [&] { fft.forward_zero_padded(good.slice(0, 8), good.span()); });
    });
    it("memory_bytes() is 8 N of tables below the PFFFT sizes and 8 N more for each of setup, work and staging array from them", [] {
        Fft small = assert_ok("Fft of 8 points", Fft::create(8));
        expect_equals("an 8-point Fft owns 64 bytes of tables", 64, small.memory_bytes());
        Fft large = assert_ok("Fft of 1024 points", Fft::create(1024));
        const bool has_setup = !large.tables().pffft_setup.is_null();
        expect_equals("a 1024-point Fft owns 8 N of tables, work and staging array, and 8 N of PFFFT setup when the kernel has one", has_setup ? 32 * 1024 : 24 * 1024,
                      large.memory_bytes());
    });
    it("at the 150 kS/s ratio 566 / 375 and the I2S period of 128 samples the outputs come in the counts of the definition", [] {
        RateAdapter a = assert_ok("rate adapter for 150 kS/s", RateAdapter::create(150000, 128));
        expect_equals("up-sampling factor", 566, a.up());
        expect_equals("down-sampling factor", 375, a.down());
        expect_equals("block capacity of 128 inputs is ceil(128 x 566 / 375) + 1", 195, a.block_capacity(128));
        expect_equals("outputs after 375 inputs", 566, a.output_length(375));
        expect_equals("outputs after 1000 inputs are ceil(1000 x 566 / 375)", 1510, a.output_length(1000));
        Buffer<Cf> x = assert_ok("1000 inputs", Buffer<Cf>::create(1000));
        for (int32_t i = 0; i < 1000; i++)
            x[i] = Cf(static_cast<float>(i % 7) - 3.0f, 0.5f);
        Buffer<Cf> out = assert_ok("block output", Buffer<Cf>::create(a.block_capacity(128)));
        int64_t total = 0;
        for (int32_t pos = 0; pos < 1000; pos += 128) {
            const int32_t len = 1000 - pos < 128 ? 1000 - pos : 128;
            const int32_t got = assert_ok("advance of one I2S period", a.advance(x.slice(pos, len), out.span()));
            expect_true("a block never gives more outputs than its capacity", got <= a.block_capacity(len));
            total += got;
        }
        expect_equals("the outputs of the blocks add up to output_length of the input count", a.output_length(1000), total);
        expect_equals("input count", 1000, a.input_count());
        expect_equals("output count", total, a.output_count());
        expect_near("group delay of (16 L - 1) / 2 up-rate samples at 150 kS/s x 566", (16.0 * 566 - 1) / 2 / (150000.0 * 566), a.delay_seconds(), 1e-12);
    });
});

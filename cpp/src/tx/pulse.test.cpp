// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "tx/pulse.h"

#include <algorithm>
#include <cmath>
#include <cstring>

#include "base/buffer.h"
#include "modem_constants.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;
typedef std::complex<float> Cf;

static Buffer<float> taps_of(int32_t sps, double beta) {
    Buffer<float> taps = assert_ok("Buffer of the RRC taps", Buffer<float>::create(rrc_tap_count(sps, RRC_SPAN)));
    expect_true("rrc_taps(RRC_ALPHA, sps, RRC_SPAN, beta, taps.span()).has_value()", rrc_taps(RRC_ALPHA, sps, RRC_SPAN, beta, taps.span()).has_value());
    return taps;
}

static TestSuite pulse_suite("Pulse", [](Tester& it) {
    it("the RRC taps have unit energy, are symmetric with the largest tap in the centre and are Nyquist at the symbol spacing", [] {
        // Unit energy, symmetric, the centre tap the largest, taps count span x sps + 1
        expect_equals("tap count at 8 samples per symbol", 129, rrc_tap_count(8, 16));
        expect_equals("tap count at 32 samples per symbol", 513, rrc_tap_count(32, 16));
        for (int32_t sps = 8; sps <= 32; sps *= 2) {
            for (int32_t kaiser = 0; kaiser < 2; kaiser++) {
                const Buffer<float> taps = taps_of(sps, kaiser == 0 ? 0.0 : KAISER_BETA);
                double energy = 0.0;
                for (int32_t i = 0; i < taps.size(); i++) {
                    energy += static_cast<double>(taps[i]) * taps[i];
                    expect_true("the taps are symmetric", taps[i] == taps[taps.size() - 1 - i]);   // symmetric
                }
                expect_near("energy of the taps", 1.0, energy, 1e-6);
                for (int32_t i = 0; i < taps.size(); i++)
                    expect_true("no tap is larger than the centre tap", std::fabs(taps[i]) <= taps[taps.size() / 2]);   // the centre tap is the largest
            }
        }
        // the plain RRC at an integer symbol time is zero for the matched pair (Nyquist after matched filtering): the self-convolution
        // at the symbol spacing is zero (up to the truncation of the span)
        const Buffer<float> taps = taps_of(16, 0.0);
        for (int32_t shift = 16; shift <= 64; shift += 16) {
            double sum = 0.0;
            for (int32_t i = 0; i + shift < taps.size(); i++)
                sum += static_cast<double>(taps[i]) * taps[i + shift];
            expect_near("self-convolution at a multiple of the symbol spacing", 0.0, sum, 2e-3);
        }
    });
    it("a wrong alpha, beta, samples per symbol or an odd length is an error and a wrong tap buffer size aborts", [] {
        Buffer<float> out = assert_ok("Buffer of 129 taps", Buffer<float>::create(129));
        assert_aborts("rrc_taps(RRC_ALPHA, 8, RRC_SPAN, 0.0, out.slice(0, 128)).is_error()", "rrc_taps: output size is not span * sps + 1", [&] { (void)rrc_taps(RRC_ALPHA, 8, RRC_SPAN, 0.0, out.slice(0, 128)).is_error(); });    // size
        expect_true("rrc_taps(0.0, 8, RRC_SPAN, 0.0, out.span()).is_error()", rrc_taps(0.0, 8, RRC_SPAN, 0.0, out.span()).is_error());                  // alpha
        expect_true("rrc_taps(RRC_ALPHA, 8, RRC_SPAN, -1.0, out.span()).is_error()", rrc_taps(RRC_ALPHA, 8, RRC_SPAN, -1.0, out.span()).is_error());           // beta
        expect_true("rrc_taps(RRC_ALPHA, 0, RRC_SPAN, 0.0, out.slice(0, 1)).is_error()", rrc_taps(RRC_ALPHA, 0, RRC_SPAN, 0.0, out.slice(0, 1)).is_error());       // sps
        expect_true("rrc_taps(RRC_ALPHA, 7, 15, 0.0, out.slice(0, 106)).is_error()", rrc_taps(RRC_ALPHA, 7, 15, 0.0, out.slice(0, 106)).is_error());           // odd span x sps
        expect_true("rrc_taps(RRC_ALPHA, 8, RRC_SPAN, 0.0, out.span()).has_value()", rrc_taps(RRC_ALPHA, 8, RRC_SPAN, 0.0, out.span()).has_value());
    });
    it("ramp windows rise from nearly 0 to nearly 1", [] {
        Buffer<float> w = assert_ok("Buffer of the ramp window", Buffer<float>::create(64));
        const RampShape shapes[3] = {RampShape::RAISED_COSINE, RampShape::HANN_SQUARED, RampShape::BLACKMAN};
        for (int32_t s = 0; s < 3; s++) {
            ramp_window(shapes[s], w.span());
            for (int32_t i = 1; i < 64; i++)
                expect_true("the ramp window rises", w[i] > w[i - 1]);   // rising
            expect_true("the ramp starts just above 0", w[0] > 0.0f && w[0] < 0.01f);
            expect_true("the ramp ends just below 1", w[63] < 1.0f && w[63] > 0.98f);
        }
        ramp_window(RampShape::RAISED_COSINE, w.slice(0, 1));
        expect_near("a one-sample ramp is the value at t = 0.5", 0.5, w[0], 1e-7);   // t = 0.5
        ramp_window(RampShape::RAISED_COSINE, Span<float>());   // empty: nothing to do
    });
    it("shape_add is a linear convolution: impulse response, superposition and accumulation", [] {
        // shape_add is a linear full convolution: impulse response, superposition, accumulation into a non-zero output
        const Buffer<float> taps = taps_of(8, KAISER_BETA);
        Buffer<Cf> one = assert_ok("Buffer of one symbol", Buffer<Cf>::create(1));
        one[0] = Cf(1.0f, 0.0f);
        Buffer<Cf> out = assert_ok("Buffer of the impulse response", Buffer<Cf>::create(8 + taps.size() - 1));
        expect_true("shape_add(one.const_span(), 8, taps.const_span(), out.span()).has_value()", shape_add(one.const_span(), 8, taps.const_span(), out.span()).has_value());
        for (int32_t i = 0; i < out.size(); i++)
            expect_true("a single symbol gives the taps as response", out[i] == Cf(i < taps.size() ? taps[i] : 0.0f, 0.0f));
        // two symbols 3 symbol periods apart: sum of the shifted impulse responses; adding again doubles the result
        Buffer<Cf> two = assert_ok("Buffer of 4 symbols", Buffer<Cf>::create(4));
        two[0] = Cf(1.0f, 2.0f);
        two[3] = Cf(-0.5f, 1.0f);
        Buffer<Cf> y = assert_ok("Buffer of the two-symbol response", Buffer<Cf>::create(4 * 8 + taps.size() - 1));
        expect_true("shape_add(two.const_span(), 8, taps.const_span(), y.span()).has_value()", shape_add(two.const_span(), 8, taps.const_span(), y.span()).has_value());
        for (int32_t n = 0; n < y.size(); n++) {
            Cf expected(0.0f, 0.0f);
            if (n < taps.size())
                expected += two[0] * taps[n];
            if (n >= 24 && n - 24 < taps.size())
                expected += two[3] * taps[n - 24];
            expect_near("sample n is the sum of the shifted impulse responses", 0.0, std::abs(y[n] - expected), 1e-6);
        }
        Buffer<Cf> once = assert_ok("Buffer of the single response", Buffer<Cf>::create(y.size()));
        for (int32_t n = 0; n < y.size(); n++)
            once[n] = y[n];
        expect_true("shape_add(two.const_span(), 8, taps.const_span(), y.span()).has_value()", shape_add(two.const_span(), 8, taps.const_span(), y.span()).has_value());
        for (int32_t n = 0; n < y.size(); n++)
            expect_near("adding again doubles sample n", 0.0, std::abs(y[n] - Cf(2.0f * once[n].real(), 2.0f * once[n].imag())), 1e-6);
        assert_aborts("shape_add(two.const_span(), 8, taps.const_span(), y.slice(0, 5)).is_error()", "shape_add: output size is not symbols * sps + taps - 1", [&] { (void)shape_add(two.const_span(), 8, taps.const_span(), y.slice(0, 5)).is_error(); });   // size
        expect_true("shape_add(two.const_span(), 0, taps.const_span(), y.span()).is_error()", shape_add(two.const_span(), 0, taps.const_span(), y.span()).is_error());        // sps
        // no symbols: the output is the filter tail length minus 1 and stays unchanged
        Buffer<Cf> none = assert_ok("Buffer of the filter tail", Buffer<Cf>::create(taps.size() - 1));
        expect_true("shape_add(Span<const Cf>(), 8, taps.const_span(), none.span()).has_value()", shape_add(Span<const Cf>(), 8, taps.const_span(), none.span()).has_value());
    });
    it("shape_add_range in pieces gives the same samples as shape_add", [] {
        // shape_add_range: any range of the full convolution, in pieces, is bit-identical to the same samples of shape_add; the range errors
        Buffer<Cf> symbols = assert_ok("Buffer of 37 symbols", Buffer<Cf>::create(37));
        for (int32_t i = 0; i < 37; i++)
            symbols[i] = Cf(0.3f * static_cast<float>(i % 5) - 0.7f, 0.11f * static_cast<float>(i % 7) - 0.3f);
        Buffer<float> taps = assert_ok("Buffer of the RRC taps", Buffer<float>::create(rrc_tap_count(8, RRC_SPAN)));
        expect_true("rrc_taps(RRC_ALPHA, 8, RRC_SPAN, KAISER_BETA, taps.span()).has_value()", rrc_taps(RRC_ALPHA, 8, RRC_SPAN, KAISER_BETA, taps.span()).has_value());
        const int32_t n = 37 * 8 + static_cast<int32_t>(taps.size()) - 1;
        Buffer<Cf> whole = assert_ok("Buffer of the whole convolution", Buffer<Cf>::create(n));
        for (int32_t i = 0; i < n; i++)
            whole[i] = Cf(0.5f, -0.25f);          // accumulation into a non-zero output
        Buffer<Cf> pieces = assert_ok("Buffer of the pieces", Buffer<Cf>::create(n));
        for (int32_t i = 0; i < n; i++)
            pieces[i] = whole[i];
        expect_true("shape_add(symbols.const_span(), 8, taps.const_span(), whole.span()).has_value()", shape_add(symbols.const_span(), 8, taps.const_span(), whole.span()).has_value());
        const int32_t steps[] = {1, 3, 40, 7};
        int32_t at = 0;
        for (int32_t k = 0; at < n; k++) {
            const int32_t m = std::min(steps[k % 4], n - at);
            expect_true("shape_add_range(symbols.const_span(), 8, taps.const_span(), at, pieces.slice(at, m)).has_value()", shape_add_range(symbols.const_span(), 8, taps.const_span(), at, pieces.slice(at, m)).has_value());
            at += m;
        }
        expect_true("the pieces equal the whole convolution", memcmp(whole.data(), pieces.data(), static_cast<size_t>(n) * sizeof(Cf)) == 0);
        expect_true("shape_add_range(symbols.const_span(), 8, taps.const_span(), -1, pieces.slice(0, 1)).is_error()", shape_add_range(symbols.const_span(), 8, taps.const_span(), -1, pieces.slice(0, 1)).is_error());
        expect_true("shape_add_range(symbols.const_span(), 8, taps.const_span(), n, pieces.slice(0, 1)).is_error()", shape_add_range(symbols.const_span(), 8, taps.const_span(), n, pieces.slice(0, 1)).is_error());
        expect_true("shape_add_range(symbols.const_span(), 0, taps.const_span(), 0, pieces.slice(0, 1)).is_error()", shape_add_range(symbols.const_span(), 0, taps.const_span(), 0, pieces.slice(0, 1)).is_error());
        expect_true("shape_add_range(symbols.const_span(), 8, taps.const_span(), n, pieces.slice(0, 0)).has_value()", shape_add_range(symbols.const_span(), 8, taps.const_span(), n, pieces.slice(0, 0)).has_value());   // empty range at the end
    });
});

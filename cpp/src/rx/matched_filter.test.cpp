// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/matched_filter.h"

#include <cmath>
#include <cstdio>

#include "base/buffer.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "tx/pulse.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

const int32_t FFT_SIZES[3] = {1024, 2048, 2048};

double uniform(uint32_t& s) {
    s = s * 1664525u + 1013904223u;
    return static_cast<double>(static_cast<int32_t>(s)) / 2147483648.0;
}

Buffer<float> rrc(int32_t k) {
    Buffer<float> t = assert_ok("Buffer of the RRC taps", Buffer<float>::create(RRC_TAPS[k]));
    assert_true("rrc_taps(RRC_ALPHA, PAYLOAD_SPS[k], RRC_SPAN, 0.0, t.span()).has_value()", rrc_taps(RRC_ALPHA, PAYLOAD_SPS[k], RRC_SPAN, 0.0, t.span()).has_value());
    return t;
}

}  // namespace

static TestSuite matched_filter_suite("MatchedFilter", [](Tester& it) {
    it("the fast convolution matches the direct sum to 2e-6 of the output RMS for all three payload rates", [] {
        // the fast convolution against the direct sum (specification) on noise (and on a one-sided large-offset signal): error relative to the RMS of the outputs
        for (int32_t k = 0; k < 3; k++) {
            const Buffer<float> taps = rrc(k);
            auto made = MatchedFilter::create(taps.const_span(), FFT_SIZES[k]);
            assert_true("made.has_value()", made.has_value());
            MatchedFilter mf = made.release_value();
            expect_equals("number of taps of the filter", RRC_TAPS[k], mf.taps());
            expect_equals("outputs per block are FFT size minus taps plus one", FFT_SIZES[k] - RRC_TAPS[k] + 1, mf.block_outputs());
            const int32_t n = mf.window();
            Buffer<double> xr = assert_ok("Buffer xr of n samples", Buffer<double>::create(n)), xi = assert_ok("Buffer xi of n samples", Buffer<double>::create(n));
            Buffer<Cf> ref = assert_ok("Buffer ref of n outputs", Buffer<Cf>::create(n)), got = assert_ok("Buffer got of n outputs", Buffer<Cf>::create(n));
            const int32_t counts[3] = {mf.block_outputs(), 1, mf.block_outputs() / 3};
            for (int32_t shape = 0; shape < 2; shape++) {
                for (int32_t c = 0; c < 3; c++) {
                    uint32_t s = 11u + static_cast<uint32_t>(10 * k + c);
                    for (int32_t j = 0; j < n; j++) {
                        const double dc = shape == 1 ? 0.8 : 0.0;   // a DC component stresses the float transforms most
                        xr[j] = uniform(s) + dc;
                        xi[j] = uniform(s) - dc;
                        mf.input()[j] = Cf(static_cast<float>(xr[j]), static_cast<float>(xi[j]));
                    }
                    mf_direct(taps.const_span(), xr.const_span(), xi.const_span(), ref.span().slice(0, counts[c]));
                    mf.run(got.span().slice(0, counts[c]));
                    double num = 0.0, den = 0.0, worst = 0.0;
                    for (int32_t i = 0; i < counts[c]; i++) {
                        num += std::norm(got[i] - ref[i]);
                        den += std::norm(ref[i]);
                    }
                    const double rms = std::sqrt(den / counts[c]);
                    for (int32_t i = 0; i < counts[c]; i++)
                        worst = std::fmax(worst, std::abs(got[i] - ref[i]) / rms);
                    printf("matched filter %d taps, shape %d, %d outputs: rms error %.3g, worst error %.3g of the output RMS\n", RRC_TAPS[k], shape, counts[c],
                           std::sqrt(num / counts[c]) / rms, worst);
                    expect_true("worst <= 2e-6", worst <= 2e-6);
                }
            }
        }
    });
    it("an impulse at the input gives the taps in correlation order at the output", [] {
        // an impulse gives the taps (correlation order: out[i] = h[taps - 1 - t] for the impulse at window index t = i + j)
        const Buffer<float> taps = rrc(0);
        MatchedFilter mf = assert_ok("MatchedFilter of 1024 FFT size", MatchedFilter::create(taps.const_span(), 1024));
        const int32_t t0 = 200;
        for (int32_t j = 0; j < mf.window(); j++)
            mf.input()[j] = Cf(0.0f, 0.0f);
        mf.input()[t0] = Cf(1.0f, -1.0f);
        Buffer<Cf> out = assert_ok("Buffer of the block outputs", Buffer<Cf>::create(mf.block_outputs()));
        mf.run(out.span());
        for (int32_t i = 0; i < mf.block_outputs(); i++) {
            const int32_t k = RRC_TAPS[0] - 1 - (t0 - i);   // tap index paired with x[t0] for output i
            const float h = (k >= 0 && k < RRC_TAPS[0]) ? taps[k] : 0.0f;
            expect_near("real part of the impulse response", h, out[i].real(), 1e-6);
            expect_near("imaginary part of the impulse response (input imaginary is -1)", -h, out[i].imag(), 1e-6);
        }
    });
    it("an FFT size that is too small or not a power of two is refused", [] {
        const Buffer<float> taps = rrc(2);
        expect_true("MatchedFilter::create(taps.const_span(), 512).is_error()", MatchedFilter::create(taps.const_span(), 512).is_error());
        expect_true("MatchedFilter::create(taps.const_span(), 1000).is_error()", MatchedFilter::create(taps.const_span(), 1000).is_error());
    });
});

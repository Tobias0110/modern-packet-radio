// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "dsp/tx_rate_adapter.h"

#include <cmath>
#include <complex>

#include "base/buffer.h"
#include "modem_constants.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

const int32_t RATES[3] = {192000, 150000, 200000};

}  // namespace

static TestSuite tx_rate_adapter_suite("TxRateAdapter", [](Tester& it) {
    it("each io rate has the design L = RX M, M = RX L; an unsupported rate is an error", [] {
        for (int32_t r = 0; r < 3; r++) {
            TxRateAdapter a = assert_ok("TxRateAdapter for the io rate", TxRateAdapter::create(RATES[r]));
            expect_equals("up factor is the RX adapter's M", RATE_ADAPTER_RX_M[r], a.up());
            expect_equals("down factor is the RX adapter's L", RATE_ADAPTER_RX_L[r], a.down());
            // the core rate x L = the io rate x M (the factors are in lowest terms for the three designs)
            expect_equals("core rate x up = io rate x down", static_cast<int64_t>(RATE_ADAPTER_CORE_RATE_HZ) * a.up(), static_cast<int64_t>(RATES[r]) * a.down());
        }
        assert_error("an io rate without a design", ErrorCode::NOT_SUPPORTED, TxRateAdapter::create(44100));
        assert_error("up of zero", ErrorCode::SIZE_OUT_OF_RANGE, TxRateAdapter::create(0, 1, 52000.0));
    });
    it("a constant input comes out with unit gain between the edges, and the output length is the stated capacity", [] {
        TxRateAdapter a = assert_ok("TxRateAdapter 192000", TxRateAdapter::create(192000));
        const int32_t n_in = 2000;
        Buffer<Cf> x = assert_ok("input", Buffer<Cf>::create(n_in));
        for (int32_t i = 0; i < n_in; i++)
            x[i] = Cf(1.0f, -0.5f);
        const int64_t n_out = a.output_length(n_in);
        expect_equals("output length = ceil(n L / M) + 8", (static_cast<int64_t>(n_in) * a.up() + a.down() - 1) / a.down() + 8, n_out);
        Buffer<Cf> y = assert_ok("output", Buffer<Cf>::create(n_out));
        a.resample(x.const_span(), 0, y.span());
        for (int32_t j = 500; j < 1500; j += 97) {
            expect_near("real part of a constant input in the middle", 1.0, y[j].real(), 5e-3);
            expect_near("imaginary part of a constant input in the middle", -0.5, y[j].imag(), 5e-3);
        }
    });
    it("a block of outputs equals the same outputs taken from the start (first selects the position only)", [] {
        TxRateAdapter a = assert_ok("TxRateAdapter 150000", TxRateAdapter::create(150000));
        const int32_t n_in = 600;
        Buffer<Cf> x = assert_ok("input", Buffer<Cf>::create(n_in));
        for (int32_t i = 0; i < n_in; i++)
            x[i] = Cf(static_cast<float>(std::sin(0.3 * i)), static_cast<float>(std::cos(0.11 * i)));
        const int64_t n_out = a.output_length(n_in);
        Buffer<Cf> all = assert_ok("all outputs", Buffer<Cf>::create(n_out));
        Buffer<Cf> part = assert_ok("a part", Buffer<Cf>::create(100));
        a.resample(x.const_span(), 0, all.span());
        a.resample(x.const_span(), 123, part.span());
        for (int32_t j = 0; j < 100; j++)
            expect_true("output 123 + j is the same value", all[123 + j] == part[j]);
    });
});

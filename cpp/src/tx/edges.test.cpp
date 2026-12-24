// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0086 C: gaps of the coverage pass in tx/ (capacity and argument errors of the burst builder and of render_burst).
#include <complex>

#include "base/buffer.h"
#include "frame/header.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "tx/burst.h"
#include "tx/burst_stages.h"

using namespace modem;
using namespace test_framework;

namespace {
typedef std::complex<float> Cf;
}

static TestSuite tx_edges_suite("TxEdges", [](Tester& it) {
    it("a burst with more user bytes than the builder was created for is an ABOVE_CAPACITY error and starts nothing", [] {
        BurstBuilder builder = assert_ok("BurstBuilder for 100 user bytes", BurstBuilder::create(100, KAISER_BETA));
        Buffer<uint8_t> user = assert_ok("101 user bytes", Buffer<uint8_t>::create(101));
        user.fill_zero();
        const Header h = header_defaults();
        assert_error("start_burst with 101 user bytes", ErrorCode::ABOVE_CAPACITY, builder.start_burst(h, true, 0, 0, user.const_span(), burst_render_defaults()));
        assert_ok("start_burst with 100 user bytes", builder.start_burst(h, true, 0, 0, user.slice(0, 100), burst_render_defaults()));
    });
    it("burst_length refuses a payload rate index outside 0 .. 2 and a payload of 0 user bytes, and gives the base burst length without a payload", [] {
        BurstBuilder builder = assert_ok("BurstBuilder for 100 user bytes", BurstBuilder::create(100, KAISER_BETA));
        assert_error("rate index 3 (the rates are 0 .. 2)", ErrorCode::ARGUMENT_OUT_OF_RANGE, builder.burst_length(true, 0, 3, 10));
        assert_error("rate index -1", ErrorCode::ARGUMENT_OUT_OF_RANGE, builder.burst_length(true, 0, -1, 10));
        assert_error("0 user bytes with a payload", ErrorCode::ARGUMENT_OUT_OF_RANGE, builder.burst_length(true, 0, 0, 0));
        expect_equals("header-only burst length", burst_sample_count(0, BASE_SPS, RRC_SPAN), assert_ok("burst_length without payload", builder.burst_length(false, 0, 0, 0)));
    });
    it("render_burst refuses an RRC span that is odd or below 2 and a payload with fewer than 1 sample per symbol", [] {
        Buffer<Cf> base = assert_ok("base symbols", Buffer<Cf>::create(BURST_BASE_SYMBOLS));
        base.fill_zero();
        Buffer<Cf> payload = assert_ok("one payload symbol", Buffer<Cf>::create(1));
        payload.fill_zero();
        Buffer<float> taps = assert_ok("taps", Buffer<float>::create(1));
        Buffer<float> ramp = assert_ok("ramp", Buffer<float>::create(1));
        Buffer<Cf> out = assert_ok("output", Buffer<Cf>::create(1));
        const BurstRender render = burst_render_defaults();
        assert_error("RRC span 3", ErrorCode::ARGUMENT_OUT_OF_RANGE,
                     render_burst(base.const_span(), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), 3, render, ramp.span(), out.span()));
        assert_error("RRC span 0", ErrorCode::ARGUMENT_OUT_OF_RANGE,
                     render_burst(base.const_span(), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), 0, render, ramp.span(), out.span()));
        assert_error("payload with 0 samples per symbol", ErrorCode::ARGUMENT_OUT_OF_RANGE,
                     render_burst(base.const_span(), payload.const_span(), 0, taps.const_span(), taps.const_span(), RRC_SPAN, render, ramp.span(), out.span()));
    });
});

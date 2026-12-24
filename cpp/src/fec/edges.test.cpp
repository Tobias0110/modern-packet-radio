// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0086 C: gaps of the coverage pass in fec/ (status names outside the enum, codeword size checks of the Viterbi decoder).
#include <string>

#include "base/buffer.h"
#include "fec/quantise.h"
#include "fec/soft_status.h"
#include "fec/viterbi.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

static TestSuite fec_edges_suite("FecEdges", [](Tester& it) {
    it("status_name and status_succeeded of the soft status name the two values and abort for a value outside the enum", [] {
        expect_equals("name of VALID", std::string("VALID"), std::string(status_name(SoftStatus::VALID)));
        expect_equals("name of ERASED", std::string("ERASED"), std::string(status_name(SoftStatus::ERASED)));
        expect_true("VALID succeeded", status_succeeded(SoftStatus::VALID));
        expect_true("ERASED did not succeed", !status_succeeded(SoftStatus::ERASED));
        assert_aborts("status_name(7)", "status_name: value outside the enum", [] { (void)status_name(static_cast<SoftStatus>(7)); });
        assert_aborts("status_succeeded(7)", "status_succeeded: value outside the enum", [] { (void)status_succeeded(static_cast<SoftStatus>(7)); });
    });
    it("a codeword of 0 or of more than max_info_bits information bits is an ARGUMENT_OUT_OF_RANGE error of decode_codeword and of the traced variant", [] {
        ViterbiDecoder dec = assert_ok("decoder for 100 information bits", ViterbiDecoder::create(100));
        Buffer<int8_t> soft = assert_ok("soft bits", Buffer<int8_t>::create(512));
        Buffer<uint8_t> bits = assert_ok("output bits", Buffer<uint8_t>::create(101));
        Buffer<uint64_t> decisions = assert_ok("decision words", Buffer<uint64_t>::create(110));
        Buffer<uint16_t> metrics = assert_ok("final metrics", Buffer<uint16_t>::create(64));
        assert_error("0 information bits", ErrorCode::ARGUMENT_OUT_OF_RANGE, dec.decode_codeword(soft.const_span(), 0, bits.slice(0, 0)));
        assert_error("101 information bits", ErrorCode::ARGUMENT_OUT_OF_RANGE, dec.decode_codeword(soft.const_span(), 0, bits.span()));
        assert_error("0 information bits, traced", ErrorCode::ARGUMENT_OUT_OF_RANGE,
                     dec.decode_codeword_traced(soft.const_span(), 0, bits.slice(0, 0), decisions.span(), metrics.span()));
        assert_error("101 information bits, traced", ErrorCode::ARGUMENT_OUT_OF_RANGE,
                     dec.decode_codeword_traced(soft.const_span(), 0, bits.span(), decisions.span(), metrics.span()));
        assert_aborts("trace buffers of the wrong size", "ViterbiDecoder: trace buffers of the wrong size", [&] { (void)dec.decode_codeword_traced(soft.const_span(), 0, bits.slice(0, 50), decisions.slice(0, 50), metrics.span()).is_error(); });
    });
    it("an all-zero LLR vector has the scale 1 and quantises to zeros, with status VALID", [] {
        Buffer<float> llr = assert_ok("LLRs", Buffer<float>::create(40));
        llr.fill_zero();
        Buffer<int8_t> q = assert_ok("quantised", Buffer<int8_t>::create(40));
        for (int32_t i = 0; i < 40; i++)
            q[i] = 9;
        const SoftScale scale = adaptive_scale(llr.const_span());
        expect_true("status VALID", scale.status == SoftStatus::VALID);
        expect_equals("scale 1", 1.0, scale.scale);
        const SoftScale done = quantise_codeword(llr.const_span(), q.span());
        expect_true("quantise_codeword succeeded", done.succeeded());
        bool zeros = true;
        for (int32_t i = 0; i < 40; i++)
            zeros = zeros && q[i] == 0;
        expect_true("every quantised value is 0", zeros);
    });
});

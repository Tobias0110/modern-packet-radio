// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
//
// Deliberately failing tests: shows the failure output. Built into a separate program (failing_tests), never into the
// regular test program.
#include "../test_framework.h"
#include "example_types.h"

#include <complex>
#include <cstdio>
#include <cstdlib>
#include <stdexcept>
#include <vector>

using namespace test_framework;
using example::crc16;
using example::ErrorCode;

static TestSuite failing_suite("Failing", [](Tester& it) {
    it("soft checks go on, then the hard one ends the test", [] {
        expect_equals("first soft check", 1, 2);
        expect_near("second soft check", 1.0, 1.1, 0.01);
        assert_true("the hard check", false);
        expect_true("never reached", false);
    });
    it("span mismatch", [] {
        const std::vector<float> expected{1.0f, 2.0f, 3.0f, 4.0f}, actual{1.0f, 2.5f, 3.0f, 4.5f};
        assert_spans_near("filter output", expected, actual, 1e-3);
    });
    it("bits", [] {
        const std::vector<float> a{0.0f}, b{-0.0f};
        assert_bits_equal("signed zero", a, b);
    });
    it("unwrap an error", [] {
        const uint16_t crc = assert_ok("crc16", crc16(nullptr, 0));
        (void)crc;
    });
    it("wrong error code", [] { expect_error("crc16 of nothing", ErrorCode::OUT_OF_MEMORY, crc16(nullptr, 0)); });
    it("unexpected exception", [] { throw std::runtime_error("boom"); });
    it("abort that did not happen", [] { assert_aborts("should abort", [] {}); });
    it("abort with another text", [] {
        assert_aborts("wrong site", "the expected site", [] {
            std::fputs("fatal: the other site\n", stderr);
            std::abort();
        });
    });
    it("abort text expected, no abort", [] { assert_aborts("should abort with a text", "some text", [] {}); });
    it("abort without any message", [] { assert_aborts("silent abort", "some text", [] { std::abort(); }); });
    it("an abort (needs --isolate)", [] {
        if (!isolated())
            fail("run with --isolate: this test aborts the process");
        std::abort();
    });
});

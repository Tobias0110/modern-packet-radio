// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
//
// Example tests for the reference test framework: every kind of check, the hooks, test options and an abort test.
#include "../test_framework.h"
#include "example_types.h"

#include <atomic>
#include <complex>
#include <cstdio>
#include <cstdlib>
#include <thread>
#include <vector>

using namespace test_framework;
using example::crc16;
using example::ErrorCode;

namespace {
// State shared by a suite lives at file scope, made in before() and released in after() (not in the suite lambda).
std::vector<uint8_t>* g_message = nullptr;
int g_counter = -1;   // reset by the before_each hook of the Hooks suite
}   // namespace

static TestSuite crc_suite("Crc", [](Tester& it) {
    it.before([] { g_message = new std::vector<uint8_t>{'1', '2', '3', '4', '5', '6', '7', '8', '9'}; });
    it.after([] {
        delete g_message;
        g_message = nullptr;
    });

    it("check value of 123456789", [] {
        const uint16_t crc = assert_ok("crc16", crc16(g_message->data(), static_cast<int>(g_message->size())));
        assert_equals("CRC-16/CCITT-FALSE check value", 0x29B1, crc);   // int and uint16_t compare as numbers
    });

    it("every single bit flip is detected", [] {
        const uint16_t reference = assert_ok("crc16", crc16(g_message->data(), static_cast<int>(g_message->size())));
        for (size_t bit = 0; bit < 8 * g_message->size(); bit++) {
            std::vector<uint8_t> flipped = *g_message;
            flipped[bit / 8] = static_cast<uint8_t>(flipped[bit / 8] ^ (1u << (bit % 8)));
            const uint16_t crc = assert_ok("crc16", crc16(flipped.data(), static_cast<int>(flipped.size())));
            expect_true("flip of bit " + std::to_string(bit) + " detected", crc != reference);
        }
    });

    it("empty input is an error",
       [] { assert_error("crc16 of nothing", ErrorCode::INVALID_ARGUMENT, crc16(nullptr, 0)); });
});

static TestSuite checks_suite("Checks", [](Tester& it) {
    it("numbers", [] {
        assert_equals("mixed signedness", 3u, 3);
        expect_equals("8-bit values", static_cast<uint8_t>(200), static_cast<uint8_t>(200));
        assert_near("absolute", 1.0, 1.0 + 1e-9, 1e-6);
        expect_near("relative", 1000.0, 1000.001, 1e-5, Tolerance::RELATIVE);
    });

    it("spans", [] {
        const std::vector<int> a{1, 2, 3}, b{1, 2, 3};
        assert_spans_equal("ints", a, b);
        const std::vector<std::complex<float>> x{{1.0f, 0.0f}, {0.0f, 1.0f}, {1e-7f, 0.0f}};
        const std::vector<std::complex<float>> y{{1.0f, 1e-6f}, {0.0f, 1.0f}, {0.0f, 0.0f}};
        assert_spans_near("complex, relative to the RMS", x, y, 1e-5, Tolerance::RELATIVE);
        const std::vector<float> f{0.1f, -0.0f}, g{0.1f, -0.0f};
        assert_bits_equal("bit identity, -0.0 included", f, g);
    });

    it("expect from a worker thread", [] {
        std::atomic<int> sum{0};
        std::thread worker([&] {
            for (int i = 1; i <= 10; i++)
                sum += i;
            expect_equals("sum in the worker", 55, sum.load());   // expect_* only: assert_* stays in the test's thread
        });
        worker.join();
        assert_equals("sum after join", 55, sum.load());
    });

    // A check that only works in some builds is still registered everywhere; its tag lets the build skip it (main.cpp),
    // so every build counts the same tests (passed + failed + skipped).
    it("abort is detected", [] {
        assert_aborts("unchecked access of an error result", [] { (void)crc16(nullptr, 0).release_value(); });
    }).tag("debug");

    // The three-argument form also checks the child's stderr; the body writes its own message, so the test works in every build.
    it("abort message is matched", [] {
        assert_aborts("the text is part of the message", "index 7 is out of range", [] {
            std::fputs("fatal: index 7 is out of range [0, 4)\n", stderr);
            std::abort();
        });
    });

    it("test options", [] {
        // Run with --data-vectors=PATH to point a data-driven test at its vector file.
        const std::optional<std::string> vectors = test_option("vectors");
        if (!vectors)
            return;   // a data-driven test without data has nothing to do; it still passes
        assert_true("vector path is not empty", !vectors->empty());
    });
});

static TestSuite tags_suite("Tags", [](Tester& it) {
    // Tags chain; most tests have none. Run with --only slow, --skip slow, --skip Tags, or --list to see them.
    it("a tagged test", [] { assert_true("runs unless its tags are skipped", true); }).tag("slow").tag("example");
    it("an untagged test", [] { assert_true("runs unless --only selects other tests", true); });
});

static TestSuite hooks_suite("Hooks", [](Tester& it) {
    // Every test starts from the state before_each makes, whatever ran before it.
    it.before_each([](const Test&) { g_counter = 0; });
    it.after_each([](const Test& test) {
        expect_true(test.name() + " used the counter", g_counter > 0);   // checks in hooks count towards the test
        g_counter = -1;
    });
    it("first", [] {
        assert_equals("counter at the start", 0, g_counter);
        g_counter += 1;
    });
    it("second", [] {
        assert_equals("counter at the start", 0, g_counter);
        g_counter += 2;
    });
});

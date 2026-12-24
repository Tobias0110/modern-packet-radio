// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0086 C: gaps of the coverage pass in base/ (ErrorOr<void> misuse).
#include "base/error_or.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {
ErrorOr<void> succeed() { return {}; }
ErrorOr<void> fail() { return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("failure of the test")}; }
}  // namespace

static TestSuite base_edges_suite("BaseEdges", [](Tester& it) {
    it("error() of a checked ErrorOr<void> that holds no error aborts, and of one that holds an error returns it", [] {
        assert_aborts("error() on a successful ErrorOr<void>", "error() on an ErrorOr<void> without an error", [] {
            ErrorOr<void> ok = succeed();
            if (ok.has_value())
                (void)ok.error();
        });
        ErrorOr<void> bad = fail();
        assert_true("the failing ErrorOr<void> is an error", bad.is_error());
        expect_equals("the error code is passed on", ErrorCode::ARGUMENT_OUT_OF_RANGE, bad.error().code());
    });
});

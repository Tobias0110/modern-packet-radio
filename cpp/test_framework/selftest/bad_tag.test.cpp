// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
//
// Project selftest (task 0083 item A1), not part of Matthias's reference: a tag equal to a suite name is an error at start-up
// (reference README, "Tags"). Built into its own program, framework_bad_tag, which must exit 1 before running anything.
#include "../test_framework.h"

using namespace test_framework;

static TestSuite first_suite("First", [](Tester& it) {
    it("a test tagged with the name of a suite", [] { assert_true("never runs", true); }).tag("Second");
});

static TestSuite second_suite("Second", [](Tester& it) {
    it("an untagged test", [] { assert_true("never runs", true); });
});

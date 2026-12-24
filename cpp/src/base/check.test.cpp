// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// fatal() and MODULE_ASSERT (cpp-style-guide.md 5.8). New with the migration (task 0081 item B6): base/check had no test program.
#include "base/check.h"

#include "test_framework.h"

using namespace modem;
using namespace test_framework;

static TestSuite check_suite("Check", [](Tester& it) {
    it("fatal and fatal_at abort in every build", [] {
        assert_aborts("fatal", "test", [] { fatal("test"); });
        assert_aborts("fatal_at", "test", [] { fatal_at("file.cpp", 1, "test"); });
    });
    it("a true MODULE_ASSERT continues", [] {
        int32_t evaluated = 0;
        MODULE_ASSERT(++evaluated > 0 || true, "never fails");
#ifdef MODULE_DEBUG
        expect_equals("condition evaluated once (debug)", 1, evaluated);
#else
        expect_equals("condition not evaluated (release)", 0, evaluated);
#endif
    });
    it("a false MODULE_ASSERT aborts", [] {
        assert_aborts("MODULE_ASSERT(false)", "arithmetic", [] { MODULE_ASSERT(1 + 1 == 3, "arithmetic"); });
    }).tag("debug");
});

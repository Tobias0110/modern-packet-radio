// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// FuncPointer<Signature> (cpp-style-guide.md 5.7).
#include "base/func_pointer.h"

#include <cstdint>
#include <type_traits>

#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

uint64_t fixed_clock() { return 42; }
int32_t add(int32_t a, int32_t b) { return a + b; }
int32_t subtract(int32_t a, int32_t b) { return a - b; }

}  // namespace

static_assert(std::is_same<FuncPointer<uint64_t()>, uint64_t (*)()>::value, "FuncPointer<S> is S*");
static_assert(sizeof(FuncPointer<uint64_t()>) == sizeof(void (*)()), "a FuncPointer is one plain pointer");

static TestSuite func_pointer_suite("FuncPointer", [](Tester& it) {
    it("an injected function is called through the pointer and can be replaced or unset", [] {
        FuncPointer<uint64_t()> clock = nullptr;
        expect_true("starts unset", clock == nullptr);
        clock = fixed_clock;
        expect_equals("called", 42, clock());
        FuncPointer<int32_t(int32_t, int32_t)> op = add;
        expect_equals("add", 7, op(3, 4));
        op = subtract;
        expect_equals("replaced", -1, op(3, 4));
    });
});

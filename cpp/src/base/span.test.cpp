// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Span<T> (cpp-style-guide.md 5.2). Migrated to the test framework (task 0081 item B6; was a CHECK program).
#include "base/span.h"

#include <cstdint>
#include <type_traits>

#include "test_framework.h"

using namespace modem;
using namespace test_framework;

static_assert(std::is_convertible<Span<int32_t>, Span<const int32_t>>::value, "Span<T> converts to Span<const T> implicitly");
static_assert(!std::is_convertible<Span<const int32_t>, Span<int32_t>>::value, "Span<const T> does not convert to Span<T>");
static_assert(!std::is_convertible<Span<int32_t>, Span<const int64_t>>::value, "no conversion between element types");
static_assert(!std::is_convertible<Span<int32_t>, Span<uint32_t>>::value, "no conversion between element types");

namespace {
int32_t sum_of(Span<const int32_t> values) {
    int32_t total = 0;
    for (ptrdiff_t i = 0; i < values.size(); i++)
        total += values[i];
    return total;
}
}  // namespace

static TestSuite span_suite("Span", [](Tester& it) {
    it("a view writes through to the viewed array, slices view parts of it", [] {
        int32_t values[5] = {1, 2, 3, 4, 5};
        Span<int32_t> s(values, 5);
        expect_equals("size", 5, s.size());
        expect_true("not empty", !s.is_empty());
        s[2] = 30;
        expect_equals("written through", 30, values[2]);
        Span<int32_t> t = s.slice(1, 3);
        expect_equals("slice size", 3, t.size());
        expect_equals("slice [0]", 2, t[0]);
        expect_equals("slice [2]", 4, t[2]);
        Span<const int32_t> c = t;   // implicit
        expect_equals("const view [1]", 30, c[1]);
        expect_true("same data", c.data() == values + 1);
    });
    it("a Span<T> is passed where a Span<const T> is expected without a call", [] {
        int32_t values[4] = {1, 2, 3, 4};
        Span<int32_t> s(values, 4);
        expect_equals("sum of the whole span", 10, sum_of(s));
        expect_equals("sum of a slice", 5, sum_of(s.slice(1, 2)));
        expect_equals("sum of an empty span", 0, sum_of(Span<int32_t>()));
    });
    it("the default span is empty", [] {
        Span<const uint8_t> e;
        expect_true("empty", e.is_empty());
        expect_equals("size", 0, e.size());
        expect_true("empty slice", e.slice(0, 0).is_empty());
    });
    it("an index or a slice out of range aborts", [] {
        int32_t values[3] = {1, 2, 3};
        Span<int32_t> s(values, 3);
        assert_aborts("s[3]", "Span index out of range", [s] { (void)s[3]; });
        assert_aborts("s[-1]", "Span index out of range", [s] { (void)s[-1]; });
        assert_aborts("slice(2, 2)", "Span slice out of range", [s] { (void)s.slice(2, 2); });
    }).tag("debug");
});

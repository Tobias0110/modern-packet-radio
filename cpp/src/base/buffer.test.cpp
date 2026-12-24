// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Buffer<T> (cpp-style-guide.md 5.1). Migrated to the test framework (task 0081 item B6; was a CHECK program).
#include "base/buffer.h"

#include <cstdint>
#include <utility>

#include "modem_adapters.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

static TestSuite buffer_suite("Buffer", [](Tester& it) {
    it("create gives a zero-filled, 64-byte aligned buffer of the size", [] {
        auto b = assert_ok("create 100", Buffer<int32_t>::create(100));
        assert_equals("size", 100, b.size());
        assert_equals("alignment remainder", 0, reinterpret_cast<uintptr_t>(b.data()) % 64);
        bool all_zero = true;
        for (ptrdiff_t i = 0; i < b.size(); i++)
            all_zero = all_zero && b[i] == 0;
        expect_true("all elements zero", all_zero);
        b[99] = 7;
        expect_equals("span()[99]", 7, b.span()[99]);
        expect_equals("slice(90, 10)[9]", 7, b.slice(90, 10)[9]);
        expect_equals("const_span size", 100, b.const_span().size());
        b.fill_zero();
        expect_equals("after fill_zero", 0, b[99]);
    });
    it("size 0 is an empty buffer without memory", [] {
        auto e = assert_ok("create 0", Buffer<uint8_t>::create(0));
        expect_equals("size", 0, e.size());
        expect_true("no memory", e.data() == nullptr);
    });
    it("a move takes the memory, the source is empty", [] {
        auto a = assert_ok("create 3", Buffer<uint8_t>::create(3));
        const uint8_t* memory = a.data();
        Buffer<uint8_t> b(std::move(a));
        expect_equals("moved size", 3, b.size());
        expect_true("same memory", b.data() == memory);
        expect_equals("source size", 0, a.size());
    });
    it("a negative size is the error SIZE_OUT_OF_RANGE", [] {
        assert_error("create -1", ErrorCode::SIZE_OUT_OF_RANGE, Buffer<float>::create(-1));
    });
    it("a size beyond the address space is SIZE_OUT_OF_RANGE, not an overflow", [] {
        assert_error("create PTRDIFF_MAX", ErrorCode::SIZE_OUT_OF_RANGE, Buffer<double>::create(PTRDIFF_MAX));
    });
    it("an index out of range aborts", [] {
        assert_aborts("b[4] of 4 elements", "Buffer index out of range", [] {
            auto b = Buffer<int16_t>::create(4);
            if (!b.is_error()) {
                Buffer<int16_t> buffer = b.release_value();
                (void)buffer[4];
            }
        });
    }).tag("debug");
});

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// String (cpp-style-guide.md 5.3). Migrated to the test framework (task 0081 item B6; was a CHECK program).
#include "base/string.h"

#include <cstring>
#include <utility>

#include "modem_adapters.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

static TestSuite string_suite("String", [](Tester& it) {
    it("a literal has no block and copies share its text", [] {
        String s = String::from_literal("abc");
        expect_equals("length", 3, s.length());
        expect_equals("text", std::string("abc"), std::string(s.chars()));
        String copy(s);
        expect_true("static text shared, not copied", copy.chars() == s.chars());
        expect_true("default is empty", String().is_empty());
        expect_equals("default is NUL-terminated", '\0', String().chars()[0]);
    });
    it("copies share a block, substring copies, a move empties the source", [] {
        String a = String::from_c_string("hello world");
        expect_equals("length", 11, a.length());
        String b(a);
        expect_true("shared text", b.chars() == a.chars());
        String c = a.substring(6, 5);
        expect_true("substring", c.equals(String::from_literal("world")));
        expect_equals("substring NUL", '\0', c.chars()[5]);
        expect_equals("a[4]", 'o', a[4]);
        String moved(std::move(b));
        expect_true("moved equals a", moved.equals(a));
        expect_true("source empty", b.is_empty());
    });
    it("a clone has a block of its own that only it references, static text stays static", [] {
        String a = String::from_c_string("hello");
        String shared(a);
        const StringBlock* a_block = reinterpret_cast<const StringBlock*>(a.chars()) - 1;
        expect_equals("original block is shared by two", 2, a_block->ref_count);
        String c = a.clone();
        expect_true("different bytes", c.chars() != a.chars());
        expect_true("same text", c.equals(a));
        expect_equals("NUL", '\0', c.chars()[5]);
        const StringBlock* c_block = reinterpret_cast<const StringBlock*>(c.chars()) - 1;
        expect_equals("clone block referenced only by the clone", 1, c_block->ref_count);
        expect_equals("original count unchanged", 2, a_block->ref_count);
        String moved(std::move(c));   // moved across, as to another thread
        expect_equals("moving does not count", 1, (reinterpret_cast<const StringBlock*>(moved.chars()) - 1)->ref_count);
        const char* kept = moved.chars();
        {
            String gone(std::move(a));
            String gone2(std::move(shared));
        }   // the original block is freed here (ASan catches a clone that pointed into it)
        expect_equals("clone text still readable", std::string("hello"), std::string(kept));
        String lit = String::from_literal("static text");
        String lit_clone = lit.clone();
        expect_true("static text stays static (same pointer, no block)", lit_clone.chars() == lit.chars());
        expect_true("empty clone", String().clone().is_empty());
    });
    it("format writes printf-style text and from_chars keeps an embedded NUL", [] {
        String f = String::format("%d-%s-%.1f", 42, "x", 0.5);
        expect_true("format " + describe(f), f.equals(String::from_literal("42-x-0.5")));
        String e = String::from_chars("ab\0c", 4);
        expect_equals("embedded NUL kept in the length", 4, e.length());
    });
    it("an index out of range aborts", [] {
        assert_aborts("\"abc\"[3]", "String index out of range", [] { (void)String::from_literal("abc")[3]; });
    }).tag("debug");
});

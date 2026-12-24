// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Error, ErrorOr<T>, ErrorOr<void> and the generated ErrorCode table (cpp-style-guide.md 4, version 3; task 0081 items B4 and B6).
#include "base/error_or.h"

#include <string>
#include <utility>

#include "base/buffer.h"
#include "json_reader.h"
#include "modem_adapters.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;
using modem_test::JsonDocument;
using modem_test::JsonValue;

namespace {

ErrorOr<int32_t> half(int32_t x) {
    if (x % 2 != 0)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("%d is odd", x)};
    return x / 2;
}

ErrorOr<void> check_length(int32_t length, int32_t capacity) {
    if (length > capacity)
        return Error{ErrorCode::ABOVE_CAPACITY, String::format("length %d above capacity %d", length, capacity)};
    return {};
}

ErrorOr<int32_t> quarter(int32_t x) {   // passes an error up with context (style guide 4.2)
    auto h = half(x);
    if (h.is_error())
        return h.error().reword(String::from_literal("quarter"));
    return half(h.value()).is_error() ? ErrorOr<int32_t>(Error{ErrorCode::ARGUMENT_OUT_OF_RANGE}) : ErrorOr<int32_t>(x / 4);
}

// TRY in its two forms (helpers of the tests of TRY itself: the one place test code uses the macro, because the macro is what is tested)
ErrorOr<int32_t> eighth(int32_t x) {
    const int32_t q = TRY(quarter(x));   // hands out the value
    TRY(check_length(q, 100));          // ErrorOr<void>: nothing handed out
    return q / 2;
}

ErrorOr<void> check_half(int32_t x) {   // TRY in a function returning ErrorOr<void>, of an ErrorOr<T> whose value is dropped
    (void)TRY(half(x));
    return {};
}

ErrorOr<Buffer<int16_t>> buffer_of(int32_t n) {   // a move-only value through TRY
    Buffer<int16_t> b = TRY(Buffer<int16_t>::create(n));
    b[0] = 7;
    return b;
}

ErrorOr<int32_t> pass_up(int32_t x) {   // release_error after other code ran (the error moves into an ErrorOr of another type)
    auto c = check_length(x, 10);
    if (c.is_error()) {
        const int32_t unused = x;
        (void)unused;
        return c.release_error();
    }
    return x;
}

std::string text(const String& s) {
    return std::string(s.chars());
}

}  // namespace

static TestSuite error_suite("Error", [](Tester& it) {
    it("a code-only error has no message and prints its code", [] {
        Error e(ErrorCode::OUT_OF_MEMORY);
        expect_equals("code", ErrorCode::OUT_OF_MEMORY, e.code());
        expect_true("no message", !e.has_message());
        expect_equals("message()", std::string("Error code: OUT_OF_MEMORY"), text(e.message()));
    });
    it("an error with a message prints NAME: message", [] {
        Error e(ErrorCode::SIZE_MISMATCH, String::format("%d values for %d symbols", 3, 4));
        expect_true("has message", e.has_message());
        expect_equals("message()", std::string("SIZE_MISMATCH: 3 values for 4 symbols"), text(e.message()));
    });
    it("reword keeps the code and puts the context in front of the old message", [] {
        Error e(ErrorCode::NOT_FINITE, String::from_literal("entry 3"));
        Error r = e.reword(String::from_literal("quantise"));
        expect_equals("code kept", ErrorCode::NOT_FINITE, r.code());
        expect_equals("context, then due to: and the old stored message", std::string("NOT_FINITE: quantise\n    due to: entry 3"), text(r.message()));
        expect_equals("the original is unchanged", std::string("NOT_FINITE: entry 3"), text(e.message()));
        Error c(e);
        expect_equals("a copy prints the same text", text(e.message()), text(c.message()));
    });
    it("two rewords read from the outermost cause to the innermost (style guide 4.2 example)", [] {
        Error cookie(ErrorCode::NOT_SUPPORTED, String::from_literal("My Error"));
        Error baked = cookie.reword(String::from_literal("Could not bake cookie"));
        expect_equals("one reword", std::string("NOT_SUPPORTED: Could not bake cookie\n    due to: My Error"), text(baked.message()));
        Error served = baked.reword(String::from_literal("Could not serve dessert"));
        expect_equals("two rewords",
                      std::string("NOT_SUPPORTED: Could not serve dessert\n    due to: Could not bake cookie\n    due to: My Error"),
                      text(served.message()));
    });
    it("rewording an error without a message gives the context alone", [] {
        Error r = Error(ErrorCode::DEGENERATE).reword(String::from_literal("header stage: equaliser training"));
        expect_equals("code kept", ErrorCode::DEGENERATE, r.code());
        assert_true("the reworded error has a message", r.has_message());
        expect_equals("message()", std::string("DEGENERATE: header stage: equaliser training"), text(r.message()));
    });
    it("the code name appears once, however often the error is reworded", [] {
        Error r = Error(ErrorCode::DEGENERATE, String::from_literal("zero centre tap"))
                      .reword(String::from_literal("equaliser training"))
                      .reword(String::from_literal("header stage"));
        const std::string m = text(r.message());
        expect_equals("the code name starts the text", 0, m.find("DEGENERATE"));
        expect_equals("and does not appear again", std::string::npos, m.find("DEGENERATE", 1));
    });
});

static TestSuite error_or_suite("ErrorOr", [](Tester& it) {
    it("a value is checked and read", [] {
        auto a = half(10);
        assert_true("has_value", a.has_value());
        expect_equals("value", 5, a.value());
        expect_equals("assert_ok", 7, assert_ok("half(14)", half(14)));
    });
    it("an error carries its code and message", [] {
        auto b = half(7);
        assert_true("is_error", b.is_error());
        expect_equals("code", ErrorCode::ARGUMENT_OUT_OF_RANGE, b.error().code());
        expect_equals("message", std::string("ARGUMENT_OUT_OF_RANGE: 7 is odd"), text(b.error().message()));
        expect_error("half(9)", ErrorCode::ARGUMENT_OUT_OF_RANGE, half(9));
    });
    it("passing an error up keeps the code", [] {
        auto q = quarter(7);
        assert_true("is_error", q.is_error());
        expect_equals("code", ErrorCode::ARGUMENT_OUT_OF_RANGE, q.error().code());
        expect_equals("message", std::string("ARGUMENT_OUT_OF_RANGE: quarter\n    due to: 7 is odd"), text(q.error().message()));
        expect_equals("quarter(8)", 2, assert_ok("quarter(8)", quarter(8)));
    });
    it("ErrorOr<void> success and failure", [] {
        assert_no_error("3 of 4", check_length(3, 4));
        expect_no_error("4 of 4", check_length(4, 4));
        expect_error("5 of 4", ErrorCode::ABOVE_CAPACITY, check_length(5, 4));
    });
    it("value and error share one storage", [] {
        expect_true("ErrorOr<int32_t> holds the larger of int32_t and Error plus the state",
                    sizeof(ErrorOr<int32_t>) <= sizeof(Error) + alignof(Error) + sizeof(void*));
        expect_true("ErrorOr<Buffer> is not the sum of both", sizeof(ErrorOr<Buffer<float>>) < sizeof(Buffer<float>) + sizeof(Error) + 2);
    });
    it("a move takes the value; release_value empties", [] {
        auto made = Buffer<int16_t>::create(8);
        assert_true("created", made.has_value());
        ErrorOr<Buffer<int16_t>> moved(std::move(made));
        assert_true("moved has the value", moved.has_value());
        expect_true("source is EMPTY", !made.has_value() && !made.is_error());
        Buffer<int16_t> buffer = moved.release_value();
        expect_equals("size", 8, buffer.size());
        expect_true("EMPTY after release_value", !moved.has_value() && !moved.is_error());
    });
    it("a move takes the error", [] {
        auto e = half(3);
        ErrorOr<int32_t> moved(std::move(e));
        assert_true("moved is an error", moved.is_error());
        expect_equals("code", ErrorCode::ARGUMENT_OUT_OF_RANGE, moved.error().code());
    });
    it("release_error moves the error out and leaves the object EMPTY", [] {
        auto e = half(3);
        assert_true("is_error", e.is_error());
        Error moved = e.release_error();
        expect_equals("code", ErrorCode::ARGUMENT_OUT_OF_RANGE, moved.code());
        expect_equals("message", std::string("ARGUMENT_OUT_OF_RANGE: 3 is odd"), text(moved.message()));
        expect_true("EMPTY after release_error", !e.is_error() && !e.has_value());
        auto v = check_length(5, 4);
        assert_true("ErrorOr<void> is_error", v.is_error());
        Error moved_void = v.release_error();
        expect_equals("ErrorOr<void> code", ErrorCode::ABOVE_CAPACITY, moved_void.code());
        expect_true("ErrorOr<void> EMPTY after release_error", !v.is_error() && !v.has_value());
        auto up = pass_up(11);
        assert_true("passed up into ErrorOr<int32_t>", up.is_error());
        expect_equals("code kept", ErrorCode::ABOVE_CAPACITY, up.error().code());
        expect_equals("pass_up(3)", 3, assert_ok("pass_up(3)", pass_up(3)));
    });
    it("release_value of ErrorOr<void> empties a success", [] {
        auto ok = check_length(3, 4);
        assert_true("has_value", ok.has_value());
        ok.release_value();
        expect_true("EMPTY after release_value", !ok.has_value() && !ok.is_error());
    });
    it("TRY hands out the value or returns the error unchanged, for ErrorOr<T> and ErrorOr<void>", [] {
        expect_equals("eighth(16)", 2, assert_ok("eighth(16)", eighth(16)));
        auto odd = eighth(6);   // quarter(6) fails in its second half: code only
        assert_true("eighth(6) is an error", odd.is_error());
        expect_equals("code of the inner error", ErrorCode::ARGUMENT_OUT_OF_RANGE, odd.error().code());
        auto first = eighth(7);
        assert_true("eighth(7) is an error", first.is_error());
        expect_equals("the message is passed on unchanged", std::string("ARGUMENT_OUT_OF_RANGE: quarter\n    due to: 7 is odd"), text(first.error().message()));
        auto long_one = eighth(800);   // quarter 200 above the capacity 100 of check_length
        assert_true("eighth(800) is an error", long_one.is_error());
        expect_equals("ErrorOr<void> through TRY", ErrorCode::ABOVE_CAPACITY, long_one.error().code());
        expect_no_error("check_half(4)", check_half(4));
        expect_error("check_half(5)", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_half(5));
        Buffer<int16_t> b = assert_ok("buffer_of(4)", buffer_of(4));
        expect_equals("a move-only value through TRY", 7, b[0]);
        expect_error("buffer_of(-1)", ErrorCode::SIZE_OUT_OF_RANGE, buffer_of(-1));
    });
    it("release_error of a value, and release_value of ErrorOr<void> holding an error, abort (all builds)", [] {
        assert_aborts("release_error() of a value", "release_error() on an ErrorOr without an error", [] {
            auto r = half(4);
            if (r.has_value())
                (void)r.release_error();
        });
        assert_aborts("release_error() twice", "release_error() on an ErrorOr without an error", [] {
            auto r = half(3);
            if (r.is_error()) {
                (void)r.release_error();
                (void)r.release_error();
            }
        });
        assert_aborts("ErrorOr<void>: release_error() of a success", "release_error() on an ErrorOr<void> without an error", [] {
            auto r = check_length(3, 4);
            if (r.has_value())
                (void)r.release_error();
        });
        assert_aborts("ErrorOr<void>: release_value() of an error", "release_value() on an ErrorOr<void> without success", [] {
            auto r = check_length(5, 4);
            if (r.is_error())
                r.release_value();
        });
    });
    it("an unchecked release_error or release_value aborts", [] {
        assert_aborts("half(3).release_error()", "unchecked ErrorOr access", [] { (void)half(3).release_error(); });
        assert_aborts("ErrorOr<void>: release_error() unchecked", "unchecked ErrorOr access", [] { (void)check_length(5, 4).release_error(); });
        assert_aborts("ErrorOr<void>: release_value() unchecked", "unchecked ErrorOr access", [] { check_length(3, 4).release_value(); });
    }).tag("debug");
    it("reading what is not there aborts (all builds)", [] {
        assert_aborts("value() of an error", "value of an ErrorOr holding an error", [] {
            auto r = half(3);
            if (r.is_error())
                (void)r.value();
        });
        assert_aborts("error() of a value", "error() on an ErrorOr without an error", [] {
            auto r = half(4);
            if (r.has_value())
                (void)r.error();
        });
        assert_aborts("release_value() twice", "value() after release_value() or a move", [] {
            auto r = half(4);
            if (r.has_value()) {
                (void)r.release_value();
                (void)r.release_value();
            }
        });
    });
    it("an unchecked access aborts, also on a temporary", [] {
        assert_aborts("half(4).value()", "unchecked ErrorOr access", [] { (void)half(4).value(); });
        assert_aborts("half(4).release_value()", "unchecked ErrorOr access", [] { (void)half(4).release_value(); });
        assert_aborts("half(3).error()", "unchecked ErrorOr access", [] { (void)half(3).error(); });
        assert_aborts("ErrorOr<void>: error() unchecked", "unchecked ErrorOr access", [] { (void)check_length(5, 4).error(); });
    }).tag("debug");
    it("an ErrorOr destroyed without a check aborts", [] {
        assert_aborts("value never checked", "ErrorOr destroyed without is_error() / has_value()", [] { auto r = half(4); });
        assert_aborts("error never checked", "ErrorOr destroyed without is_error() / has_value()", [] { auto r = half(3); });
        assert_aborts("ErrorOr<void> never checked", "ErrorOr<void> destroyed without is_error() / has_value()", [] { auto r = check_length(5, 4); });
    }).tag("debug");
});

static TestSuite error_code_suite("ErrorCode", [](Tester& it) {
    it("the generated name table equals cpp/generated/error_codes.json (drift test)", [] {
        const JsonDocument doc = assert_ok("parse cpp/generated/error_codes.json (run from the repository root)",
                                           JsonDocument::parse_file("cpp/generated/error_codes.json"));
        const JsonValue codes = doc.root().get("codes");
        assert_equals("codes in the json and in the table", ERROR_CODE_COUNT, codes.count());
        for (int32_t n = 0; n < codes.count(); n++) {
            const ErrorCode code = error_code_at(n);
            const std::string name = text(codes.at(n).get("name").as_string());
            expect_equals("name of entry " + std::to_string(n), name, std::string(error_code_name(code)));
            expect_equals("value of " + name, codes.at(n).get("value").as_int(), static_cast<uint16_t>(code));
        }
        expect_equals("the name of a value that is not in the list", std::string("UNKNOWN_ERROR_CODE"),
                      std::string(error_code_name(static_cast<ErrorCode>(0xFFFF))));
    });
});

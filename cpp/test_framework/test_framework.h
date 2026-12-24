// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
//
// Reference implementation of the C++ test framework of cpp-style-guide.md section 9.3 (version 3.1).
// Test code only: it may use the standard library, exceptions and lambdas, and adds no third-party dependency.
// Library code never includes this header.
//
// Declaring tests (one suite per file, a global object; no test function is called by hand):
//
//     static TestSuite crc_suite("Crc", [](Tester& it) {
//         it.before_each([](const Test& test) { /* ... */ });
//         it("check values", [] {
//             assert_equals("CRC-16 of 123456789", CRC16_CHECK, crc16_ccitt(text_span("123456789")));
//         });
//         it("an index out of range aborts", [] { /* ... */ }).tag("debug");
//     });
//
//     int main(int argc, char** argv) { return run_tests(argc, argv); }
//
// Tags: it(...) returns the new Test, and Test::tag(name) adds a tag and returns the Test again, so tags chain:
// it("...", [] {...}).tag("debug").tag("slow"). Most tests have no tags.
//
// Checks: a required description first, then expected, then actual (JUnit order); the location is implicit.
// assert_* records the failure and ends the test; expect_* records it and the test goes on (and fails at its end).
//
// Command line: --list, --suite S, --test S/name, --only TAG, --skip S | S/name | TAG (all repeatable), --isolate,
//               --data-NAME=VALUE (read in a test as test_option("NAME")), --help.
// A test runs when it is selected by --suite / --test (all tests when neither is given), has one of the --only tags
// (when any is given), and is not left out by --skip or by a tag the program skips by default (run_tests).
// Every registered test is counted: passed + failed + skipped is the same in every build and selection.
//
// Traps (style guide 9.3):
// * link the test object files directly, not through a static archive (the linker drops registration objects nobody
//   references), or with --whole-archive;
// * the suite lambda only declares tests and hooks: it runs during static initialisation, and its local variables end
//   when it returns (tests must not capture them by reference; shared state lives at file scope, made in before());
// * no assert_* inside a callback that library code calls (the library is built without exceptions): use expect_*;
// * assert_* only in the test's own thread; expect_* is safe from other threads.
#ifndef TEST_FRAMEWORK_H
#define TEST_FRAMEWORK_H

#include <cmath>
#include <complex>
#include <cstdint>
#include <cstring>
#include <deque>
#include <functional>
#include <optional>
#include <sstream>
#include <string>
#include <type_traits>
#include <utility>
#include <vector>

namespace test_framework {

// ---------------------------------------------------------------- locations

// The caller's file and line, from compiler builtins used as default arguments (GCC and Clang; the C++17 counterpart
// of std::source_location). Every check takes `TestLocation loc = TestLocation::here()` as its last parameter.
struct TestLocation {
    const char* file;
    int line;
    static TestLocation here(const char* file = __builtin_FILE(), int line = __builtin_LINE()) {
        return TestLocation{file, line};
    }
    // "filepath:linenum", the form compilers and editors understand.
    std::string to_string() const { return std::string(file ? file : "?") + ":" + std::to_string(line); }
};

// Thrown by assert_* and fail(); caught by the runner. A plain struct, no inheritance.
struct TestFailure {
    std::string message;
    TestLocation location;
};

// How a tolerance is meant: ABSOLUTE is |actual - expected| <= tolerance; RELATIVE scales it by |expected| for single
// values and by the RMS of the expected elements for spans (so near-zero elements of a signal are judged by its level).
enum class Tolerance { ABSOLUTE, RELATIVE };

// ---------------------------------------------------------------- tests, suites, registry

class Test {
public:
    Test(std::string suite, std::string name, TestLocation location, std::function<void()> body);
    const std::string& suite() const { return m_suite; }
    const std::string& name() const { return m_name; }
    std::string full_name() const { return m_suite + "/" + m_name; }
    TestLocation location() const { return m_location; }
    void run() const { m_body(); }

    // Adds a tag (a short lowercase word such as "debug" or "slow") and returns the test, so tags chain.
    Test& tag(std::string name);
    const std::vector<std::string>& tags() const { return m_tags; }
    bool has_tag(const std::string& name) const;

private:
    std::string m_suite;
    std::string m_name;
    TestLocation m_location;
    std::function<void()> m_body;
    std::vector<std::string> m_tags;
};

using SuiteHook = std::function<void()>;
using TestHook = std::function<void(const Test&)>;

// Passed to the suite lambda: declares the tests and hooks of one suite.
class Tester {
public:
    explicit Tester(std::string suite) : m_suite(std::move(suite)) {}

    // it("does something", [] { ... }): declares one test and returns it, for .tag(...). The reference is for that
    // chain; it stays valid while the suite exists (the tests are kept in a deque, which does not move them).
    Test& operator()(std::string name, std::function<void()> body, TestLocation location = TestLocation::here());

    // before / after: once per suite, only when at least one of its tests runs; after runs also after failures.
    void before(SuiteHook hook) { m_before = std::move(hook); }
    void after(SuiteHook hook) { m_after = std::move(hook); }
    // before_each / after_each: around every test; after_each runs also when the test failed.
    void before_each(TestHook hook) { m_before_each = std::move(hook); }
    void after_each(TestHook hook) { m_after_each = std::move(hook); }

    const std::string& suite() const { return m_suite; }
    const std::deque<Test>& tests() const { return m_tests; }
    const SuiteHook& before_hook() const { return m_before; }
    const SuiteHook& after_hook() const { return m_after; }
    const TestHook& before_each_hook() const { return m_before_each; }
    const TestHook& after_each_hook() const { return m_after_each; }

private:
    std::string m_suite;
    std::deque<Test> m_tests;
    SuiteHook m_before, m_after;
    TestHook m_before_each, m_after_each;
};

// A test suite: a named set of tests and their hooks. Declared as a global object; its constructor calls `declare` and
// registers the suite in a registry built on first use (so the order of static initialisation does not matter).
// Suite names are unique; a test's full name is "Suite/test".
class TestSuite {
public:
    TestSuite(std::string suite, const std::function<void(Tester&)>& declare);
    TestSuite(const TestSuite&) = delete;
    TestSuite& operator=(const TestSuite&) = delete;

private:
    Tester m_tester;
};

// Runs the tests selected by the command line; returns the exit code: 0 when every selected test passed, 1 otherwise
// (a failure, no tests ran, or a usage error). Tests with one of `skipped_tags` are skipped in every run, as if the
// command line said --skip TAG: a build skips what cannot work in it, for example
//     run_tests(argc, argv, {"debug"})   // in builds without MODULE_DEBUG
int run_tests(int argc, char** argv, const std::vector<std::string>& skipped_tags = {});

// --data-NAME=VALUE from the command line; empty when the option was not given.
std::optional<std::string> test_option(const std::string& name);

// True while the runner executes tests in child processes (--isolate).
bool isolated();

// ---------------------------------------------------------------- recording (used by the checks)

namespace detail {
void count_check();                                                                   // every check counts
void record_failure(const std::string& message, TestLocation location);               // expect_*: record, go on
[[noreturn]] void raise_failure(const std::string& message, TestLocation location);   // assert_*: record, end the test

// Printing of values in failure messages. Numbers and anything with an operator<< print as usual; 8-bit integers as
// numbers, bool as true / false, enums as #number. For its own types a test file adds an overload
// std::string describe(const MyType&) in the namespace of the type (it is found by argument-dependent lookup).
template <typename T> std::string describe(const T& value) {
    if constexpr (std::is_enum<T>::value) {
        return "#" + std::to_string(static_cast<long long>(value));
    } else {
        std::ostringstream s;
        s.precision(9);
        s << value;
        return s.str();
    }
}
inline std::string describe(bool value) {
    return value ? "true" : "false";
}
inline std::string describe(uint8_t value) {
    return std::to_string(static_cast<unsigned>(value));
}
inline std::string describe(int8_t value) {
    return std::to_string(static_cast<int>(value));
}
inline std::string describe(const char* value) {
    return value ? std::string("\"") + value + "\"" : "null";
}
inline std::string describe(const std::string& value) {
    return "\"" + value + "\"";
}

// Equality that also compares integers of mixed signedness correctly (no -Wsign-compare surprises).
template <typename E, typename A> bool values_equal(const E& expected, const A& actual) {
    if constexpr (std::is_integral<E>::value && std::is_integral<A>::value && !std::is_same<E, bool>::value &&
                  !std::is_same<A, bool>::value) {
        if constexpr (std::is_signed<E>::value == std::is_signed<A>::value)
            return expected == actual;
        else if constexpr (std::is_signed<E>::value)
            return expected >= 0 &&
                   static_cast<unsigned long long>(expected) == static_cast<unsigned long long>(actual);
        else
            return actual >= 0 && static_cast<unsigned long long>(expected) == static_cast<unsigned long long>(actual);
    } else {
        return expected == actual;
    }
}

template <typename E, typename A>
std::string equals_message(const std::string& message, const E& expected, const A& actual) {
    return message + ": expected " + describe(expected) + ", actual " + describe(actual);
}

std::string near_message(const std::string& message, double expected, double actual, double tolerance, Tolerance kind);

// The error text of an ErrorOr-like result: Error::message() of the style guide (a String with chars()).
// These two are the adapters to the project's error types; change them here if the names differ.
template <typename R> std::string error_text(const R& result) {
    return result.error().message().chars();
}
// An ErrorCode in a failure message. The generated enum has a name table (style guide 4); until the framework is wired
// to it, codes print as numbers. The project provides std::string describe_code(ErrorCode) in the namespace of
// ErrorCode (found by argument-dependent lookup, and preferred to this template) to print the name.
template <typename C> std::string describe_code(C code) {
    return "#" + std::to_string(static_cast<long long>(code));
}
template <typename C> std::string code_text(C code) {
    return describe_code(code);   // unqualified on purpose: argument-dependent lookup
}
}   // namespace detail

// ---------------------------------------------------------------- checks

inline void fail(const std::string& message, TestLocation loc = TestLocation::here()) {
    detail::count_check();
    detail::raise_failure(message, loc);
}

inline void assert_true(const std::string& message, bool condition, TestLocation loc = TestLocation::here()) {
    detail::count_check();
    if (!condition)
        detail::raise_failure(message + ": expected true, actual false", loc);
}
inline void expect_true(const std::string& message, bool condition, TestLocation loc = TestLocation::here()) {
    detail::count_check();
    if (!condition)
        detail::record_failure(message + ": expected true, actual false", loc);
}

template <typename E, typename A> void assert_equals(const std::string& message, const E& expected, const A& actual,
                                                     TestLocation loc = TestLocation::here()) {
    detail::count_check();
    if (!detail::values_equal(expected, actual))
        detail::raise_failure(detail::equals_message(message, expected, actual), loc);
}
template <typename E, typename A> void expect_equals(const std::string& message, const E& expected, const A& actual,
                                                     TestLocation loc = TestLocation::here()) {
    detail::count_check();
    if (!detail::values_equal(expected, actual))
        detail::record_failure(detail::equals_message(message, expected, actual), loc);
}

namespace detail {
inline bool within(double expected, double actual, double tolerance, Tolerance kind) {
    const double bound = kind == Tolerance::RELATIVE ? tolerance * std::fabs(expected) : tolerance;
    return std::fabs(actual - expected) <= bound;   // false for NaN
}
}   // namespace detail

inline void assert_near(const std::string& message, double expected, double actual, double tolerance,
                        Tolerance kind = Tolerance::ABSOLUTE, TestLocation loc = TestLocation::here()) {
    detail::count_check();
    if (!detail::within(expected, actual, tolerance, kind))
        detail::raise_failure(detail::near_message(message, expected, actual, tolerance, kind), loc);
}
inline void expect_near(const std::string& message, double expected, double actual, double tolerance,
                        Tolerance kind = Tolerance::ABSOLUTE, TestLocation loc = TestLocation::here()) {
    detail::count_check();
    if (!detail::within(expected, actual, tolerance, kind))
        detail::record_failure(detail::near_message(message, expected, actual, tolerance, kind), loc);
}

// ---- spans: anything with size() and operator[] (Span, Buffer, std::vector, ...)

namespace detail {
// Element i of anything with size() and operator[], indexed with its own size type (Span may use a signed one).
template <typename S> decltype(auto) element(const S& span, long long i) {
    return span[static_cast<decltype(span.size())>(i)];
}

template <typename SE, typename SA> std::string spans_equal_problem(const SE& expected, const SA& actual) {
    const long long ne = static_cast<long long>(expected.size()), na = static_cast<long long>(actual.size());
    if (ne != na)
        return "expected " + std::to_string(ne) + " elements, actual " + std::to_string(na);
    long long mismatches = 0, first = -1;
    for (long long i = 0; i < ne; i++)
        if (!values_equal(element(expected, i), element(actual, i)) && mismatches++ == 0)
            first = i;
    if (mismatches == 0)
        return "";
    return std::to_string(mismatches) + " of " + std::to_string(ne) + " elements differ; first at [" +
           std::to_string(first) + "]: expected " + describe(element(expected, first)) + ", actual " +
           describe(element(actual, first));
}

template <typename SE, typename SA>
std::string spans_near_problem(const SE& expected, const SA& actual, double tolerance, Tolerance kind) {
    const long long ne = static_cast<long long>(expected.size()), na = static_cast<long long>(actual.size());
    if (ne != na)
        return "expected " + std::to_string(ne) + " elements, actual " + std::to_string(na);
    double bound = tolerance;
    if (kind == Tolerance::RELATIVE) {
        double sum = 0.0;
        for (long long i = 0; i < ne; i++)
            sum += std::norm(std::complex<double>(element(expected, i)));
        bound = tolerance * (ne > 0 ? std::sqrt(sum / static_cast<double>(ne)) : 0.0);
    }
    long long mismatches = 0, first = -1;
    double worst = 0.0;
    for (long long i = 0; i < ne; i++) {
        const double d =
            std::abs(std::complex<double>(element(actual, i)) - std::complex<double>(element(expected, i)));
        if (d > worst || std::isnan(d))
            worst = d;
        if (!(d <= bound) && mismatches++ == 0)
            first = i;
    }
    if (mismatches == 0)
        return "";
    std::ostringstream s;
    s.precision(9);
    s << mismatches << " of " << ne << " elements outside " << tolerance
      << (kind == Tolerance::RELATIVE ? " of the RMS" : "") << " (bound " << bound << ", worst " << worst
      << "); first at [" << first << "]: expected " << describe(element(expected, first)) << ", actual "
      << describe(element(actual, first));
    return s.str();
}

std::string bytes_problem(const void* expected, size_t expected_bytes, const void* actual, size_t actual_bytes);
}   // namespace detail

template <typename SE, typename SA> void assert_spans_equal(const std::string& message, const SE& expected,
                                                            const SA& actual, TestLocation loc = TestLocation::here()) {
    detail::count_check();
    const std::string problem = detail::spans_equal_problem(expected, actual);
    if (!problem.empty())
        detail::raise_failure(message + ": " + problem, loc);
}
template <typename SE, typename SA> void expect_spans_equal(const std::string& message, const SE& expected,
                                                            const SA& actual, TestLocation loc = TestLocation::here()) {
    detail::count_check();
    const std::string problem = detail::spans_equal_problem(expected, actual);
    if (!problem.empty())
        detail::record_failure(message + ": " + problem, loc);
}

// Element-wise |actual - expected| within the tolerance; works for real and complex elements.
template <typename SE, typename SA>
void assert_spans_near(const std::string& message, const SE& expected, const SA& actual, double tolerance,
                       Tolerance kind = Tolerance::ABSOLUTE, TestLocation loc = TestLocation::here()) {
    detail::count_check();
    const std::string problem = detail::spans_near_problem(expected, actual, tolerance, kind);
    if (!problem.empty())
        detail::raise_failure(message + ": " + problem, loc);
}
template <typename SE, typename SA>
void expect_spans_near(const std::string& message, const SE& expected, const SA& actual, double tolerance,
                       Tolerance kind = Tolerance::ABSOLUTE, TestLocation loc = TestLocation::here()) {
    detail::count_check();
    const std::string problem = detail::spans_near_problem(expected, actual, tolerance, kind);
    if (!problem.empty())
        detail::record_failure(message + ": " + problem, loc);
}

// Bit identity of two spans (byte comparison of their storage), for the kernel comparison tests.
template <typename SE, typename SA> void assert_bits_equal(const std::string& message, const SE& expected,
                                                           const SA& actual, TestLocation loc = TestLocation::here()) {
    detail::count_check();
    const std::string problem =
        detail::bytes_problem(expected.data(), sizeof(expected[0]) * static_cast<size_t>(expected.size()),
                              actual.data(), sizeof(actual[0]) * static_cast<size_t>(actual.size()));
    if (!problem.empty())
        detail::raise_failure(message + ": " + problem, loc);
}
template <typename SE, typename SA> void expect_bits_equal(const std::string& message, const SE& expected,
                                                           const SA& actual, TestLocation loc = TestLocation::here()) {
    detail::count_check();
    const std::string problem =
        detail::bytes_problem(expected.data(), sizeof(expected[0]) * static_cast<size_t>(expected.size()),
                              actual.data(), sizeof(actual[0]) * static_cast<size_t>(actual.size()));
    if (!problem.empty())
        detail::record_failure(message + ": " + problem, loc);
}

// ---- ErrorOr results (anything with is_error(), error(), release_value())

// Unwraps a result or ends the test with the error's message. Always hard: without a value there is nothing to go on
// with.
template <typename R> auto assert_ok(const std::string& message, R&& result,
                                     TestLocation loc = TestLocation::here()) -> decltype(result.release_value()) {
    detail::count_check();
    if (result.is_error())
        detail::raise_failure(message + ": expected a value, actual the error \"" + detail::error_text(result) + "\"",
                              loc);
    return result.release_value();
}

// For results without a value (ErrorOr<void>) or when the value is not needed.
template <typename R>
void assert_no_error(const std::string& message, const R& result, TestLocation loc = TestLocation::here()) {
    detail::count_check();
    if (result.is_error())
        detail::raise_failure(message + ": expected no error, actual \"" + detail::error_text(result) + "\"", loc);
}
template <typename R>
void expect_no_error(const std::string& message, const R& result, TestLocation loc = TestLocation::here()) {
    detail::count_check();
    if (result.is_error())
        detail::record_failure(message + ": expected no error, actual \"" + detail::error_text(result) + "\"", loc);
}

// The result is an error with the given code.
template <typename C, typename R> void assert_error(const std::string& message, C expected_code, const R& result,
                                                    TestLocation loc = TestLocation::here()) {
    detail::count_check();
    if (!result.is_error())
        detail::raise_failure(
            message + ": expected the error code " + detail::code_text(expected_code) + ", actual a value", loc);
    if (result.error().code() != expected_code)
        detail::raise_failure(message + ": expected the error code " + detail::code_text(expected_code) + ", actual " +
                                  detail::code_text(result.error().code()) + " (\"" + detail::error_text(result) +
                                  "\")",
                              loc);
}
template <typename C, typename R> void expect_error(const std::string& message, C expected_code, const R& result,
                                                    TestLocation loc = TestLocation::here()) {
    detail::count_check();
    if (!result.is_error())
        detail::record_failure(
            message + ": expected the error code " + detail::code_text(expected_code) + ", actual a value", loc);
    else if (result.error().code() != expected_code)
        detail::record_failure(message + ": expected the error code " + detail::code_text(expected_code) + ", actual " +
                                   detail::code_text(result.error().code()) + " (\"" + detail::error_text(result) +
                                   "\")",
                               loc);
}

// ---- aborts (death tests)

// Runs `body` in a child process and passes when the child is ended by SIGABRT (a module assertion, fatal(), an
// unchecked ErrorOr). Works with and without --isolate; the child's stderr is not shown.
void assert_aborts(const std::string& message, const std::function<void()>& body,
                   TestLocation loc = TestLocation::here());
// As above, and the child's stderr must contain `expected_text` (a substring of the fatal() / MODULE_ASSERT message of the site under
// test): a different abort fails the test, showing the expected text and the (shortened) actual stderr.
void assert_aborts(const std::string& message, const std::string& expected_text, const std::function<void()>& body,
                   TestLocation loc = TestLocation::here());

}   // namespace test_framework

#endif

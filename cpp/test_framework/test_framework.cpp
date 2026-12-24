// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
//
// Reference implementation of the test runner of cpp-style-guide.md section 9.3. See test_framework.h.
#include "test_framework.h"

#include <cerrno>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <exception>
#include <map>
#include <mutex>
#include <set>

#include <fcntl.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>

namespace test_framework {

// ---------------------------------------------------------------- tests and suites

Test::Test(std::string suite, std::string name, TestLocation location, std::function<void()> body)
    : m_suite(std::move(suite)), m_name(std::move(name)), m_location(location), m_body(std::move(body)) {}

Test& Test::tag(std::string name) {
    if (!has_tag(name))
        m_tags.push_back(std::move(name));
    return *this;
}

bool Test::has_tag(const std::string& name) const {
    for (const std::string& t : m_tags)
        if (t == name)
            return true;
    return false;
}

Test& Tester::operator()(std::string name, std::function<void()> body, TestLocation location) {
    m_tests.emplace_back(m_suite, std::move(name), location, std::move(body));
    return m_tests.back();
}

namespace {
// Built on first use, so suites in other translation units may register in any order during static initialisation.
std::vector<const Tester*>& registry() {
    static std::vector<const Tester*> suites;
    return suites;
}
}   // namespace

TestSuite::TestSuite(std::string suite, const std::function<void(Tester&)>& declare) : m_tester(std::move(suite)) {
    declare(m_tester);
    registry().push_back(&m_tester);
}

// ---------------------------------------------------------------- the current-test record

namespace {
struct RecordedFailure {
    std::string message;
    std::string location;   // "file:line", a copy: the record may travel through a pipe (--isolate)
};

struct Record {
    long checks = 0;
    std::vector<RecordedFailure> failures;
};

// One process-wide record of the test (or suite hook) that is running, guarded by a mutex so that worker threads of a
// BurstTransceiver test may use expect_*. Null when nothing runs: a check then aborts.
std::mutex g_record_mutex;
Record* g_record = nullptr;

void set_record(Record* record) {
    std::lock_guard<std::mutex> lock(g_record_mutex);
    g_record = record;
}

[[noreturn]] void no_test_running() {
    std::fprintf(stderr, "test_framework: a check ran while no test was running (in a suite lambda during static "
                         "initialisation, or in a thread that outlived its test)\n");
    std::abort();
}

void add_failure(Record& record, const std::string& message, TestLocation location) {
    record.failures.push_back(RecordedFailure{message, location.to_string()});
}
}   // namespace

namespace detail {
void count_check() {
    std::lock_guard<std::mutex> lock(g_record_mutex);
    if (!g_record)
        no_test_running();
    g_record->checks++;
}

void record_failure(const std::string& message, TestLocation location) {
    std::lock_guard<std::mutex> lock(g_record_mutex);
    if (!g_record)
        no_test_running();
    add_failure(*g_record, message, location);
}

void raise_failure(const std::string& message, TestLocation location) {
    record_failure(message, location);
    throw TestFailure{message, location};   // already recorded; the runner only ends the test
}

std::string near_message(const std::string& message, double expected, double actual, double tolerance, Tolerance kind) {
    std::ostringstream s;
    s.precision(9);
    s << message << ": expected " << expected << ", actual " << actual << " (difference "
      << std::fabs(actual - expected) << ", tolerance " << tolerance << (kind == Tolerance::RELATIVE ? " relative" : "")
      << ")";
    return s.str();
}

std::string bytes_problem(const void* expected, size_t expected_bytes, const void* actual, size_t actual_bytes) {
    if (expected_bytes != actual_bytes)
        return "expected " + std::to_string(expected_bytes) + " bytes, actual " + std::to_string(actual_bytes);
    const auto* e = static_cast<const uint8_t*>(expected);
    const auto* a = static_cast<const uint8_t*>(actual);
    size_t mismatches = 0, first = 0;
    for (size_t i = 0; i < expected_bytes; i++)
        if (e[i] != a[i] && mismatches++ == 0)
            first = i;
    if (mismatches == 0)
        return "";
    char hex[64];
    std::snprintf(hex, sizeof hex, "expected 0x%02x, actual 0x%02x", e[first], a[first]);
    return std::to_string(mismatches) + " of " + std::to_string(expected_bytes) + " bytes differ; first at byte " +
           std::to_string(first) + ": " + hex;
}
}   // namespace detail

// ---------------------------------------------------------------- options

namespace {
struct Options {
    bool list = false;
    bool isolate = false;
    std::vector<std::string> suites;           // --suite
    std::vector<std::string> tests;            // --test S/name
    std::vector<std::string> only;             // --only TAG
    std::vector<std::string> skips;            // --skip S, S/name or TAG
    std::vector<std::string> skipped_tags;     // run_tests(..., skipped_tags): skipped in every run of this program
    std::map<std::string, std::string> data;   // --data-NAME=VALUE
};

Options g_options;

const char* const USAGE = "options:\n"
                          "  --list                 print the selected tests with their tags and exit; a test a tag skips is marked (skipped)\n"
                          "  --suite S              run the suite S (repeatable)\n"
                          "  --test S/name          run one test (repeatable)\n"
                          "  --only TAG             run only tests with this tag (repeatable: any of the tags)\n"
                          "  --skip S | S/name | TAG  leave out a suite, a test or the tests with a tag (repeatable)\n"
                          "  --isolate              run every test in its own child process\n"
                          "  --data-NAME=VALUE      an option for the tests, read as test_option(\"NAME\")\n"
                          "  --help                 this text\n";

// Returns false (after printing why) on a usage error.
bool parse_options(int argc, char** argv, Options& options, bool& help) {
    for (int i = 1; i < argc; i++) {
        const std::string arg = argv[i];
        auto value = [&](std::vector<std::string>& into) {
            if (i + 1 >= argc) {
                std::fprintf(stderr, "%s needs a value\n", arg.c_str());
                return false;
            }
            into.push_back(argv[++i]);
            return true;
        };
        if (arg == "--help") {
            help = true;
        } else if (arg == "--list") {
            options.list = true;
        } else if (arg == "--isolate") {
            options.isolate = true;
        } else if (arg == "--suite") {
            if (!value(options.suites))
                return false;
        } else if (arg == "--test") {
            if (!value(options.tests))
                return false;
        } else if (arg == "--only") {
            if (!value(options.only))
                return false;
        } else if (arg == "--skip") {
            if (!value(options.skips))
                return false;
        } else if (arg.compare(0, 7, "--data-") == 0) {
            const size_t eq = arg.find('=');
            if (eq == std::string::npos || eq == 7) {
                std::fprintf(stderr, "write test options as --data-NAME=VALUE: %s\n", arg.c_str());
                return false;
            }
            options.data[arg.substr(7, eq - 7)] = arg.substr(eq + 1);
        } else {
            std::fprintf(stderr, "unknown option: %s\n", arg.c_str());
            return false;
        }
    }
    return true;
}

bool contains(const std::vector<std::string>& list, const std::string& item) {
    for (const std::string& entry : list)
        if (entry == item)
            return true;
    return false;
}

// Why a test does not run (or RUN). A test skipped by a tag gets a SKIP line in the output: it is a test this program
// or this run excludes on purpose. A test outside the selection (--suite, --test, --only, --skip S) is only counted.
struct Selection {
    bool run;
    std::string skip_tag;   // set when a tag skipped the test
};

Selection select_test(const Test& test, const Options& options) {
    const std::string full = test.full_name();
    if (contains(options.skips, test.suite()) || contains(options.skips, full))
        return Selection{false, ""};
    if (!options.suites.empty() || !options.tests.empty())
        if (!contains(options.suites, test.suite()) && !contains(options.tests, full))
            return Selection{false, ""};
    if (!options.only.empty()) {
        bool tagged = false;
        for (const std::string& t : options.only)
            tagged = tagged || test.has_tag(t);
        if (!tagged)
            return Selection{false, ""};
    }
    // Selected: a skipped tag still leaves it out, with a SKIP line.
    for (const std::string& t : test.tags())
        if (contains(options.skipped_tags, t) || contains(options.skips, t))
            return Selection{false, t};
    return Selection{true, ""};
}

// Start-up checks: unique suite names and full names, and every name on the command line exists (a typo would silently
// select nothing).
bool check_names(const Options& options) {
    std::set<std::string> suites, tests, tags;
    bool ok = true;
    for (const Tester* tester : registry()) {
        if (!suites.insert(tester->suite()).second) {
            const TestLocation where =
                tester->tests().empty() ? TestLocation{"?", 0} : tester->tests().front().location();
            std::fprintf(stderr, "%s: duplicate suite name %s\n", where.to_string().c_str(), tester->suite().c_str());
            ok = false;
        }
        for (const Test& test : tester->tests()) {
            if (!tests.insert(test.full_name()).second) {
                std::fprintf(stderr, "%s: duplicate test name %s\n", test.location().to_string().c_str(),
                             test.full_name().c_str());
                ok = false;
            }
            for (const std::string& t : test.tags()) {
                if (t.empty() || t.find('/') != std::string::npos) {
                    std::fprintf(stderr, "%s: tag \"%s\" of %s: a tag is a non-empty word without '/'\n",
                                 test.location().to_string().c_str(), t.c_str(), test.full_name().c_str());
                    ok = false;
                }
                tags.insert(t);
            }
        }
    }
    for (const std::string& t : tags)
        if (suites.count(t)) {
            std::fprintf(stderr, "\"%s\" is both a suite and a tag: --skip could not tell them apart\n", t.c_str());
            ok = false;
        }
    for (const std::string& t : options.only)
        if (!tags.count(t)) {
            std::fprintf(stderr, "--only %s: no test has this tag\n", t.c_str());
            ok = false;
        }
    for (const std::string& name : options.suites)
        if (!suites.count(name)) {
            std::fprintf(stderr, "--suite %s: no such suite\n", name.c_str());
            ok = false;
        }
    for (const std::string& t : options.tests)
        if (!tests.count(t)) {
            std::fprintf(stderr, "--test %s: no such test\n", t.c_str());
            ok = false;
        }
    for (const std::string& s : options.skips)
        if (!suites.count(s) && !tests.count(s) && !tags.count(s)) {
            std::fprintf(stderr, "--skip %s: no such suite, test or tag\n", s.c_str());
            ok = false;
        }
    return ok;
}
}   // namespace

std::optional<std::string> test_option(const std::string& name) {
    auto it = g_options.data.find(name);
    if (it == g_options.data.end())
        return std::nullopt;
    return it->second;
}

bool isolated() {
    return g_options.isolate;
}

// ---------------------------------------------------------------- running

namespace {
// Runs `step` with `record` as the current record. A TestFailure is already recorded; other exceptions are recorded
// here at `where`. Returns false when the step ended early.
bool run_step(Record& record, const std::function<void()>& step, TestLocation where, const char* what) {
    set_record(&record);
    bool completed = true;
    try {
        step();
    } catch (const TestFailure&) {
        completed = false;
    } catch (const std::exception& e) {
        add_failure(record, std::string(what) + " threw an exception: " + e.what(), where);
        completed = false;
    } catch (...) {
        add_failure(record, std::string(what) + " threw an unknown exception", where);
        completed = false;
    }
    set_record(nullptr);
    return completed;
}

// One test with its before_each / after_each hooks, in this process.
Record run_one(const Tester& tester, const Test& test) {
    Record record;
    bool ready = true;
    if (tester.before_each_hook())
        ready = run_step(record, [&] { tester.before_each_hook()(test); }, test.location(), "before_each");
    if (ready)
        run_step(record, [&] { test.run(); }, test.location(), "the test");
    if (tester.after_each_hook())
        run_step(record, [&] { tester.after_each_hook()(test); }, test.location(), "after_each");
    return record;
}

// ---- the record through a pipe (--isolate): "checks count\n", then per failure "location_length message_length\n"
// followed by the location and the message

bool write_all(int fd, const std::string& data) {
    size_t done = 0;
    while (done < data.size()) {
        const ssize_t n = write(fd, data.data() + done, data.size() - done);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            return false;
        done += static_cast<size_t>(n);
    }
    return true;
}

std::string encode(const Record& record) {
    std::string out = std::to_string(record.checks) + " " + std::to_string(record.failures.size()) + "\n";
    for (const RecordedFailure& f : record.failures)
        out +=
            std::to_string(f.location.size()) + " " + std::to_string(f.message.size()) + "\n" + f.location + f.message;
    return out;
}

bool decode(const std::string& in, Record& record) {
    size_t pos = 0;
    auto number = [&](long& value) {
        const size_t end = in.find_first_of(" \n", pos);
        if (end == std::string::npos)
            return false;
        value = std::strtol(in.c_str() + pos, nullptr, 10);
        pos = end + 1;
        return true;
    };
    long count = 0;
    if (!number(record.checks) || !number(count))
        return false;
    for (long i = 0; i < count; i++) {
        long location_length = 0, message_length = 0;
        if (!number(location_length) || !number(message_length))
            return false;
        if (pos + static_cast<size_t>(location_length + message_length) > in.size())
            return false;
        RecordedFailure f;
        f.location = in.substr(pos, static_cast<size_t>(location_length));
        f.message = in.substr(pos + static_cast<size_t>(location_length), static_cast<size_t>(message_length));
        pos += static_cast<size_t>(location_length + message_length);
        record.failures.push_back(std::move(f));
    }
    return true;
}

std::string signal_text(int sig) {
    const char* name = sig == SIGABRT   ? "SIGABRT"
                       : sig == SIGSEGV ? "SIGSEGV"
                       : sig == SIGFPE  ? "SIGFPE"
                       : sig == SIGBUS  ? "SIGBUS"
                       : sig == SIGILL  ? "SIGILL"
                                        : nullptr;
    return name ? std::string(name) : "signal " + std::to_string(sig);
}

// One test in a child process; the child sends its record through a pipe. An abort or crash becomes a failure.
Record run_one_isolated(const Tester& tester, const Test& test) {
    Record record;
    int fds[2];
    std::fflush(stdout);
    std::fflush(stderr);
    if (pipe(fds) != 0) {
        add_failure(record, "--isolate: pipe() failed", test.location());
        return record;
    }
    const pid_t child = fork();
    if (child < 0) {
        close(fds[0]);
        close(fds[1]);
        add_failure(record, "--isolate: fork() failed", test.location());
        return record;
    }
    if (child == 0) {
        close(fds[0]);
        const Record result = run_one(tester, test);
        const bool sent = write_all(fds[1], encode(result));
        close(fds[1]);
        std::fflush(stdout);
        _exit(sent ? 0 : 3);
    }
    close(fds[1]);
    std::string received;
    char buffer[4096];
    for (;;) {
        const ssize_t n = read(fds[0], buffer, sizeof buffer);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            break;
        received.append(buffer, static_cast<size_t>(n));
    }
    close(fds[0]);
    int status = 0;
    while (waitpid(child, &status, 0) < 0 && errno == EINTR) {}
    if (WIFSIGNALED(status)) {
        add_failure(record, "ended by " + signal_text(WTERMSIG(status)), test.location());
    } else if (!WIFEXITED(status) || WEXITSTATUS(status) != 0 || !decode(received, record)) {
        record = Record{};
        add_failure(record,
                    "the test process exited without sending its record (status " +
                        std::to_string(WIFEXITED(status) ? WEXITSTATUS(status) : -1) + ")",
                    test.location());
    }
    return record;
}

void print_result(const std::string& name, const Record& record) {
    std::printf("%s %s (%ld check%s)\n", record.failures.empty() ? "PASS" : "FAIL", name.c_str(), record.checks,
                record.checks == 1 ? "" : "s");
    for (const RecordedFailure& f : record.failures)
        std::printf("    %s: %s\n", f.location.c_str(), f.message.c_str());
}

// " [debug, slow]" for --list, empty without tags.
std::string tag_text(const Test& test) {
    std::string text;
    for (const std::string& t : test.tags())
        text += (text.empty() ? " [" : ", ") + t;
    return text.empty() ? text : text + "]";
}

void report_skip(const Test& test, const Selection& selection, long& skipped) {
    skipped++;
    if (!selection.skip_tag.empty())
        std::printf("SKIP %s (tag %s)\n", test.full_name().c_str(), selection.skip_tag.c_str());
}

std::string first_message(const Record& record) {
    return record.failures.empty() ? std::string() : record.failures.front().message;
}
}   // namespace

int run_tests(int argc, char** argv, const std::vector<std::string>& skipped_tags) {
    g_options.skipped_tags = skipped_tags;
    bool help = false;
    if (!parse_options(argc, argv, g_options, help)) {
        std::fputs(USAGE, stderr);
        return 1;
    }
    if (help) {
        std::fputs(USAGE, stdout);
        return 0;
    }
    if (!check_names(g_options))
        return 1;

    long passed = 0, failed = 0, skipped = 0, checks = 0;
    for (const Tester* tester : registry()) {
        std::vector<Selection> selection;
        std::vector<const Test*> chosen;
        for (const Test& test : tester->tests()) {
            selection.push_back(select_test(test, g_options));
            if (selection.back().run)
                chosen.push_back(&test);
        }
        if (g_options.list) {
            // A test a tag skips is listed too, marked "(skipped)": the list is the same in every build of a family.
            for (size_t i = 0; i < selection.size(); i++) {
                const Test& test = tester->tests()[i];
                if (selection[i].run)
                    std::printf("%s%s\n", test.full_name().c_str(), tag_text(test).c_str());
                else if (!selection[i].skip_tag.empty())
                    std::printf("%s%s (skipped)\n", test.full_name().c_str(), tag_text(test).c_str());
            }
            continue;
        }
        if (chosen.empty()) {   // no hooks for a suite of which nothing runs
            for (size_t i = 0; i < selection.size(); i++)
                report_skip(tester->tests()[i], selection[i], skipped);
            continue;
        }

        // before: in this process also with --isolate, so that the state it creates reaches the children.
        Record before;
        const TestLocation suite_location = chosen.front()->location();
        if (tester->before_hook())
            run_step(before, tester->before_hook(), suite_location, "before");
        checks += before.checks;

        for (size_t i = 0; i < selection.size(); i++) {
            const Test* test = &tester->tests()[i];
            if (!selection[i].run) {
                report_skip(*test, selection[i], skipped);
                continue;
            }
            Record record;
            if (!before.failures.empty())
                record.failures.push_back(
                    RecordedFailure{"before failed: " + first_message(before), before.failures.front().location});
            else
                record = g_options.isolate ? run_one_isolated(*tester, *test) : run_one(*tester, *test);
            print_result(test->full_name(), record);
            checks += record.checks;
            (record.failures.empty() ? passed : failed)++;
        }

        // after: runs also when tests (or before) failed; its own failures are reported as a line of the suite.
        if (tester->after_hook()) {
            Record after;
            run_step(after, tester->after_hook(), suite_location, "after");
            checks += after.checks;
            if (!after.failures.empty()) {
                print_result(tester->suite() + " (after)", after);
                failed++;
            }
        }
    }
    if (g_options.list)
        return 0;

    std::printf("\n%ld passed, %ld failed, %ld skipped, %ld check%s\n", passed, failed, skipped, checks,
                checks == 1 ? "" : "s");
    if (passed + failed == 0) {
        std::printf("no tests ran\n");
        return 1;
    }
    return failed == 0 ? 0 : 1;
}

// ---------------------------------------------------------------- assert_aborts

namespace {

// The child of assert_aborts: runs the body with stderr on the pipe; never returns.
[[noreturn]] void run_abort_child(const std::function<void()>& body, int write_fd) {
    dup2(write_fd, STDERR_FILENO);
    close(write_fd);
    rlimit no_core{0, 0};
    setrlimit(RLIMIT_CORE, &no_core);
    try {
        body();
    } catch (...) {
        _exit(4);   // a check in the body failed: not an abort
    }
    _exit(0);
}

std::string shortened(const std::string& text) {
    constexpr size_t limit = 400;
    std::string t = text.size() > limit ? text.substr(0, limit) + "... (" + std::to_string(text.size()) + " bytes)" : text;
    return t.empty() ? "<empty>" : "\"" + t + "\"";
}

// Common part: expected_text == nullptr means "any abort".
void abort_check(const std::string& message, const std::function<void()>& body, const std::string* expected_text,
                 TestLocation loc) {
    detail::count_check();
    std::fflush(stdout);
    std::fflush(stderr);
    int fds[2];
    if (pipe(fds) != 0)
        detail::raise_failure(message + ": pipe() failed", loc);
    const pid_t child = fork();
    if (child < 0) {
        close(fds[0]);
        close(fds[1]);
        detail::raise_failure(message + ": fork() failed", loc);
    }
    if (child == 0) {
        close(fds[0]);
        run_abort_child(body, fds[1]);
    }
    close(fds[1]);
    std::string captured;   // the child's stderr, read until the child closes it (kept up to 64 KiB, the pipe is drained)
    char buffer[4096];
    for (;;) {
        const ssize_t n = read(fds[0], buffer, sizeof buffer);
        if (n > 0) {
            if (captured.size() < 65536)
                captured.append(buffer, static_cast<size_t>(n));
        } else if (n < 0 && errno == EINTR) {
            continue;
        } else {
            break;
        }
    }
    close(fds[0]);
    int status = 0;
    while (waitpid(child, &status, 0) < 0 && errno == EINTR) {}
    if (WIFSIGNALED(status) && WTERMSIG(status) == SIGABRT) {
        if (expected_text == nullptr || captured.find(*expected_text) != std::string::npos)
            return;
        detail::raise_failure(message + ": aborted, but the message does not contain the expected text " +
                                  shortened(*expected_text) + "; actual stderr " + shortened(captured),
                              loc);
    }
    if (WIFSIGNALED(status))
        detail::raise_failure(message + ": expected an abort, actual " + signal_text(WTERMSIG(status)), loc);
    if (WIFEXITED(status) && WEXITSTATUS(status) == 4)
        detail::raise_failure(message + ": expected an abort, actual a failed check or an exception", loc);
    detail::raise_failure(message + ": expected an abort, actual a normal return", loc);
}

}   // namespace

void assert_aborts(const std::string& message, const std::function<void()>& body, TestLocation loc) {
    abort_check(message, body, nullptr, loc);
}

void assert_aborts(const std::string& message, const std::string& expected_text, const std::function<void()>& body,
                   TestLocation loc) {
    abort_check(message, body, &expected_text, loc);
}

}   // namespace test_framework

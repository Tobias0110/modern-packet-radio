// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// must(result): the checked unwrap of an ErrorOr for the tests (until update 71 replaces it there with assert_ok) and for the tools of cpp/tools/
// (task 0081 item B4: ErrorOr must be checked before any access, so `create(n).release_value()` aborts in debug builds). It checks the result,
// prints the error's message with the caller's position and aborts on an error, else moves the value out. Test and tool code only (it uses the
// compiler builtins for the position, as the test framework does).
#ifndef MODEM_TESTS_MUST_H
#define MODEM_TESTS_MUST_H

#include <cstdio>
#include <cstdlib>
#include <utility>

#include "base/error_or.h"

template <typename T> T must(modem::ErrorOr<T>&& result, const char* file = __builtin_FILE(), int line = __builtin_LINE()) {
    if (result.is_error()) {
        modem::String text = result.error().message();
        std::fprintf(stderr, "%s:%d: must: %s\n", file, line, text.chars());
        std::abort();
    }
    return result.release_value();
}

inline void must(modem::ErrorOr<void>&& result, const char* file = __builtin_FILE(), int line = __builtin_LINE()) {
    if (result.is_error()) {
        modem::String text = result.error().message();
        std::fprintf(stderr, "%s:%d: must: %s\n", file, line, text.chars());
        std::abort();
    }
}

#endif

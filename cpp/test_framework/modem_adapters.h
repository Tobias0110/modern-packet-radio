// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The project's adapters of the test framework (task 0081 item B5; cpp-style-guide.md 9.3, the reference implementation's README "Connecting it
// to the project's types"). Test code only: included by the test files after test_framework.h, never by library code.
//   error_text(result): the framework's default already calls result.error().message().chars() (Error::message() of style guide 4.2).
//   describe_code(ErrorCode): the name from the generated table (cpp/generated/error_codes.h), found by argument-dependent lookup.
//   describe(String): the text in quotes, for failure messages of checks on modem::String.
//   describe of the closed integer types (Id, SampleIndex, SampleCount: the plain number) and of Callsign (the eight bytes in quotes), so that
//   assert_equals / expect_equals compare them as they are (task 0095 E).
#ifndef MODEM_TEST_FRAMEWORK_MODEM_ADAPTERS_H
#define MODEM_TEST_FRAMEWORK_MODEM_ADAPTERS_H

#include <string>

#include "base/closed_types.h"
#include "base/string.h"
#include "error_codes.h"
#include "frame/callsign.h"

namespace modem {

inline std::string describe_code(ErrorCode code) {
    return error_code_name(code);
}

inline std::string describe(const String& text) {
    return "\"" + std::string(text.chars(), static_cast<size_t>(text.length())) + "\"";
}

template <typename Tag, typename Rep> std::string describe(const Id<Tag, Rep>& id) {
    return std::to_string(static_cast<uint64_t>(id.value()));
}

template <typename Clock> std::string describe(const SampleIndex<Clock>& position) {
    return std::to_string(position.index());
}

template <typename Clock> std::string describe(const SampleCount<Clock>& count) {
    return std::to_string(count.count()) + " samples";
}

inline std::string describe(const Callsign& call) {
    return "\"" + std::string(reinterpret_cast<const char*>(call.bytes), CALLSIGN_FIELD_LEN) + "\"";
}

}  // namespace modem

#endif

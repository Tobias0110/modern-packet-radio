// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
//
// Stand-ins for the project's String, Error, ErrorCode and ErrorOr (style guide 4 and 5), only as far as the example
// tests need them. The real types live in the library; the framework reaches them through is_error(), error(),
// release_value(), Error::code() and Error::message().chars().
#ifndef EXAMPLE_TYPES_H
#define EXAMPLE_TYPES_H

#include <cstdint>
#include <cstdlib>
#include <string>
#include <utility>

namespace example {

enum class ErrorCode : uint16_t { INVALID_ARGUMENT = 1, OUT_OF_MEMORY = 2 };

// The generated name table of the real ErrorCode; the test framework finds this function by argument-dependent lookup.
inline std::string describe_code(ErrorCode code) {
    switch (code) {
    case ErrorCode::INVALID_ARGUMENT:
        return "INVALID_ARGUMENT";
    case ErrorCode::OUT_OF_MEMORY:
        return "OUT_OF_MEMORY";
    }
    return "#" + std::to_string(static_cast<int>(code));
}

struct String {
    std::string text;
    const char* chars() const { return text.c_str(); }
};

class Error {
public:
    Error(ErrorCode code, std::string message) : m_code(code), m_message(std::move(message)) {}
    ErrorCode code() const { return m_code; }
    String message() const { return String{m_message}; }

private:
    ErrorCode m_code;
    std::string m_message;
};

template <typename T> class ErrorOr {
public:
    ErrorOr(T value) : m_error(ErrorCode::INVALID_ARGUMENT, ""), m_value(std::move(value)), m_is_error(false) {}
    ErrorOr(Error error) : m_error(std::move(error)), m_value(), m_is_error(true) {}
    bool is_error() const { return m_is_error; }
    const Error& error() const { return m_error; }
    T release_value() {
        if (m_is_error)
            std::abort();   // the real ErrorOr aborts on any unchecked access
        return std::move(m_value);
    }

private:
    Error m_error;
    T m_value;
    bool m_is_error;
};

// A function under test: a CRC-16/CCITT-FALSE, with an error for an empty input.
inline ErrorOr<uint16_t> crc16(const uint8_t* data, int length) {
    if (length <= 0)
        return Error(ErrorCode::INVALID_ARGUMENT, "crc16 of an empty input");
    uint16_t crc = 0xFFFF;
    for (int i = 0; i < length; i++) {
        crc = static_cast<uint16_t>(crc ^ (data[i] << 8));
        for (int bit = 0; bit < 8; bit++)
            crc = static_cast<uint16_t>((crc & 0x8000) ? (crc << 1) ^ 0x1021 : crc << 1);
    }
    return crc;
}

}   // namespace example

#endif

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// String: immutable, reference counted, NUL-terminated (cpp-style-guide.md 5.3). Single-threaded reference count.
#ifndef MODEM_BASE_STRING_H
#define MODEM_BASE_STRING_H

#include <cstdint>

#include "base/check.h"

namespace modem {

struct StringBlock {      // allocated as one piece: sizeof(StringBlock) + length + 1 bytes
    uint32_t ref_count;
    uint32_t length;      // bytes without the NUL
};                        // the bytes follow the struct: reinterpret_cast<char*>(block + 1)

class String {
public:
    String();                                                       // empty: points at a static "", no block
    static String from_chars(const char* chars, int32_t length);    // copies into a new block
    static String from_c_string(const char* c_string);
    static String format(const char* fmt, ...) __attribute__((format(printf, 1, 2)));
    template <uint32_t N> static String from_literal(const char (&text)[N]) {   // no block, no allocation
        static_assert(N >= 1, "a literal has at least its NUL");
        return String(text, (N - 1) | STATIC_BIT);
    }
    String(const String& other);                                    // shares: ref_count + 1 (nothing for static text)
    String(String&& other);
    String& operator=(const String&) = delete;
    String& operator=(String&&) = delete;
    ~String();

    char operator[](int32_t i) const;                               // debug-checked
    int32_t length() const { return static_cast<int32_t>(m_length_and_static & LENGTH_MASK); }
    bool is_empty() const { return length() == 0; }
    const char* chars() const { return m_chars; }                   // always NUL-terminated
    String clone() const;                                           // a new block of its own (static text stays static): to hand text to another thread
    String substring(int32_t start, int32_t length) const;          // copies into a new block
    bool equals(const String& other) const;

private:
    static constexpr uint32_t STATIC_BIT = 0x80000000u;
    static constexpr uint32_t LENGTH_MASK = 0x7FFFFFFFu;
    String(const char* chars, uint32_t length_and_static) : m_chars(chars), m_length_and_static(length_and_static) {}
    bool is_static() const { return (m_length_and_static & STATIC_BIT) != 0; }
    StringBlock* block() const;

    const char* m_chars;            // the bytes behind the block, or the static text
    uint32_t m_length_and_static;   // bits 0-30: length; bit 31: 1 = static text without a block
};

}  // namespace modem

#endif

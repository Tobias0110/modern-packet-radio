// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "base/string.h"

#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <new>

namespace modem {

namespace {

// Allocates a block for `length` bytes plus the NUL; out of memory aborts (style guide 5.3).
StringBlock* new_block(uint32_t length) {
    void* raw = ::operator new(sizeof(StringBlock) + length + 1, std::nothrow);
    if (raw == nullptr)
        fatal("String: out of memory");
    StringBlock* block = static_cast<StringBlock*>(raw);
    block->ref_count = 1;
    block->length = length;
    return block;
}

char* block_chars(StringBlock* block) { return reinterpret_cast<char*>(block + 1); }

}  // namespace

String::String() : m_chars(""), m_length_and_static(STATIC_BIT) {}

StringBlock* String::block() const { return reinterpret_cast<StringBlock*>(const_cast<char*>(m_chars)) - 1; }

String String::from_chars(const char* chars, int32_t length) {
    MODULE_ASSERT(length >= 0, "String::from_chars with a negative length");
    StringBlock* block = new_block(static_cast<uint32_t>(length));
    char* text = block_chars(block);
    if (length > 0)
        memcpy(text, chars, static_cast<size_t>(length));
    text[length] = '\0';
    return String(text, static_cast<uint32_t>(length));
}

String String::from_c_string(const char* c_string) { return from_chars(c_string, static_cast<int32_t>(strlen(c_string))); }

String String::format(const char* fmt, ...) {
    va_list args;
    va_start(args, fmt);
    va_list copy;
    va_copy(copy, args);
    const int needed = vsnprintf(nullptr, 0, fmt, copy);
    va_end(copy);
    if (needed < 0) {
        va_end(args);
        return from_literal("(format error)");
    }
    StringBlock* block = new_block(static_cast<uint32_t>(needed));
    char* text = block_chars(block);
    vsnprintf(text, static_cast<size_t>(needed) + 1, fmt, args);
    va_end(args);
    return String(text, static_cast<uint32_t>(needed));
}

String::String(const String& other) : m_chars(other.m_chars), m_length_and_static(other.m_length_and_static) {
    if (!is_static())
        block()->ref_count++;
}

String::String(String&& other) : m_chars(other.m_chars), m_length_and_static(other.m_length_and_static) {
    other.m_chars = "";
    other.m_length_and_static = STATIC_BIT;
}

String::~String() {
    if (is_static())
        return;
    StringBlock* b = block();
    b->ref_count--;
    if (b->ref_count == 0)
        ::operator delete(static_cast<void*>(b));
}

char String::operator[](int32_t i) const {
    MODULE_ASSERT(i >= 0 && i < length(), "String index out of range");
    return m_chars[i];
}

// A block referenced only by the clone (the original's block keeps its own count); static text has no block and is returned as it is.
String String::clone() const {
    if (is_static())
        return String(m_chars, m_length_and_static);
    return from_chars(m_chars, length());
}

String String::substring(int32_t start, int32_t count) const {
    MODULE_ASSERT(start >= 0 && count >= 0 && start + count <= length(), "String::substring out of range");
    return from_chars(m_chars + start, count);
}

bool String::equals(const String& other) const {
    return length() == other.length() && memcmp(m_chars, other.m_chars, static_cast<size_t>(length())) == 0;
}

}  // namespace modem

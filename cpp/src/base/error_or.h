// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Error and ErrorOr<T> (cpp-style-guide.md section 4, version 3). Programming errors abort; failures are returned as an Error with a required
// generated ErrorCode (cpp/generated/error_codes.h) and an optional message. Expected outcomes (everything from the air) are status codes in
// the results, never Errors (4.4).
#ifndef MODEM_BASE_ERROR_OR_H
#define MODEM_BASE_ERROR_OR_H

#include <cstdint>
#include <cstdio>
#include <new>
#include <type_traits>
#include <utility>

#include "base/check.h"
#include "base/string.h"
#include "error_codes.h"

namespace modem {

class Error {
public:
    Error(ErrorCode code) : m_message(), m_code(code) {}                                   // code only: no allocation
    Error(ErrorCode code, String message) : m_message(std::move(message)), m_code(code) {}  // code plus a formatted message
    Error(const Error& other) = default;                                                    // shares the message text (String is reference counted)
    Error(Error&& other) = default;
    Error& operator=(const Error&) = delete;
    Error& operator=(Error&&) = delete;

    ErrorCode code() const { return m_code; }
    bool has_message() const { return !m_message.is_empty(); }
    // "NAME: message", or "Error code: NAME" without a message; built on demand (error path: it may allocate)
    String message() const;
    // the same code; the message becomes `context`, a new line, four spaces, "due to: " and the old stored message (style guide 4.2,
    // version 3.1), or `context` alone when there was none. Each further reword puts its context in front (outermost cause first).
    Error reword(String context) const;

private:
    String m_message;   // may be empty
    ErrorCode m_code;   // always set
};

namespace error_or_state {
constexpr uint8_t HAS_VALUE = 0;
constexpr uint8_t HAS_ERROR = 1;
constexpr uint8_t EMPTY = 2;     // released or moved from
}  // namespace error_or_state

// Debug builds (MODULE_DEBUG): value(), release_value() and error() abort unless is_error() or has_value() was called first (also on a temporary:
// `f().value()` always aborts), and the destructor aborts when a held value or error was never checked. A move takes the checked mark over and
// leaves the source EMPTY (moving a checked result keeps it checked; with or without return-value elision the outcome is the same).
template <typename T> class [[nodiscard]] ErrorOr {
public:
    ErrorOr(T&& value) : m_state(error_or_state::HAS_VALUE) { new (m_storage) T(std::move(value)); init_checked(); }
    ErrorOr(const T& value) : m_state(error_or_state::HAS_VALUE) { new (m_storage) T(value); init_checked(); }
    ErrorOr(Error&& error) : m_state(error_or_state::HAS_ERROR) { new (m_storage) Error(std::move(error)); init_checked(); }
    ErrorOr(ErrorOr&& other) : m_state(other.m_state) {
        if (m_state == error_or_state::HAS_VALUE) {
            new (m_storage) T(std::move(*other.value_pointer()));
            other.value_pointer()->~T();
        } else if (m_state == error_or_state::HAS_ERROR) {
            new (m_storage) Error(std::move(*other.error_pointer()));
            other.error_pointer()->~Error();
        }
        other.m_state = error_or_state::EMPTY;
#ifdef MODULE_DEBUG
        m_checked = other.m_checked;
        other.m_checked = true;
#endif
    }
    ErrorOr(const ErrorOr&) = delete;
    ErrorOr& operator=(const ErrorOr&) = delete;
    ErrorOr& operator=(ErrorOr&&) = delete;
    ~ErrorOr() {
#ifdef MODULE_DEBUG
        if (m_state != error_or_state::EMPTY && !m_checked)
            fatal("ErrorOr destroyed without is_error() / has_value()");
#endif
        if (m_state == error_or_state::HAS_VALUE)
            value_pointer()->~T();
        else if (m_state == error_or_state::HAS_ERROR)
            error_pointer()->~Error();
    }

    bool is_error() const { mark_checked(); return m_state == error_or_state::HAS_ERROR; }      // marks the object as checked
    bool has_value() const { mark_checked(); return m_state == error_or_state::HAS_VALUE; }     // marks the object as checked
    const Error& error() const {
        require_checked("error()");
        if (m_state != error_or_state::HAS_ERROR)
            fatal("error() on an ErrorOr without an error");
        return *error_pointer();
    }
    const T& value() const {
        check_value("value()");
        return *value_pointer();
    }
    T release_value() {
        check_value("release_value()");
        T out(std::move(*value_pointer()));
        value_pointer()->~T();
        m_state = error_or_state::EMPTY;
        return out;
    }
    // Moves the error out (style guide 3.8 section 4.3, the twin of release_value): `return x.release_error();` passes it up unchanged into the
    // caller's ErrorOr of any value type, without a copy. Aborts unless HAS_ERROR (all builds) and, in debug builds, unless checked first.
    Error release_error() {
        require_checked("release_error()");
        if (m_state != error_or_state::HAS_ERROR)
            fatal("release_error() on an ErrorOr without an error");
        Error out(std::move(*error_pointer()));
        error_pointer()->~Error();
        m_state = error_or_state::EMPTY;
        return out;
    }

private:
    T* value_pointer() { return reinterpret_cast<T*>(m_storage); }
    const T* value_pointer() const { return reinterpret_cast<const T*>(m_storage); }
    Error* error_pointer() { return reinterpret_cast<Error*>(m_storage); }
    const Error* error_pointer() const { return reinterpret_cast<const Error*>(m_storage); }
    void check_value(const char* what) const {
        require_checked(what);
        if (m_state == error_or_state::HAS_ERROR) {
            String text = error_pointer()->message();
            fprintf(stderr, "%s on an ErrorOr holding the error: %s\n", what, text.chars());
            fatal("value of an ErrorOr holding an error");
        }
        if (m_state == error_or_state::EMPTY)
            fatal("value() after release_value() or a move");
    }
#ifdef MODULE_DEBUG
    void init_checked() { m_checked = false; }
    void mark_checked() const { m_checked = true; }
    void require_checked(const char* what) const {
        if (!m_checked) {
            fprintf(stderr, "%s on an ErrorOr that was not checked with is_error() / has_value()\n", what);
            fatal("unchecked ErrorOr access");
        }
    }
#else
    void init_checked() {}
    void mark_checked() const {}
    void require_checked(const char*) const {}
#endif

    static constexpr size_t STORAGE = sizeof(T) > sizeof(Error) ? sizeof(T) : sizeof(Error);
    alignas(T) alignas(Error) uint8_t m_storage[STORAGE];   // value OR error, created with placement new; never both
    uint8_t m_state;                                        // HAS_VALUE, HAS_ERROR or EMPTY (released or moved from)
#ifdef MODULE_DEBUG
    mutable bool m_checked;
#endif
};

template <> class [[nodiscard]] ErrorOr<void> {
public:
    ErrorOr() : m_state(error_or_state::HAS_VALUE) { init_checked(); }      // implicit success: `return {};`
    ErrorOr(Error&& error) : m_state(error_or_state::HAS_ERROR) { new (m_storage) Error(std::move(error)); init_checked(); }
    ErrorOr(ErrorOr&& other) : m_state(other.m_state) {
        if (m_state == error_or_state::HAS_ERROR) {
            new (m_storage) Error(std::move(*other.error_pointer()));
            other.error_pointer()->~Error();
        }
        other.m_state = error_or_state::EMPTY;
#ifdef MODULE_DEBUG
        m_checked = other.m_checked;
        other.m_checked = true;
#endif
    }
    ErrorOr(const ErrorOr&) = delete;
    ErrorOr& operator=(const ErrorOr&) = delete;
    ErrorOr& operator=(ErrorOr&&) = delete;
    ~ErrorOr() {
#ifdef MODULE_DEBUG
        if (m_state != error_or_state::EMPTY && !m_checked)
            fatal("ErrorOr<void> destroyed without is_error() / has_value()");
#endif
        if (m_state == error_or_state::HAS_ERROR)
            error_pointer()->~Error();
    }

    bool is_error() const { mark_checked(); return m_state == error_or_state::HAS_ERROR; }
    bool has_value() const { mark_checked(); return m_state == error_or_state::HAS_VALUE; }
    const Error& error() const {
#ifdef MODULE_DEBUG
        if (!m_checked) {
            fprintf(stderr, "error() on an ErrorOr<void> that was not checked with is_error() / has_value()\n");
            fatal("unchecked ErrorOr access");
        }
#endif
        if (m_state != error_or_state::HAS_ERROR)
            fatal("error() on an ErrorOr<void> without an error");
        return *error_pointer();
    }
    // Success has no value; this only empties the object, so that TRY treats ErrorOr<T> and ErrorOr<void> alike. Aborts unless HAS_VALUE (all
    // builds) and, in debug builds, unless checked first.
    void release_value() {
        require_checked("release_value()");
        if (m_state != error_or_state::HAS_VALUE)
            fatal("release_value() on an ErrorOr<void> without success");
        m_state = error_or_state::EMPTY;
    }
    // As ErrorOr<T>::release_error().
    Error release_error() {
        require_checked("release_error()");
        if (m_state != error_or_state::HAS_ERROR)
            fatal("release_error() on an ErrorOr<void> without an error");
        Error out(std::move(*error_pointer()));
        error_pointer()->~Error();
        m_state = error_or_state::EMPTY;
        return out;
    }

private:
    Error* error_pointer() { return reinterpret_cast<Error*>(m_storage); }
    const Error* error_pointer() const { return reinterpret_cast<const Error*>(m_storage); }
#ifdef MODULE_DEBUG
    void init_checked() { m_checked = false; }
    void mark_checked() const { m_checked = true; }
    void require_checked(const char* what) const {
        if (!m_checked) {
            fprintf(stderr, "%s on an ErrorOr<void> that was not checked with is_error() / has_value()\n", what);
            fatal("unchecked ErrorOr access");
        }
    }
#else
    void init_checked() {}
    void mark_checked() const {}
    void require_checked(const char*) const {}
#endif

    alignas(Error) uint8_t m_storage[sizeof(Error)];   // the Error, created with placement new when there is one
    uint8_t m_state;
#ifdef MODULE_DEBUG
    mutable bool m_checked;
#endif
};

}  // namespace modem

// TRY(expression) (style guide 3.8 sections 2.1, 2.6, 4.3): evaluates `expression` (an ErrorOr), returns its error from the enclosing function when
// there is one, and otherwise hands out the value (nothing for ErrorOr<void>). A GNU statement expression, marked __extension__ so that the strict
// flags (-Wpedantic) accept it: the one named exception of 2.1. Rules: only in functions that return an ErrorOr; no TRY inside the expression of
// another TRY (the inner try_result_ would shadow the outer one, -Wshadow); not in tests (they use assert_ok); and only where the caller has no
// context to add (4.2): where it has, the explicit form `if (x.is_error()) return x.error().reword(...);` is written instead.
#define TRY(expression)                                   \
    __extension__({                                       \
        auto try_result_ = (expression);                  \
        if (try_result_.is_error())                       \
            return try_result_.release_error();           \
        try_result_.release_value();                      \
    })

#endif

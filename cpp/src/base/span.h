// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Span<T>: non-owning view, a pointer and a length (cpp-style-guide.md 5.2). Index checks in debug builds. constexpr (task 0087 A.5): the constexpr count
// functions of base/frame_geometry.h take their pattern tables as spans.
#ifndef MODEM_BASE_SPAN_H
#define MODEM_BASE_SPAN_H

#include <cstddef>
#include <type_traits>

#include "base/check.h"

namespace modem {

template <typename T> class Span {
public:
    constexpr Span() : m_data(nullptr), m_size(0) {}
    constexpr Span(T* data, ptrdiff_t size) : m_data(data), m_size(size) { MODULE_ASSERT(size >= 0, "Span with a negative size"); }

    // Implicit Span<U> -> Span<const U> (style guide 2.5, 5.2): the only conversion, a read-only view of the same elements.
    template <typename U, typename = typename std::enable_if<std::is_same<const U, T>::value && !std::is_same<U, T>::value>::type>
    constexpr Span(const Span<U>& other) : m_data(other.data()), m_size(other.size()) {}

    constexpr T& operator[](ptrdiff_t i) const {
        MODULE_ASSERT(i >= 0 && i < m_size, "Span index out of range");
        return m_data[i];
    }
    constexpr T* data() const { return m_data; }
    constexpr ptrdiff_t size() const { return m_size; }
    constexpr bool is_empty() const { return m_size == 0; }

    constexpr Span slice(ptrdiff_t start, ptrdiff_t count) const {
        MODULE_ASSERT(start >= 0 && count >= 0 && start + count <= m_size, "Span slice out of range");
        return Span(m_data + start, count);
    }

private:
    T* m_data;
    ptrdiff_t m_size;
};

}  // namespace modem

#endif

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Buffer<T>: owning array, allocated once in create(), zero-filled, 64-byte aligned, never resized (cpp-style-guide.md 5.1).
#ifndef MODEM_BASE_BUFFER_H
#define MODEM_BASE_BUFFER_H

#include <cstddef>
#include <cstring>
#include <new>
#include <type_traits>

#include "base/check.h"
#include "base/error_or.h"
#include "base/span.h"

namespace modem {

template <typename T> class Buffer {
    static_assert(std::is_trivially_copyable<T>::value, "Buffer<T> holds trivially copyable types only");

public:
    static constexpr size_t ALIGNMENT = 64;

    static ErrorOr<Buffer<T>> create(ptrdiff_t count) {
        if (count < 0)
            return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("Buffer: negative size %td", count)};
        if (count == 0)
            return Buffer();
        if (static_cast<size_t>(count) > static_cast<size_t>(PTRDIFF_MAX) / sizeof(T))
            return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("Buffer: size %td too large", count)};
        const size_t bytes = static_cast<size_t>(count) * sizeof(T);
        void* raw = ::operator new(bytes, std::align_val_t(ALIGNMENT), std::nothrow);
        if (raw == nullptr)
            return Error{ErrorCode::OUT_OF_MEMORY, String::format("Buffer: out of memory for %zu bytes", bytes)};
        memset(raw, 0, bytes);
        return Buffer(static_cast<T*>(raw), count);
    }

    Buffer() : m_data(nullptr), m_size(0) {}
    Buffer(Buffer&& other) : m_data(other.m_data), m_size(other.m_size) {
        other.m_data = nullptr;
        other.m_size = 0;
    }
    Buffer(const Buffer&) = delete;
    Buffer& operator=(const Buffer&) = delete;
    Buffer& operator=(Buffer&&) = delete;
    ~Buffer() {
        if (m_data != nullptr)
            ::operator delete(static_cast<void*>(m_data), std::align_val_t(ALIGNMENT));
    }

    T& operator[](ptrdiff_t i) {
        MODULE_ASSERT(i >= 0 && i < m_size, "Buffer index out of range");
        return m_data[i];
    }
    const T& operator[](ptrdiff_t i) const {
        MODULE_ASSERT(i >= 0 && i < m_size, "Buffer index out of range");
        return m_data[i];
    }
    T* data() { return m_data; }
    const T* data() const { return m_data; }
    ptrdiff_t size() const { return m_size; }
    Span<T> span() { return Span<T>(m_data, m_size); }
    Span<const T> const_span() const { return Span<const T>(m_data, m_size); }
    Span<T> slice(ptrdiff_t start, ptrdiff_t count) {
        MODULE_ASSERT(start >= 0 && count >= 0 && start + count <= m_size, "Buffer slice out of range");
        return Span<T>(m_data + start, count);
    }
    void fill_zero() {
        if (m_size > 0)
            memset(static_cast<void*>(m_data), 0, static_cast<size_t>(m_size) * sizeof(T));
    }

private:
    Buffer(T* data, ptrdiff_t size) : m_data(data), m_size(size) {}

    T* m_data;
    ptrdiff_t m_size;
};

}  // namespace modem

#endif

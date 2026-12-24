// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// MatrixSpan<T> (non-owning 2-D view) and Matrix<T> (owning, allocated once): row-major with an explicit row stride
// (cpp-style-guide.md 5.5). Shape, views and checked access only; arithmetic lives in free kernel functions.
#ifndef MODEM_BASE_MATRIX_H
#define MODEM_BASE_MATRIX_H

#include <cstddef>
#include <cstring>
#include <type_traits>

#include "base/buffer.h"
#include "base/check.h"
#include "base/error_or.h"
#include "base/span.h"

namespace modem {

// A view of rows x cols elements; element (r, c) is at data[r * row_stride + c]. A view never outlives what it views.
template <typename T> class MatrixSpan {
public:
    MatrixSpan() : m_data(nullptr), m_rows(0), m_cols(0), m_row_stride(0) {}
    MatrixSpan(T* data, ptrdiff_t rows, ptrdiff_t cols, ptrdiff_t row_stride)
        : m_data(data), m_rows(rows), m_cols(cols), m_row_stride(row_stride) {
        MODULE_ASSERT(rows >= 0 && cols >= 0 && row_stride >= cols, "MatrixSpan with a negative size or a stride below the column count");
    }
    // Implicit MatrixSpan<U> -> MatrixSpan<const U> (style guide 2.5); no other conversion.
    template <typename U, typename = typename std::enable_if<std::is_same<const U, T>::value && !std::is_same<U, T>::value>::type>
    MatrixSpan(const MatrixSpan<U>& other) : m_data(other.data()), m_rows(other.rows()), m_cols(other.cols()), m_row_stride(other.row_stride()) {}

    T* data() const { return m_data; }
    ptrdiff_t rows() const { return m_rows; }
    ptrdiff_t cols() const { return m_cols; }
    ptrdiff_t row_stride() const { return m_row_stride; }

    T& at(ptrdiff_t r, ptrdiff_t c) const {
        MODULE_ASSERT(r >= 0 && r < m_rows && c >= 0 && c < m_cols, "MatrixSpan index out of range");
        return m_data[r * m_row_stride + c];
    }
    Span<T> row(ptrdiff_t r) const {
        MODULE_ASSERT(r >= 0 && r < m_rows, "MatrixSpan row out of range");
        return Span<T>(m_data + r * m_row_stride, m_cols);
    }
    MatrixSpan row_block(ptrdiff_t first, ptrdiff_t count) const {
        MODULE_ASSERT(first >= 0 && count >= 0 && first + count <= m_rows, "MatrixSpan row_block out of range");
        return MatrixSpan(m_data + first * m_row_stride, count, m_cols, m_row_stride);
    }
    // The columns first .. first + count - 1 of every row; the row stride stays the one of this view.
    MatrixSpan col_window(ptrdiff_t first, ptrdiff_t count) const {
        MODULE_ASSERT(first >= 0 && count >= 0 && first + count <= m_cols, "MatrixSpan col_window out of range");
        return MatrixSpan(m_data + first, m_rows, count, m_row_stride);
    }
    MatrixSpan sub(ptrdiff_t r0, ptrdiff_t c0, ptrdiff_t nr, ptrdiff_t nc) const {
        MODULE_ASSERT(r0 >= 0 && c0 >= 0 && nr >= 0 && nc >= 0 && r0 + nr <= m_rows && c0 + nc <= m_cols, "MatrixSpan sub out of range");
        return MatrixSpan(m_data + r0 * m_row_stride + c0, nr, nc, m_row_stride);
    }
    bool is_contiguous() const { return m_row_stride == m_cols; }
    Span<T> as_span() const {
        MODULE_ASSERT(is_contiguous(), "MatrixSpan::as_span of a view with padding between the rows");
        return Span<T>(m_data, m_rows * m_cols);
    }
    void fill_zero() const {
        for (ptrdiff_t r = 0; r < m_rows; r++)
            if (m_cols > 0)
                memset(static_cast<void*>(m_data + r * m_row_stride), 0, static_cast<size_t>(m_cols) * sizeof(T));
    }

private:
    T* m_data;
    ptrdiff_t m_rows;
    ptrdiff_t m_cols;
    ptrdiff_t m_row_stride;
};

// Owning rows x cols matrix, contiguous (row stride = cols), zero-filled, 64-byte aligned, never resized, move-only.
template <typename T> class Matrix {
public:
    static ErrorOr<Matrix<T>> create(ptrdiff_t rows, ptrdiff_t cols) {
        if (rows < 0 || cols < 0)
            return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("Matrix: negative shape %td x %td", rows, cols)};
        if (cols != 0 && rows > PTRDIFF_MAX / cols)
            return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("Matrix: shape %td x %td too large", rows, cols)};
        auto buffer = TRY(Buffer<T>::create(rows * cols));
        return Matrix(std::move(buffer), rows, cols);
    }

    Matrix() : m_rows(0), m_cols(0) {}
    Matrix(Matrix&& other) : m_buffer(static_cast<Buffer<T>&&>(other.m_buffer)), m_rows(other.m_rows), m_cols(other.m_cols) {
        other.m_rows = 0;
        other.m_cols = 0;
    }
    Matrix(const Matrix&) = delete;
    Matrix& operator=(const Matrix&) = delete;
    Matrix& operator=(Matrix&&) = delete;

    ptrdiff_t rows() const { return m_rows; }
    ptrdiff_t cols() const { return m_cols; }
    T& at(ptrdiff_t r, ptrdiff_t c) {
        MODULE_ASSERT(r >= 0 && r < m_rows && c >= 0 && c < m_cols, "Matrix index out of range");
        return m_buffer.data()[r * m_cols + c];
    }
    const T& at(ptrdiff_t r, ptrdiff_t c) const {
        MODULE_ASSERT(r >= 0 && r < m_rows && c >= 0 && c < m_cols, "Matrix index out of range");
        return m_buffer.data()[r * m_cols + c];
    }
    Span<T> row(ptrdiff_t r) {
        MODULE_ASSERT(r >= 0 && r < m_rows, "Matrix row out of range");
        return Span<T>(m_buffer.data() + r * m_cols, m_cols);
    }
    MatrixSpan<T> view() { return MatrixSpan<T>(m_buffer.data(), m_rows, m_cols, m_cols); }
    MatrixSpan<const T> const_view() const { return MatrixSpan<const T>(m_buffer.data(), m_rows, m_cols, m_cols); }

private:
    Matrix(Buffer<T>&& buffer, ptrdiff_t rows, ptrdiff_t cols) : m_buffer(static_cast<Buffer<T>&&>(buffer)), m_rows(rows), m_cols(cols) {}

    Buffer<T> m_buffer;
    ptrdiff_t m_rows;
    ptrdiff_t m_cols;
};

}  // namespace modem

#endif

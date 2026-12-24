// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Matrix<T> and MatrixSpan<T> (cpp-style-guide.md 5.5).
#include "base/matrix.h"

#include <cstdint>
#include <type_traits>

#include "test_framework.h"

using namespace modem;
using namespace test_framework;

static_assert(std::is_convertible<MatrixSpan<int32_t>, MatrixSpan<const int32_t>>::value, "MatrixSpan<T> converts to MatrixSpan<const T>");
static_assert(!std::is_convertible<MatrixSpan<const int32_t>, MatrixSpan<int32_t>>::value, "MatrixSpan<const T> does not convert to MatrixSpan<T>");
static_assert(!std::is_convertible<MatrixSpan<int32_t>, MatrixSpan<const int64_t>>::value, "no other conversion");
static_assert(!std::is_copy_constructible<Matrix<int32_t>>::value, "Matrix is move-only");

static TestSuite matrix_suite("Matrix", [](Tester& it) {
    it("a view indexes row-major with the row stride, at() and row()[] agree", [] {
        int32_t values[12];
        for (int32_t i = 0; i < 12; i++)
            values[i] = i;
        MatrixSpan<int32_t> m(values, 3, 3, 4);   // 3 x 3 with one padding column
        expect_equals("rows", 3, m.rows());
        expect_equals("cols", 3, m.cols());
        expect_equals("stride", 4, m.row_stride());
        expect_equals("at(1, 2)", 6, m.at(1, 2));
        expect_equals("row(2)[1]", 9, m.row(2)[1]);
        expect_equals("row size", 3, m.row(0).size());
        m.at(2, 0) = 80;
        expect_equals("written through", 80, values[8]);
        expect_true("padding is not contiguous", !m.is_contiguous());
        MatrixSpan<const int32_t> c = m;
        expect_equals("const view", 6, c.at(1, 2));
    });
    it("row_block, col_window and sub are views that keep the stride", [] {
        int32_t values[20];
        for (int32_t i = 0; i < 20; i++)
            values[i] = i;
        MatrixSpan<int32_t> m(values, 4, 5, 5);
        expect_true("whole is contiguous", m.is_contiguous());
        MatrixSpan<int32_t> rb = m.row_block(1, 2);
        expect_equals("row_block rows", 2, rb.rows());
        expect_equals("row_block (0, 0)", 5, rb.at(0, 0));
        expect_true("row_block stays contiguous", rb.is_contiguous());
        expect_equals("as_span size", 10, rb.as_span().size());
        expect_equals("as_span [9]", 14, rb.as_span()[9]);
        MatrixSpan<int32_t> cw = m.col_window(2, 2);
        expect_equals("col_window cols", 2, cw.cols());
        expect_equals("col_window stride", 5, cw.row_stride());
        expect_equals("col_window (3, 1)", 18, cw.at(3, 1));
        expect_true("col_window is not contiguous", !cw.is_contiguous());
        MatrixSpan<int32_t> sb = m.sub(1, 1, 2, 3);
        expect_equals("sub (0, 0)", 6, sb.at(0, 0));
        expect_equals("sub (1, 2)", 13, sb.at(1, 2));
        expect_equals("sub rows", 2, sb.rows());
        expect_equals("sub cols", 3, sb.cols());
    });
    it("fill_zero clears the elements of the view and leaves the padding", [] {
        int32_t values[8] = {1, 2, 3, 4, 5, 6, 7, 8};
        MatrixSpan<int32_t> m(values, 2, 3, 4);
        m.fill_zero();
        for (int32_t r = 0; r < 2; r++)
            for (int32_t c = 0; c < 3; c++)
                expect_equals("zero", 0, m.at(r, c));
        expect_equals("padding 0 kept", 4, values[3]);
        expect_equals("padding 1 kept", 8, values[7]);
    });
    it("an owning matrix is zero-filled, aligned, contiguous and movable", [] {
        Matrix<int32_t> m = assert_ok("create", Matrix<int32_t>::create(3, 4));
        expect_equals("rows", 3, m.rows());
        expect_equals("cols", 4, m.cols());
        for (int32_t r = 0; r < 3; r++)
            for (int32_t c = 0; c < 4; c++)
                expect_equals("zero filled", 0, m.at(r, c));
        expect_true("aligned", reinterpret_cast<uintptr_t>(m.view().data()) % 64 == 0);
        m.at(2, 3) = 7;
        m.row(1)[2] = 5;
        MatrixSpan<int32_t> v = m.view();
        expect_true("view is contiguous", v.is_contiguous());
        expect_equals("view sees at()", 7, v.at(2, 3));
        expect_equals("view sees row()", 5, v.at(1, 2));
        expect_equals("const view", 7, m.const_view().at(2, 3));
        Matrix<int32_t> n = static_cast<Matrix<int32_t>&&>(m);
        expect_equals("moved to", 7, n.at(2, 3));
        expect_equals("moved from is empty", 0, m.rows());
    });
    it("create reports a negative or oversized shape as an error", [] {
        expect_true("negative rows", Matrix<int32_t>::create(-1, 3).is_error());
        expect_true("negative cols", Matrix<int32_t>::create(3, -1).is_error());
        expect_true("overflowing shape", Matrix<int32_t>::create(PTRDIFF_MAX / 2, 4).is_error());
        Matrix<int32_t> empty = assert_ok("empty", Matrix<int32_t>::create(0, 5));
        expect_equals("empty rows", 0, empty.rows());
    });
    it("an index, row or window out of range, a short stride or as_span of padded rows aborts", [] {
        int32_t values[12] = {};
        MatrixSpan<int32_t> m(values, 3, 3, 4);
        assert_aborts("at(3, 0)", "MatrixSpan index out of range", [m] { (void)m.at(3, 0); });
        assert_aborts("at(0, 3)", "MatrixSpan index out of range", [m] { (void)m.at(0, 3); });
        assert_aborts("at(-1, 0)", "MatrixSpan index out of range", [m] { (void)m.at(-1, 0); });
        assert_aborts("row(3)", "MatrixSpan row out of range", [m] { (void)m.row(3); });
        assert_aborts("row_block(2, 2)", "MatrixSpan row_block out of range", [m] { (void)m.row_block(2, 2); });
        assert_aborts("col_window(2, 2)", "MatrixSpan col_window out of range", [m] { (void)m.col_window(2, 2); });
        assert_aborts("sub(1, 1, 3, 1)", "MatrixSpan sub out of range", [m] { (void)m.sub(1, 1, 3, 1); });
        assert_aborts("as_span of padded rows", "MatrixSpan::as_span of a view with padding between the rows", [m] { (void)m.as_span(); });
        assert_aborts("stride below cols", "MatrixSpan with a negative size or a stride below the column count", [&] { MatrixSpan<int32_t> bad(values, 2, 4, 3); (void)bad; });
        Matrix<int32_t> o = assert_ok("create", Matrix<int32_t>::create(2, 2));
        assert_aborts("Matrix at(2, 0)", "Matrix index out of range", [&] { (void)o.at(2, 0); });
        assert_aborts("Matrix row(2)", "Matrix row out of range", [&] { (void)o.row(2); });
    }).tag("debug");
});

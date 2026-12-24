// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/equalizer.h"

#include <cmath>

#include "base/check.h"
#include "base/matrix.h"
#include "base/string.h"
#include "dsp/small_linalg.h"
#include "modem_constants.h"

namespace modem {

typedef std::complex<float> Cf;
typedef std::complex<double> Cd;

namespace {

const int32_t MAX_P = EQ_MAX_COLUMNS + 1;   // columns plus the constant regressor

static_assert(MAX_P <= LINALG_MAX_DIM, "the equaliser matrices must fit the linear algebra kernel");

// Row i of the scaled regressor matrix Fn of rx_v1_eq.train: F / g0, the constant column not scaled (all ones, or column[i] when a column is given:
// rx_v1_eq.train_select with a const vector, task 0092 A (b)).
inline void scaled_row(Span<const Cf> r, int32_t ncols, bool constant, Span<const Cd> column, int32_t i, Cd inv_g0, Span<Cd> fn) {
    for (int32_t j = 0; j < ncols; j++)
        fn[j] = Cd(static_cast<double>(r[j].real()), static_cast<double>(r[j].imag())) * inv_g0;
    if (constant)
        fn[ncols] = column.is_empty() ? Cd(1.0, 0.0) : column[i];
}

// rx_v1_eq.train on R[:, col0 : col0 + ncols] (+ the constant column: ones, or `const_column`). False for a degenerate input.
bool train_core(MatrixSpan<const Cf> R, int32_t col0, int32_t ncols, bool constant, Span<const Cd> const_column, Span<const Cf> b, Span<Cd> w_out, double& nv_out,
                double& press_out) {
    const int32_t rows = static_cast<int32_t>(R.rows());
    const int32_t p = ncols + (constant ? 1 : 0);
    const double n = static_cast<double>(rows);
    // g0 = vdot(b, F[:, q // 2]) / vdot(b, b), q = number of tap columns
    Cd num(0.0, 0.0);
    double bb = 0.0;
    const int32_t centre = col0 + ncols / 2;
    for (int32_t i = 0; i < rows; i++) {
        const Cd bi(static_cast<double>(b[i].real()), static_cast<double>(b[i].imag()));
        const Cf fc = R.at(i, centre);
        num += std::conj(bi) * Cd(static_cast<double>(fc.real()), static_cast<double>(fc.imag()));
        bb += std::norm(bi);
    }
    if (!(bb > 0.0))
        return false;
    const Cd g0 = num / bb;
    if (!(std::norm(g0) > 0.0) || !std::isfinite(g0.real()) || !std::isfinite(g0.imag()))
        return false;
    const Cd inv_g0 = Cd(1.0, 0.0) / g0;

    // normal equations A = Fn^H Fn (lower triangle) and c = Fn^H b
    Cd A[MAX_P * MAX_P], M[MAX_P * MAX_P], Ai[MAX_P * MAX_P], c[MAX_P], w[MAX_P], column[MAX_P], fn[MAX_P];
    const MatrixSpan<Cd> Am(A, p, p, p), Mm(M, p, p, p), Aim(Ai, p, p, p);   // views of the p x p scratch (contiguous)
    Am.fill_zero();
    for (int32_t j = 0; j < p; j++)
        c[j] = Cd(0.0, 0.0);
    for (int32_t i = 0; i < rows; i++) {
        scaled_row(R.row(i).slice(col0, ncols), ncols, constant, const_column, i, inv_g0, Span<Cd>(fn, MAX_P));
        const Cd bi(static_cast<double>(b[i].real()), static_cast<double>(b[i].imag()));
        for (int32_t j = 0; j < p; j++) {
            const Cd cj = std::conj(fn[j]);
            for (int32_t k = 0; k <= j; k++)
                Am.at(j, k) += cj * fn[k];
            c[j] += cj * bi;
        }
    }

    double lam = 1e-3 * n;
    double nv = 0.0, press = 0.0;
    for (int32_t pass = 0; pass < 2; pass++) {
        for (int32_t j = 0; j < p; j++)
            for (int32_t k = 0; k <= j; k++)
                Mm.at(j, k) = Am.at(j, k) + (j == k ? Cd(lam, 0.0) : Cd(0.0, 0.0));
        if (!cholesky_factor(Mm))
            return false;
        cholesky_inverse(Mm, Aim, Span<Cd>(column, p));
        for (int32_t j = 0; j < p; j++) {
            Cd s(0.0, 0.0);
            for (int32_t k = 0; k < p; k++)
                s += Aim.at(j, k) * c[k];
            w[j] = s;
        }
        const bool last = pass == 1;
        double rsum = 0.0;
        press = 0.0;
        for (int32_t i = 0; i < rows; i++) {
            scaled_row(R.row(i).slice(col0, ncols), ncols, constant, const_column, i, inv_g0, Span<Cd>(fn, MAX_P));
            Cd r = -Cd(static_cast<double>(b[i].real()), static_cast<double>(b[i].imag()));
            for (int32_t j = 0; j < p; j++)
                r += fn[j] * w[j];
            const double r2 = std::norm(r);
            rsum += r2;
            if (last) {   // hat matrix diagonal of the final pass, h = Re(Fn Ai Fn^H)_ii; its residuals and PRESS term
                double h = 0.0;
                for (int32_t k = 0; k < p; k++) {
                    Cd u(0.0, 0.0);
                    for (int32_t j = 0; j < p; j++)
                        u += fn[j] * Aim.at(j, k);
                    h += (u * std::conj(fn[k])).real();
                }
                const double den = 1.0 - (h < 0.95 ? h : 0.95);
                press += r2 / (den * den);
            }
        }
        // p1 = sum ev / (ev + lam) = p - lam tr(Ai),  p2 = sum ev^2 / (ev + lam)^2 = tr((I - lam Ai)^2) = p - 2 lam tr(Ai) + lam^2 |Ai|_F^2
        double tr = 0.0, fro2 = 0.0;
        for (int32_t j = 0; j < p; j++) {
            tr += Aim.at(j, j).real();
            for (int32_t k = 0; k < p; k++)
                fro2 += std::norm(Aim.at(j, k));
        }
        const double p1 = static_cast<double>(p) - lam * tr;
        const double p2 = static_cast<double>(p) - 2.0 * lam * tr + lam * lam * fro2;
        const double dof = n - 2.0 * p1 + p2;
        const double s2 = (rsum / n) * n / (dof > 1.0 ? dof : 1.0);   // unbiased noise variance
        nv = s2 * (1.0 + p2 / n);
        lam = EQ_KAPPA * s2;
    }
    for (int32_t j = 0; j < ncols; j++)
        w_out[j] = w[j] * inv_g0;
    if (constant)
        w_out[ncols] = w[ncols];
    nv_out = nv;
    press_out = press;
    return true;
}

ErrorOr<void> check_window(int32_t rows, int32_t stride, int32_t col0, int32_t ncols, ptrdiff_t r_size, ptrdiff_t b_size) {
    if (rows < 1 || ncols < 1 || ncols > EQ_MAX_COLUMNS || col0 < 0 || col0 + ncols > stride || b_size < rows ||
        r_size < static_cast<ptrdiff_t>(rows) * stride)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("equalizer: bad window (rows %d, stride %d, columns %d + %d, R %d, b %d)", rows, stride, col0, ncols,
                                    static_cast<int>(r_size), static_cast<int>(b_size))};
    return {};
}

}  // namespace

const char* status_name(EqStatus status) {
    switch (status) {
        case EqStatus::TRAINED:
            return "TRAINED";
        case EqStatus::NOT_TRAINABLE:
            return "NOT_TRAINABLE";
    }
    fatal("status_name: value outside the enum");
}

bool status_succeeded(EqStatus status) {
    switch (status) {
        case EqStatus::TRAINED:
            return true;
        case EqStatus::NOT_TRAINABLE:
            return false;
    }
    fatal("status_succeeded: value outside the enum");
}

// rx_v1_eq.lagrange (one position)
Cf lagrange_at(Span<const Cf> m, double pos) {
    const double fl = std::floor(pos);
    const int64_t i = static_cast<int64_t>(fl);
    MODULE_ASSERT(i >= 1 && i + 2 < m.size(), "lagrange_at: position outside [1, len - 3]");
    const double f = pos - fl;
    const double w0 = -f * (f - 1) * (f - 2) / 6, w1 = (f + 1) * (f - 1) * (f - 2) / 2, w2 = -(f + 1) * f * (f - 2) / 2,
                 w3 = (f + 1) * f * (f - 1) / 6;
    const Cf a = m[i - 1], b = m[i], c = m[i + 1], d = m[i + 2];
    const double re = static_cast<double>(a.real()) * w0 + static_cast<double>(b.real()) * w1 + static_cast<double>(c.real()) * w2 +
                      static_cast<double>(d.real()) * w3;
    const double im = static_cast<double>(a.imag()) * w0 + static_cast<double>(b.imag()) * w1 + static_cast<double>(c.imag()) * w2 +
                      static_cast<double>(d.imag()) * w3;
    return Cf(static_cast<float>(re), static_cast<float>(im));
}

namespace {

// The one definition of the position condition of eq_regressors and eq_positions_inside: floor(x) in [1, len - 3] <=> 1 <= x < len - 2 (false for NaN)
double tap_position(double pos, int32_t j, int32_t step, int32_t ntaps) { return pos + static_cast<double>((j - ntaps / 2) * step); }
bool tap_inside(double x, ptrdiff_t m_size) { return x >= 1.0 && x < static_cast<double>(m_size) - 2.0; }

}  // namespace

bool eq_positions_inside(ptrdiff_t m_size, Span<const double> pos, int32_t step, int32_t ntaps) {
    for (ptrdiff_t i = 0; i < pos.size(); i++) {
        for (int32_t j = 0; j < ntaps; j++) {
            if (!tap_inside(tap_position(pos[i], j, step, ntaps), m_size))
                return false;
        }
    }
    return true;
}

// rx_v1_eq.regressors
ErrorOr<void> eq_regressors(Span<const Cf> m, Span<const double> pos, int32_t step, int32_t ntaps, Span<Cf> R) {
    if (ntaps < 1 || R.size() < pos.size() * ntaps)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("eq_regressors: ntaps %d or output size %d wrong", ntaps, static_cast<int>(R.size()))};
    const MatrixSpan<Cf> Rm(R.data(), pos.size(), ntaps, ntaps);
    for (ptrdiff_t i = 0; i < pos.size(); i++) {
        for (int32_t j = 0; j < ntaps; j++) {
            const double x = tap_position(pos[i], j, step, ntaps);
            if (!tap_inside(x, m.size()))
                return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("eq_regressors: position %g (row %d, tap %d) outside [1, %d)", x, static_cast<int>(i), j,
                                            static_cast<int>(m.size()) - 2)};
            Rm.at(i, j) = lagrange_at(m, x);
        }
    }
    return {};
}

// rx_v1_eq.train
ErrorOr<EqFit> eq_train(Span<const Cf> R, int32_t rows, int32_t stride, int32_t col0, int32_t ncols, bool constant, Span<const Cf> b,
                        Span<Cd> w) {
    TRY(check_window(rows, stride, col0, ncols, R.size(), b.size()));
    // impossible by construction (caller duty): the weight span is carved with ncols (+1 for a constant); the only callers are tests and vectors
    if (w.size() < ncols + (constant ? 1 : 0))
        fatal("eq_train: weight buffer too small");
    EqFit fit = {EqStatus::TRAINED, 0.0, 0.0};
    if (!train_core(MatrixSpan<const Cf>(R.data(), rows, stride, stride), col0, ncols, constant, Span<const Cd>(), b, w, fit.nv, fit.press))
        return EqFit{EqStatus::NOT_TRAINABLE, 0.0, 0.0};
    return fit;
}

// rx_v1_eq.press
ErrorOr<EqPress> eq_press(Span<const Cf> R, int32_t rows, int32_t stride, Span<const Cf> b, int32_t taps, bool constant) {
    const int32_t o = stride / 2 - taps / 2;
    TRY(check_window(rows, stride, o, taps, R.size(), b.size()));
    Cd w[MAX_P];
    double nv = 0.0, press = 0.0;
    if (!train_core(MatrixSpan<const Cf>(R.data(), rows, stride, stride), o, taps, constant, Span<const Cd>(), b, Span<Cd>(w, MAX_P), nv, press))
        return EqPress{EqStatus::NOT_TRAINABLE, 0.0};
    return EqPress{EqStatus::TRAINED, press};
}

namespace {

// rx_v1_eq.train_select; column: the constant regressor's values (empty = all ones); const_tol: the PRESS factor of the constant is 1 + const_tol
ErrorOr<EqSelection> train_select_core(Span<const Cf> R, int32_t rows, int32_t stride, Span<const Cf> b, Span<const int32_t> counts, bool try_constant,
                                       Span<const Cd> column, double const_tol, Span<Cd> weights) {
    auto ok = check_window(rows, stride, 0, stride < EQ_MAX_COLUMNS ? stride : EQ_MAX_COLUMNS, R.size(), b.size());
    if (ok.is_error() || stride > EQ_MAX_COLUMNS)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("eq_train_select: bad input (rows %d, stride %d, at most %d columns)", rows, stride, EQ_MAX_COLUMNS)};
    // impossible by construction: every caller declares Cd w[RX_NT_HDR] or w[RX_NT_PAY] (w[RX_NT_PAY + 1] with a constant column) and passes a span of
    // stride (+ 1) values with the same constant as stride
    if (weights.size() < stride + (try_constant ? 1 : 0))
        fatal("eq_train_select: weight buffer too small");
    const Span<const int32_t> candidates = counts.is_empty() ? Span<const int32_t>(EQ_TAP_COUNTS, static_cast<ptrdiff_t>(EQ_TAP_COUNTS_COUNT)) : counts;
    bool have = false;
    EqSelection best = {EqStatus::TRAINED, 0.0, 0.0, 0, false};
    int32_t best_offset = 0;
    Cd best_w[MAX_P], w[MAX_P];
    for (ptrdiff_t ci = 0; ci < candidates.size(); ci++) {
        const int32_t c = candidates[ci];
        if (c > stride)
            continue;
        if (c < 1)
            return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("eq_train_select: tap count below 1")};
        const int32_t o = stride / 2 - c / 2;
        for (int32_t k = 0; k < (try_constant ? 2 : 1); k++) {
            double nv = 0.0, press = 0.0;
            if (!train_core(MatrixSpan<const Cf>(R.data(), rows, stride, stride), o, c, k == 1, column, b, Span<Cd>(w, MAX_P), nv, press))
                continue;   // a candidate that cannot be trained never wins (Python: LinAlgError or NaN)
            if (k == 1)
                press *= 1.0 + const_tol;
            if (!have || press < best.press) {
                have = true;
                best = {EqStatus::TRAINED, nv, press, c, k == 1};
                best_offset = o;
                for (int32_t j = 0; j < c + k; j++)
                    best_w[j] = w[j];
            }
        }
    }
    if (!have)
        return EqSelection{EqStatus::NOT_TRAINABLE, 0.0, 0.0, 0, false};
    for (ptrdiff_t j = 0; j < weights.size(); j++)
        weights[j] = Cd(0.0, 0.0);
    for (int32_t j = 0; j < best.taps; j++)
        weights[best_offset + j] = best_w[j];
    if (best.constant)
        weights[stride] = best_w[best.taps];
    return best;
}

}  // namespace

// rx_v1_eq.train_select
ErrorOr<EqSelection> eq_train_select(Span<const Cf> R, int32_t rows, int32_t stride, Span<const Cf> b, Span<const int32_t> counts,
                                     bool try_constant, Span<Cd> weights) {
    return train_select_core(R, rows, stride, b, counts, try_constant, Span<const Cd>(), EQ_CONST_TOL, weights);
}

// rx_v1_eq.train_select(R, b, counts, const=column, const_tol=const_tol)
ErrorOr<EqSelection> eq_train_select_column(Span<const Cf> R, int32_t rows, int32_t stride, Span<const Cf> b, Span<const int32_t> counts,
                                            Span<const Cd> column, double const_tol, Span<Cd> weights) {
    if (column.size() < rows)
        fatal("eq_train_select_column: the column is shorter than the rows");   // the caller sizes it with the rows
    return train_select_core(R, rows, stride, b, counts, true, column, const_tol, weights);
}

// rx_v1_eq.apply
Cd eq_apply(Span<const Cf> R, int32_t rows, int32_t stride, Span<const Cd> w, Span<Cf> z) {
    MODULE_ASSERT(R.size() >= static_cast<ptrdiff_t>(rows) * stride && w.size() >= stride && z.size() >= rows, "eq_apply: bad size");
    const MatrixSpan<const Cf> Rm(R.data(), rows, stride, stride);
    for (int32_t i = 0; i < rows; i++) {
        double re = 0.0, im = 0.0;
        for (int32_t j = 0; j < stride; j++) {
            const Cf r = Rm.at(i, j);
            const double rr = static_cast<double>(r.real()), ri = static_cast<double>(r.imag());
            re += rr * w[j].real() - ri * w[j].imag();
            im += rr * w[j].imag() + ri * w[j].real();
        }
        z[i] = Cf(static_cast<float>(re), static_cast<float>(im));
    }
    return w.size() > stride ? w[stride] : Cd(0.0, 0.0);
}

}  // namespace modem

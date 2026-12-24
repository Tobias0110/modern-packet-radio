// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Stages 13 and 14 of the frame v1 receiver (analysis/rx_v1_eq.py): fractional sampling regressors (4-point Lagrange, T/2 taps) and the ridge
// least-squares equaliser with its tap-count selection by the leave-one-out error (PRESS). Free functions without state (rule 1: nothing kept
// between calls); the only scratch are a few small fixed-size arrays on the stack (p <= EQ_MAX_COLUMNS + 1), so there is no create().
//
// Data layout: a regressor matrix R is row-major complex<float> (rows x stride); the training block of a call is the column window
// [col0, col0 + ncols) of R. The constant (offset) regressor of rx_v1_eq (OFFSET_LS) is the implicit last column of all ones (the only vector
// rx_v1 ever passes): `constant` = true appends it, its weight is the last element of the weights.
// Numerics: the matrix data are float32 (as the Python float32 study allows for stage "eq"); the normal equations, the Cholesky solve and the
// accumulated sums are double (decision: tap counts must equal Python). Differences to Python are listed in docs/cpp-port/review-package-0075.md:
// the eigenvalue sums of train() are computed as traces of the inverse; a Cholesky pivot <= 0 (a singular normal matrix, which numpy.linalg.inv
// may or may not report) makes that candidate unusable instead of raising.
#ifndef MODEM_RX_EQUALIZER_H
#define MODEM_RX_EQUALIZER_H

#include <complex>
#include <cstdint>

#include "forward.h"

namespace modem {

static constexpr int32_t EQ_MAX_COLUMNS = 9;    // widest candidate (largest of EQ_TAP_COUNTS = RX_NT_HDR = RX_NT_PAY)

// rx_v1_eq.lagrange for one position: m at the float position pos, 4-point cubic Lagrange interpolation; needs 1 <= floor(pos) <= len(m) - 3.
std::complex<float> lagrange_at(Span<const std::complex<float>> m, double pos);

// rx_v1_eq.regressors: R[i][j] = lagrange(m, pos[i] + (j - ntaps / 2) * step), j < ntaps; R has pos.size() x ntaps elements, row-major.
// Error (nothing written beyond the rows done) when a position is not finite or outside [1, len(m) - 3] after adding the tap offsets.
ErrorOr<void> eq_regressors(Span<const std::complex<float>> m, Span<const double> pos, int32_t step, int32_t ntaps, Span<std::complex<float>> R);

// The position condition of eq_regressors alone, without computing anything (task 0086 A1, Q-g of review package 0085): true when every position
// pos[i] + (j - ntaps / 2) step, j < ntaps, is finite and inside [1, m_size - 2), i.e. when eq_regressors on a stream of m_size samples would not refuse
// a position. The receiver calls it where the positions derive from received values (the refined start, the header length, the clock estimate) and turns
// false into a status (rx/demodulator.h); eq_regressors keeps its Error for a caller's argument values. ntaps < 1 has no taps: true.
bool eq_positions_inside(ptrdiff_t m_size, Span<const double> pos, int32_t step, int32_t ntaps);

// Outcome of an equaliser training. Success: TRAINED. NOT_TRAINABLE = the data do not allow a fit (zero centre-tap gain, or the normal matrix is
// not positive definite; for eq_train_select: no candidate could be trained). That is a property of the received data, not a programming error.
enum class EqStatus : uint8_t { TRAINED, NOT_TRAINABLE };

const char* status_name(EqStatus status);
bool status_succeeded(EqStatus status);

struct EqFit {          // result of eq_train; with NOT_TRAINABLE nv and press are 0 and the weights are not written
    EqStatus status;
    double nv;          // estimated out-of-sample error variance
    double press;       // leave-one-out prediction error sum
    bool succeeded() const { return status_succeeded(status); }
};

// rx_v1_eq.train: ridge LS equaliser on the column window of R for the known symbols b (rows of them) with kappa = EQ_KAPPA.
// w receives the weights of the window (ncols values, plus the offset weight when `constant`). Status NOT_TRAINABLE (not an error) for
// a degenerate input (b or the centre column orthogonal so the centre-tap gain is 0, a normal matrix that is not positive definite).
ErrorOr<EqFit> eq_train(Span<const std::complex<float>> R, int32_t rows, int32_t stride, int32_t col0, int32_t ncols, bool constant,
                        Span<const std::complex<float>> b, Span<std::complex<double>> w);

// rx_v1_eq.press: the PRESS of the centred `taps` columns of the whole matrix (R has `stride` columns), with the constant regressor if `constant`.
struct EqPress {        // result of eq_press; with NOT_TRAINABLE press is 0
    EqStatus status;
    double press;
    bool succeeded() const { return status_succeeded(status); }
};
ErrorOr<EqPress> eq_press(Span<const std::complex<float>> R, int32_t rows, int32_t stride, Span<const std::complex<float>> b, int32_t taps, bool constant);

struct EqSelection {    // result of eq_train_select; with NOT_TRAINABLE all other fields are 0 / false and `weights` is not written
    EqStatus status;
    double nv;          // of the chosen candidate
    double press;       // of the chosen candidate (including the factor 1 + EQ_CONST_TOL for a constant regressor)
    int32_t taps;       // chosen tap count
    bool constant;      // the constant regressor was chosen
    bool succeeded() const { return status_succeeded(status); }
};

// rx_v1_eq.train_select: the candidate tap counts (counts; empty = EQ_TAP_COUNTS, counts larger than stride are skipped), each on the centred columns
// o = stride / 2 - c / 2, and with `try_constant` also with the constant regressor (PRESS times 1 + EQ_CONST_TOL); the smallest PRESS wins, the first
// (shorter tap count, without constant) on ties. `weights` has stride values (stride + 1 with try_constant): the weights of the chosen window in
// place, zero elsewhere, the offset weight last (0 when not chosen). Status NOT_TRAINABLE when no candidate could be trained.
ErrorOr<EqSelection> eq_train_select(Span<const std::complex<float>> R, int32_t rows, int32_t stride, Span<const std::complex<float>> b,
                                     Span<const int32_t> counts, bool try_constant, Span<std::complex<double>> weights);

// rx_v1_eq.train_select(R, b, counts, const=column, const_tol=const_tol) (task 0092 A (b)): as eq_train_select with try_constant, the constant regressor being
// `column` (rows values, not scaled by the centre-tap gain) instead of all ones, its PRESS times 1 + const_tol (instead of 1 + EQ_CONST_TOL). `weights` has stride + 1 values; the last is the column's weight (0 when not chosen). A column shorter
// than the rows aborts (the caller sizes it).
ErrorOr<EqSelection> eq_train_select_column(Span<const std::complex<float>> R, int32_t rows, int32_t stride, Span<const std::complex<float>> b,
                                            Span<const int32_t> counts, Span<const std::complex<double>> column, double const_tol,
                                            Span<std::complex<double>> weights);

// rx_v1_eq.apply: z = R w[:stride] (R has `stride` columns; z gets `rows` values); returns the offset weight w[stride] when w has stride + 1 values, else 0.
std::complex<double> eq_apply(Span<const std::complex<float>> R, int32_t rows, int32_t stride, Span<const std::complex<double>> w,
                              Span<std::complex<float>> z);

}  // namespace modem

#endif

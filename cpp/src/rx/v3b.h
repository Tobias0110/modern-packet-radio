// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Stage 16 of the frame v1 receiver: V3b, the pilot-aided windowed equaliser (analysis/rx_v1_eq.py v3b, v3b_solve, v3b_interp, v3b_ramp; specification
// docs/cpp-port/v3b-specification.md; task 0091 V). At every pilot the (up to 9) T/2 taps are re-estimated from the known symbols (36 training symbols and the
// pilots) in a window around the pilot by a ridge least squares whose prior is the burst-average taps; the taps are interpolated linearly in time between the
// pilots and applied to the payload rows. It replaces the gain tracking of the payload (the output has unit gain).
//
// Two steps, as the Python function: solve() takes the known rows of one burst and chooses the window (the smallest error estimate) and the taps at the
// update times; apply() equalises payload rows of any block with the chosen taps (the data rows are not needed by solve(): the demodulator generates them
// block by block). Numerics: the regressor rows are float32 (as everywhere), the prefix sums, the Cholesky factors, the solves and the application are double,
// the output is float32. The scalar kernel is the only implementation (no SIMD variant yet: the cost on the Pi is measured first, task 0091 V.4).
#ifndef MODEM_RX_V3B_H
#define MODEM_RX_V3B_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/error_or.h"
#include "base/span.h"
#include "forward.h"
#include "rx/equalizer.h"

namespace modem {

// THE SWITCH (task 0091 V.2): V3b on / off for a new Demodulator. ON = the product chain; the Python receiver's own default (analysis/rx_v1.py EQ_V3B) is OFF and the
// differential checker (cpp/tools/demod_port_check.cpp) therefore sets it off with Demodulator::set_v3b(false). Flip this constant to change the default of every
// Demodulator; a running instance is switched by set_v3b().
static constexpr bool RX_EQ_V3B_DEFAULT = true;

// Constants of the port (specification section 2: no run-time knobs; they are not in the generated modem_constants.h, which follows the Python defaults of the
// options, and the vector file v3b.json carries kappa and the windows so that a change on either side fails the test).
static constexpr double V3B_KAPPA = 1.0;                 // ridge weight in units of the noise power of one regressor element
static constexpr int32_t V3B_WINDOW_COUNT = 4;
static constexpr double V3B_WINDOWS_MS[V3B_WINDOW_COUNT] = {10.0, 20.0, 40.0, 1000.0};   // candidate half windows; 1000 ms = the whole burst (static taps)
static constexpr int32_t V3B_MIN_PILOTS = 6;             // fewer pilots: the training noise estimate, the shortest window
static constexpr double V3B_LEVERAGE_CLIP = 0.95;        // guards 1 - h of the noise estimate
static constexpr int32_t V3B_MAX_COLUMNS = EQ_MAX_COLUMNS;
static constexpr int32_t V3B_PACKED_MAX = V3B_MAX_COLUMNS * (V3B_MAX_COLUMNS + 1) / 2;   // lower triangle of a normal matrix

// Success: SOLVED. NOT_SOLVABLE = a normal matrix of a window is not positive definite or not finite (the ridge makes it positive definite for finite data, so only
// non-finite received values reach it): a property of the received data, not a programming error. The demodulator reports PAYLOAD_EQ_NOT_TRAINABLE.
enum class V3bStatus : uint8_t { SOLVED, NOT_SOLVABLE };

const char* status_name(V3bStatus status);
bool status_succeeded(V3bStatus status);

// One burst for solve(). rows: (TRAIN_LEN + pil.size()) rows of `stride` float32 complex regressors at the corrected symbol positions, UNDIVIDED (the rows of the
// known symbols: the training rows 0 .. TRAIN_LEN - 1, then the pilot rows); the columns o .. o + taps - 1 with o = stride / 2 - taps / 2 are used.
struct V3bInput {
    Span<const std::complex<float>> rows;
    int32_t stride;
    int32_t taps;                              // tap count of the retraining pass (1 / 3 / 5 / 9), at most stride
    Span<const int32_t> pil;                   // pilot positions in the payload block (row index in the block; the burst row is TRAIN_LEN + pil)
    Span<const std::complex<float>> training;  // the TRAIN_LEN known training symbols
    Span<const std::complex<float>> ref;       // the known pilot symbols
    Span<const std::complex<double>> wref;     // burst-average taps (the ridge prior), stride values (the retraining's weights, zero outside its window)
    double nv_train;                           // training noise variance estimate (output units)
    double rho;                                // residual carrier offset, rad per symbol (PilotTracker::ramp_rho on the retrained taps' output at the pilots)
    double rate_sym;                           // symbol rate in Hz of this burst (FS / samples per symbol)
};

struct V3bResult {
    V3bStatus status;
    double nv;                                 // noise variance estimate of the chosen window, output units (the training estimate with fewer than V3B_MIN_PILOTS pilots)
    int32_t window;                            // index into V3B_WINDOWS_MS (-1 when not solved)
    double half_ms;                            // the chosen half window in ms
    double scores[V3B_WINDOW_COUNT];           // the error estimate of every window
    bool succeeded() const { return status_succeeded(status); }
};

class V3bEqualizer {
public:
    // max_pilots: the most pilots of a burst. Errors: max_pilots below 1, no memory.
    static ErrorOr<V3bEqualizer> create(int32_t max_pilots);
    V3bEqualizer(V3bEqualizer&& other);
    ~V3bEqualizer();
    V3bEqualizer(const V3bEqualizer&) = delete;
    V3bEqualizer& operator=(const V3bEqualizer&) = delete;
    V3bEqualizer& operator=(V3bEqualizer&&) = delete;

    // rx_v1_eq.v3b (solve part): the taps at every update time for every candidate window, the window with the smallest error estimate wins (the first on ties).
    // The chosen taps stay until the next solve(). A size that does not match (spans shorter than the geometry, more pilots than max_pilots, taps outside 1 ..
    // stride, stride above V3B_MAX_COLUMNS, pilots not strictly increasing) aborts: these come from the caller, not from the air (style guide 4.6).
    V3bResult solve(const V3bInput& in);

    // rx_v1_eq.v3b_interp for the payload rows first .. first + rows - 1 (payload row index; burst row TRAIN_LEN + index): the rows of `regs` (rows x stride, the
    // regressors of those rows, undivided) are divided by the carrier ramp exp(j rho index), then z = (1 - a) x W_k + a x W_(k+1) (double inside, float32 out).
    // Needs a successful solve() (aborts in debug builds otherwise); the stride is the one of the solve.
    void apply(Span<const std::complex<float>> regs, int32_t first, int32_t rows, Span<std::complex<float>> z) const;

    // Comparison hooks (porting guide 3), valid after a successful solve() until the next: the chosen window's taps (updates x columns, row 0 the training
    // update at symbol TRAIN_LEN / 2, then one per pilot), the leverage of every pilot update (index 0: 0), and the normal-equation sums (without the ridge) of the
    // chosen window at an update: the known rows lo .. hi - 1, A as the lower triangle by rows (a(a+1)/2 + b, b <= a) and b = sum x^H d.
    int32_t updates() const { return m_updates; }
    int32_t columns() const { return m_p; }
    Span<const std::complex<double>> taps() const { return m_W.const_span().slice(m_best * m_W_stride, static_cast<ptrdiff_t>(m_updates) * m_p); }
    Span<const double> leverage() const { return m_h.const_span().slice(m_best * m_h_stride, m_updates); }
    void window_sums(int32_t update, int32_t& lo, int32_t& hi, Span<std::complex<double>> A, Span<std::complex<double>> b) const;

    ptrdiff_t memory_bytes() const;

private:
    V3bEqualizer(Buffer<std::complex<double>>&& x, Buffer<std::complex<double>>&& G, Buffer<std::complex<double>>&& b, Buffer<std::complex<double>>&& W,
                 Buffer<double>&& h, Buffer<double>&& t, Buffer<int32_t>&& tu, int32_t max_pilots);

    Buffer<std::complex<double>> m_x;   // the known rows after the ramp division and the column cut: (TRAIN_LEN + max_pilots) x V3B_MAX_COLUMNS
    Buffer<std::complex<double>> m_G;   // prefix sums of x^H x, (rows + 1) x V3B_PACKED_MAX
    Buffer<std::complex<double>> m_b;   // prefix sums of x^H d, (rows + 1) x V3B_MAX_COLUMNS
    Buffer<std::complex<double>> m_W;   // taps at the updates: two sets (the chosen window and the one being solved)
    Buffer<double> m_h;                 // leverage per update, two sets
    Buffer<double> m_t;                 // times (burst row index) of the known rows
    Buffer<int32_t> m_tu;               // update times: TRAIN_LEN / 2, then TRAIN_LEN + pil
    int32_t m_max_pilots;
    ptrdiff_t m_W_stride, m_h_stride;
    int32_t m_best;                     // which of the two sets holds the chosen window (-1: no solve yet)
    int32_t m_updates, m_p, m_stride, m_col0;
    int32_t m_window;
    double m_rho, m_half_rows;          // carrier ramp; half width of the chosen window in rows (symbols)
};

}  // namespace modem

#endif

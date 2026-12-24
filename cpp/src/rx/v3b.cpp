// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/v3b.h"

#include <cmath>
#include <utility>

#include "base/check.h"
#include "base/matrix.h"
#include "base/string.h"
#include "dsp/small_linalg.h"
#include "modem_constants.h"

namespace modem {

typedef std::complex<float> Cf;
typedef std::complex<double> Cd;

static_assert(V3B_MAX_COLUMNS <= LINALG_MAX_DIM, "the V3b normal matrices must fit the linear algebra kernel");
static_assert(V3B_MAX_COLUMNS == RX_NT_PAY, "V3b works on the payload regressor columns");

const char* status_name(V3bStatus status) {
    switch (status) {
        case V3bStatus::SOLVED:
            return "SOLVED";
        case V3bStatus::NOT_SOLVABLE:
            return "NOT_SOLVABLE";
    }
    fatal("status_name: value outside the enum");
}

bool status_succeeded(V3bStatus status) {
    switch (status) {
        case V3bStatus::SOLVED:
            return true;
        case V3bStatus::NOT_SOLVABLE:
            return false;
    }
    fatal("status_succeeded: value outside the enum");
}

namespace {

// index of element (a, b), b <= a, in the packed lower triangle
inline int32_t packed(int32_t a, int32_t b) { return a * (a + 1) / 2 + b; }

// The ramp factor exp(-j rho n) that divides a row at n symbols from the first training symbol's successor (rx_v1_eq.v3b_ramp: gain = exp(j rho (i - n0)); rows / gain).
inline Cd ramp_factor(double rho, double n) {
    const double phase = rho * n;
    return Cd(std::cos(phase), -std::sin(phase));
}

}  // namespace

ErrorOr<V3bEqualizer> V3bEqualizer::create(int32_t max_pilots) {
    if (max_pilots < 1)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("V3bEqualizer: max_pilots must be positive")};
    const ptrdiff_t rows = TRAIN_LEN + max_pilots;
    auto x = Buffer<Cd>::create(rows * V3B_MAX_COLUMNS);
    auto G = Buffer<Cd>::create((rows + 1) * V3B_PACKED_MAX);
    auto b = Buffer<Cd>::create((rows + 1) * V3B_MAX_COLUMNS);
    auto W = Buffer<Cd>::create(2 * static_cast<ptrdiff_t>(max_pilots + 1) * V3B_MAX_COLUMNS);
    auto h = Buffer<double>::create(2 * static_cast<ptrdiff_t>(max_pilots + 1));
    auto t = Buffer<double>::create(rows);
    auto tu = Buffer<int32_t>::create(max_pilots + 1);
    if (x.is_error() || G.is_error() || b.is_error() || W.is_error() || h.is_error() || t.is_error() || tu.is_error())
        return Error{ErrorCode::OUT_OF_MEMORY, String::from_literal("V3bEqualizer: out of memory")};
    return V3bEqualizer(x.release_value(), G.release_value(), b.release_value(), W.release_value(), h.release_value(), t.release_value(), tu.release_value(),
                        max_pilots);
}

V3bEqualizer::V3bEqualizer(Buffer<Cd>&& x, Buffer<Cd>&& G, Buffer<Cd>&& b, Buffer<Cd>&& W, Buffer<double>&& h, Buffer<double>&& t, Buffer<int32_t>&& tu,
                           int32_t max_pilots)
    : m_x(std::move(x)), m_G(std::move(G)), m_b(std::move(b)), m_W(std::move(W)), m_h(std::move(h)), m_t(std::move(t)), m_tu(std::move(tu)), m_max_pilots(max_pilots),
      m_W_stride(static_cast<ptrdiff_t>(max_pilots + 1) * V3B_MAX_COLUMNS), m_h_stride(max_pilots + 1), m_best(-1), m_updates(0), m_p(0), m_stride(0), m_col0(0),
      m_window(-1), m_rho(0.0), m_half_rows(0.0) {}

V3bEqualizer::V3bEqualizer(V3bEqualizer&& other)
    : m_x(std::move(other.m_x)), m_G(std::move(other.m_G)), m_b(std::move(other.m_b)), m_W(std::move(other.m_W)), m_h(std::move(other.m_h)), m_t(std::move(other.m_t)),
      m_tu(std::move(other.m_tu)), m_max_pilots(other.m_max_pilots), m_W_stride(other.m_W_stride), m_h_stride(other.m_h_stride), m_best(other.m_best),
      m_updates(other.m_updates), m_p(other.m_p), m_stride(other.m_stride), m_col0(other.m_col0), m_window(other.m_window), m_rho(other.m_rho),
      m_half_rows(other.m_half_rows) {}

V3bEqualizer::~V3bEqualizer() {}

ptrdiff_t V3bEqualizer::memory_bytes() const {
    return static_cast<ptrdiff_t>(sizeof(Cd)) * (m_x.size() + m_G.size() + m_b.size() + m_W.size()) + static_cast<ptrdiff_t>(sizeof(double)) * (m_h.size() + m_t.size()) +
           static_cast<ptrdiff_t>(sizeof(int32_t)) * m_tu.size();
}

// rx_v1_eq.v3b (the solve part) with v3b_solve per window and the window choice
V3bResult V3bEqualizer::solve(const V3bInput& in) {
    const int32_t npil = static_cast<int32_t>(in.pil.size());
    const int32_t stride = in.stride;
    const int32_t p = in.taps;
    // sizes come from the caller (the burst geometry), never from received values: aborts (style guide 4.6), before the first access they guard
    if (npil > m_max_pilots || stride < 1 || stride > V3B_MAX_COLUMNS || p < 1 || p > stride)
        fatal("V3bEqualizer::solve: pilot count or column count outside the instance");
    if (in.rows.size() < static_cast<ptrdiff_t>(TRAIN_LEN + npil) * stride || in.training.size() < TRAIN_LEN || in.ref.size() < npil || in.wref.size() < stride)
        fatal("V3bEqualizer::solve: an input span is shorter than the burst geometry");
    for (int32_t k = 1; k < npil; k++) {
        if (in.pil[k] <= in.pil[k - 1])
            fatal("V3bEqualizer::solve: pilot positions must increase");
    }
    const int32_t K = TRAIN_LEN + npil;     // known rows
    const int32_t nu = npil + 1;            // update times
    const int32_t col0 = stride / 2 - p / 2;   // the centred `taps` columns (rx_v1_eq.v3b: o = p // 2 - taps // 2)
    // known rows: times, the rows divided by the carrier ramp (training rows too), prefix sums in double (specification section 3 steps 2-5)
    double wref_power = 0.0;
    for (int32_t c = 0; c < p; c++)
        wref_power += std::norm(in.wref[col0 + c]);
    const double mu = V3B_KAPPA * in.nv_train / (wref_power > 1e-30 ? wref_power : 1e-30);   // max(|wref|^2, 1e-30) as the Python guard
    for (int32_t c = 0; c < V3B_PACKED_MAX; c++)
        m_G[c] = Cd(0.0, 0.0);
    for (int32_t c = 0; c < V3B_MAX_COLUMNS; c++)
        m_b[c] = Cd(0.0, 0.0);
    for (int32_t j = 0; j < K; j++) {
        const int32_t row = j < TRAIN_LEN ? j : TRAIN_LEN + in.pil[j - TRAIN_LEN];
        m_t[j] = static_cast<double>(row);
        const Cd c = ramp_factor(in.rho, static_cast<double>(row - TRAIN_LEN));
        Cd* x = m_x.data() + static_cast<ptrdiff_t>(j) * V3B_MAX_COLUMNS;
        for (int32_t a = 0; a < p; a++) {
            const Cf r = in.rows[static_cast<ptrdiff_t>(j) * stride + col0 + a];
            x[a] = Cd(static_cast<double>(r.real()), static_cast<double>(r.imag())) * c;
        }
        const Cf dj = j < TRAIN_LEN ? in.training[j] : in.ref[j - TRAIN_LEN];
        const Cd d(static_cast<double>(dj.real()), static_cast<double>(dj.imag()));
        const Cd* Gprev = m_G.data() + static_cast<ptrdiff_t>(j) * V3B_PACKED_MAX;
        Cd* Gnext = m_G.data() + static_cast<ptrdiff_t>(j + 1) * V3B_PACKED_MAX;
        const Cd* bprev = m_b.data() + static_cast<ptrdiff_t>(j) * V3B_MAX_COLUMNS;
        Cd* bnext = m_b.data() + static_cast<ptrdiff_t>(j + 1) * V3B_MAX_COLUMNS;
        for (int32_t a = 0; a < p; a++) {
            const Cd ca = std::conj(x[a]);
            for (int32_t b = 0; b <= a; b++)
                Gnext[packed(a, b)] = Gprev[packed(a, b)] + ca * x[b];
            bnext[a] = bprev[a] + ca * d;
        }
    }
    // update times: the centre of the training, then every pilot
    m_tu[0] = TRAIN_LEN / 2;
    for (int32_t k = 0; k < npil; k++)
        m_tu[k + 1] = TRAIN_LEN + in.pil[k];

    V3bResult result{V3bStatus::SOLVED, in.nv_train, -1, 0.0, {0.0, 0.0, 0.0, 0.0}};
    int32_t best = -1;   // set index of the best window so far (0 / 1 of m_W)
    double best_nv = 0.0;
    m_best = -1;
    for (int32_t w = 0; w < V3B_WINDOW_COUNT; w++) {
        const int32_t cur = best == 0 ? 1 : 0;
        Cd* W = m_W.data() + cur * m_W_stride;
        double* h = m_h.data() + cur * m_h_stride;
        const double H = V3B_WINDOWS_MS[w] * 1e-3 * in.rate_sym;   // ms * 1e-3 * rate, in this order (rx_v1_eq.v3b)
        int32_t lo = 0, hi = 0, prev_lo = -1, prev_hi = -1;
        Cd L[V3B_MAX_COLUMNS * V3B_MAX_COLUMNS];
        Cd rhs[V3B_MAX_COLUMNS], y[V3B_MAX_COLUMNS];
        double sum_e2 = 0.0, sum_one_minus_h = 0.0;
        h[0] = 0.0;
        for (int32_t k = 0; k < nu; k++) {
            const double u = static_cast<double>(m_tu[k]);
            // window of the update: the known rows with |t - u| <= H (closed interval; the times increase, so the borders only move forward)
            while (lo < K && m_t[lo] < u - H)
                lo++;
            while (hi < K && m_t[hi] <= u + H)
                hi++;
            if (lo != prev_lo || hi != prev_hi) {   // the same window as the previous update (the whole burst): the same factor and the same taps, the arithmetic is identical
                const MatrixSpan<Cd> Lm(L, p, p, V3B_MAX_COLUMNS);
                const Cd* Ghi = m_G.data() + static_cast<ptrdiff_t>(hi) * V3B_PACKED_MAX;
                const Cd* Glo = m_G.data() + static_cast<ptrdiff_t>(lo) * V3B_PACKED_MAX;
                const Cd* bhi = m_b.data() + static_cast<ptrdiff_t>(hi) * V3B_MAX_COLUMNS;
                const Cd* blo = m_b.data() + static_cast<ptrdiff_t>(lo) * V3B_MAX_COLUMNS;
                for (int32_t a = 0; a < p; a++) {
                    for (int32_t b = 0; b <= a; b++)
                        Lm.at(a, b) = (Ghi[packed(a, b)] - Glo[packed(a, b)]) + (a == b ? Cd(mu, 0.0) : Cd(0.0, 0.0));
                    rhs[a] = (bhi[a] - blo[a]) + mu * in.wref[col0 + a];
                }
                if (!cholesky_factor(Lm)) {
                    m_best = -1;
                    result.status = V3bStatus::NOT_SOLVABLE;
                    return result;
                }
                for (int32_t a = 0; a < p; a++)
                    y[a] = rhs[a];
                cholesky_solve(Lm, Span<Cd>(y, p));   // y = taps of this window (reused as the output below)
                prev_lo = lo;
                prev_hi = hi;
            }
            const MatrixSpan<const Cd> Lc(L, p, p, V3B_MAX_COLUMNS);
            for (int32_t a = 0; a < p; a++)
                W[static_cast<ptrdiff_t>(k) * V3B_MAX_COLUMNS + a] = y[a];
            if (k >= 1 && npil >= V3B_MIN_PILOTS) {
                // leverage of the pilot's own row in its window, h = x^H A^-1 x (x as a column), and the residual of the pilot with the taps solved there
                const Cd* xr = m_x.data() + static_cast<ptrdiff_t>(TRAIN_LEN + k - 1) * V3B_MAX_COLUMNS;
                Cd s[V3B_MAX_COLUMNS];
                for (int32_t a = 0; a < p; a++)
                    s[a] = xr[a];
                cholesky_solve(Lc, Span<Cd>(s, p));
                double hk = 0.0;
                Cd z(0.0, 0.0);
                for (int32_t a = 0; a < p; a++) {
                    hk += (std::conj(xr[a]) * s[a]).real();
                    z += xr[a] * y[a];
                }
                h[k] = hk;
                const Cf rf = in.ref[k - 1];
                sum_e2 += std::norm(z - Cd(static_cast<double>(rf.real()), static_cast<double>(rf.imag())));
                sum_one_minus_h += 1.0 - (hk < V3B_LEVERAGE_CLIP ? hk : V3B_LEVERAGE_CLIP);
            } else if (k >= 1) {
                h[k] = 0.0;
            }
        }
        // error power of the window: pilot residual power over the mean of (1 - leverage); fewer than V3B_MIN_PILOTS pilots: the training estimate
        const double nv = npil >= V3B_MIN_PILOTS ? (sum_e2 / npil) / (sum_one_minus_h / npil) : in.nv_train;
        result.scores[w] = nv;
        if (best < 0 || nv < best_nv) {   // strictly smaller: the shorter window wins a tie (and a NaN never replaces the first)
            best = cur;
            best_nv = nv;
            result.window = w;
        }
    }
    m_best = best;
    m_window = result.window;
    m_updates = nu;
    m_p = p;
    m_stride = stride;
    m_col0 = col0;
    m_rho = in.rho;
    m_half_rows = V3B_WINDOWS_MS[result.window] * 1e-3 * in.rate_sym;
    result.nv = best_nv;
    result.half_ms = V3B_WINDOWS_MS[result.window];
    return result;
}

// rx_v1_eq.v3b_interp for payload rows: k = the last update with t_k <= t (clamped to 0 .. nu - 2), a = clamp((t - t_k) / (t_(k+1) - t_k), 0, 1)
void V3bEqualizer::apply(Span<const Cf> regs, int32_t first, int32_t rows, Span<Cf> z) const {
    MODULE_ASSERT(m_best >= 0, "V3bEqualizer::apply before a successful solve");
    if (first < 0 || rows < 0 || regs.size() < static_cast<ptrdiff_t>(rows) * m_stride || z.size() < rows)
        fatal("V3bEqualizer::apply: a span is shorter than the rows asked for");
    const Cd* W = m_W.data() + m_best * m_W_stride;
    const int32_t nu = m_updates, p = m_p;
    // the update interval of the first row (binary search over the increasing update times), then forward
    int32_t k = 0;
    {
        int32_t lo = 0, hi = nu;   // count of update times <= t of the first row
        const int32_t t0 = TRAIN_LEN + first;
        while (lo < hi) {
            const int32_t mid = (lo + hi) / 2;
            if (m_tu[mid] <= t0)
                lo = mid + 1;
            else
                hi = mid;
        }
        k = lo - 1;   // clamped to 0 .. nu - 2 (a single update: 0)
        k = k > nu - 2 ? nu - 2 : k;
        k = k < 0 ? 0 : k;
    }
    for (int32_t i = 0; i < rows; i++) {
        const int32_t t = TRAIN_LEN + first + i;
        while (k + 2 < nu && m_tu[k + 1] <= t)
            k++;
        double a = 0.0;
        if (nu >= 2) {
            a = static_cast<double>(t - m_tu[k]) / static_cast<double>(m_tu[k + 1] - m_tu[k]);
            a = a < 0.0 ? 0.0 : (a > 1.0 ? 1.0 : a);
        }
        const Cd c = ramp_factor(m_rho, static_cast<double>(first + i));
        const Cf* r = regs.data() + static_cast<ptrdiff_t>(i) * m_stride + m_col0;
        const Cd* W0 = W + static_cast<ptrdiff_t>(k) * V3B_MAX_COLUMNS;
        const Cd* W1 = nu >= 2 ? W + static_cast<ptrdiff_t>(k + 1) * V3B_MAX_COLUMNS : W0;
        Cd s0(0.0, 0.0), s1(0.0, 0.0);
        for (int32_t j = 0; j < p; j++) {
            const Cd x = Cd(static_cast<double>(r[j].real()), static_cast<double>(r[j].imag())) * c;
            s0 += x * W0[j];
            s1 += x * W1[j];
        }
        const Cd zi = (1.0 - a) * s0 + a * s1;
        z[i] = Cf(static_cast<float>(zi.real()), static_cast<float>(zi.imag()));
    }
}

void V3bEqualizer::window_sums(int32_t update, int32_t& lo, int32_t& hi, Span<Cd> A, Span<Cd> b) const {
    MODULE_ASSERT(m_best >= 0 && update >= 0 && update < m_updates, "V3bEqualizer::window_sums: no solve or the update is outside");
    if (A.size() < m_p * (m_p + 1) / 2 || b.size() < m_p)
        fatal("V3bEqualizer::window_sums: output spans too short");
    const int32_t K = TRAIN_LEN + m_updates - 1;
    const double u = static_cast<double>(m_tu[update]);
    lo = 0;
    hi = 0;
    while (lo < K && m_t[lo] < u - m_half_rows)
        lo++;
    while (hi < K && m_t[hi] <= u + m_half_rows)
        hi++;
    const Cd* Ghi = m_G.data() + static_cast<ptrdiff_t>(hi) * V3B_PACKED_MAX;
    const Cd* Glo = m_G.data() + static_cast<ptrdiff_t>(lo) * V3B_PACKED_MAX;
    const Cd* bhi = m_b.data() + static_cast<ptrdiff_t>(hi) * V3B_MAX_COLUMNS;
    const Cd* blo = m_b.data() + static_cast<ptrdiff_t>(lo) * V3B_MAX_COLUMNS;
    for (int32_t a = 0; a < m_p; a++) {
        for (int32_t c = 0; c <= a; c++)
            A[packed(a, c)] = Ghi[packed(a, c)] - Glo[packed(a, c)];
        b[a] = bhi[a] - blo[a];
    }
}

}  // namespace modem

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The float32 tie rule of the differential checkers (owner 2026-11-19, docs/cpp-port/answers-to-open-questions-20261115.md section 7, task 0074 item 6).
// Integer decisions of the C++ receiver (power edges, candidates, cells, n0, refine starts, gate pass / fail) must be identical to Python except
// float32 ties: a mismatch whose decision variable differs from the variable of the other alternative (or from its threshold) by less than the
// resolution of the float32 input, relative 1e-6 of the variable. Every mismatch is classified as FLOAT_TIE_NAME or "FAIL"; ties are counted per
// decision kind with the largest relative difference seen; any other mismatch is a failure. Tool code (not a module of cpp/src).
#ifndef MODEM_TOOLS_TIE_RULE_H
#define MODEM_TOOLS_TIE_RULE_H

#include <cmath>
#include <complex>
#include <cstdint>
#include <cstdio>
#include <cstdlib>

#include "base/buffer.h"
#include "base/span.h"
#include "rx/power_edges.h"
#include "modem_constants.h"
#include "rx/search.h"

namespace modem_tool {

static const double FLOAT_TIE_REL = 1e-6;
static const char* const FLOAT_TIE_NAME = "tie (float32 rule, answers page section 7: decision variables differ by < 1e-6 relative)";

// Equaliser tap-count selections compare leave-one-out errors (PRESS) of 36 to 78 training rows (and, in the payload retraining, the pilots): the normal matrix
// amplifies the float32 input resolution. Measured (task 0075 item 3d, Python, 845 selections of 90 generated cases: header, payload training, clock grid
// cost evaluations, payload retraining): a random relative perturbation of 1e-6 of the regressors changes a PRESS by 6e-7 (median), 9e-6 (99th percentile) and
// 1.4e-5 (maximum). A tap-count decision whose PRESS values of the chosen and the other count differ by less than PRESS_TIE_REL = 2e-5 (the measured maximum
// plus 40 %) is a float tie; the smallest gap of a real decision of 845 was 1.7e-4 (median 5e-3). Used for the kind tap_select and the clock cost evaluations.
static const double PRESS_TIE_REL = 2e-5;

// Relative difference |a - b| / max(|a|, |b|) (0 when both are 0).
inline double tie_relative_difference(double a, double b) {
    const double m = std::fmax(std::fabs(a), std::fabs(b));
    return m > 0.0 ? std::fabs(a - b) / m : 0.0;
}

// One decision kind: how many mismatches were ties, how many were failures, the largest relative difference of a tie.
struct TieCounter {
    long ties = 0;
    long fails = 0;
    double max_rel = 0.0;

    // The rule: true (and counted as a tie) when the two variables differ by less than FLOAT_TIE_REL relative; else counted as a FAIL and false.
    bool classify(double variable_a, double variable_b) {
        const double rel = tie_relative_difference(variable_a, variable_b);
        if (rel < FLOAT_TIE_REL) {
            ties++;
            if (rel > max_rel)
                max_rel = rel;
            return true;
        }
        fails++;
        return false;
    }
    // A mismatch whose variables are not both known to the checker is classified by the caller; this records the outcome.
    void record(bool tie, double rel) {
        if (tie) {
            ties++;
            if (rel > max_rel)
                max_rel = rel;
        } else {
            fails++;
        }
    }
};

// r[t] = s[t] / max(s[t - W], 1e-12 max(s[W .. n - W - 1], 1e-30)) of window_edges (W of 8 ms), in double from the C++ stream z: the decision
// variable of a power edge. `sums` and `ratio` hold at least z.size() values. Only needed when the edge lists differ.
inline void edge_ratio_table(modem::Span<const std::complex<float>> z, modem::Buffer<double>& sums, modem::Buffer<double>& ratio) {
    const int32_t n = static_cast<int32_t>(z.size());
    const int32_t w = modem::edge_window_length(8.0);
    if (n < 3 * w)
        return;
    double acc = 0.0;
    for (int32_t i = 0; i < w; i++)
        acc += static_cast<double>(z[i].real()) * z[i].real() + static_cast<double>(z[i].imag()) * z[i].imag();
    sums[0] = acc;
    for (int32_t i = 1; i <= n - w; i++) {
        const double add = static_cast<double>(z[i + w - 1].real()) * z[i + w - 1].real() + static_cast<double>(z[i + w - 1].imag()) * z[i + w - 1].imag();
        const double sub = static_cast<double>(z[i - 1].real()) * z[i - 1].real() + static_cast<double>(z[i - 1].imag()) * z[i - 1].imag();
        acc += add - sub;
        if (acc < 0.0)
            acc = 0.0;
        sums[i] = acc;
    }
    double max_after = 0.0;
    for (int32_t t = w; t < n - w; t++)
        max_after = std::fmax(max_after, sums[t]);
    const double floor_value = 1e-12 * (max_after > 1e-30 ? max_after : 1e-30);
    for (int32_t t = w; t < n - w; t++)
        ratio[t] = sums[t] / (sums[t - w] > floor_value ? sums[t - w] : floor_value);
}

// Classifies the difference of the edge list of the C++ receiver (cpp, n_cpp) and of Python (py, n_py) on the stream z by the float tie rule: every edge
// that is in only one list is a tie when its ratio differs from the threshold 1.15 or from the ratio of an edge of the other list within W (two peaks
// inside one distance window compete by height; a plateau or a neighbouring sample can win by rounding) by less than FLOAT_TIE_REL. Returns true when
// the lists are equal or every difference is a tie; `counter` receives the ties (and the failures). `detail` prints a line per failing edge.
inline bool classify_edge_lists(modem::Span<const std::complex<float>> z, modem::Span<const int64_t> cpp, modem::Span<const int64_t> py,
                                modem::Buffer<double>& sums, modem::Buffer<double>& ratio, TieCounter& counter, bool detail, long long case_id) {
    const int32_t n_cpp = static_cast<int32_t>(cpp.size()), n_py = static_cast<int32_t>(py.size());
    bool differ = n_cpp != n_py;
    for (int32_t i = 0; !differ && i < n_cpp; i++)
        differ = cpp[i] != py[i];
    if (!differ)
        return true;
    edge_ratio_table(z, sums, ratio);
    const int32_t w = modem::edge_window_length(8.0);
    const int64_t nz = z.size();
    bool all_ties = true;
    for (int side = 0; side < 2; side++) {
        const modem::Span<const int64_t> mine = side == 0 ? cpp : py;
        const int32_t n_mine = side == 0 ? n_cpp : n_py;
        const modem::Span<const int64_t> other = side == 0 ? py : cpp;
        const int32_t n_other = side == 0 ? n_py : n_cpp;
        for (int32_t i = 0; i < n_mine; i++) {
            bool present = false;
            for (int32_t j = 0; j < n_other; j++)
                present = present || other[j] == mine[i];
            if (present)
                continue;
            const int64_t t = mine[i] / 4;
            double best_rel = 1e9;
            if (t >= w && t < nz - w) {
                best_rel = tie_relative_difference(ratio[t], modem::EDGE_RATIO);
                for (int32_t j = 0; j < n_other; j++) {
                    const int64_t t2 = other[j] / 4;
                    if (t2 >= w && t2 < nz - w && std::llabs(t2 - t) < w)
                        best_rel = std::fmin(best_rel, tie_relative_difference(ratio[t], ratio[t2]));
                }
            }
            const bool tie = best_rel < FLOAT_TIE_REL;
            counter.record(tie, best_rel);
            all_ties = all_ties && tie;
            if (!tie && detail)
                printf("DETAIL case=%lld edge %lld (t=%lld, in the %s list only) ratio %.9g threshold %.3g: not a tie (best rel %.3g)\n", case_id, static_cast<long long>(mine[i]),
                       static_cast<long long>(t), side == 0 ? "C++" : "Python", t >= w && t < nz - w ? ratio[t] : -1.0, modem::EDGE_RATIO, best_rel);
        }
    }
    return all_ties;
}

// Power of the band hypothesis `h` after the edge at decimated index `e`, in double: sum over the 2048-point periodogram of the stream (window [e, min(e + 2048, size)))
// weighted with the band table of BurstSearch (w = band_weights(), 9 x 2048), divided by the window length: the variable the band hypothesis of the ranking is the
// argmax of (rx_v1_search.rank_hypotheses `pa`). Direct DFT (only evaluated when the band hypotheses of the two languages differ).
inline double band_power_after(modem::Span<const float> w, int32_t h, modem::Span<const std::complex<float>> z, int64_t e) {
    const int32_t npsd = modem::SEARCH_NPSD;
    int64_t b = e + modem::SEARCH_RANK_AFTER;
    if (b > z.size())
        b = z.size();
    const int32_t len = static_cast<int32_t>(b - e);
    if (len <= 0)
        return 0.0;
    const double pi = 3.14159265358979323846;
    double c[modem::SEARCH_NPSD], s[modem::SEARCH_NPSD];
    for (int32_t k = 0; k < npsd; k++) {
        c[k] = std::cos(2.0 * pi * k / npsd);
        s[k] = -std::sin(2.0 * pi * k / npsd);
    }
    double total = 0.0;
    for (int32_t bin = 0; bin < npsd; bin++) {
        double re = 0.0, im = 0.0;
        for (int32_t n = 0; n < len; n++) {
            const int32_t k = static_cast<int32_t>((static_cast<int64_t>(n) * bin) % npsd);
            const double xr = z[e + n].real(), xi = z[e + n].imag();
            re += xr * c[k] - xi * s[k];
            im += xr * s[k] + xi * c[k];
        }
        total += static_cast<double>(w[h * npsd + bin]) * (re * re + im * im);
    }
    return total / len;
}

// Cell tie of the full search of one edge (named tie "coarse-peak argmax": the third decision of _cells, the next-highest coarse row, taken
// as np.argmax / the first maximum). The C++ search and Python pick different fine cells when two coarse rows of one map have peaks within the float rule of
// each other (exactly equal in float32 in most cases: C++ takes the lower index; Python's float64 values order them by their last digits), because the fine stage
// of the two rows gives different cells. Decided here on the C++ values only: for every pair of rows of one hypothesis map (the maps of the hypotheses of `rk`) whose
// peaks differ by less than FLOAT_TIE_REL relative, the selection `cells()` is run again with either row of the pair put above the other (all other maps unchanged; the
// hypothesis choice of search_ranked repeated: fine stage for the maps within 0.85 of the best peak, best fine rho wins). True when one of these re-runs gives the best
// cell of Python (same n0, rho within 1e-3); `rel` receives the relative difference of that pair. Only used when the best cells differ.
inline bool cell_explained_by_peak_tie(modem::BurstSearch& search, modem::Span<const std::complex<float>> z, int64_t edge, const modem::Ranking& rk, int64_t py_n0,
                                       double py_rho, double& rel) {
    const int32_t rows = modem::SEARCH_COARSE_POSITIONS;
    const int64_t c = (edge + 256) / 4;
    int32_t hyps[3];
    const int32_t n_h = modem::BurstSearch::hypotheses(rk, modem::Span<int32_t>(hyps, 3));
    float peaks[3][modem::SEARCH_COARSE_POSITIONS];
    int32_t f_hz[3];
    float map_max[3];
    int32_t n_maps = 0;
    for (int32_t i = 0; i < n_h; i++) {
        f_hz[n_maps] = static_cast<int32_t>(SEARCH_HYPOTHESES_HZ[hyps[i]]);
        if (!search.coarse(z, 0, c, f_hz[n_maps], modem::Span<float>(peaks[n_maps], rows)))
            continue;
        float mx = 0.0f;
        for (int32_t j = 0; j < rows; j++)
            mx = peaks[n_maps][j] > mx ? peaks[n_maps][j] : mx;
        map_max[n_maps++] = mx;
    }
    if (n_maps == 0)
        return false;
    float best_max = 0.0f;
    for (int32_t m = 0; m < n_maps; m++)
        best_max = map_max[m] > best_max ? map_max[m] : best_max;
    // best cell over the maps with the map `swap_map` taken from `tmp` instead of its own peaks (swap_map < 0: none)
    auto best_cell = [&](int32_t swap_map, modem::Span<const float> tmp, modem::SearchCell& out) {
        bool have = false;
        for (int32_t m = 0; m < n_maps; m++) {
            if (static_cast<double>(map_max[m]) < modem::SEARCH_FINE_RATIO * static_cast<double>(best_max))
                continue;
            modem::SearchCell found[modem::SEARCH_MAX_CELLS];
            const modem::Span<const float> p = m == swap_map ? tmp : modem::Span<const float>(peaks[m], rows);
            const int32_t k = search.cells(z, 0, f_hz[m], c, p, modem::Span<modem::SearchCell>(found, modem::SEARCH_MAX_CELLS));
            if (k > 0 && (!have || found[0].rho > out.rho)) {
                out = found[0];
                have = true;
            }
        }
        return have;
    };
    float tmp[modem::SEARCH_COARSE_POSITIONS];
    for (int32_t m = 0; m < n_maps; m++) {
        if (static_cast<double>(map_max[m]) < modem::SEARCH_FINE_RATIO * static_cast<double>(best_max))
            continue;
        int32_t tried = 0;
        for (int32_t i = 0; i < rows && tried < 64; i++) {
            for (int32_t j = i + 1; j < rows && tried < 64; j++) {
                if (!(peaks[m][i] > 0.0f) || !(peaks[m][j] > 0.0f))
                    continue;
                const double r = tie_relative_difference(peaks[m][i], peaks[m][j]);
                if (r >= FLOAT_TIE_REL)
                    continue;
                tried++;
                for (int32_t side = 0; side < 2; side++) {
                    for (int32_t k = 0; k < rows; k++)
                        tmp[k] = peaks[m][k];
                    const float top = (peaks[m][i] > peaks[m][j] ? peaks[m][i] : peaks[m][j]) * (1.0f + 4.0f * static_cast<float>(FLOAT_TIE_REL));
                    tmp[side == 0 ? i : j] = top;
                    modem::SearchCell got;
                    if (best_cell(m, modem::Span<const float>(tmp, rows), got) && got.n0 == py_n0 && std::fabs(got.rho - py_rho) <= 1e-3) {
                        rel = r;
                        return true;
                    }
                }
            }
        }
    }
    return false;
}

// ---------------------------------------------------------------- task 0075 item 3b: float -> int8 quantiser and the demapper in front of it
// The rule is extended to the quantiser (owner 2026-11-20): the demapper runs in float32, the quantiser in double on float32 LLRs, Python in float64. Kinds:
//   quant_half_edge  q differs by 1 where the scaled value |llr x scale| lies within float32 rounding of a x.5 boundary (round half to even)
//   quant_clip_edge  the same at the boundary 126.5 below the clip value 127 (the clip itself cannot differ: rint(127.5) = 128 clips to 127 like 127)
//   llr_sign         the LLR has the other sign in C++ and in Python where |llr| is within the float32 resolution of the demapper (q is 0 on both sides
//                    unless the scale is huge; counted because the sign decides the bit of an erased-looking value)
// Within float32 rounding = the distance to the edge is below FLOAT_TIE_REL x max(|v|, 1) plus `extra`, the float32 resolution of the demapper in units of v
// (the squared distances of the max-log LLR cancel; the caller passes scale x 4e-7 x 2 (|y| + 2) / nv, the bound of the LLR error). Any other q difference is a FAIL.
struct QuantiserTies {
    TieCounter half_edge, clip_edge, llr_sign;
};

// One mismatch q_cpp != q_py of one entry, scaled values v_cpp = llr_cpp x scale_cpp and v_py = llr_py x scale_py (signed, before rounding). True (counted
// in the matching kind) when |q_cpp - q_py| == 1 and both values lie within the rule's distance of the same x.5 edge; else counted as a FAIL in half_edge.
inline bool classify_quantiser_mismatch(int32_t q_cpp, int32_t q_py, double v_cpp, double v_py, double extra, QuantiserTies& ties) {
    const double a = std::fabs(v_cpp), b = std::fabs(v_py);
    const double edge = std::floor(a) + 0.5;
    const double rel_a = std::fabs(a - edge), rel_b = std::fabs(b - edge);
    const double tol = FLOAT_TIE_REL * std::fmax(std::fmax(a, b), 1.0) + extra;
    const bool tie = std::abs(q_cpp - q_py) == 1 && rel_a <= tol && rel_b <= tol;
    const modem::NonNull<TieCounter> kind(std::fabs(edge - 126.5) < 1e-9 ? ties.clip_edge : ties.half_edge);
    kind->record(tie, tie ? std::fmax(rel_a, rel_b) / std::fmax(std::fmax(a, b), 1.0) : 1.0);
    return tie;
}

// An LLR sign flip between C++ and Python: a tie when both |llr| are below `bound` (the float32 resolution of the demapper for this symbol, plus
// FLOAT_TIE_REL x the mean |llr| of the codeword given by the caller as part of `bound`); counted in llr_sign, else a FAIL there.
inline bool classify_llr_sign(double llr_cpp, double llr_py, double bound, QuantiserTies& ties) {
    const bool tie = std::fabs(llr_cpp) <= bound && std::fabs(llr_py) <= bound;
    ties.llr_sign.record(tie, tie ? std::fmax(std::fabs(llr_cpp), std::fabs(llr_py)) / bound * FLOAT_TIE_REL : 1.0);
    return tie;
}

// ---------------------------------------------------------------- task 0075 item 3b: sample-clock grid search (rx/clock_grid.h)
// Kind clock_grid_argmin: the first minimum of the 13 grid costs differs between C++ and Python by one grid point and the Python costs of the two points
// (the one Python chose and the one C++ chose) differ by less than FLOAT_TIE_REL relative + `extra` (the float32 error of the costs, passed by the caller).
// Any other argmin mismatch is a FAIL. The estimate of a tie differs by the difference of two parabolas through neighbouring triples; the caller checks it
// against its own bound.
inline bool classify_clock_grid_argmin(int32_t best_cpp, int32_t best_py, modem::Span<const double> costs_py, double extra, TieCounter& counter) {
    if (best_cpp == best_py)
        return true;
    const bool near = best_cpp >= 0 && best_py >= 0 && std::abs(best_cpp - best_py) == 1;
    const double r = near ? tie_relative_difference(costs_py[best_cpp], costs_py[best_py]) : 1.0;
    const bool tie = near && r < FLOAT_TIE_REL + extra;
    counter.record(tie, tie ? r : 1.0);
    return tie;
}

// ---------------------------------------------------------------- task 0075 item 3b stage 15: gain / phase tracking (cpp/src/rx/tracking.h)
// The tracker runs in double on float32 pilots, but its ramp spectrum is a float32 FFT and the Python reference a double one. Kinds (variables taken from the C++ run):
//   ramp_argmax        the argmax bin of the ramp spectrum differs: |X| at the two bins within FLOAT_TIE_REL relative
//   global_argmax      the argmax of the static-model grid (2001 values) differs: the peak and the runner-up within FLOAT_TIE_REL relative
//   half_window        the chosen half window differs: the leave-one-out error of the deciding candidate (the longer of the two chosen) within FLOAT_TIE_REL of the
//                      threshold smallest error x (1 + tol)
//   static_local       the static / local header gain decision differs: vl within FLOAT_TIE_REL of 0.8 x vg
// A mismatch outside the rule is a FAIL in its kind. After a tie the dependent values (gain tracks, noise) of that case differ legitimately and are not compared.
struct TrackingTies {
    TieCounter ramp_argmax, global_argmax, half_window, static_local;
};

inline bool classify_ramp_argmax(double x_cpp_bin, double x_python_bin, TrackingTies& ties) { return ties.ramp_argmax.classify(x_cpp_bin, x_python_bin); }

inline bool classify_global_argmax(double peak, double runner_up, TrackingTies& ties) { return ties.global_argmax.classify(peak, runner_up); }

// loo[0 .. n) of the candidates (ascending half windows), indices of the chosen candidate in C++ and in Python; tol = ADAPT_TOL
inline bool classify_half_window(modem::Span<const double> loo, int32_t chosen_cpp, int32_t chosen_python, double tol, TrackingTies& ties) {
    const int32_t n = static_cast<int32_t>(loo.size());
    double best = loo[0];
    for (int32_t i = 1; i < n; i++)
        best = loo[i] < best ? loo[i] : best;
    const int32_t deciding = chosen_cpp > chosen_python ? chosen_cpp : chosen_python;
    return ties.half_window.classify(loo[deciding], best * (1.0 + tol));
}

inline bool classify_static_local(double vl, double vg, double ratio, TrackingTies& ties) { return ties.static_local.classify(vl, ratio * vg); }

}  // namespace modem_tool

#endif

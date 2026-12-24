// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/power_edges.h"

#include <cmath>
#include <utility>

#include "base/check.h"
#include "base/string.h"
#include "modem_constants.h"
#include "rx/idle_kernel.h"

namespace modem {

typedef std::complex<float> Cf;

namespace {

const double FSD = FS / 4.0;   // 56 600 S/s

}  // namespace

int32_t edge_window_length(double win_ms) { return static_cast<int32_t>(win_ms * 1e-3 * FSD); }

PowerEdges::PowerEdges(Buffer<double>&& sums, Buffer<double>&& r, Buffer<int32_t>&& peaks, Buffer<int32_t>&& order,
                       Buffer<int32_t>&& scratch, Buffer<uint8_t>&& keep)
    : m_sums(std::move(sums)), m_r(std::move(r)), m_peaks(std::move(peaks)), m_order(std::move(order)), m_scratch(std::move(scratch)),
      m_keep(std::move(keep)) {}

PowerEdges::PowerEdges(PowerEdges&& other)
    : m_sums(std::move(other.m_sums)), m_r(std::move(other.m_r)), m_peaks(std::move(other.m_peaks)), m_order(std::move(other.m_order)),
      m_scratch(std::move(other.m_scratch)), m_keep(std::move(other.m_keep)) {}

ErrorOr<PowerEdges> PowerEdges::create(int32_t max_z) {
    if (max_z < 1)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("PowerEdges: max_z must be positive")};
    auto a = Buffer<double>::create(max_z);
    auto b = Buffer<double>::create(max_z);
    auto c = Buffer<int32_t>::create(max_z);
    auto d = Buffer<int32_t>::create(max_z);
    auto e = Buffer<int32_t>::create(max_z);
    auto f = Buffer<uint8_t>::create(max_z);
    if (a.is_error() || b.is_error() || c.is_error() || d.is_error() || e.is_error() || f.is_error())
        return Error{ErrorCode::OUT_OF_MEMORY, String::from_literal("PowerEdges: out of memory")};
    return PowerEdges(a.release_value(), b.release_value(), c.release_value(), d.release_value(), e.release_value(), f.release_value());
}

ErrorOr<WindowEdges> PowerEdges::window_edges(Span<const Cf> z, int64_t z0, double win_ms, double ratio, Span<int64_t> edges) {
    const int32_t n = static_cast<int32_t>(z.size());
    if (n > m_sums.size())
        return Error{ErrorCode::ABOVE_CAPACITY, String::format("window_edges: %d samples above the capacity %d", n, static_cast<int>(m_sums.size()))};
    const int32_t w = edge_window_length(win_ms);
    if (w < 1)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("window_edges: window shorter than one sample")};
    if (n < 3 * w)
        return WindowEdges{0, 0};
    // window sums s[i], i = 0 .. n - w (double; the first one exact, then running sums): the kernel of idle_kernel.h
    idle_window_sums(z.slice(0, n), w, m_sums.span());
    // t = w .. n - w - 1; r index i = t - w
    const int32_t n_r = n - 2 * w;
    double max_after = 0.0;
    for (int32_t t = w; t < n - w; t++)
        if (m_sums[t] > max_after)
            max_after = m_sums[t];
    const double floor_value = 1e-12 * (max_after > 1e-30 ? max_after : 1e-30);
    for (int32_t i = 0; i < n_r; i++) {
        const double after = m_sums[i + w], before = m_sums[i];
        m_r[i] = after / (before > floor_value ? before : floor_value);
    }
    // scipy _local_maxima_1d: strict rise on the left, plateau allowed, the middle sample of the plateau
    int32_t n_peaks = 0;
    {
        int32_t i = 1;
        const int32_t i_max = n_r - 1;
        while (i < i_max) {
            if (m_r[i - 1] < m_r[i]) {
                int32_t ahead = i + 1;
                while (ahead < i_max && m_r[ahead] == m_r[i])
                    ahead++;
                if (m_r[ahead] < m_r[i]) {
                    const int32_t left = i, right = ahead - 1;
                    m_peaks[n_peaks++] = (left + right) / 2;
                    i = ahead;
                }
            }
            i++;
        }
    }
    // height filter (>= ratio)
    int32_t n_high = 0;
    for (int32_t j = 0; j < n_peaks; j++)
        if (m_r[m_peaks[j]] >= ratio)
            m_peaks[n_high++] = m_peaks[j];
    n_peaks = n_high;
    // scipy _select_by_peak_distance: highest first, a kept peak removes every other peak closer than w; equal heights: stable order
    // by height ascending, processed from the end (so the later peak of equal height is considered first)
    for (int32_t j = 0; j < n_peaks; j++) {
        m_order[j] = j;
        m_keep[j] = 1;
    }
    // bottom-up merge sort of m_order by (height ascending, index ascending)
    for (int32_t width = 1; width < n_peaks; width *= 2) {
        for (int32_t lo = 0; lo < n_peaks; lo += 2 * width) {
            const int32_t mid = lo + width < n_peaks ? lo + width : n_peaks;
            const int32_t hi = lo + 2 * width < n_peaks ? lo + 2 * width : n_peaks;
            int32_t a = lo, b = mid, o = lo;
            while (a < mid && b < hi) {
                if (m_r[m_peaks[m_order[b]]] < m_r[m_peaks[m_order[a]]])
                    m_scratch[o++] = m_order[b++];
                else
                    m_scratch[o++] = m_order[a++];
            }
            while (a < mid)
                m_scratch[o++] = m_order[a++];
            while (b < hi)
                m_scratch[o++] = m_order[b++];
        }
        for (int32_t j = 0; j < n_peaks; j++)
            m_order[j] = m_scratch[j];
    }
    for (int32_t jj = n_peaks - 1; jj >= 0; jj--) {
        const int32_t j = m_order[jj];
        if (m_keep[j] == 0)
            continue;
        for (int32_t k = j - 1; k >= 0 && m_peaks[j] - m_peaks[k] < w; k--)
            m_keep[k] = 0;
        for (int32_t k = j + 1; k < n_peaks && m_peaks[k] - m_peaks[j] < w; k++)
            m_keep[k] = 0;
    }
    int32_t n_edges = 0, dropped = 0;
    for (int32_t j = 0; j < n_peaks; j++) {
        if (m_keep[j] == 0)
            continue;
        if (n_edges >= edges.size()) {
            dropped++;
            continue;
        }
        edges[n_edges++] = 4 * (z0 + static_cast<int64_t>(w) + m_peaks[j]);
    }
    return WindowEdges{n_edges, dropped};
}

}  // namespace modem

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Power edges of burst search v2 (analysis/rx_v1_search.py window_edges): rising power edges of the decimated stream z.
//   P = |z|^2, W = int(win_ms x 56600 / 1000) (8 ms: 452), s[i] = sum P[i, i + W) (window sums, double),
//   r[t] = s[t] / max(s[t - W], 1e-12 x max(s[W .. n - W - 1], 1e-30)) for t = W .. n - W - 1,
//   peaks of r with height >= ratio (1.15) and distance W, as scipy.signal.find_peaks(r, height=ratio, distance=W); the edge is the
//   INPUT sample index 4 t (int64, plus the stream offset of z).
//
// Interpretations (review-package-0073.md, decided by the coordinator): (1) equal heights of two peaks inside one distance window are
// resolved by a STABLE order (scipy's quicksort order is unspecified; with float data it never happens); (2) the epsilon floor uses the
// maximum of the retained buffer z (batch: the whole array, as Python); (3) window sums are running sums in double (re-computed exactly at
// the start), not the direct convolution of NumPy: the difference is below 1e-13 relative.
// No state between calls (batch form); the scratch is sized in create().
#ifndef MODEM_RX_POWER_EDGES_H
#define MODEM_RX_POWER_EDGES_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "forward.h"

namespace modem {

static constexpr int32_t EDGE_WINDOW_MS_X10 = 80;   // 8.0 ms
static constexpr double EDGE_RATIO = 1.15;

// W of the edge detector: int(win_ms x 1e-3 x 56600).
int32_t edge_window_length(double win_ms);

struct WindowEdges {
    int32_t count;      // edges written to the output
    int32_t dropped;    // edges found beyond the capacity of the output (not written)
};

class PowerEdges {
public:
    // max_z: the longest decimated stream window_edges() will be given.
    static ErrorOr<PowerEdges> create(int32_t max_z);
    PowerEdges(PowerEdges&& other);
    PowerEdges(const PowerEdges&) = delete;
    PowerEdges& operator=(const PowerEdges&) = delete;
    PowerEdges& operator=(PowerEdges&&) = delete;

    // rx_v1_search.window_edges(z, win_ms, ratio): z.size() <= max_z. Writes the edges (input indices 4 t + 4 z0, increasing) and returns
    // their number (capacity edges.size() >= z.size() / (W + 1) + 1 is enough; edges beyond the capacity are not written and counted in `dropped`, the
    // scan continues; no error). z0: absolute decimated index of z[0] (the edge value is 4 (z0 + t)); 0 in batch use.
    ErrorOr<WindowEdges> window_edges(Span<const std::complex<float>> z, int64_t z0, double win_ms, double ratio, Span<int64_t> edges);

private:
    PowerEdges(Buffer<double>&& sums, Buffer<double>&& r, Buffer<int32_t>&& peaks, Buffer<int32_t>&& order, Buffer<int32_t>&& scratch,
               Buffer<uint8_t>&& keep);
    Buffer<double> m_sums;
    Buffer<double> m_r;
    Buffer<int32_t> m_peaks;
    Buffer<int32_t> m_order;
    Buffer<int32_t> m_scratch;
    Buffer<uint8_t> m_keep;
};

}  // namespace modem

#endif

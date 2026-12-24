// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Fine timing and CFO of a burst candidate (analysis/rx_v1_sync.py refine, matched_filter, derotate; docs/cpp-handoff.md R1).
// One candidate per call, nothing kept between calls (rule 1): the window y[n0 - 416, n0 + 8736) (13 symbols of margin before the preamble,
// 260 header symbols + 13 symbols after) is derotated by the candidate's CFO (phase from the ABSOLUTE stream index, double), filtered with the
// plain RRC at 32 samples per symbol (513 taps), and
//   start   = n0 + argmax_o | sum_i mf[n0 + o + 32 i] conj(PREAMBLE[i]) |, o = -96 .. 96 (first maximum),
//   frac    = clip(0.5 (c[-1] - c[+1]) / (c[-1] - 2 c[0] + c[+1]), -1, 1) for an interior maximum, else 0,
//   cfo_new = cfo + clip(slope x 7075 / (2 pi), -150, 150), slope = weighted least-squares line through unwrap(angle(q)) at the abscissae
//             [15.5, 47.5, header pilot positions] with weights [sqrt 32, sqrt 32, 1 ...] (np.polyfit semantics: weights multiply residuals).
// Interpretation (decided): the matched filter is evaluated directly at the outputs that are used (2209 contiguous ones around the preamble
// and 260 header symbols) instead of Python's fftconvolve(..., "same") over the whole window: the same values (the zero padding of the window
// ends reaches none of the used outputs, which are at least 320 samples from the start and 352 from the end; the filter reaches 256).
#ifndef MODEM_RX_REFINE_H
#define MODEM_RX_REFINE_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "forward.h"

namespace modem {

static constexpr int32_t REFINE_SEARCH = 3;                  // symbols
static constexpr int32_t REFINE_MARGIN = 10;                 // symbols
static constexpr int32_t REFINE_HEADER_PILOTS = 14;
static constexpr int32_t REFINE_MF_TAPS = 513;
static constexpr int32_t REFINE_WINDOW_BEFORE = (REFINE_SEARCH + REFINE_MARGIN) * 32;                       // 416
static constexpr int32_t REFINE_WINDOW_LENGTH = (260 + 2 * (REFINE_SEARCH + REFINE_MARGIN)) * 32 + 0;     // 9152 - 0: lo .. hi
static constexpr double REFINE_CLIP_HZ = 150.0;

struct RefineResult {
    bool valid;        // false = None (window outside the stream)
    int64_t start;     // preamble symbol 0, integer input index
    double start_f;    // start + fractional part
    double cfo_hz;
};

class Refiner {
public:
    static ErrorOr<Refiner> create();
    Refiner(Refiner&& other);
    Refiner(const Refiner&) = delete;
    Refiner& operator=(const Refiner&) = delete;
    Refiner& operator=(Refiner&&) = delete;

    // rx_v1_sync.refine(y, n0, cfo): y holds the stream from the absolute input index y0 on. valid == false when the window
    // [n0 - 416, n0 + 8736) is not inside y.
    RefineResult refine(Span<const std::complex<float>> y, int64_t y0, int64_t n0, double cfo_hz);

private:
    Refiner(Buffer<float>&& mf, Buffer<std::complex<float>>&& pre, Buffer<std::complex<float>>&& seg, Buffer<std::complex<float>>&& mfo,
            Buffer<int32_t>&& hdr_pilot, Buffer<std::complex<float>>&& hdr_ref);
    Buffer<float> m_mf;                       // 513 taps
    Buffer<std::complex<float>> m_pre;        // PREAMBLE, 64
    Buffer<std::complex<float>> m_seg;        // derotated window, 9152
    Buffer<std::complex<float>> m_mfo;        // matched filter outputs, 2209
    Buffer<int32_t> m_hdr_pilot;              // 64 + header pilot positions, 14
    Buffer<std::complex<float>> m_hdr_ref;    // pilot_values(14, 2)
};

}  // namespace modem

#endif

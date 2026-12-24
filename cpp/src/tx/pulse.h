// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// RRC pulse shaping and burst ramps of frame v1 (sounder/pulse.py rrc, sounder/frame_v1.py _rrc, shape, ramp_window).
// Float type: taps and samples are float32; the taps are computed in double and rounded once (error below 6e-8 per tap); the
// convolution sums at most span + 1 = 17 products per output sample in float (sequentially, no fused reordering, no -ffast-math).
// Pure functions on plain data, no state. Scalar code: the specification; a NEON variant is written only if the board needs it.
#ifndef MODEM_TX_PULSE_H
#define MODEM_TX_PULSE_H

#include <complex>
#include <cstdint>

#include "forward.h"

namespace modem {

// Number of taps of the RRC of `span` symbols at `sps` samples per symbol: span x sps + 1.
int32_t rrc_tap_count(int32_t sps, int32_t span);

// sounder/pulse.py rrc(alpha, sps, span) with, for kaiser_beta > 0, the TX window of frame_v1._rrc(sps, span, beta): taps times
// np.kaiser(len, beta), renormalised to unit energy; kaiser_beta == 0 gives the plain RRC (unit energy). out.size() must be
// rrc_tap_count(sps, span). Errors: sps < 1, span < 2, span x sps odd (the Python tap grid needs it even), alpha outside (0, 1),
// kaiser_beta < 0 or NaN. A wrong size aborts (a programming error).
ErrorOr<void> rrc_taps(double alpha, int32_t sps, int32_t span, double kaiser_beta, Span<float> out);

// frame_v1.py RAMP_SHAPES.
enum class RampShape : uint8_t { RAISED_COSINE, HANN_SQUARED, BLACKMAN };

// frame_v1.py ramp_window(n, kind): rising edge of n samples, t = (i + 0.5) / n; raised cosine (= sounder/pulse.py rc_ramp),
// its square, or the rising half of a Blackman window. An empty `out` is allowed (no samples).
void ramp_window(RampShape shape, Span<float> out);

// frame_v1.py shape(): full convolution of the symbols (one per sps samples, zeros between) with the taps, ADDED to out:
// out[k x sps + j] += symbols[k] x taps[j]. out.size() must be symbols.size() x sps + taps.size() - 1. The caller clears out for a
// plain `shape()`; frame_v1.build_burst adds the base and the payload segments into one buffer in the same way. Errors: sps < 1, no taps;
// a wrong out size aborts (a programming error).
ErrorOr<void> shape_add(Span<const std::complex<float>> symbols, int32_t sps, Span<const float> taps, Span<std::complex<float>> out);

// The samples first .. first + out.size() - 1 of that full convolution, ADDED to out (out[i] is sample first + i): every output sample is computed on
// its own from the symbols and the taps, in the same order of operations as shape_add, so a range gives the same bits as the same samples of the
// whole (task 0073 item 3b: block-wise rendering). Errors: sps < 1, no taps, first < 0 or the range beyond the convolution.
ErrorOr<void> shape_add_range(Span<const std::complex<float>> symbols, int32_t sps, Span<const float> taps, ptrdiff_t first, Span<std::complex<float>> out);

}  // namespace modem

#endif

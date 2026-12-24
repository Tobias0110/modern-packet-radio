// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Known sequences and amplitudes of a burst: Frank polyphase code (preamble 8 x 8, training 6 x 6) and the segment amplitude
// (sounder/frame_v1.py frank, segment_amplitude). Pure functions. Float type: float32 (angles reduced exactly in integers, then
// cos / sin in double, stored as float).
#ifndef MODEM_TX_SEQUENCES_H
#define MODEM_TX_SEQUENCES_H

#include <complex>
#include <cstdint>

#include "forward.h"

namespace modem {

// frank(m): s[k] = exp(2 pi j (k div m) (k mod m) / m), k = 0 .. m x m - 1. Error: m < 1. out.size() != m x m aborts (a programming error).
ErrorOr<void> frank(int32_t m, Span<std::complex<float>> out);

// segment_amplitude(sps) = sqrt(sps / AMP_REF_SPS): equal mean power in every segment. sps >= 1 (programming error otherwise).
double segment_amplitude(int32_t sps);

}  // namespace modem

#endif

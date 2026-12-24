// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Soft demapper of frame v1 (modem/fec.py soft_demap, task 0075 item 3b): exact max-log LLRs of the Gray-mapped square QAM,
// LLR = (d1^2 - d0^2) / noise_var per bit, where d0 / d1 are the distances of the received value to the nearest level of the axis whose
// bit is 0 / 1; LLR > 0 means bit 0. Bits of one symbol: I axis first (MSB first), then Q axis, as in tx/mapper.h.
// This is the scalar kernel and the specification; float32 throughout (the Python function runs in float64 unless PR.on("demap")), the
// levels are computed in double and stored as float. Pure function on plain data, no state (rule 1 of the streaming-ready design).
#ifndef MODEM_RX_DEMAP_H
#define MODEM_RX_DEMAP_H

#include <complex>
#include <cstdint>

#include "forward.h"

namespace modem {

// y: n equalised symbols (unit-energy constellation); noise_var: one value per symbol (size n) or a single value for all (size 1),
// bits_per_symbol 2 / 4 / 6; llr: n x bits_per_symbol values.
// Error: bits_per_symbol not 2 / 4 / 6. Wrong sizes abort (a programming error). A noise variance that is not finite and positive gives ERASED (llr set to all zeros), not an error.
ErrorOr<SoftStatus> soft_demap(Span<const std::complex<float>> y, Span<const float> noise_var, int32_t bits_per_symbol, Span<float> llr);

}  // namespace modem

#endif

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// K = 7 (133, 171) convolutional encoder with tail termination (modem/fec.py conv_encode). One call encodes one codeword.
#ifndef MODEM_FEC_CONV_ENCODER_H
#define MODEM_FEC_CONV_ENCODER_H

#include <cstdint>

#include "forward.h"

namespace modem {

// modem/fec.py conv_encode(): info bits (0 / 1 per byte, K = info.size() >= 1) -> 2 x (K + CONV_TAIL) coded bits A1 B1 A2 B2 ...
// (A = generator 133 octal, B = 171 octal), CONV_TAIL zero bits appended before encoding, encoder starts in state 0 and ends in
// state 0. Errors: K < 1, an info bit above 1. coded.size() != 2 x (K + CONV_TAIL) aborts (a programming error).
ErrorOr<void> conv_encode(Span<const uint8_t> info, Span<uint8_t> coded);

}  // namespace modem

#endif

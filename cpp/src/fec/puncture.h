// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Puncturing patterns of the 11 modes and the soft-value depuncturing (modem/fec.py PUNCT, MODES, coded_bits, depuncture).
// This is the ONE place of the pattern table: the encoder side (puncture_bits) and the decoder side (depuncture_soft) use it.
#ifndef MODEM_FEC_PUNCTURE_H
#define MODEM_FEC_PUNCTURE_H

#include <cstdint>

#include "forward.h"

namespace modem {

static constexpr int32_t PUNCTURE_MAX_PERIOD = 10;   // longest pattern (rate 5/6)

// One puncturing pattern over the coded bits A1 B1 A2 B2 ... (1 = kept), repeated (np.resize) over the codeword.
struct PuncturePattern {
    int32_t period;                        // 2 / 4 / 6 / 10
    int32_t kept_per_period;               // number of ones in one period
    uint8_t kept[PUNCTURE_MAX_PERIOD];     // first `period` entries are used
};

// modem/fec.py PUNCT[MODES[mode]["rate"]]: the pattern of a ladder mode 0..N_MODES-1 (from the generated constants).
ErrorOr<PuncturePattern> puncture_pattern(int32_t mode);

// modem/fec.py coded_bits(): kept bits of a codeword of k_info info bits, 2 x (k_info + CONV_TAIL) before puncturing.
int32_t coded_bits(int32_t k_info, const PuncturePattern& pattern);

// modem/fec.py puncture(): the kept bits (0 / 1 per byte) of a full coded stream A1 B1 A2 B2 ... of full.size() bits, in order.
// kept.size() must be the number of kept positions of full.size() (= coded_bits for full.size() = 2 x (K + CONV_TAIL)); otherwise the call aborts (a programming error).
// Bit values are copied, not checked.
void puncture_bits(Span<const uint8_t> full, const PuncturePattern& pattern, Span<uint8_t> kept);

// modem/fec.py depuncture(): kept soft values in order -> full stream with 0 (no information) at punctured positions.
// kept.size() must equal the number of kept positions of full.size() (checked in debug builds; decode_codeword checks it).
void depuncture_soft(Span<const int8_t> kept, const PuncturePattern& pattern, Span<int8_t> full);

}  // namespace modem

#endif

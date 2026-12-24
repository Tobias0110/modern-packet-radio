// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Scalar Viterbi kernel: the specification of the integer decoder (audit 5.4 option B) and the reference of every test.
#include <cstring>

#include "fec/viterbi_kernel.h"
#include "base/span.h"
#include "modem_constants.h"

namespace modem {

namespace {

int32_t parity(uint32_t value) {
    int32_t p = 0;
    for (; value != 0; value &= value - 1)
        p ^= 1;
    return p;
}

// modem/fec.py _OUTT[s, u]: output index 2A + B when input u enters the shift register holding state s.
uint8_t output_index(int32_t state, int32_t input) {
    const uint32_t reg = (static_cast<uint32_t>(input) << 6) | static_cast<uint32_t>(state);
    return static_cast<uint8_t>(2 * parity(reg & CONV_G[0]) + parity(reg & CONV_G[1]));
}

}  // namespace

// modem/fec.py _P0, _P1, _O0, _O1 (trellis tables)
void viterbi_tables(ViterbiTables& tables) {
    for (int32_t ns = 0; ns < VITERBI_STATES; ns++) {
        const int32_t input = ns >> 5;
        const int32_t p0 = (ns & 31) << 1;
        tables.out0[ns] = output_index(p0, input);
        tables.out1[ns] = output_index(p0 | 1, input);
        tables.negate_a[0][ns] = static_cast<int16_t>((tables.out0[ns] & 2) ? -1 : 0);
        tables.negate_b[0][ns] = static_cast<int16_t>((tables.out0[ns] & 1) ? -1 : 0);
        tables.negate_a[1][ns] = static_cast<int16_t>((tables.out1[ns] & 2) ? -1 : 0);
        tables.negate_b[1][ns] = static_cast<int16_t>((tables.out1[ns] & 1) ? -1 : 0);
    }
}

// modem/fec.py viterbi() forward pass, integer form of sim/viterbi_int.py viterbi_int() with wrapping metrics
void viterbi_acs_scalar(const ViterbiTables& tables, Span<const int8_t> soft, Span<uint64_t> decisions,
                        Span<uint16_t> final_metrics) {
    const ptrdiff_t steps = soft.size() / 2;
    MODULE_ASSERT(soft.size() == 2 * steps, "viterbi: odd number of soft values");
    MODULE_ASSERT(decisions.size() >= steps, "viterbi: decision buffer too small");
    MODULE_ASSERT(final_metrics.size() == VITERBI_STATES, "viterbi: final_metrics must hold 64 values");
    uint16_t metric[VITERBI_STATES];
    uint16_t next[VITERBI_STATES];
    for (int32_t s = 0; s < VITERBI_STATES; s++)
        metric[s] = static_cast<uint16_t>(s == 0 ? 0 : -VITERBI_START_PENALTY);
    const int8_t* in = soft.data();
    for (ptrdiff_t t = 0; t < steps; t++) {
        const int32_t a = in[2 * t];
        const int32_t b = in[2 * t + 1];
        const uint16_t branch[4] = {static_cast<uint16_t>(a + b), static_cast<uint16_t>(a - b), static_cast<uint16_t>(b - a),
                                    static_cast<uint16_t>(-a - b)};
        uint64_t word = 0;
        for (int32_t ns = 0; ns < VITERBI_STATES; ns++) {
            const int32_t p0 = (ns & 31) << 1;
            const uint16_t c0 = static_cast<uint16_t>(metric[p0] + branch[tables.out0[ns]]);
            const uint16_t c1 = static_cast<uint16_t>(metric[p0 | 1] + branch[tables.out1[ns]]);
            const uint16_t difference = static_cast<uint16_t>(c1 - c0);
            const bool from_p1 = difference != 0 && difference < 0x8000u;   // signed 16-bit difference > 0
            next[ns] = from_p1 ? c1 : c0;
            word |= static_cast<uint64_t>(from_p1) << ns;
        }
        decisions[t] = word;
        memcpy(metric, next, sizeof metric);
    }
    for (int32_t s = 0; s < VITERBI_STATES; s++)
        final_metrics[s] = metric[s];
}

// modem/fec.py viterbi() traceback (terminated in state 0)
void viterbi_traceback(Span<const uint64_t> decisions, Span<uint8_t> out_bits) {
    MODULE_ASSERT(out_bits.size() <= decisions.size(), "viterbi_traceback: more bits than steps");
    int32_t state = 0;
    for (ptrdiff_t t = decisions.size() - 1; t >= 0; t--) {
        if (t < out_bits.size())
            out_bits[t] = static_cast<uint8_t>(state >> 5);
        state = ((state & 31) << 1) | static_cast<int32_t>((decisions[t] >> state) & 1u);
    }
}

}  // namespace modem

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Viterbi K = 7 (133, 171) add-compare-select kernels: int8 soft input, int16 WRAPPING path metrics.
//
// Conventions (modem/fec.py viterbi(), integer model sim/viterbi_int.py): 64 states, the newest input bit is bit 5 of the next
// state ns, its predecessors are P0 = (ns & 31) << 1 and P1 = P0 | 1; soft value > 0 means bit 0, punctured positions are 0;
// branch metric of output index o = 2A + B is (A ? -a : a) + (B ? -b : b) = 2 x the float metric; MAXIMISING path metric;
// strict tie rule: the survivor comes from P1 only if c1 > c0.
//
// Wrapping metrics: metrics are added modulo 2^16 and never normalised; c1 > c0 is decided by the signed 16-bit difference
// (c1 - c0 mod 2^16 in 1 .. 32767). This decides exactly like an int32 decoder without normalisation as long as
// |c1 - c0| < 2^15. Task 0068 item 1 bounds |c1 - c0| <= 3556 after the first 6 steps and <= 4096 + 3556 before them
// (int8 soft values, start penalty 4096) and found 0 mismatches against int32 in 11 M codewords over 11 modes x 10 extreme
// input classes (analysis/results/viterbi_wrap_0068/report.md, init_pen_4096/). The proof is not repeated here.
//
// Start: metric 0 for state 0, -VITERBI_START_PENALTY (mod 2^16) for the 63 others (state 0 is the encoder's start state).
// Termination: the caller traces back from state 0 (6 zero tail bits, modem/fec.py TAIL).
//
// Variants (each in its own file, all bit-exact with each other for EVERY input, including -128):
//   viterbi_acs_scalar   viterbi_kernel_scalar.cpp   the specification and test reference (audit 5.4 option B)
//   viterbi_acs_vext     viterbi_kernel_vext.cpp     GCC vector extensions, 8 states per vector (built unless MODEM_SIMD=scalar)
//   viterbi_acs_neon     viterbi_kernel_neon.cpp     ARM NEON intrinsics (built only with MODEM_SIMD=neon)
//   viterbi_acs          viterbi_select_<simd>.cpp   the production kernel chosen by the build (MODEM_SIMD)
#ifndef MODEM_FEC_VITERBI_KERNEL_H
#define MODEM_FEC_VITERBI_KERNEL_H

#include <cstdint>

#include "forward.h"

namespace modem {

static constexpr int32_t VITERBI_STATES = 64;
static constexpr int32_t VITERBI_START_PENALTY = 4096;   // task 0068 recommendation, owner decision task 0070 item 4

// Trellis tables, computed from CONV_G by viterbi_tables() (porting guide 3: tables are computed by the C++ code).
struct ViterbiTables {
    uint8_t out0[VITERBI_STATES];   // modem/fec.py _O0: output index 2A + B of the branch P0 -> ns
    uint8_t out1[VITERBI_STATES];   // modem/fec.py _O1: output index of the branch P1 -> ns
    // Lane masks for the vector kernels, [branch 0 / 1][next state]: -1 where the output bit is 1 (term -a), else 0 (+a).
    alignas(16) int16_t negate_a[2][VITERBI_STATES];
    alignas(16) int16_t negate_b[2][VITERBI_STATES];
};

// Fills the tables from the generator polynomials of the constants header.
void viterbi_tables(ViterbiTables& tables);

// Forward pass over n = soft.size() / 2 trellis steps.
//   soft            2 n soft values A1 B1 A2 B2 ... (depunctured)
//   decisions       n words; bit ns of word t = 1: the survivor of state ns after step t comes from P1
//   final_metrics   64 path metrics after the last step, modulo 2^16 (as the int32 metrics' low 16 bits)
void viterbi_acs_scalar(const ViterbiTables& tables, Span<const int8_t> soft, Span<uint64_t> decisions,
                        Span<uint16_t> final_metrics);
void viterbi_acs_vext(const ViterbiTables& tables, Span<const int8_t> soft, Span<uint64_t> decisions,
                      Span<uint16_t> final_metrics);
void viterbi_acs_neon(const ViterbiTables& tables, Span<const int8_t> soft, Span<uint64_t> decisions,
                      Span<uint16_t> final_metrics);

// The production kernel of this build and its name ("scalar", "vext" or "neon").
void viterbi_acs(const ViterbiTables& tables, Span<const int8_t> soft, Span<uint64_t> decisions, Span<uint16_t> final_metrics);
const char* viterbi_acs_variant();

// modem/fec.py viterbi() traceback: from state 0 backwards over all decisions; writes the first out_bits.size() bits (0 / 1).
void viterbi_traceback(Span<const uint64_t> decisions, Span<uint8_t> out_bits);

}  // namespace modem

#endif

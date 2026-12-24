// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Production Viterbi kernel of the build MODEM_SIMD=scalar (cpp/build.py compiles exactly one viterbi_select_*.cpp).
#include "base/span.h"
#include "fec/viterbi_kernel.h"

namespace modem {

void viterbi_acs(const ViterbiTables& tables, Span<const int8_t> soft, Span<uint64_t> decisions, Span<uint16_t> final_metrics) {
    viterbi_acs_scalar(tables, soft, decisions, final_metrics);
}

const char* viterbi_acs_variant() { return "scalar"; }

}  // namespace modem

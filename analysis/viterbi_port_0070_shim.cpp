// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0070 item 5a: the C++ port kernels (cpp/src/fec/) against the int32 reference of analysis/viterbi_wrap_0068_core.c on the
// inputs of its 10 classes. Linked into one shared library with the core by analysis/viterbi_port_0070.py; test code, not shipped.
// For every codeword (K = 4000 info bits, 4006 steps, soft values with zeros at the punctured positions):
//   scalar   viterbi_acs_scalar + viterbi_traceback on the depunctured stream q
//   vext     viterbi_acs_vext + viterbi_traceback on q
//   decode   ViterbiDecoder::decode_codeword_traced on the KEPT values of q (the module entry point: depuncturing, production
//            kernel of this build, traceback)
// each compared bit-exactly with REF: all 64 decision bits of every step, the 4000 decoded bits (traceback from state 0; for
// `decode` the K info bits) and the 64 final metrics (REF int32 modulo 2^16).
#include <cstdint>
#include <cstring>
#include <utility>

#include "base/buffer.h"
#include "fec/puncture.h"
#include "fec/viterbi.h"
#include "fec/viterbi_kernel.h"

using namespace modem;

extern "C" {
typedef void (*vw_check_fn)(void* ctx, int mode, const int8_t* q, const uint64_t* ref_dec, const uint8_t* ref_bits0,
                            const int32_t* ref_pm);
int vw_run_cell_check(int mode, int cls, int ncw, uint64_t seed, int64_t* st, vw_check_fn check, void* ctx);
int vw_nstep(void);
void vw_set_init_pen(int p);
}

namespace {

constexpr int32_t K_INFO = 4000;
constexpr int32_t STEPS = K_INFO + 6;
// counts layout (int64): [variant 0..2][decisions, bits, metrics], then [9] = codewords with any mismatch
constexpr int32_t N_COUNTS = 10;

struct PortCheck {
    ViterbiDecoder decoder;
    Buffer<int8_t> kept;
    Buffer<uint64_t> decisions;
    Buffer<uint16_t> metrics;
    Buffer<uint8_t> bits;
    int64_t* counts;
};

Buffer<int8_t> make_int8(ptrdiff_t n) { return Buffer<int8_t>::create(n).release_value(); }

// 3 flags of one variant: decisions, bits, final metrics differ from REF
int32_t compare(const PortCheck& c, int32_t n_bits, const uint64_t* ref_dec, const uint8_t* ref_bits0, const int32_t* ref_pm,
                int64_t* counts) {
    int32_t bad = 0;
    if (memcmp(c.decisions.data(), ref_dec, sizeof(uint64_t) * STEPS) != 0) { counts[0]++; bad = 1; }
    if (memcmp(c.bits.data(), ref_bits0, static_cast<size_t>(n_bits)) != 0) { counts[1]++; bad = 1; }
    for (int32_t s = 0; s < VITERBI_STATES; s++)
        if (c.metrics[s] != static_cast<uint16_t>(static_cast<uint32_t>(ref_pm[s]) & 0xFFFFu)) { counts[2]++; bad = 1; break; }
    return bad;
}

void check_codeword(void* ctx, int mode, const int8_t* q, const uint64_t* ref_dec, const uint8_t* ref_bits0, const int32_t* ref_pm) {
    PortCheck& c = *static_cast<PortCheck*>(ctx);
    const Span<const int8_t> full(q, 2 * STEPS);
    int32_t bad = 0;
    // scalar and vext kernels on the depunctured stream
    viterbi_acs_scalar(c.decoder.tables(), full, c.decisions.span(), c.metrics.span());
    viterbi_traceback(c.decisions.const_span(), c.bits.span());
    bad |= compare(c, STEPS, ref_dec, ref_bits0, ref_pm, c.counts + 0);
    viterbi_acs_vext(c.decoder.tables(), full, c.decisions.span(), c.metrics.span());
    viterbi_traceback(c.decisions.const_span(), c.bits.span());
    bad |= compare(c, STEPS, ref_dec, ref_bits0, ref_pm, c.counts + 3);
    // module entry point on the kept values
    const PuncturePattern pattern = puncture_pattern(mode).release_value();
    int32_t n = 0;
    for (int32_t i = 0; i < 2 * STEPS; i++)
        if (pattern.kept[i % pattern.period] != 0)
            c.kept[n++] = q[i];
    c.bits.fill_zero();
    auto r = c.decoder.decode_codeword_traced(c.kept.slice(0, n), mode, c.bits.slice(0, K_INFO), c.decisions.span(),
                                              c.metrics.span());
    if (!r.has_value())
        fatal("decode_codeword_traced failed");
    bad |= compare(c, K_INFO, ref_dec, ref_bits0, ref_pm, c.counts + 6);
    c.counts[9] += bad;
}

}  // namespace

extern "C" {

int vp_n_counts(void) { return N_COUNTS; }

// One cell of task 0068 (mode, class, ncw codewords from seed): st = the core's statistics, counts = mismatches per variant.
int vp_run_cell(int mode, int cls, int ncw, uint64_t seed, int init_pen, int64_t* st, int64_t* counts) {
    if (vw_nstep() != STEPS)
        return -1;
    vw_set_init_pen(init_pen);
    auto decoder = ViterbiDecoder::create(K_INFO);
    if (decoder.is_error())
        return -2;
    PortCheck c = {decoder.release_value(), make_int8(2 * STEPS), Buffer<uint64_t>::create(STEPS).release_value(),
                   Buffer<uint16_t>::create(VITERBI_STATES).release_value(), Buffer<uint8_t>::create(STEPS).release_value(), counts};
    for (int32_t i = 0; i < N_COUNTS; i++)
        counts[i] = 0;
    return vw_run_cell_check(mode, cls, ncw, seed, st, check_codeword, &c);
}

const char* vp_production_variant(void) { return viterbi_acs_variant(); }

}  // extern "C"

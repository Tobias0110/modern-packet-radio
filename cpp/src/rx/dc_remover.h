// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Receiver DC removal, stage (a) of task 0092 A (analysis/rx_dc.py DcRemover, the reference): a slow estimate of the constant at 0 Hz of the core-rate stream,
// taken only over samples that no burst covers, subtracted before the blanker and the detectors. No high-pass filter: the single carrier sits at the LO and has
// energy at DC (owner's decision, 2026-12-13).
//
// The stream is cut into chunks of DC_CHUNK samples (absolute index / DC_CHUNK). Per chunk the stage keeps the sum of the samples after the blanker (a blanked,
// zeroed sample then counts as "equal to the estimate") and the sum of the estimate subtracted from them: together the chunk's raw mean. The caller marks the
// ranges a burst covers (exclude) and moves a frontier behind which nothing new can be learned about the stream (commit): a complete chunk that ends at or
// before the frontier is folded into the estimate when no range covers it, else skipped.
//   fold of the k-th chunk mean m:  est += w (m - est),  w = max(1 / k, 1 / DC_TAU_CHUNKS)  (the plain mean first, then the exponential average)
//   start-up (nothing folded yet): the raw mean of the quietest complete chunk so far (smallest raw variance sum |x|^2 / N - |mean|^2, the first on a tie),
//   updated at each chunk end until the first fold (a burst raises a chunk's variance, a constant line does not).
// Numerics as the reference: the estimate and the sums are complex double, the subtraction is float (x - complex<float>(est)), the subtracted sum of a piece is
// complex<double>(complex<float>(est)) x its length. Per sample: 2 float subtractions (subtract) and 2 double additions (accumulate); until the first fold
// (about 0.12 s) also the raw sum and power (2 multiplications, 4 additions).
// The stage is not split-invariant on purpose: the estimate changes when the caller commits. State: a ring of DC_RING chunks; nothing is allocated after create().
#ifndef MODEM_RX_DC_REMOVER_H
#define MODEM_RX_DC_REMOVER_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "forward.h"

namespace modem {

// THE SWITCH of the stage in the RX chain (RxConfig::dc_remove of transceiver/rx_stage.h takes it as its default): on = the product chain.
// The Python reference receiver's own default (analysis/rx_v1.py DC_REMOVE) is listed in analysis/results/update80_0092/dc_removal.md.
static constexpr bool RX_DC_REMOVE_DEFAULT = true;

static constexpr double DC_FS = 226400.0;
static constexpr int32_t DC_CHUNK = 1024;            // samples per chunk (4.5 ms)
static constexpr int32_t DC_RING = 2048;             // chunks kept (9.3 s); a frontier held back longer drops the oldest chunk unfolded (DcStats::dropped)
static constexpr double DC_TAU_S = 2.0;              // time constant (owner 2026-12-13: a few seconds; reason and data in analysis/results/update80_0092/dc_removal.md)
static constexpr int32_t DC_TAU_CHUNKS = 442;        // round(DC_TAU_S x DC_FS / DC_CHUNK)
static constexpr int32_t DC_GUARD = 4096;            // samples kept out on each side of a known burst range
static constexpr int32_t DC_EDGE_HOLD = 260 * 32;    // samples after an edge that no candidate explains (preamble + header)

static_assert(DC_TAU_CHUNKS == static_cast<int32_t>(DC_TAU_S * DC_FS / DC_CHUNK + 0.5), "DC_TAU_CHUNKS = round(DC_TAU_S x DC_FS / DC_CHUNK)");

struct DcStats {
    int64_t folded;    // chunks folded into the estimate
    int64_t skipped;   // chunks skipped (a range covered them)
    int64_t dropped;   // chunks that left the ring unfolded (frontier held back too long)
    int64_t late;      // exclude() calls whose range began in chunks already folded or skipped
};

class DcRemover {
public:
    static ErrorOr<DcRemover> create();
    DcRemover(DcRemover&& other);
    DcRemover(const DcRemover&) = delete;
    DcRemover& operator=(const DcRemover&) = delete;
    DcRemover& operator=(DcRemover&&) = delete;

    // x -= the estimate, in place; x holds the absolute samples first .. first + x.size() - 1 and continues the previous call (aborts otherwise: call order).
    void subtract(Span<std::complex<float>> x, int64_t first);
    // The same samples after the blanker (output i = input i), in order, never ahead of subtract() (aborts otherwise).
    void accumulate(Span<const std::complex<float>> y, int64_t first);
    // No chunk that overlaps [lo, hi) is folded; chunks not created yet are excluded when they start before hi.
    void exclude(int64_t lo, int64_t hi);
    // Folds or skips every complete chunk (accumulated in full) that ends at or before `frontier`, oldest first.
    void commit(int64_t frontier);

    std::complex<double> estimate() const { return m_est; }
    DcStats stats() const { return m_stats; }

private:
    DcRemover(Buffer<std::complex<double>>&& sum_y, Buffer<std::complex<double>>&& sum_applied, Buffer<int32_t>&& n_y, Buffer<uint8_t>&& excluded);
    void create_chunk(int64_t chunk);

    Buffer<std::complex<double>> m_sum_y;         // per ring slot: sum of the samples after the blanker
    Buffer<std::complex<double>> m_sum_applied;   // per ring slot: sum of the estimate subtracted
    Buffer<int32_t> m_n_y;                        // per ring slot: samples accumulated
    Buffer<uint8_t> m_excluded;                   // per ring slot: 1 = a range covers the chunk
    std::complex<double> m_est;
    std::complex<double> m_start_sum;   // start-up: raw sum and raw power of the current chunk
    double m_start_pow;
    double m_start_var;                 // raw variance of the quietest complete chunk so far (negative: none yet)
    int64_t m_good;          // chunks folded
    int64_t m_created;       // chunks touched by subtract()
    int64_t m_next_commit;   // oldest chunk neither folded nor skipped
    int64_t m_sub_pos, m_acc_pos;
    int64_t m_future_hi;     // a chunk created later that starts before this is excluded
    DcStats m_stats;
};

}  // namespace modem

#endif

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/dc_remover.h"

#include <utility>

#include "base/check.h"
#include "base/error_or.h"
#include "base/span.h"

namespace modem {

typedef std::complex<float> Cf;
typedef std::complex<double> Cd;

DcRemover::DcRemover(Buffer<Cd>&& sum_y, Buffer<Cd>&& sum_applied, Buffer<int32_t>&& n_y, Buffer<uint8_t>&& excluded)
    : m_sum_y(std::move(sum_y)), m_sum_applied(std::move(sum_applied)), m_n_y(std::move(n_y)), m_excluded(std::move(excluded)), m_est(0.0, 0.0),
      m_start_sum(0.0, 0.0), m_start_pow(0.0), m_start_var(-1.0), m_good(0), m_created(0), m_next_commit(0), m_sub_pos(0), m_acc_pos(0), m_future_hi(0), m_stats{0, 0, 0, 0} {}

DcRemover::DcRemover(DcRemover&& other)
    : m_sum_y(std::move(other.m_sum_y)), m_sum_applied(std::move(other.m_sum_applied)), m_n_y(std::move(other.m_n_y)), m_excluded(std::move(other.m_excluded)),
      m_est(other.m_est), m_start_sum(other.m_start_sum), m_start_pow(other.m_start_pow), m_start_var(other.m_start_var), m_good(other.m_good), m_created(other.m_created),
      m_next_commit(other.m_next_commit), m_sub_pos(other.m_sub_pos), m_acc_pos(other.m_acc_pos), m_future_hi(other.m_future_hi), m_stats(other.m_stats) {}

ErrorOr<DcRemover> DcRemover::create() {
    auto sum_y = TRY(Buffer<Cd>::create(DC_RING));
    auto sum_applied = TRY(Buffer<Cd>::create(DC_RING));
    auto n_y = TRY(Buffer<int32_t>::create(DC_RING));
    auto excluded = TRY(Buffer<uint8_t>::create(DC_RING));
    return DcRemover(std::move(sum_y), std::move(sum_applied), std::move(n_y), std::move(excluded));
}

void DcRemover::create_chunk(int64_t chunk) {
    while (chunk - m_next_commit >= DC_RING) {   // the frontier is held back too long: the oldest chunk leaves unfolded
        m_next_commit++;
        m_stats.dropped++;
    }
    const ptrdiff_t s = static_cast<ptrdiff_t>(chunk % DC_RING);
    m_sum_y[s] = Cd(0.0, 0.0);
    m_sum_applied[s] = Cd(0.0, 0.0);
    m_n_y[s] = 0;
    m_excluded[s] = chunk * DC_CHUNK < m_future_hi ? 1 : 0;
    m_created = chunk + 1;
    m_start_sum = Cd(0.0, 0.0);
    m_start_pow = 0.0;
}

void DcRemover::subtract(Span<Cf> x, int64_t first) {
    MODULE_ASSERT(first == m_sub_pos, "DcRemover::subtract: not contiguous with the previous call");
    ptrdiff_t i = 0;
    while (i < x.size()) {
        const int64_t pos = first + i;
        const int64_t chunk = pos / DC_CHUNK;
        if (chunk >= m_created)
            create_chunk(chunk);
        const int64_t end = (chunk + 1) * DC_CHUNK;
        const ptrdiff_t n = x.size() - i < end - pos ? x.size() - i : static_cast<ptrdiff_t>(end - pos);
        const Cf e(static_cast<float>(m_est.real()), static_cast<float>(m_est.imag()));
        const bool start_up = m_good == 0;
        Cd raw(0.0, 0.0);
        double pw = 0.0;
        if (start_up) {
            for (ptrdiff_t k = i; k < i + n; k++) {
                const double re = x[k].real(), im = x[k].imag();
                raw += Cd(re, im);
                pw += re * re + im * im;
            }
        }
        for (ptrdiff_t k = i; k < i + n; k++)
            x[k] -= e;
        m_sum_applied[static_cast<ptrdiff_t>(chunk % DC_RING)] += Cd(e.real(), e.imag()) * static_cast<double>(n);
        if (start_up) {   // the raw mean of the quietest complete chunk (its sums began at its first sample: the stream starts at 0)
            m_start_sum += raw;
            m_start_pow += pw;
            if (pos + n == end) {
                const Cd m = m_start_sum / static_cast<double>(DC_CHUNK);
                const double v = m_start_pow / static_cast<double>(DC_CHUNK) - (m.real() * m.real() + m.imag() * m.imag());
                if (m_start_var < 0.0 || v < m_start_var) {
                    m_start_var = v;
                    m_est = m;
                }
            }
        }
        i += n;
    }
    m_sub_pos = first + x.size();
}

void DcRemover::accumulate(Span<const Cf> y, int64_t first) {
    MODULE_ASSERT(first == m_acc_pos && first + y.size() <= m_sub_pos, "DcRemover::accumulate: not contiguous or ahead of subtract()");
    ptrdiff_t i = 0;
    while (i < y.size()) {
        const int64_t pos = first + i;
        const int64_t chunk = pos / DC_CHUNK;
        const int64_t end = (chunk + 1) * DC_CHUNK;
        const ptrdiff_t n = y.size() - i < end - pos ? y.size() - i : static_cast<ptrdiff_t>(end - pos);
        if (chunk >= m_next_commit) {   // a chunk that left the ring (dropped) is not touched
            const ptrdiff_t s = static_cast<ptrdiff_t>(chunk % DC_RING);
            Cd sum(0.0, 0.0);
            for (ptrdiff_t k = i; k < i + n; k++)
                sum += Cd(y[k].real(), y[k].imag());
            m_sum_y[s] += sum;
            m_n_y[s] += static_cast<int32_t>(n);
        }
        i += n;
    }
    m_acc_pos = first + y.size();
}

void DcRemover::exclude(int64_t lo, int64_t hi) {
    if (hi <= lo)
        return;
    const int64_t c0 = lo / DC_CHUNK, c1 = (hi - 1) / DC_CHUNK;   // lo >= 0 in every use; a negative lo only marks more chunks as late
    if (c0 < m_next_commit)
        m_stats.late++;
    const int64_t a = c0 > m_next_commit ? c0 : m_next_commit;
    const int64_t b = c1 < m_created - 1 ? c1 : m_created - 1;
    for (int64_t c = a; c <= b; c++)
        m_excluded[static_cast<ptrdiff_t>(c % DC_RING)] = 1;
    if (hi > m_future_hi)
        m_future_hi = hi;
}

void DcRemover::commit(int64_t frontier) {
    while (m_next_commit < m_created && (m_next_commit + 1) * DC_CHUNK <= frontier) {
        const ptrdiff_t s = static_cast<ptrdiff_t>(m_next_commit % DC_RING);
        if (m_n_y[s] < DC_CHUNK)
            break;   // the blanker has not delivered the whole chunk yet
        if (m_excluded[s] != 0) {
            m_stats.skipped++;
        } else {
            const Cd m = (m_sum_y[s] + m_sum_applied[s]) / static_cast<double>(DC_CHUNK);
            m_good++;
            const double inv = 1.0 / static_cast<double>(m_good);
            const double w = inv > 1.0 / DC_TAU_CHUNKS ? inv : 1.0 / DC_TAU_CHUNKS;
            m_est += w * (m - m_est);
            m_stats.folded++;
        }
        m_next_commit++;
    }
}

}  // namespace modem

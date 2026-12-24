// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/idle_gate.h"

#include <utility>

#include "modem_constants.h"
#include "rx/idle_kernel.h"
#include "rx/search.h"
#include "tx/pulse.h"
#include "tx/sequences.h"

namespace modem {

typedef std::complex<float> Cf;

namespace {

const int32_t L = SEARCH_MF_TAPS / 2;                                                        // 64
const int32_t SEG_LEN = IDLE_GATE_STEP * (IDLE_GATE_MF_COUNT - 1) + SEARCH_MF_TAPS;       // 1593 derotated samples
const int32_t SPACING = SEARCH_SPSD / IDLE_GATE_STEP;                                      // preamble symbol spacing in grid steps: 2

}  // namespace

double idle_gate_threshold(IdleGateKind kind) {
    switch (kind) {
        case IdleGateKind::B: return IDLE_GATE_THRESHOLD_B;
        case IdleGateKind::D: return IDLE_GATE_THRESHOLD_D;
        case IdleGateKind::Off: break;
    }
    return 0.0;
}

IdleGate::IdleGate(Fft&& fft, Buffer<float>&& mf, Buffer<Cf>&& pre_conj, Buffer<Cf>&& rot, Buffer<Cf>&& seg, Buffer<Cf>&& mfo, Buffer<Cf>&& row,
                   Buffer<Cf>&& spectrum)
    : m_fft(std::move(fft)), m_mf(std::move(mf)), m_pre_conj(std::move(pre_conj)), m_rot(std::move(rot)), m_seg(std::move(seg)), m_mfo(std::move(mfo)),
      m_row(std::move(row)), m_spectrum(std::move(spectrum)) {}

IdleGate::IdleGate(IdleGate&& other)
    : m_fft(std::move(other.m_fft)), m_mf(std::move(other.m_mf)), m_pre_conj(std::move(other.m_pre_conj)), m_rot(std::move(other.m_rot)),
      m_seg(std::move(other.m_seg)), m_mfo(std::move(other.m_mfo)), m_row(std::move(other.m_row)), m_spectrum(std::move(other.m_spectrum)) {}

ErrorOr<IdleGate> IdleGate::create() {
    auto fft = TRY(Fft::create(IDLE_GATE_NFFT));
    auto mf = TRY(Buffer<float>::create(SEARCH_MF_TAPS));
    auto pre_conj = TRY(Buffer<Cf>::create(PREAMBLE_LEN));
    auto rot = TRY(Buffer<Cf>::create(SEG_LEN));
    auto seg = TRY(Buffer<Cf>::create(SEG_LEN));
    auto mfo = TRY(Buffer<Cf>::create(IDLE_GATE_MF_COUNT));
    auto row = TRY(Buffer<Cf>::create(PREAMBLE_LEN));
    auto spectrum = TRY(Buffer<Cf>::create(IDLE_GATE_NFFT));
    static_assert(IDLE_GATE_NFFT == PREAMBLE_LEN, "the gate uses the preamble length as its bin count");
    // the matched filter of the search: the plain RRC at 8 samples per symbol (rx_v1_search._H_MF)
    TRY(rrc_taps(RRC_ALPHA, 8, RRC_SPAN, 0.0, mf.span()));
    TRY(frank(8, pre_conj.span()));
    for (int32_t k = 0; k < PREAMBLE_LEN; k++)
        pre_conj[k] = std::conj(pre_conj[k]);
    return IdleGate(std::move(fft), std::move(mf), std::move(pre_conj), std::move(rot), std::move(seg), std::move(mfo), std::move(row), std::move(spectrum));
}

bool IdleGate::statistic(Span<const Cf> z, int64_t z0, int64_t c, int32_t f_hz, double& rho) {
    const int64_t start = c - SEARCH_SYMBOLS * SEARCH_SPSD;   // first position, decimated index
    const int64_t lo = start - L, hi = start + static_cast<int64_t>(IDLE_GATE_STEP) * (IDLE_GATE_MF_COUNT - 1) + L + 1;
    if (lo < z0 || hi > z0 + z.size())
        return false;
    // derotation by the hypothesis, then the matched filter at every 4th sample (rx_v1_search.mf_grid with step 4)
    const int32_t n = static_cast<int32_t>(hi - lo);
    BurstSearch::rotator(m_rot.span().slice(0, n), f_hz, lo);
    for (int32_t i = 0; i < n; i++) {
        const Cf v = z[lo - z0 + i];
        const Cf r = m_rot[i];
        m_seg[i] = Cf(v.real() * r.real() - v.imag() * r.imag(), v.real() * r.imag() + v.imag() * r.real());
    }
    idle_fir(m_mf.const_span().slice(0, SEARCH_MF_TAPS), m_seg.const_span(), IDLE_GATE_STEP, m_mfo.span().slice(0, IDLE_GATE_MF_COUNT));
    float best = 0.0f;
    for (int32_t pos = 0; pos < IDLE_GATE_POSITIONS; pos++) {
        const float energy = idle_gate_row(m_mfo.const_span().slice(pos, SPACING * (PREAMBLE_LEN - 1) + 1), SPACING, m_pre_conj.const_span().slice(0, PREAMBLE_LEN), m_row.span().slice(0, PREAMBLE_LEN));
        m_fft.forward(m_row.const_span(), m_spectrum.span());
        const float peak = idle_max_norm(m_spectrum.const_span().slice(0, IDLE_GATE_NFFT));
        const float value = peak / (static_cast<float>(PREAMBLE_LEN) * (energy > 1e-30f ? energy : 1e-30f));
        if (value > best)
            best = value;
    }
    rho = static_cast<double>(best);
    return true;
}

}  // namespace modem

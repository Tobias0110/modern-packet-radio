// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Gate of the idle stage (stage 12; analysis/idle_load_0054.py GATES["B"], GATES["D"], gate_stat; handoff section 12): a cheaper first detector
// in front of the full coherent search of one power edge. For one hypothesis (a CFO in Hz of the nine of the ranking) it computes a coherent
// coarse map on a thinned grid: matched filter (the 129-tap RRC of the search) after derotation at every 4th decimated sample (half a symbol),
// positions c - 480 .. c + 480 (241), the 64 preamble symbols read at a spacing of 2 grid steps, the preamble correlation with 64 bins (no
// zero padding), rho = |FFT(M x conj(preamble))|^2 / (64 sum |M|^2); the statistic is the peak rho over positions and bins.
// The decision (IdleSearch) uses the maximum over the hypotheses of the ranking: below the threshold (B 0.20, D 0.17) the edge gets no
// further work. Near the stream ends the map does not exist: statistic() returns false and the gate lets the edge through.
//
// No state between calls; the scratch (segment, rotator, matched-filter outputs, 64-point FFT) is sized in create(). One gate per thread.
#ifndef MODEM_RX_IDLE_GATE_H
#define MODEM_RX_IDLE_GATE_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "dsp/fft.h"
#include "forward.h"

namespace modem {

enum class IdleGateKind : uint8_t { Off = 0, B = 1, D = 2 };

static constexpr double IDLE_GATE_THRESHOLD_B = 0.20;   // default of the idle stage
static constexpr double IDLE_GATE_THRESHOLD_D = 0.17;   // fallback
static constexpr int32_t IDLE_GATE_STEP = 4;             // decimated samples between positions: half a symbol
static constexpr int32_t IDLE_GATE_NFFT = 64;            // bins = preamble length
static constexpr int32_t IDLE_GATE_POSITIONS = 241;      // 2 x 60 symbols x 2 + 1
static constexpr int32_t IDLE_GATE_MF_COUNT = IDLE_GATE_POSITIONS + 2 * 63;   // 367 matched-filter outputs (preamble symbol spacing 2 steps)

// Threshold of a gate kind (Off: 0, nothing is below it).
double idle_gate_threshold(IdleGateKind kind);

class IdleGate {
public:
    static ErrorOr<IdleGate> create();
    IdleGate(IdleGate&& other);
    IdleGate(const IdleGate&) = delete;
    IdleGate& operator=(const IdleGate&) = delete;
    IdleGate& operator=(IdleGate&&) = delete;

    // gate_stat(z, c, f_h): peak rho of the thinned coarse map around the search centre c (decimated index, absolute; z0 = absolute index of
    // z[0]) for the hypothesis f_hz. false = None: the map reaches outside z (c - 544 < z0 or c + 1049 > z0 + z.size()).
    bool statistic(Span<const std::complex<float>> z, int64_t z0, int64_t c, int32_t f_hz, double& rho);

private:
    IdleGate(Fft&& fft, Buffer<float>&& mf, Buffer<std::complex<float>>&& pre_conj, Buffer<std::complex<float>>&& rot, Buffer<std::complex<float>>&& seg,
             Buffer<std::complex<float>>&& mfo, Buffer<std::complex<float>>&& row, Buffer<std::complex<float>>&& spectrum);

    Fft m_fft;
    Buffer<float> m_mf;                          // 129 taps, plain RRC at 8 sps
    Buffer<std::complex<float>> m_pre_conj;      // conj(PREAMBLE), 64
    Buffer<std::complex<float>> m_rot, m_seg;    // rotator and derotated segment, 1600
    Buffer<std::complex<float>> m_mfo;           // 367 matched-filter outputs
    Buffer<std::complex<float>> m_row, m_spectrum;   // 64
};

}  // namespace modem

#endif

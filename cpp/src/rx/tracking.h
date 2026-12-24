// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Stage 15 of the frame v1 receiver: gain / phase tracking from the pilots and the pilot noise (analysis/rx_v1_eq.py _ramp, _local_fit, _expand, track,
// track_adaptive, track_global; analysis/rx_v1.py header_gain, half_window, pay_track3 and the noise formulas of header_stage / payload_stage).
// tracked_offset is not ported: it is a no-op while OFFSET_LS is off (RX_OFFSET_LS = false, ADR 0021).
//
// State + advance form (owner rule of task 3b). The Python functions are whole-burst: the ramp needs the FFT over all pilots, the half window the
// leave-one-out error over all pilots. PilotTracker therefore works in two steps: advance() only appends the observations of a block of pilots
// (position, equalised value, known value; r = z / ref in double) and does no arithmetic that depends on the block boundaries; the result methods
// (track, track_adaptive, payload_track, track_global, header_track) do the whole-burst computation in exactly the order of the Python functions on
// everything stored so far. Any split of the pilot stream into blocks (1 pilot, random, one block) therefore gives bit-identical results. This is NOT an
// early-output streaming tracker: a gain available while the burst is still arriving needs the checkpoint model of analysis/streaming_rx_0054.py
// (docs/cpp-port/streaming-rx-0054.md), which is outside this task. The result methods do not change the stored pilots and may be called several times
// (different half windows, the clock grid calls track() for every candidate); reset() starts a new burst.
//
// Numerics: the pilots and the outputs are float32 (the gain is rounded once at the end), the arithmetic inside is double (the phase rho * n reaches
// thousands of radians in a long burst, and the decisions argmax / leave-one-out / 0.8 ratio are taken in double). The FFT of the ramp is the float32
// Fft of dsp/fft.h (PFFFT, sizes 32 .. 4096) and, above 4096 (payloads of more than 512 pilots: nfft = 2^ceil(log2(8 m)) reaches 131072 for the
// 9085 pilots of the longest burst at spacing 8), the FftBank of dsp/fft_bank.h (task 0076 item 2: PFFFT per size by TRACK_RAMP_FFT_PFFFT_MASK, scalar radix-2
// kernel for a size whose bit is clear).
#ifndef MODEM_RX_TRACKING_H
#define MODEM_RX_TRACKING_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/span.h"
#include "base/stage_timing.h"
#include "dsp/fft.h"
#include "dsp/fft_bank.h"
#include "forward.h"

namespace modem {

static constexpr int32_t TRACK_MAX_HALVES = 16;        // most candidates of track_adaptive
static constexpr int32_t TRACK_RAMP_OVERSAMPLE = 8;    // _ramp: nfft = 2^ceil(log2(8 m))
static constexpr int32_t TRACK_RAMP_MIN_PILOTS = 5;    // _ramp_and_q: the ramp is estimated when there are more than 4 pilots
static constexpr int32_t TRACK_NOISE_MIN_PILOTS = 6;   // fewer pilots: the training residual is the noise, the leave-one-out error is 0
static constexpr int32_t TRACK_GLOBAL_GRID = 2001;     // track_global: linspace(-0.1, 0.1, 2001) rad per symbol
static constexpr double TRACK_GLOBAL_SPAN = 0.1;
static constexpr double TRACK_AMPLITUDE_FLOOR = 1e-3;  // _expand: np.maximum(interp(|a|), 1e-3)
static constexpr int32_t TRACK_FFT_SMALL_LOG2_MIN = 5; // Fft sizes 32 .. 4096 are created once; larger ones are held by the FftBank
// Kernel of the ramp search per large size (bit k = size 2^k, 13 .. 17): 1 = PFFFT, 0 = scalar radix-2. The switch for the board result of task 0076 item 2b: a size where
// the scalar kernel wins on the A7 is cleared here (analysis/results/fft_board_0076/report.md), nothing else changes. Product value: PFFFT everywhere.
static constexpr uint32_t TRACK_RAMP_FFT_PFFFT_MASK = FftBank::ALL_PFFFT;
static constexpr int32_t TRACK_FFT_SMALL_COUNT = 8;
static constexpr int32_t TRACK_FFT_BIG_MAX_LOG2 = FftBank::MAX_LOG2;  // 131072 = nfft of 16384 pilots (the longest burst has 9085)

// half_window(sps): pilot tracking half window (pilots) for RX_TRACK_MS each side of a pilot at sps samples per symbol, clipped to 2 .. 12.
int32_t track_half_window(int32_t sps);

// The tracked symbols and their noise: zt = z / g, nv_symbol = nv / |g|^2 (the last lines of header_stage / payload_stage). All spans have z.size() values (otherwise the call aborts: a programming error).
void track_normalise(Span<const std::complex<float>> z, Span<const std::complex<float>> gain, double nv, Span<std::complex<float>> zt, Span<float> nv_symbol);

struct TrackInfo {                 // diagnostics of the last result call (tie classification of the tests, bench output)
    double rho;                    // phase ramp, rad per symbol (0 without a ramp estimate)
    int32_t ramp_bin;              // argmax bin of the ramp spectrum (-1: no ramp estimate)
    int32_t ramp_nfft;
    int32_t n_halves;              // candidates of track_adaptive / payload_track
    int32_t halves[TRACK_MAX_HALVES];
    double loo[TRACK_MAX_HALVES];  // leave-one-out error of each candidate (0 with fewer than 6 pilots)
    int32_t grid_bin;              // track_global: argmax of the grid
    double grid_peak;
    double grid_runner_up;         // the largest value of any other bin
};

// Smallest relative margin of the two argmax decisions of the tracker since clear_margins() (diagnostics of the differential checkers, tools/tie_rule.h):
// (peak - runner-up) / peak of the ramp spectrum (float32 FFT, argmax bin) and of the static-model grid (2001 values); NO_TRACK_MARGIN when the decision did not occur.
static constexpr double NO_TRACK_MARGIN = 1e9;
struct TrackMargins {
    double ramp;
    double global;
};

struct AdaptiveTrack {
    int32_t half;                  // the chosen half window
    double nv;                     // noise variance of the pilots in the units of z / ref: mean |e|^2 / mean(1 - H_ii)
};

struct PayloadTrack {              // pay_track3
    int32_t half;
    double nv;                     // in the units of z (times mean |ref|^2), or nv_train with fewer than 6 pilots
};

struct HeaderTrack {               // header_gain + the noise of header_stage
    bool local;                    // the local regression was chosen (vl < RX_HDR_LOCAL_RATIO * vg and RX_HDR_DOPPLER)
    double vg;                     // pilot residual of the static model (corrected for its own weight)
    double vl;                     // the same for the local regression
    double nv;                     // header noise variance in equaliser units (NV_RAW: mean |z - g ref|^2 / (1 - 1/m)^2; nv_train with fewer than 6 pilots)
};

class PilotTracker {
public:
    // max_pilots: the most pilots a burst can have (9085 for the longest payload at spacing 8). Errors: max_pilots < 1 or an FFT size above 2^17.
    static ErrorOr<PilotTracker> create(int32_t max_pilots);
    PilotTracker(PilotTracker&& other);
    ~PilotTracker();
    PilotTracker(const PilotTracker&) = delete;
    PilotTracker& operator=(const PilotTracker&) = delete;
    PilotTracker& operator=(PilotTracker&&) = delete;

    // Forget the stored pilots (a new burst).
    void reset();

    // Appends the pilots of the next block: symbol index pos (strictly increasing over the whole stream, >= 0), the equalised value z at the pilot and
    // the known pilot value ref. Error (state unchanged) when more than max_pilots would be stored or the positions are not increasing.
    ErrorOr<void> advance(Span<const int32_t> pos, Span<const std::complex<float>> z, Span<const std::complex<float>> ref);

    int32_t count() const { return m_count; }
    int32_t capacity() const { return static_cast<int32_t>(m_pos.size()); }

    // rx_v1_eq.track(z, pos, ref, half): complex gain at every symbol index < n_symbols (> the last pilot position), gain.size() == n_symbols (otherwise the call aborts,
    // as does a call before advance() has stored a pilot: programming errors).
    ErrorOr<void> track(int32_t half, int32_t n_symbols, Span<std::complex<float>> gain);
    // The same values at the pilots only (gain.size() == count(), otherwise the call aborts; also before the first advance()): track(...)[pos], without the work for the symbols in between (the clock grid cost).
    ErrorOr<void> track_at_pilots(int32_t half, Span<std::complex<float>> gain);

    // rx_v1_eq.track_adaptive(z, pos, ref, halves, tol): half window among `halves` (sorted ascending, as sorted(set(halves))) by the leave-one-out error;
    // the longest within 1 + tol of the smallest wins. Gain at every symbol; the squared residuals are not returned.
    ErrorOr<AdaptiveTrack> track_adaptive(Span<const int32_t> halves, double tol, int32_t n_symbols, Span<std::complex<float>> gain);

    // rx_v1_eq._ramp_and_q(z, pil, ref)[1] on the stored pilots: the residual carrier offset rho in rad per symbol (the V3b ramp, rx/v3b.h); 0 with fewer than
    // TRACK_RAMP_MIN_PILOTS pilots. The same estimator the gain tracking runs first (margins() and info() are updated like after a result call).
    double ramp_rho();

    // rx_v1.pay_track3(z, pil, ref, half, nv_train): candidates RX_TRACK_HALVES below `half` and `half` itself, RX_ADAPT_TOL.
    ErrorOr<PayloadTrack> payload_track(int32_t half, double nv_train, int32_t n_symbols, Span<std::complex<float>> gain);

    // rx_v1_eq.track_global(z, pos, ref, anchor_pos, anchor_weight): constant gain times a linear phase ramp (grid search of the ramp).
    ErrorOr<void> track_global(double anchor_pos, double anchor_weight, int32_t n_symbols, Span<std::complex<float>> gain);

    // rx_v1.header_gain + the NV_RAW noise of header_stage: static model anchored at the preamble (anchor -(PREAMBLE_LEN + 1) / 2, weight PREAMBLE_LEN) unless the
    // local regression of RX_HDR_HALF pilots has a residual below RX_HDR_LOCAL_RATIO times that of the static one.
    ErrorOr<HeaderTrack> header_track(double nv_train, int32_t n_symbols, Span<std::complex<float>> gain);

    // rx_v1.pilot_noise(z / gain, pos, ref, half, fallback) on the stored pilots with the gain AT THE PILOTS (gain_at_pilots.size() == count()).
    double pilot_noise(Span<const std::complex<float>> gain_at_pilots, int32_t half, double fallback) const;

    // Largest magnitude |X[bin]| of the ramp spectrum of the last result call (0 when no ramp was estimated or the bin is out of range).
    double ramp_magnitude(int32_t bin) const;
    const TrackInfo& info() const { return m_info; }
    // Smallest argmax margins of all ramp / grid decisions since the last clear_margins() (reset() does not clear them).
    const TrackMargins& margins() const { return m_margins; }
#ifdef MODULE_STAGE_TIMING
    // Stage timing (base/stage_timing.h, debug builds only): the ramp FFT and the magnitude loop of estimate_ramp() are timed into the two given entries.
    // The pointer is not carried over a move of the object: set it after create() (and again after a move). nullptr switches the timing off.
    void set_stage_timers(Nullable<StageTimers> timers, StageId fft_stage, StageId magnitude_stage) {
        m_timers = timers;
        m_fft_stage = fft_stage;
        m_mag_stage = magnitude_stage;
    }
#endif
    // Memory of the ramp FFTs above 4096 points (PFFFT setups + one work array) and of the work array alone (task 0076 item 2: the scalar tables it replaces were the setups' size).
    ptrdiff_t ramp_fft_bytes() const { return m_big.memory_bytes(); }
    ptrdiff_t ramp_fft_work_bytes() const { return m_big.work_bytes(); }
    void clear_margins() { m_margins = TrackMargins{NO_TRACK_MARGIN, NO_TRACK_MARGIN}; }

private:
    struct Store {   // everything create() allocates besides the Ffts; the views below are cut from these buffers
        Store(Buffer<int32_t>&& i, Buffer<std::complex<float>>&& f, Buffer<double>&& d, Buffer<std::complex<double>>&& c, Buffer<std::complex<float>>&& s,
              Buffer<std::complex<double>>&& g)
            : ints(std::move(i)), floats(std::move(f)), doubles(std::move(d)), complexes(std::move(c)), spectrum(std::move(s)), grid(std::move(g)) {}
        Buffer<int32_t> ints;                  // 2 max_pilots: pos, diff
        Buffer<std::complex<float>> floats;    // 2 max_pilots: z, ref
        Buffer<double> doubles;                // 3 max_pilots: h, amp, phase
        Buffer<std::complex<double>> complexes;   // 4 max_pilots: r, q, a, gp
        Buffer<std::complex<float>> spectrum;  // nfft_max
        Buffer<std::complex<double>> grid;     // track_global accumulation, 2001 values
    };

    PilotTracker(Fft&& f32, Fft&& f64, Fft&& f128, Fft&& f256, Fft&& f512, Fft&& f1024, Fft&& f2048, Fft&& f4096, FftBank&& big, Store&& store);

    void set_views();                                           // the per-pilot views from the buffers of the store
    double estimate_ramp();                                     // _ramp_and_q: rho; q in m_s.q
    void local_fit(int32_t half, bool want_h);                  // _local_fit: m_s.a (and m_s.h)
    void global_fit(double anchor_pos, double anchor_weight, double& rho, std::complex<double>& a);   // track_global without the expansion
    void expand_pilots(double rho);                             // gain at the pilots from m_s.a: m_s.amp, m_s.phase, m_s.gp
    void expand_all(double rho, int32_t n_symbols, Span<std::complex<float>> gain);   // _expand
    ErrorOr<void> check_output(int32_t n_symbols, ptrdiff_t gain_size) const;
    void transform(int32_t nfft);                               // in place on m_s.spectrum
    double leave_one_out(double& mean_e, double& mean_one_minus_h) const;   // mean(e / (1 - h)^2), mean(e), mean(1 - h) of the last local_fit(half, true)

    Fft m_fft[TRACK_FFT_SMALL_COUNT];
    FftBank m_big;                                  // 8192 .. nfft_max (empty up to 4096)
    Store m_s;
    Span<int32_t> m_pos, m_diff;                    // pilot positions; spacing scratch for the median
    Span<std::complex<float>> m_z, m_ref;           // the pilots as given
    Span<double> m_h, m_amp, m_phase;               // hat matrix diagonal; smoothed amplitude and unwrapped phase at the pilots
    Span<std::complex<double>> m_r, m_q, m_a, m_gp; // z / ref; r freed from the ramp; local fit; gain at the pilots
    Span<std::complex<float>> m_spectrum;           // ramp spectrum
    Span<std::complex<double>> m_grid;
    int32_t m_count;
    TrackInfo m_info;
    TrackMargins m_margins;
    int32_t m_spectrum_nfft;                        // size of the last ramp spectrum (0: none)
#ifdef MODULE_STAGE_TIMING
    Nullable<StageTimers> m_timers;
    StageId m_fft_stage = StageId::TRK_FFT, m_mag_stage = StageId::TRK_MAG;
#endif
};

}  // namespace modem

#endif

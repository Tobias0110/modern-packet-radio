// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Impulse blanker of ADR 0022 (analysis/impulse_blanker.py: Params, LAYOUTS["r226_o-75_n12"], side_bands, band_power, _prepost, detect,
// limit, apply, mask_of; handoff "Impulse blanker" sections 1-7): side-band detector, event list, blanking of the stream.
// Only the accepted layout is ported: device rate 226.4 kS/s, channel at -75 kHz, ONE side band -50 .. -37.5 kHz (centre -43.75 kHz,
// width 12.5 kHz), thr 12 dB (+ 6 dB strict), guard 40 us, merge 100 us, occupied 6 dB over the floor, limiter 10 % per 100 ms. The
// study options (two side bands, agree_db, other layouts, to_bb_mask, 250 kS/s) are not ported: create() refuses another channel offset.
//
// Streaming design (rule 2): the whole detector is one state machine, advance() consumes any block of input samples and returns the
// samples that became final, DELAYED by at most BLANKER_MAX_DELAY (about 620 samples = 2.7 ms in the usual case), with the events
// zeroed; output sample i is input sample i (zero in the events). Any split of the input gives the identical output, events and
// statistics (tested with splits down to 1-sample blocks). finish() ends the stream with the batch rules of the Python reference
// (zeros beyond the end for the filter, the last value repeated at the end of the running medians, the incomplete last block of 9 dropped).
//
// Pipeline per sample: raw ring (the delay line, 8192 samples) | mix by exp(-j 2 pi fc n / fs) (table of 4528) -> 65-tap real
// low pass (kernel, zero group delay: output n uses inputs n - 32 .. n + 32) -> block power of 9 outputs (pw) -> exact running medians
// (125 blocks "med", 7 blocks for "pre" / "post") -> floor and hit rule -> groups with merge gap 2 blocks -> events with guard 9
// samples -> causal limiter -> zero in the ring. Block k is decided when pw[k + 62] is known (latency 62 blocks).
//
// Interpretations and deviations (review-package-0074.md): the floor is the sliding 10 s histogram of floor_tracker.h (values seen so
// far at start-up, without the 62 edge medians of the stream start, no occupancy before 64 values), not numpy's percentile over a whole window; the limiter is the causal variant of handoff section 6; an event
// longer than BLANKER_MAX_EVENT samples (only a pulse train every 3 blocks produces one) is split there; block powers that are not
// finite (NaN, Inf input) are replaced by FLT_MAX so that the medians stay sortable (hardening; the samples are not touched); the number of decisions within 1e-6
// relative of a threshold is counted (float32 ties, answers-to-open-questions-20261115.md section 7).
#ifndef MODEM_RX_BLANKER_H
#define MODEM_RX_BLANKER_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/span.h"
#include "forward.h"
#include "rx/blanker_kernel.h"
#include "rx/floor_tracker.h"
#include "rx/running_median.h"

namespace modem {

static constexpr double BLANKER_FS = 226400.0;
static constexpr double BLANKER_CHANNEL_OFFSET_HZ = -75000.0;
static constexpr int32_t BLANKER_MIX_PERIOD = 4528;      // fc / fs = -875 / 4528: the phase repeats after 4528 samples
static constexpr int32_t BLANKER_MED_HALF = 62;          // 125-block local median: nmed = int(5 ms x 226400 / 9) | 1
static constexpr int32_t BLANKER_PREPOST_HALF = 3;       // 7-block medians: npp = int(300 us x 226400 / 9)
static constexpr int32_t BLANKER_FLOOR_MIN_VALUES = 64;   // floor values needed before a block can be "occupied"
static constexpr int32_t BLANKER_GAP = 2;                // merge gap in blocks: int(100 us x 226400 / 9)
static constexpr int32_t BLANKER_GUARD = 9;              // samples: round(40 us x 226400)
static constexpr int64_t BLANKER_LIMIT_WINDOW = 22640;   // int(0.1 s x 226400)
static constexpr int64_t BLANKER_LIMIT_BUDGET = 2264;    // 0.10 x window: a window with more blanked samples is "bad"
static constexpr int32_t BLANKER_RING = 8192;            // delay line, power of two
static constexpr int32_t BLANKER_MAX_EVENT = 4096;       // longer events are split
static constexpr int32_t BLANKER_MAX_DELAY = 4864;       // bound of (input consumed - output produced), see blanker.cpp
static constexpr int32_t BLANKER_CHUNK = 1024;           // advance() works through its input in chunks of this size

struct BlankEvent {
    int64_t start;   // absolute sample index (= baseband sample index of y)
    int64_t stop;    // exclusive
};

struct BlankerOutput {
    int32_t samples;   // samples written to `out`
    int32_t events;    // events written to `events`
};

struct BlankerStats {
    int64_t blocks;               // block powers computed
    int64_t decided;              // blocks decided (hit or not)
    int64_t hits;                 // hit blocks
    int64_t occupied;             // blocks with the detector off (occupied side band)
    int64_t events;               // events emitted (after the limiter)
    int64_t dropped_by_limiter;
    int64_t forced_splits;        // events cut at BLANKER_MAX_EVENT
    int64_t blanked_samples;      // samples inside emitted events
    int64_t ties_decisive;        // hit decisions where one comparison was within 1e-6 relative of its threshold and the others all held
    int64_t ties_any;             // comparisons within 1e-6 relative, whatever the others
};

// out.size() >= samples_in + BLANKER_MAX_DELAY and events.size() >= (samples_in + BLANKER_MAX_DELAY) / 27 + 2 always suffice.
int32_t blanker_output_capacity(int32_t samples_in);
int32_t blanker_event_capacity(int32_t samples_in);

// The 65 real low-pass taps: firwin(65, 6250 Hz, fs = 226400) in double (Hamming, unit DC gain), rounded to float.
void blanker_fir_taps(Span<float> out);

class Blanker {
public:
    // channel_offset_hz must be -75000 (the accepted layout); anything else is an error.
    static ErrorOr<Blanker> create(double channel_offset_hz);
    Blanker(Blanker&& other);
    Blanker(const Blanker&) = delete;
    Blanker& operator=(const Blanker&) = delete;
    Blanker& operator=(Blanker&&) = delete;

    // Consumes the next block of input samples; writes the samples that became final to `out` and the events that became final to
    // `events` (sorted, absolute indices). Error: a block above the length limit (ABOVE_CAPACITY). A span below the capacities above, or a call after finish() without reset(), aborts (a programming error).
    ErrorOr<BlankerOutput> advance(Span<const std::complex<float>> x, Span<std::complex<float>> out, Span<BlankEvent> events);
    // Ends the stream (batch rules, see above) and writes the rest. out.size() >= BLANKER_MAX_DELAY, events as above for 0 samples (smaller spans, or a second finish() without reset(), abort).
    BlankerOutput finish(Span<std::complex<float>> out, Span<BlankEvent> events);
    // Back to the state of a stream start (also after finish()).
    void reset();

    int64_t input_count() const { return m_state.n_in; }
    int64_t output_count() const { return m_state.released; }
    const BlankerStats& stats() const { return m_state.stats; }
    float floor_db() const { return m_floor.floor_db(); }

    // Diagnostic output for stage-by-stage checks: the block powers and local medians go to these spans (index = block), as far as they
    // reach. The spans must outlive the use; pass empty spans to stop.
    void set_trace(Span<float> block_power, Span<float> median);

private:
    struct State {
        int64_t n_in;          // input samples consumed
        int64_t released;      // output samples produced
        int32_t phase;         // n_in mod 4528
        int32_t u_length;      // mixed samples in m_u (u[0] = mixed index 9 blocks - 32)
        int64_t blocks;        // block powers computed
        int64_t decided;       // blocks decided
        int64_t m7_count;      // outputs of the 7-block median stored in m_m7_ring
        bool group_open;
        int64_t group_first;
        int64_t group_last;
        int64_t cover_window[4];   // limiter: window index of each slot (-1: none) and its blanked samples
        int64_t cover_samples[4];
        bool finished;
        BlankerStats stats;
    };
    Blanker(Buffer<float>&& taps, Buffer<std::complex<float>>&& mix, Buffer<std::complex<float>>&& ring, Buffer<std::complex<float>>&& u,
            Buffer<float>&& pw_tmp, Buffer<float>&& pw_ring, Buffer<float>&& m7_ring, RunningMedian&& med, RunningMedian&& prepost,
            FloorTracker&& floor);
    void init_state();
    void run_chunk(Span<const std::complex<float>> x);
    void compute_blocks();
    void push_block(float power);
    void decide(float median);
    void finalize_group();
    void emit_event(int64_t start, int64_t stop);
    bool limiter_accepts(int64_t start, int64_t stop);
    void release(int64_t up_to);
    int64_t release_boundary() const;

    Buffer<float> m_taps;
    Buffer<std::complex<float>> m_mix;      // exp(-j 2 pi fc n / fs), n = 0 .. 4527
    Buffer<std::complex<float>> m_ring;     // raw input, the delay line (zeroed inside emitted events)
    Buffer<std::complex<float>> m_u;        // mixed samples for the kernel
    Buffer<float> m_pw_tmp;
    Buffer<float> m_pw_ring;                // last 128 block powers
    Buffer<float> m_m7_ring;                // last 128 outputs of the 7-block median
    RunningMedian m_med;
    RunningMedian m_prepost;
    FloorTracker m_floor;
    State m_state;
    float m_th;                             // 10^(thr / 10), thr = 12 dB
    float m_th_strict;                      // 10^((thr + strict) / 10) = 18 dB
    float m_occ_db;
    Span<float> m_trace_pw;
    Span<float> m_trace_med;
    // sinks of the current call
    Span<std::complex<float>> m_out;
    int32_t m_out_n;
    Span<BlankEvent> m_events;
    int32_t m_events_n;
};

}  // namespace modem

#endif

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/blanker.h"

#include <cfloat>
#include <cmath>
#include <cstring>
#include <utility>

#include "base/check.h"
#include "base/string.h"

namespace modem {

typedef std::complex<float> Cf;

namespace {

constexpr int32_t U_CAPACITY = 1280;     // mixed samples: at most 72 carried over + a chunk of 1024 + 32 flush zeros
constexpr int32_t PW_TMP = (U_CAPACITY - BLANKER_TAPS + 1) / BLANKER_BLOCK + 1;
constexpr int32_t SMALL_RING = 128;      // block power and 7-median rings (power of two)
constexpr float TIE = 1e-6f;             // relative distance that counts as a float32 tie

// distance of a decision variable from its threshold, relative to the threshold
bool is_tie(float value, float threshold) { return fabsf(value - threshold) <= TIE * fabsf(threshold); }

int64_t imin(int64_t a, int64_t b) { return a < b ? a : b; }
int64_t imax(int64_t a, int64_t b) { return a > b ? a : b; }

}  // namespace

int32_t blanker_output_capacity(int32_t samples_in) { return samples_in + BLANKER_MAX_DELAY; }
int32_t blanker_event_capacity(int32_t samples_in) { return (samples_in + BLANKER_MAX_DELAY) / (BLANKER_BLOCK + 2 * BLANKER_GUARD) + 2; }

void blanker_fir_taps(Span<float> out) {
    // impossible by construction: the only caller (Blanker::create) creates the buffer with BLANKER_TAPS
    if (out.size() != BLANKER_TAPS)
        fatal("blanker_fir_taps: output size is not BLANKER_TAPS");
    // scipy.signal.firwin(65, 6250, fs=226400): sinc low pass of normalised cut-off c = 6250 / 113200, Hamming window (symmetric), unit sum
    const double pi = 3.14159265358979323846;
    const double cutoff = 6250.0 / (0.5 * BLANKER_FS);
    double h[BLANKER_TAPS];
    double sum = 0.0;
    for (int32_t i = 0; i < BLANKER_TAPS; i++) {
        const double x = pi * cutoff * (i - BLANKER_HALF_TAPS);
        const double sinc = x == 0.0 ? 1.0 : sin(x) / x;
        const double window = 0.54 - 0.46 * cos(2.0 * pi * i / (BLANKER_TAPS - 1));
        h[i] = cutoff * sinc * window;
        sum += h[i];
    }
    for (int32_t i = 0; i < BLANKER_TAPS; i++)
        out[i] = static_cast<float>(h[i] / sum);
}

Blanker::Blanker(Buffer<float>&& taps, Buffer<Cf>&& mix, Buffer<Cf>&& ring, Buffer<Cf>&& u, Buffer<float>&& pw_tmp, Buffer<float>&& pw_ring,
                 Buffer<float>&& m7_ring, RunningMedian&& med, RunningMedian&& prepost, FloorTracker&& floor)
    : m_taps(std::move(taps)), m_mix(std::move(mix)), m_ring(std::move(ring)), m_u(std::move(u)), m_pw_tmp(std::move(pw_tmp)),
      m_pw_ring(std::move(pw_ring)), m_m7_ring(std::move(m7_ring)), m_med(std::move(med)), m_prepost(std::move(prepost)),
      m_floor(std::move(floor)), m_th(0.0f), m_th_strict(0.0f), m_occ_db(0.0f), m_out_n(0), m_events_n(0) {
    memset(&m_state, 0, sizeof m_state);
    init_state();
}

Blanker::Blanker(Blanker&& other)
    : m_taps(std::move(other.m_taps)), m_mix(std::move(other.m_mix)), m_ring(std::move(other.m_ring)), m_u(std::move(other.m_u)),
      m_pw_tmp(std::move(other.m_pw_tmp)), m_pw_ring(std::move(other.m_pw_ring)), m_m7_ring(std::move(other.m_m7_ring)),
      m_med(std::move(other.m_med)), m_prepost(std::move(other.m_prepost)), m_floor(std::move(other.m_floor)), m_state(other.m_state),
      m_th(other.m_th), m_th_strict(other.m_th_strict), m_occ_db(other.m_occ_db), m_trace_pw(other.m_trace_pw),
      m_trace_med(other.m_trace_med), m_out(other.m_out), m_out_n(other.m_out_n), m_events(other.m_events), m_events_n(other.m_events_n) {}

ErrorOr<Blanker> Blanker::create(double channel_offset_hz) {
    if (channel_offset_hz != BLANKER_CHANNEL_OFFSET_HZ)
        return Error{ErrorCode::NOT_SUPPORTED, String::format("Blanker: only the layout r226_o-75_n12 (channel offset -75000 Hz) is ported, got %g Hz", channel_offset_hz)};
    Buffer<float> t = TRY(Buffer<float>::create(BLANKER_TAPS));
    Buffer<Cf> m = TRY(Buffer<Cf>::create(BLANKER_MIX_PERIOD));
    auto ring = TRY(Buffer<Cf>::create(BLANKER_RING));
    auto u = TRY(Buffer<Cf>::create(U_CAPACITY));
    auto pw_tmp = TRY(Buffer<float>::create(PW_TMP));
    auto pw_ring = TRY(Buffer<float>::create(SMALL_RING));
    auto m7_ring = TRY(Buffer<float>::create(SMALL_RING));
    auto med = RunningMedian::create(BLANKER_MED_HALF);
    if (med.is_error())
        return med.error().reword(String::from_literal("Blanker: running median of the power"));
    auto prepost = RunningMedian::create(BLANKER_PREPOST_HALF);
    if (prepost.is_error())
        return prepost.error().reword(String::from_literal("Blanker: pre/post median"));
    auto floor_made = FloorTracker::create();
    if (floor_made.is_error())
        return floor_made.error().reword(String::from_literal("Blanker: floor tracker"));
    blanker_fir_taps(t.span());
    // mixing table: exp(-j 2 pi fc n / fs) with fc = -43750 Hz, fc / fs = -875 / 4528, in double
    const double pi = 3.14159265358979323846;
    for (int32_t n = 0; n < BLANKER_MIX_PERIOD; n++) {
        const double a = 2.0 * pi * static_cast<double>((875 * static_cast<int64_t>(n)) % BLANKER_MIX_PERIOD) / BLANKER_MIX_PERIOD;
        m[n] = Cf(static_cast<float>(cos(a)), static_cast<float>(sin(a)));
    }
    Blanker b(std::move(t), std::move(m), std::move(ring), std::move(u), std::move(pw_tmp), std::move(pw_ring),
              std::move(m7_ring), med.release_value(), prepost.release_value(), floor_made.release_value());
    b.m_th = static_cast<float>(pow(10.0, 12.0 / 10.0));
    b.m_th_strict = static_cast<float>(pow(10.0, (12.0 + 6.0) / 10.0));
    b.m_occ_db = 6.0f;
    return b;
}

void Blanker::init_state() {
    memset(&m_state, 0, sizeof m_state);
    for (int32_t i = 0; i < 4; i++)
        m_state.cover_window[i] = -1;
    m_state.u_length = BLANKER_HALF_TAPS;   // zeros before the stream (the filter sees zeros outside the window)
}

void Blanker::reset() {
    m_ring.fill_zero();
    m_u.fill_zero();
    m_pw_ring.fill_zero();
    m_m7_ring.fill_zero();
    m_med.reset();
    m_prepost.reset();
    m_floor.reset();
    init_state();
}

void Blanker::set_trace(Span<float> block_power, Span<float> median) {
    m_trace_pw = block_power;
    m_trace_med = median;
}

// ------------------------------------------------------------------ filter and block powers

void Blanker::run_chunk(Span<const Cf> x) {
    const int32_t n = static_cast<int32_t>(x.size());
    // raw ring: up to two contiguous copies (the ring is a power of two); mixing: one kernel call per run of the table without a wrap
    const int32_t ring_pos = static_cast<int32_t>(m_state.n_in & (BLANKER_RING - 1));
    const int32_t first = n < BLANKER_RING - ring_pos ? n : BLANKER_RING - ring_pos;
    memcpy(static_cast<void*>(m_ring.data() + ring_pos), static_cast<const void*>(x.data()), static_cast<size_t>(first) * sizeof(Cf));
    memcpy(static_cast<void*>(m_ring.data()), static_cast<const void*>(x.data() + first), static_cast<size_t>(n - first) * sizeof(Cf));
    int32_t done = 0;
    while (done < n) {
        const int32_t len = n - done < BLANKER_MIX_PERIOD - m_state.phase ? n - done : BLANKER_MIX_PERIOD - m_state.phase;
        blanker_mix(x.slice(done, len), m_mix.const_span().slice(m_state.phase, len), m_u.span().slice(m_state.u_length + done, len));
        done += len;
        m_state.phase = m_state.phase + len == BLANKER_MIX_PERIOD ? 0 : m_state.phase + len;
    }
    m_state.n_in += n;
    m_state.u_length += n;
    compute_blocks();
}

void Blanker::compute_blocks() {
    if (m_state.u_length < BLANKER_TAPS - 1 + BLANKER_BLOCK)
        return;
    const int32_t nb = (m_state.u_length - (BLANKER_TAPS - 1)) / BLANKER_BLOCK;
    MODULE_ASSERT(nb <= PW_TMP, "blanker: too many blocks in one batch");
    blanker_block_power(m_taps.const_span(), m_u.slice(0, BLANKER_BLOCK * nb + BLANKER_TAPS - 1), m_pw_tmp.slice(0, nb));
    for (int32_t b = 0; b < nb; b++)
        push_block(m_pw_tmp[b]);
    const int32_t consumed = BLANKER_BLOCK * nb;
    memmove(static_cast<void*>(m_u.data()), static_cast<const void*>(m_u.data() + consumed), static_cast<size_t>(m_state.u_length - consumed) * sizeof(Cf));
    m_state.u_length -= consumed;
}

void Blanker::push_block(float power) {
    if (!(power <= FLT_MAX))   // NaN or Inf: a large finite value keeps the medians sortable (the run of such blocks is no pulse by the shape rule)
        power = FLT_MAX;
    if (m_state.blocks < m_trace_pw.size())
        m_trace_pw[static_cast<ptrdiff_t>(m_state.blocks)] = power;
    m_pw_ring[static_cast<ptrdiff_t>(m_state.blocks & (SMALL_RING - 1))] = power;
    m_state.blocks++;
    m_state.stats.blocks++;
    float m7;
    if (m_prepost.push(power, m7)) {
        m_m7_ring[static_cast<ptrdiff_t>(m_state.m7_count & (SMALL_RING - 1))] = m7;
        m_state.m7_count++;
    }
    float med;
    if (m_med.push(power, med))
        decide(med);
}

// ------------------------------------------------------------------ hit rule and events

void Blanker::decide(float median) {
    const int64_t k = m_state.decided;
    const float pw = m_pw_ring[static_cast<ptrdiff_t>(k & (SMALL_RING - 1))];
    if (k < m_trace_med.size())
        m_trace_med[static_cast<ptrdiff_t>(k)] = median;
    // pre[k] = m7[k - 4] (m7[0] below), post[k] = m7[k + 4] (the last m7 above): handoff section 4
    const float pre = m_m7_ring[static_cast<ptrdiff_t>(imax(k - 4, 0) & (SMALL_RING - 1))];
    const float post = m_m7_ring[static_cast<ptrdiff_t>(imin(k + 4, m_state.m7_count - 1) & (SMALL_RING - 1))];
    // The first 62 medians use the replicated first value (a start-up artefact, low by up to 10 dB) and stay out of the floor; the batch
    // reference has a whole window, a stream has not: no occupancy decision before 64 floor values (about 4 ms of medians) are in.
    if (k >= BLANKER_MED_HALF)
        m_floor.add(median);
    const bool occupied = m_floor.count() >= BLANKER_FLOOR_MIN_VALUES && power_to_db(median) > m_floor.floor_db() + m_occ_db;
    const float ex = pw / (median > 1e-30f ? median : 1e-30f);
    const bool c_ex = ex > m_th_strict;
    const bool c_pre = pw > m_th * pre;
    const bool c_post = pw > m_th * post;
    const bool hit = !occupied && c_ex && c_pre && c_post;
    if (occupied)
        m_state.stats.occupied++;
    else {
        const bool t_ex = is_tie(ex, m_th_strict), t_pre = is_tie(pw, m_th * pre), t_post = is_tie(pw, m_th * post);
        m_state.stats.ties_any += (t_ex ? 1 : 0) + (t_pre ? 1 : 0) + (t_post ? 1 : 0);
        // a tie decides the block when every other condition holds
        if ((t_ex && c_pre && c_post) || (t_pre && c_ex && c_post) || (t_post && c_ex && c_pre))
            m_state.stats.ties_decisive++;
    }
    if (hit) {
        m_state.stats.hits++;
        if (m_state.group_open && k - m_state.group_last <= BLANKER_GAP) {
            m_state.group_last = k;
        } else {
            if (m_state.group_open)
                finalize_group();
            m_state.group_open = true;
            m_state.group_first = m_state.group_last = k;
        }
        const int64_t start = imax(0, BLANKER_BLOCK * m_state.group_first - BLANKER_GUARD);
        if (BLANKER_BLOCK * (k + 1) + BLANKER_GUARD - start >= BLANKER_MAX_EVENT) {
            m_state.stats.forced_splits++;
            finalize_group();
        }
    } else if (m_state.group_open && k - m_state.group_last >= BLANKER_GAP) {
        finalize_group();   // no later hit can come within the merge gap
    }
    m_state.decided++;
    m_state.stats.decided++;
}

void Blanker::finalize_group() {
    const int64_t start = imax(0, BLANKER_BLOCK * m_state.group_first - BLANKER_GUARD);
    const int64_t stop = imin(m_state.n_in, BLANKER_BLOCK * (m_state.group_last + 1) + BLANKER_GUARD);
    m_state.group_open = false;
    emit_event(start, stop);
}

// Causal limiter (handoff section 6, deliberate deviation): an event is dropped when it would take any 100 ms window it touches over
// 10 % blanked samples; the windows keep the samples of the events accepted so far. Events are in increasing start order, so four
// window slots suffice (an event touching three windows covers one completely and exceeds the budget anyway).
bool Blanker::limiter_accepts(int64_t start, int64_t stop) {
    const int64_t first = start / BLANKER_LIMIT_WINDOW, last = (stop - 1) / BLANKER_LIMIT_WINDOW;
    if (last - first >= 2)
        return false;
    int64_t add[2];
    for (int64_t w = first; w <= last; w++) {
        const int32_t slot = static_cast<int32_t>(w & 3);
        if (m_state.cover_window[slot] != w) {
            m_state.cover_window[slot] = w;
            m_state.cover_samples[slot] = 0;
        }
        add[w - first] = imin(stop, (w + 1) * BLANKER_LIMIT_WINDOW) - imax(start, w * BLANKER_LIMIT_WINDOW);
        if (m_state.cover_samples[slot] + add[w - first] > BLANKER_LIMIT_BUDGET)
            return false;
    }
    for (int64_t w = first; w <= last; w++)
        m_state.cover_samples[w & 3] += add[w - first];
    return true;
}

void Blanker::emit_event(int64_t start, int64_t stop) {
    if (stop <= start)
        return;
    if (!limiter_accepts(start, stop)) {
        m_state.stats.dropped_by_limiter++;
        return;
    }
    MODULE_ASSERT(start >= m_state.released, "blanker: event starts before the released samples");
    for (int64_t i = start; i < stop; i++)
        m_ring[static_cast<ptrdiff_t>(i & (BLANKER_RING - 1))] = Cf(0.0f, 0.0f);
    if (m_events_n >= m_events.size())
        fatal("Blanker: event span too small (capacity rule violated)");
    m_events[m_events_n++] = BlankEvent{start, stop};
    m_state.stats.events++;
    m_state.stats.blanked_samples += stop - start;
}

// ------------------------------------------------------------------ release of the delay line

// Everything below this index is final: no undecided block can start an event before 9 D - 9, and an open group starts at 9 first - 9.
int64_t Blanker::release_boundary() const {
    int64_t r = imax(0, BLANKER_BLOCK * m_state.decided - BLANKER_GUARD);
    if (m_state.group_open)
        r = imin(r, imax(0, BLANKER_BLOCK * m_state.group_first - BLANKER_GUARD));
    return imin(r, m_state.n_in);
}

void Blanker::release(int64_t up_to) {
    if (up_to - m_state.released > m_out.size() - m_out_n)
        fatal("Blanker: output span too small (capacity rule violated)");
    // up to two contiguous copies out of the ring
    const int64_t count = up_to - m_state.released;
    if (count > 0) {
        const int32_t pos = static_cast<int32_t>(m_state.released & (BLANKER_RING - 1));
        const int32_t first = count < BLANKER_RING - pos ? static_cast<int32_t>(count) : BLANKER_RING - pos;
        memcpy(static_cast<void*>(m_out.data() + m_out_n), static_cast<const void*>(m_ring.data() + pos), static_cast<size_t>(first) * sizeof(Cf));
        memcpy(static_cast<void*>(m_out.data() + m_out_n + first), static_cast<const void*>(m_ring.data()),
               static_cast<size_t>(count - first) * sizeof(Cf));
        m_out_n += static_cast<int32_t>(count);
    }
    m_state.released = up_to;
}

// ------------------------------------------------------------------ public calls

ErrorOr<BlankerOutput> Blanker::advance(Span<const Cf> x, Span<Cf> out, Span<BlankEvent> events) {
    // impossible by construction (requirement on the BurstTransceiver): the RX thread calls reset() between streams; fatal and not MODULE_ASSERT because the
    // running medians were drained by finish() and a later push can erase a value that is not in the window (an unchecked memmove)
    if (m_state.finished)
        fatal("Blanker::advance after finish() (call reset())");
    if (x.size() > 0x7fffffff - BLANKER_MAX_DELAY)
        return Error{ErrorCode::ABOVE_CAPACITY, String::from_literal("Blanker::advance: block too long")};
    const int32_t n = static_cast<int32_t>(x.size());
    // impossible by construction (requirement on the BurstTransceiver): out and events are carved with blanker_output_capacity(n) / blanker_event_capacity(n)
    // for the block size n, a device constant; release() and emit_event() abort on the same rule
    if (out.size() < blanker_output_capacity(n) || events.size() < blanker_event_capacity(n))
        fatal("Blanker::advance: output spans too small (carve them with the capacity helpers)");
    m_out = out;
    m_out_n = 0;
    m_events = events;
    m_events_n = 0;
    for (int32_t pos = 0; pos < n; pos += BLANKER_CHUNK) {
        const int32_t len = n - pos < BLANKER_CHUNK ? n - pos : BLANKER_CHUNK;
        run_chunk(x.slice(pos, len));
        release(release_boundary());
    }
    return BlankerOutput{m_out_n, m_events_n};
}

BlankerOutput Blanker::finish(Span<Cf> out, Span<BlankEvent> events) {
    // impossible by construction (requirement on the BurstTransceiver): finish() once per stream, then reset(); fatal because the drained running medians are
    // not safe to run again
    if (m_state.finished)
        fatal("Blanker::finish called twice (call reset())");
    // impossible by construction (requirement on the BurstTransceiver): out and events are carved with blanker_output_capacity(0) / blanker_event_capacity(0)
    if (out.size() < blanker_output_capacity(0) || events.size() < blanker_event_capacity(0))
        fatal("Blanker::finish: output spans too small");
    m_out = out;
    m_out_n = 0;
    m_events = events;
    m_events_n = 0;
    // the filter sees zeros after the end of the stream: 32 zeros complete the last block
    for (int32_t i = 0; i < BLANKER_HALF_TAPS; i++)
        m_u[m_state.u_length + i] = Cf(0.0f, 0.0f);
    m_state.u_length += BLANKER_HALF_TAPS;
    compute_blocks();
    // the running medians see the last value repeated: 3 outputs of the 7-block median, then 62 of the 125-block median
    while (m_prepost.pending() > 0) {
        m_m7_ring[static_cast<ptrdiff_t>(m_state.m7_count & (SMALL_RING - 1))] = m_prepost.finish_one();
        m_state.m7_count++;
    }
    while (m_med.pending() > 0)
        decide(m_med.finish_one());
    if (m_state.group_open)
        finalize_group();
    release(m_state.n_in);
    m_state.finished = true;
    return BlankerOutput{m_out_n, m_events_n};
}

}  // namespace modem

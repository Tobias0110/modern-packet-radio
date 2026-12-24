// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Stage timers of the demodulator core (task 0076 item 3), a debug aid behind the compile-time macro MODULE_STAGE_TIMING.
// Off (the product build): this header defines only the empty macros STAGE_BEGIN / STAGE_END, the classes using it contain no timer member and no
// call, so the object code is that of a build without the feature. On: a StageTimers object (fixed arrays, no allocation) holds, per stage, the
// EXCLUSIVE time (the time of nested stages is taken out of the enclosing one: the entries add up to the call, nothing is counted twice) and the
// number of entries of the stage. The clock is not read from the operating system here (ADR 0017 point 2: the core library has no OS dependency):
// the caller installs a function that returns nanoseconds (demod_bench: clock_gettime; the tests: a counting fake clock). Without a clock every
// call is a no-op. One StageTimers object belongs to one Demodulator (instances share nothing).
// Use: the Demodulator calls start_call() / end_call() around demodulate(), STAGE_BEGIN(m_timers, StageId::X) / STAGE_END(m_timers) bracket a
// stage (m_timers is a Nullable<StageTimers>, may be null: no-op). Stages that return early through an error are closed by end_call().
#ifndef MODEM_BASE_STAGE_TIMING_H
#define MODEM_BASE_STAGE_TIMING_H

#ifdef MODULE_STAGE_TIMING

#include <cstdint>

#include "base/func_pointer.h"
#include "base/pointers.h"

namespace modem {

// One entry per stage of docs/cpp-port/signal-paths.md; the clock grid is split further (the GRID_* entries), the ramp FFT and the magnitude loop of
// the tracker are separate entries for the grid tracker (GRID_FFT, GRID_MAG) and for the header / payload tracking (TRK_FFT, TRK_MAG).
enum class StageId : int32_t {
    OTHER = 0,    // the rest of demodulate(): result set-up, pilot tables, ClockGrid::begin, glue between the stages
    REFINE,       // Refiner::refine (start and CFO refinement per ambiguity cell)
    HDR_FRONT,    // header stage: segment, derotation, matched filter, positions, regressors
    HDR_EQ,       // header stage: equaliser training (preamble, then with the pilots), retraining matrix, applying the weights
    HDR_TRACK,    // header stage: pilot tracking (static gain, header gain and noise, normalise), without its ramp FFT
    HDR_DECODE,   // header decode (demap, Viterbi, CRC-16)
    GRID_REG,     // clock grid: regressors of the training and pilot rows (13 points)
    GRID_TRAIN,   // clock grid: equaliser training with the PRESS tap selection, and the final PRESS of the cost
    GRID_TRACK,   // clock grid: tracker (reset, advance, track at the pilots) without the ramp FFT and the magnitude loop
    GRID_FFT,     // clock grid: the FFT of the ramp search
    GRID_MAG,     // clock grid: the magnitude loop and argmax over the ramp spectrum
    GRID_REST,    // clock grid: everything else inside finish() (apply weights, divide by gain, pick)
    PAY_MF,       // payload stage: derotation and matched filter at the payload rate (and the copy into the ClockGrid store)
    PAY_EQ_ROWS,  // payload stage: equalise_rows (regressors per row block and the weighted sum), both passes
    PAY_TRAIN,    // payload stage: regressors of the training and pilot rows, equaliser training and retraining
    PAY_TRACK,    // payload stage: pilot tracking (both passes) and normalise, without its ramp FFT
    TRK_FFT,      // the FFT of the ramp search of the header and payload tracking
    TRK_MAG,      // the magnitude loop over the ramp spectrum of the header and payload tracking
    PAY_DECODE,   // batch payload decode (demap, deinterleave, quantise, depuncture, Viterbi, CRC-32, descramble): one entry
    SINR,         // SINR figures (re-encoding of the decoded bits, pilots, gain fit)
    COUNT
};
static constexpr int32_t STAGE_COUNT = static_cast<int32_t>(StageId::COUNT);
static constexpr int32_t STAGE_MAX_DEPTH = 8;

using StageClock = FuncPointer<uint64_t()>;   // returns nanoseconds from any fixed origin (injected clock, style guide 5.7)

class StageTimers {
public:
    // Installs the clock (nullptr: the timers do nothing). Does not clear the sums.
    void set_clock(StageClock clock) { m_clock = clock; }
    bool has_clock() const { return m_clock != nullptr; }
    // Clears the sums, the entry counts and the open stages.
    void reset() {
        for (int32_t i = 0; i < STAGE_COUNT; i++) {
            m_ns[i] = 0;
            m_count[i] = 0;
        }
        m_depth = 0;
        m_call_ns = 0;
        m_calls = 0;
        m_overflow = 0;
    }
    // Opens a call: the OTHER entry runs until the first stage begins.
    void start_call() {
        if (m_clock == nullptr)
            return;
        m_depth = 1;
        m_stack[0] = StageId::OTHER;
        m_count[0]++;
        m_last = m_call_start = m_clock();
    }
    // Closes the call and every stage still open; adds the call to call_ns().
    void end_call() {
        if (m_clock == nullptr || m_depth == 0)
            return;
        const uint64_t t = m_clock();
        m_ns[static_cast<int32_t>(m_stack[m_depth - 1])] += t - m_last;
        m_call_ns += t - m_call_start;
        m_calls++;
        m_depth = 0;
    }
    void begin(StageId id) {
        if (m_clock == nullptr || m_depth == 0)
            return;
        if (m_depth >= STAGE_MAX_DEPTH) {
            m_overflow++;
            return;
        }
        const uint64_t t = m_clock();
        m_ns[static_cast<int32_t>(m_stack[m_depth - 1])] += t - m_last;
        m_stack[m_depth++] = id;
        m_count[static_cast<int32_t>(id)]++;
        m_last = t;
    }
    void end() {
        if (m_clock == nullptr || m_depth <= 1)
            return;
        const uint64_t t = m_clock();
        m_ns[static_cast<int32_t>(m_stack[m_depth - 1])] += t - m_last;
        m_depth--;
        m_last = t;
    }

    uint64_t ns(StageId id) const { return m_ns[static_cast<int32_t>(id)]; }
    uint64_t entries(StageId id) const { return m_count[static_cast<int32_t>(id)]; }
    uint64_t call_ns() const { return m_call_ns; }   // sum over the closed calls, first to last clock read of each
    uint64_t calls() const { return m_calls; }
    uint64_t overflow() const { return m_overflow; }   // begin() calls dropped for lack of depth (0 in the code as written)
    uint64_t sum_ns() const {
        uint64_t s = 0;
        for (int32_t i = 0; i < STAGE_COUNT; i++)
            s += m_ns[i];
        return s;
    }
    static const char* name(StageId id) {
        static const char* const NAMES[STAGE_COUNT] = {"other",         "refine",       "header front", "header equaliser", "header tracking", "header decode", "grid regressors",
                                                        "grid PRESS+training", "grid tracking", "grid ramp FFT", "grid ramp magnitude", "grid rest",     "payload matched filter",
                                                        "payload equaliser rows", "payload training", "payload tracking", "tracking ramp FFT", "tracking ramp magnitude",
                                                        "payload decode", "SINR"};
        return NAMES[static_cast<int32_t>(id)];
    }

private:
    StageClock m_clock = nullptr;
    uint64_t m_ns[STAGE_COUNT] = {};
    uint64_t m_count[STAGE_COUNT] = {};
    StageId m_stack[STAGE_MAX_DEPTH] = {};
    int32_t m_depth = 0;
    uint64_t m_last = 0, m_call_start = 0, m_call_ns = 0, m_calls = 0, m_overflow = 0;
};

}  // namespace modem

#define STAGE_BEGIN(timers, id) \
    do { \
        if (!(timers).is_null()) \
            (timers).get()->begin(id); \
    } while (0)
#define STAGE_END(timers) \
    do { \
        if (!(timers).is_null()) \
            (timers).get()->end(); \
    } while (0)

#else

#define STAGE_BEGIN(timers, id) do { } while (0)
#define STAGE_END(timers) do { } while (0)

#endif

#endif

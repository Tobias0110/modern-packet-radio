// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/alsa_stream.h"

#include <cerrno>
#include <cmath>
#include <cstring>
#include <utility>

#include "base/check.h"
#include "base/string.h"

namespace modem {

typedef std::complex<float> Cf;

namespace {

constexpr int64_t PROBE_VOTE_FRAMES = 4096;      // the steady-state frames the marker vote is taken over (the spike's 8192 slots)
constexpr uint32_t MARKER_SLOT0 = 0xA5;          // the spike's marker bytes (mk_of): slot 0 / slot 1
constexpr uint32_t MARKER_SLOT1 = 0x5A;
constexpr int32_t RESUME_TRIES = 5;              // the spike's snd_pcm_resume loop
constexpr int64_t PROBE_NO_DATA_LIMIT = 100000;  // consecutive wait time-outs in the probe (the stall limit ends it long before)

// The marker word of a slot: 24-bit value (marker << 16 | frame counter), MSB aligned in the 32-bit word like the chip's samples (the marker is the top byte).
int32_t marker_word(uint32_t marker, int64_t frame) {
    const uint32_t v = (marker << 16) | static_cast<uint32_t>(frame & 0xFFFF);
    return static_cast<int32_t>(v << 8);
}

uint32_t top_byte(int32_t word) { return (static_cast<uint32_t>(word) >> 24) & 0xFF; }

float to_float(int32_t word) { return static_cast<float>(word) * (1.0f / 2147483648.0f); }

// Full scale 1.0 = 2^31 per component, rounded and clamped (never wraps).
int32_t to_word(float x) {
    const double scaled = static_cast<double>(x) * 2147483648.0;
    if (!(scaled > -2147483648.0))   // also catches NaN
        return INT32_MIN;
    if (scaled >= 2147483647.0)
        return INT32_MAX;
    return static_cast<int32_t>(std::llround(scaled));
}

}  // namespace

const char* status_name(SlotOrder order) {
    switch (order) {
        case SlotOrder::I_FIRST: return "I_FIRST";
        case SlotOrder::Q_FIRST: return "Q_FIRST";
    }
    return "UNKNOWN_SLOT_ORDER";
}

const char* status_name(SlotPhaseCheck check) {
    switch (check) {
        case SlotPhaseCheck::NOT_CHECKED: return "NOT_CHECKED";
        case SlotPhaseCheck::MARKER_LOOPBACK: return "MARKER_LOOPBACK";
    }
    return "UNKNOWN_SLOT_PHASE_CHECK";
}

const char* status_name(SlotPhase phase) {
    switch (phase) {
        case SlotPhase::NOT_CHECKED: return "NOT_CHECKED";
        case SlotPhase::VERIFIED: return "VERIFIED";
        case SlotPhase::CORRECTED: return "CORRECTED";
    }
    return "UNKNOWN_SLOT_PHASE";
}

const char* status_name(PeriodStatus status) {
    switch (status) {
        case PeriodStatus::DONE: return "DONE";
        case PeriodStatus::NO_DATA: return "NO_DATA";
        case PeriodStatus::FAULT: return "FAULT";
    }
    return "UNKNOWN_PERIOD_STATUS";
}

const char* status_name(StreamFault fault) {
    switch (fault) {
        case StreamFault::CAPTURE_XRUN: return "CAPTURE_XRUN";
        case StreamFault::PLAYBACK_XRUN: return "PLAYBACK_XRUN";
        case StreamFault::SUSPENDED: return "SUSPENDED";
        case StreamFault::CLOCK_LOSS: return "CLOCK_LOSS";
    }
    return "UNKNOWN_STREAM_FAULT";
}

bool alsa_os_complete(const AlsaOs& os) {
    return os.open != nullptr && os.configure != nullptr && os.link != nullptr && os.prepare != nullptr && os.start != nullptr && os.drop != nullptr && os.resume != nullptr &&
           os.close != nullptr && os.wait != nullptr && os.read != nullptr && os.write != nullptr && os.now_ns != nullptr;
}

AlsaStream::AlsaStream(const AlsaStreamConfig& config, int32_t device_rate, int32_t buffer, Buffer<int32_t>&& raw, Buffer<int32_t>&& shifted, Buffer<int32_t>&& carry,
                       Buffer<int32_t>&& out_words, Buffer<int32_t>&& probe)
    : m_config(config),
      m_device_rate(device_rate),
      m_buffer(buffer),
      m_cap(0),
      m_play(0),
      m_running(false),
      m_linked(false),
      m_ever_started(false),
      m_rx_drop(false),
      m_have_carry(false),
      m_phase(SlotPhase::NOT_CHECKED),
      m_partial(0),
      m_marker_frame(0),
      m_last_progress_ns(0),
      m_last_read_end_ns(0),
      m_last_write_progress_ns(0),
      m_window_start_ns(0),
      m_window_frames(0),
      m_short_reads(0),
      m_suspended(false),
      m_raw(std::move(raw)),
      m_shifted(std::move(shifted)),
      m_carry(std::move(carry)),
      m_out_words(std::move(out_words)),
      m_probe(std::move(probe)) {}

AlsaStream::AlsaStream(AlsaStream&& other)
    : m_config(other.m_config),
      m_device_rate(other.m_device_rate),
      m_buffer(other.m_buffer),
      m_cap(other.m_cap),
      m_play(other.m_play),
      m_running(other.m_running),
      m_linked(other.m_linked),
      m_ever_started(other.m_ever_started),
      m_rx_drop(other.m_rx_drop),
      m_have_carry(other.m_have_carry),
      m_phase(other.m_phase),
      m_partial(other.m_partial),
      m_marker_frame(other.m_marker_frame),
      m_last_progress_ns(other.m_last_progress_ns),
      m_last_read_end_ns(other.m_last_read_end_ns),
      m_last_write_progress_ns(other.m_last_write_progress_ns),
      m_window_start_ns(other.m_window_start_ns),
      m_window_frames(other.m_window_frames),
      m_short_reads(other.m_short_reads),
      m_suspended(other.m_suspended),
      m_raw(std::move(other.m_raw)),
      m_shifted(std::move(other.m_shifted)),
      m_carry(std::move(other.m_carry)),
      m_out_words(std::move(other.m_out_words)),
      m_probe(std::move(other.m_probe)) {
    other.m_cap = 0;
    other.m_play = 0;
    other.m_running = false;
}

AlsaStream::~AlsaStream() { stop(); }

ErrorOr<AlsaStream> AlsaStream::create(const AlsaStreamConfig& config, int32_t device_rate) {
    if (!alsa_os_complete(config.os))
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("AlsaStream: the ALSA table is incomplete")};
    if (device_rate < 1 || config.alsa_rate < 1)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("AlsaStream: device_rate and alsa_rate must be positive")};
    if (config.capture_device[0] == 0 || config.playback_device[0] == 0)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("AlsaStream: the capture and playback device names must not be empty")};
    if (config.period_frames < 16 || config.period_frames > 65536)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("AlsaStream: period_frames outside 16 .. 65536")};
    int32_t buffer = config.buffer_frames;
    if (buffer == 0) {   // 20 ms of the rate ALSA is asked for, whole periods, rounded down, at least two: the spike's --buffer-ms 20 (3840 frames at 192000)
        const int64_t want = static_cast<int64_t>(config.alsa_rate) * 20 / 1000;
        const int64_t whole = (want / config.period_frames) * config.period_frames;
        buffer = static_cast<int32_t>(whole < 2 * static_cast<int64_t>(config.period_frames) ? 2 * static_cast<int64_t>(config.period_frames) : whole);
    }
    if (buffer < 2 * config.period_frames || buffer % config.period_frames != 0)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("AlsaStream: buffer_frames must be a multiple of the period and at least two periods")};
    if (config.wait_timeout_ms < 1 || config.stall_limit_ms < config.wait_timeout_ms || config.clock_window_ms < 10 || config.clock_tolerance_permille < 1 ||
        config.clock_tolerance_permille > 500 || config.restart_limit < 1 || config.restart_limit > ALSA_RESTART_LIMIT_MAX || config.restart_window_ms < 1)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("AlsaStream: a time-out, window, tolerance or limit is out of range")};
    const int64_t words = 2 * static_cast<int64_t>(config.period_frames);
    auto raw = TRY(Buffer<int32_t>::create(words));
    auto shifted = TRY(Buffer<int32_t>::create(words));
    auto carry = TRY(Buffer<int32_t>::create(words));
    auto out_words = TRY(Buffer<int32_t>::create(words));
    auto probe = TRY(Buffer<int32_t>::create(2 * PROBE_VOTE_FRAMES));
    return AlsaStream(config, device_rate, buffer, std::move(raw), std::move(shifted), std::move(carry), std::move(out_words), std::move(probe));
}

Error AlsaStream::device_error(const char* step, int64_t error) const {
    return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("AlsaStream %s (capture %s, playback %s): errno %lld", step, m_config.capture_device, m_config.playback_device,
                                                              static_cast<long long>(-error))};
}

StreamFault AlsaStream::fault_of(int64_t error) const { return error == -ESTRPIPE ? StreamFault::SUSPENDED : StreamFault::CAPTURE_XRUN; }

void AlsaStream::reset_clock(int64_t now) {
    m_last_progress_ns = now;
    m_last_write_progress_ns = now;
    m_window_start_ns = now;
    m_window_frames = 0;
}

ErrorOr<void> AlsaStream::open_devices() {
    const AlsaOs& os = m_config.os;
    const int64_t cap = os.open(m_config.capture_device, AlsaDirection::CAPTURE);
    if (cap <= 0)
        return device_error("open (capture)", cap);
    const int64_t play = os.open(m_config.playback_device, AlsaDirection::PLAYBACK);
    if (play <= 0) {
        os.close(cap);
        return device_error("open (playback)", play);
    }
    m_cap = cap;
    m_play = play;
    AlsaStreamParams params;
    params.rate = m_config.alsa_rate;
    params.channels = 2;
    params.period_frames = m_config.period_frames;
    params.buffer_frames = m_buffer;
    int32_t rc = os.configure(m_cap, params);
    if (rc < 0) {
        close_devices();
        return device_error("hw/sw parameters (capture)", rc);
    }
    rc = os.configure(m_play, params);
    if (rc < 0) {
        close_devices();
        return device_error("hw/sw parameters (playback)", rc);
    }
    // a refused link is not fatal (task 0079 item 3b: the two directions are then started one after the other); linked() says which
    m_linked = os.link(m_cap, m_play) >= 0;
    return ErrorOr<void>();
}

void AlsaStream::close_devices() {
    if (m_cap > 0) {
        m_config.os.drop(m_cap);
        m_config.os.close(m_cap);
    }
    if (m_play > 0) {
        m_config.os.drop(m_play);
        m_config.os.close(m_play);
    }
    m_cap = 0;
    m_play = 0;
}

void AlsaStream::fill_marker(Span<int32_t> words) {
    const int64_t frames = words.size() / 2;
    for (int64_t k = 0; k < frames; k++) {
        words[2 * k] = marker_word(MARKER_SLOT0, m_marker_frame);
        words[2 * k + 1] = marker_word(MARKER_SLOT1, m_marker_frame);
        m_marker_frame++;
    }
}

// Drop, prepare, prefill the whole playback buffer, start (linked: one trigger; else capture first, then playback).
ErrorOr<void> AlsaStream::begin_stream(bool probe_pattern) {
    const AlsaOs& os = m_config.os;
    const int32_t period = m_config.period_frames;
    m_rx_drop = false;
    m_have_carry = false;
    m_partial = 0;
    m_marker_frame = 0;
    os.drop(m_cap);
    if (!m_linked)
        os.drop(m_play);
    int32_t rc = os.prepare(m_cap);
    if (rc < 0)
        return device_error("prepare (capture)", rc);
    if (!m_linked) {
        rc = os.prepare(m_play);
        if (rc < 0)
            return device_error("prepare (playback)", rc);
    }
    for (int32_t k = 0; k < m_buffer / period; k++) {
        if (probe_pattern)
            fill_marker(m_out_words.span());
        else
            memset(m_out_words.data(), 0, static_cast<size_t>(m_out_words.size()) * sizeof(int32_t));
        const int64_t w = os.write(m_play, m_out_words.const_span(), period);
        if (w < 0)
            return device_error("prefill write", w);
        if (w != period)
            return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("AlsaStream: short prefill write (%lld of %d frames)", static_cast<long long>(w), period)};
    }
    rc = os.start(m_cap);
    if (rc < 0)
        return device_error("start (capture)", rc);
    if (!m_linked) {
        rc = os.start(m_play);
        if (rc < 0)
            return device_error("start (playback)", rc);
    }
    reset_clock(os.now_ns());
    return ErrorOr<void>();
}

// One period of device words into m_raw: a short read is completed (counted), a wait that times out returns NO_DATA with the frames kept.
ErrorOr<PeriodResult> AlsaStream::read_raw() {
    const AlsaOs& os = m_config.os;
    const int32_t period = m_config.period_frames;
    while (m_partial < period) {
        const int32_t w = os.wait(m_cap, m_config.wait_timeout_ms);
        if (w < 0) {
            if (w == -EPIPE || w == -ESTRPIPE)
                return PeriodResult{PeriodStatus::FAULT, fault_of(w)};
            return device_error("wait (capture)", w);
        }
        if (w == 0) {
            const int64_t stalled = os.now_ns() - m_last_progress_ns;
            if (stalled >= static_cast<int64_t>(m_config.stall_limit_ms) * 1000000)
                return PeriodResult{PeriodStatus::FAULT, StreamFault::CLOCK_LOSS};
            return PeriodResult{PeriodStatus::NO_DATA, StreamFault::CAPTURE_XRUN};
        }
        const int64_t want = period - m_partial;
        const int64_t n = os.read(m_cap, Span<int32_t>(m_raw.data() + 2 * static_cast<ptrdiff_t>(m_partial), 2 * want), want);
        if (n < 0) {
            if (n == -EPIPE || n == -ESTRPIPE)
                return PeriodResult{PeriodStatus::FAULT, fault_of(n)};
            if (n == -EAGAIN || n == -EINTR)
                continue;
            return device_error("read", n);
        }
        if (n > 0) {
            if (n < want)
                m_short_reads++;
            m_partial += static_cast<int32_t>(n);
            m_last_progress_ns = os.now_ns();
        }
    }
    m_partial = 0;
    m_last_read_end_ns = os.now_ns();
    return PeriodResult{PeriodStatus::DONE, StreamFault::CAPTURE_XRUN};
}

ErrorOr<PeriodResult> AlsaStream::write_words(Span<const int32_t> words) {
    const AlsaOs& os = m_config.os;
    const int64_t frames = words.size() / 2;
    int64_t done = 0;
    while (done < frames) {
        const int32_t w = os.wait(m_play, m_config.wait_timeout_ms);
        if (w < 0) {
            if (w == -EPIPE || w == -ESTRPIPE)
                return PeriodResult{PeriodStatus::FAULT, w == -ESTRPIPE ? StreamFault::SUSPENDED : StreamFault::PLAYBACK_XRUN};
            return device_error("wait (playback)", w);
        }
        if (w == 0) {
            if (os.now_ns() - m_last_write_progress_ns >= static_cast<int64_t>(m_config.stall_limit_ms) * 1000000)
                return PeriodResult{PeriodStatus::FAULT, StreamFault::CLOCK_LOSS};
            continue;
        }
        const int64_t n = os.write(m_play, Span<const int32_t>(words.data() + 2 * done, 2 * (frames - done)), frames - done);
        if (n < 0) {
            if (n == -EPIPE || n == -ESTRPIPE)
                return PeriodResult{PeriodStatus::FAULT, n == -ESTRPIPE ? StreamFault::SUSPENDED : StreamFault::PLAYBACK_XRUN};
            if (n == -EAGAIN || n == -EINTR)
                continue;
            return device_error("write", n);
        }
        if (n > 0) {
            done += n;
            m_last_write_progress_ns = os.now_ns();
        }
    }
    return PeriodResult{PeriodStatus::DONE, StreamFault::PLAYBACK_XRUN};
}

// The one-word correction (the spike's rx_block): the stream is one word late from now on. The first period after the drop is swallowed (its words become the carry);
// every later period is the carry plus the first word of the new period.
bool AlsaStream::shift_in() {
    const size_t words = static_cast<size_t>(m_raw.size());
    if (!m_rx_drop) {
        memcpy(m_shifted.data(), m_raw.data(), words * sizeof(int32_t));
        return true;
    }
    if (!m_have_carry) {
        memcpy(m_carry.data(), m_raw.data() + 1, (words - 1) * sizeof(int32_t));
        m_have_carry = true;
        return false;
    }
    memcpy(m_shifted.data(), m_carry.data(), (words - 1) * sizeof(int32_t));
    m_shifted[static_cast<ptrdiff_t>(words) - 1] = m_raw[0];
    memcpy(m_carry.data(), m_raw.data() + 1, (words - 1) * sizeof(int32_t));
    return true;
}

// Plays the marker pattern and reads it back: the steady state of the last PROBE_VOTE_FRAMES frames decides the phase (the first frames after the start are stale or
// silent: the playback buffer was prefilled and the loop has its own delay). The frames played cover the buffer, the vote and two periods of margin. *result_phase is
// VERIFIED (phase 0) or CORRECTED (phase 1: the caller applies the correction and probes again).
ErrorOr<void> AlsaStream::run_probe(SlotPhase* result_phase) {
    const int32_t period = m_config.period_frames;
    const int64_t frames_total = static_cast<int64_t>(m_buffer) + PROBE_VOTE_FRAMES + 2 * static_cast<int64_t>(period);
    const int64_t periods = (frames_total + period - 1) / period + 1;   // +1: the correction swallows the first period
    int64_t stored = 0;   // frames put into the circular vote buffer
    int64_t no_data = 0;
    for (int64_t k = 0; k < periods;) {
        auto r = TRY(read_raw());
        if (r.status == PeriodStatus::NO_DATA) {
            if (++no_data > PROBE_NO_DATA_LIMIT)
                return Error{ErrorCode::SYSTEM_CALL_FAILED, String::from_literal("AlsaStream: the slot-phase probe got no data")};
            continue;
        }
        no_data = 0;
        if (r.status == PeriodStatus::FAULT)
            return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("AlsaStream: the slot-phase probe was interrupted by %s", status_name(r.fault))};
        if (shift_in()) {
            for (int32_t f = 0; f < period; f++) {
                const int64_t slot = (stored++ % PROBE_VOTE_FRAMES) * 2;
                m_probe[slot] = m_shifted[2 * f];
                m_probe[slot + 1] = m_shifted[2 * f + 1];
            }
        }
        fill_marker(m_out_words.span());
        auto w = TRY(write_words(m_out_words.const_span()));
        if (w.status != PeriodStatus::DONE)
            return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("AlsaStream: the slot-phase probe was interrupted by %s", status_name(w.fault))};
        k++;
    }
    int64_t phase0 = 0, phase1 = 0;
    for (int64_t f = 0; f < PROBE_VOTE_FRAMES; f++) {
        const uint32_t a = top_byte(m_probe[2 * f]);
        const uint32_t b = top_byte(m_probe[2 * f + 1]);
        if (a == MARKER_SLOT0 && b == MARKER_SLOT1)
            phase0++;
        else if (a == MARKER_SLOT1 && b == MARKER_SLOT0)
            phase1++;
    }
    const int64_t need = PROBE_VOTE_FRAMES - PROBE_VOTE_FRAMES / 100;   // 99 % of the vote frames must agree
    if (phase0 >= need)
        *result_phase = SlotPhase::VERIFIED;
    else if (phase1 >= need)
        *result_phase = SlotPhase::CORRECTED;
    else
        return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("AlsaStream: the slot phase cannot be decided (marker votes: phase 0 %lld, phase 1 %lld of %lld frames)",
                                                                  static_cast<long long>(phase0), static_cast<long long>(phase1), static_cast<long long>(PROBE_VOTE_FRAMES))};
    return ErrorOr<void>();
}

// begin_stream and the phase check with the correction.
ErrorOr<void> AlsaStream::start_and_check() {
    if (m_config.phase_check == SlotPhaseCheck::NOT_CHECKED) {
        TRY(begin_stream(false));
        m_phase = SlotPhase::NOT_CHECKED;
        return ErrorOr<void>();
    }
    TRY(begin_stream(true));
    SlotPhase seen = SlotPhase::NOT_CHECKED;
    TRY(run_probe(&seen));
    if (seen == SlotPhase::VERIFIED) {
        m_phase = SlotPhase::VERIFIED;
    } else {
        // phase 1: start again with the one-word correction in the capture path and confirm phase 0
        TRY(begin_stream(true));
        m_rx_drop = true;
        SlotPhase again = SlotPhase::NOT_CHECKED;
        TRY(run_probe(&again));
        if (again != SlotPhase::VERIFIED)
            return Error{ErrorCode::SYSTEM_CALL_FAILED, String::from_literal("AlsaStream: the slot phase is still wrong after the one-word correction")};
        m_phase = SlotPhase::CORRECTED;
    }
    reset_clock(m_config.os.now_ns());
    return ErrorOr<void>();
}

ErrorOr<void> AlsaStream::start() {
    if (m_running)
        return Error{ErrorCode::CALL_ORDER, String::from_literal("AlsaStream: start() on a running stream")};
    TRY(open_devices());
    if (m_config.warm_up && !m_ever_started) {   // W2: one start and stop of the linked stream before the real one
        auto warmed = begin_stream(false);
        if (warmed.is_error()) {
            close_devices();
            return Error(warmed.error());
        }
        auto period = read_raw();   // one period proves that the stream ran; a failure here shows at the real start
        if (period.is_error()) {
            close_devices();
            return Error(period.error());
        }
        m_partial = 0;
    }
    auto started = start_and_check();
    if (started.is_error()) {
        close_devices();
        return Error(started.error());
    }
    m_running = true;
    m_ever_started = true;
    m_suspended = false;
    return ErrorOr<void>();
}

ErrorOr<void> AlsaStream::restart() {
    if (!m_running)
        return Error{ErrorCode::CALL_ORDER, String::from_literal("AlsaStream: restart() on a stream that does not run")};
    for (int32_t i = 0; i < RESUME_TRIES && m_suspended; i++)
        m_config.os.resume(m_cap);
    m_suspended = false;
    auto started = start_and_check();
    if (started.is_error()) {
        close_devices();
        m_running = false;
        return Error(started.error());
    }
    return ErrorOr<void>();
}

void AlsaStream::stop() {
    if (m_cap > 0 || m_play > 0)
        close_devices();
    m_running = false;
}

ErrorOr<PeriodResult> AlsaStream::read_period(Span<Cf> out) {
    MODULE_ASSERT(m_running, "AlsaStream::read_period needs a running stream");
    MODULE_ASSERT(out.size() == m_config.period_frames, "AlsaStream::read_period takes exactly one period");
    auto r = TRY(read_raw());
    if (r.status == PeriodStatus::FAULT) {
        m_suspended = r.fault == StreamFault::SUSPENDED;
        return r;
    }
    if (r.status != PeriodStatus::DONE)
        return r;
    const bool have = shift_in();
    MODULE_ASSERT(have, "AlsaStream: a swallowed period after the probe");
    const int32_t i_slot = m_config.order == SlotOrder::I_FIRST ? 0 : 1;
    for (int32_t f = 0; f < m_config.period_frames; f++)
        out[f] = Cf(to_float(m_shifted[2 * f + i_slot]), to_float(m_shifted[2 * f + 1 - i_slot]));
    // frames against time (threading-model.md 6a)
    const int64_t now = m_last_read_end_ns;
    m_window_frames += m_config.period_frames;
    const int64_t elapsed = now - m_window_start_ns;
    if (elapsed >= static_cast<int64_t>(m_config.clock_window_ms) * 1000000) {
        const int64_t expected = elapsed * static_cast<int64_t>(m_device_rate) / 1000000000;
        const int64_t allowed = expected * m_config.clock_tolerance_permille / 1000 + 2 * static_cast<int64_t>(m_config.period_frames);
        const bool lost = expected - m_window_frames > allowed;
        m_window_start_ns = now;
        m_window_frames = 0;
        if (lost)
            return PeriodResult{PeriodStatus::FAULT, StreamFault::CLOCK_LOSS};
    }
    return r;
}

ErrorOr<PeriodResult> AlsaStream::write_period(Span<const Cf> in) {
    MODULE_ASSERT(m_running, "AlsaStream::write_period needs a running stream");
    MODULE_ASSERT(in.size() == m_config.period_frames, "AlsaStream::write_period takes exactly one period");
    const int32_t i_slot = m_config.order == SlotOrder::I_FIRST ? 0 : 1;
    for (int32_t f = 0; f < m_config.period_frames; f++) {
        m_out_words[2 * f + i_slot] = to_word(in[f].real());
        m_out_words[2 * f + 1 - i_slot] = to_word(in[f].imag());
    }
    auto r = TRY(write_words(m_out_words.const_span()));
    if (r.status == PeriodStatus::FAULT)
        m_suspended = r.fault == StreamFault::SUSPENDED;
    return r;
}

}  // namespace modem

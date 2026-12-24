// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/sample_io.h"

#include <cerrno>
#include <cmath>
#include <cstring>
#include <fcntl.h>
#include <unistd.h>
#include <utility>

#include "base/check.h"
#include "base/string.h"
#include "transceiver/monotonic_clock.h"
#include "transceiver/tx_level.h"

namespace modem {

typedef std::complex<float> Cf;

const char* status_name(IoBackend backend) {
    switch (backend) {
        case IoBackend::NONE: return "NONE";
        case IoBackend::FILE: return "FILE";
        case IoBackend::ALSA: return "ALSA";
    }
    return "UNKNOWN_IO_BACKEND";
}

const char* status_name(StreamOpenState state) {
    switch (state) {
        case StreamOpenState::PENDING: return "PENDING";
        case StreamOpenState::READY: return "READY";
        case StreamOpenState::FAILED: return "FAILED";
    }
    return "UNKNOWN_STREAM_OPEN_STATE";
}

const char* status_name(IoServiceStatus status) {
    switch (status) {
        case IoServiceStatus::MOVED: return "MOVED";
        case IoServiceStatus::WAITING: return "WAITING";
        case IoServiceStatus::ENDED: return "ENDED";
        case IoServiceStatus::NO_DATA: return "NO_DATA";
        case IoServiceStatus::RECOVERED: return "RECOVERED";
    }
    return "UNKNOWN_IO_SERVICE_STATUS";
}

bool set_io_path(char (&dest)[IO_PATH_MAX], const char* text) {
    const size_t n = strlen(text);
    if (n >= static_cast<size_t>(IO_PATH_MAX))
        return false;
    memcpy(dest, text, n + 1);
    return true;
}

SampleIo::SampleIo(const SampleIoConfig& config, RxRing&& rx, TxRing&& tx, Buffer<Cf>&& rx_block, Buffer<Cf>&& tx_block, int32_t rx_fd, int32_t tx_fd,
                   int32_t tx_lead, NullableOwnPtr<AlsaStream>&& alsa, OwnPtr<CounterTimeMapCell>&& map, Buffer<Cf>&& rx_tap, Buffer<Cf>&& tx_tap, Buffer<int32_t>&& tx_tap_words)
    : m_backend(config.backend),
      m_tx_lead(tx_lead),
      m_rx(std::move(rx)),
      m_tx(std::move(tx)),
      m_counter(0),
      m_rx_overflows(0),
      m_device_rate(config.device_rate),
      m_block(config.block),
      m_realtime(config.realtime),
      m_loop(config.loop),
      m_rx_block(std::move(rx_block)),
      m_tx_block(std::move(tx_block)),
      m_rx_fd(rx_fd),
      m_tx_fd(tx_fd),
      m_rx_tap(std::move(rx_tap)),
      m_tx_tap(std::move(tx_tap)),
      m_tx_tap_words(std::move(tx_tap_words)),
      m_rx_tap_n(0),
      m_tx_tap_n(0),
      m_have_block(false),
      m_t0_ns(0),
      m_periods(0),
      m_tx_write_errors(0),
      m_tx_dc_i(config.tx_dc_i),
      m_tx_dc_q(config.tx_dc_q),
      m_tx_offset(config.tx_dc_i != 0.0f || config.tx_dc_q != 0.0f),
      m_tx_clipped(0),
      m_tx_max_component(0.0f),
      m_ended(false),
      m_mute(false),
      m_dead(false),
      m_alsa(std::move(alsa)),
      m_map(std::move(map)),
      m_restart_limit(config.alsa.restart_limit),
      m_restart_window_ms(config.alsa.restart_window_ms),
      m_restart_times{},
      m_restart_count(0),
      m_last_fault{StreamFault::CAPTURE_XRUN, 0, 0, SlotPhase::NOT_CHECKED, DeviceSample(0)},
      m_xruns_capture(0),
      m_xruns_playback(0),
      m_suspends(0),
      m_clock_losses(0),
      m_gap_frames(0),
      m_tx_frames_lost(0),
      m_short_reads(0),
      m_phase(static_cast<uint8_t>(SlotPhase::NOT_CHECKED)),
      m_stream_open(false),
      m_open_state(static_cast<uint8_t>(StreamOpenState::PENDING)),
      m_open_error() {}

SampleIo::SampleIo(SampleIo&& other)
    : m_backend(other.m_backend),
      m_tx_lead(other.m_tx_lead),
      m_rx(std::move(other.m_rx)),
      m_tx(std::move(other.m_tx)),
      m_counter(other.m_counter.load(std::memory_order_relaxed)),
      m_rx_overflows(other.m_rx_overflows.load(std::memory_order_relaxed)),
      m_device_rate(other.m_device_rate),
      m_block(other.m_block),
      m_realtime(other.m_realtime),
      m_loop(other.m_loop),
      m_rx_block(std::move(other.m_rx_block)),
      m_tx_block(std::move(other.m_tx_block)),
      m_rx_fd(other.m_rx_fd),
      m_tx_fd(other.m_tx_fd),
      m_rx_tap(std::move(other.m_rx_tap)),
      m_tx_tap(std::move(other.m_tx_tap)),
      m_tx_tap_words(std::move(other.m_tx_tap_words)),
      m_rx_tap_n(other.m_rx_tap_n),
      m_tx_tap_n(other.m_tx_tap_n),
      m_have_block(other.m_have_block),
      m_t0_ns(other.m_t0_ns),
      m_periods(other.m_periods.load(std::memory_order_relaxed)),
      m_tx_write_errors(other.m_tx_write_errors.load(std::memory_order_relaxed)),
      m_tx_dc_i(other.m_tx_dc_i),
      m_tx_dc_q(other.m_tx_dc_q),
      m_tx_offset(other.m_tx_offset),
      m_tx_clipped(other.m_tx_clipped.load(std::memory_order_relaxed)),
      m_tx_max_component(other.m_tx_max_component.load(std::memory_order_relaxed)),
      m_ended(other.m_ended.load(std::memory_order_relaxed)),
      m_mute(other.m_mute.load(std::memory_order_relaxed)),
      m_dead(other.m_dead.load(std::memory_order_relaxed)),
      m_alsa(std::move(other.m_alsa)),
      m_map(std::move(other.m_map)),
      m_restart_limit(other.m_restart_limit),
      m_restart_window_ms(other.m_restart_window_ms),
      m_restart_times{},
      m_restart_count(other.m_restart_count),
      m_last_fault(other.m_last_fault),
      m_xruns_capture(other.m_xruns_capture.load(std::memory_order_relaxed)),
      m_xruns_playback(other.m_xruns_playback.load(std::memory_order_relaxed)),
      m_suspends(other.m_suspends.load(std::memory_order_relaxed)),
      m_clock_losses(other.m_clock_losses.load(std::memory_order_relaxed)),
      m_gap_frames(other.m_gap_frames.load(std::memory_order_relaxed)),
      m_tx_frames_lost(other.m_tx_frames_lost.load(std::memory_order_relaxed)),
      m_short_reads(other.m_short_reads.load(std::memory_order_relaxed)),
      m_phase(other.m_phase.load(std::memory_order_relaxed)),
      m_stream_open(other.m_stream_open),
      m_open_state(other.m_open_state.load(std::memory_order_relaxed)),
      m_open_error(std::move(other.m_open_error)) {
    for (int32_t i = 0; i <= ALSA_RESTART_LIMIT_MAX; i++)
        m_restart_times[i] = other.m_restart_times[i];
    other.m_rx_fd = -1;
    other.m_tx_fd = -1;
}

SampleIo::~SampleIo() {
    if (!m_alsa.is_null())
        m_alsa.get()->stop();
    if (m_rx_fd >= 0)
        close(m_rx_fd);
    if (m_tx_fd >= 0)
        close(m_tx_fd);
}

ErrorOr<SampleIo> SampleIo::create(const SampleIoConfig& config) {
    if (config.rx_ring_samples < 1 || config.tx_ring_samples < 1)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("SampleIo: ring capacities must be positive")};
    if (config.rx_tap_samples < 0 || config.tx_tap_samples < 0)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("SampleIo: tap sizes must not be negative")};
    if (config.tx_lead < 0)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("SampleIo: tx_lead must not be negative")};
    if (config.tx_lead != 0 && config.backend != IoBackend::FILE)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("SampleIo: tx_lead is a FILE setting (ALSA derives it from its buffer, step mode has none)")};
    auto rx = TRY(RxRing::create(config.rx_ring_samples));
    int32_t rx_fd = -1;
    int32_t tx_fd = -1;
    const bool file = config.backend == IoBackend::FILE;
    const bool alsa = config.backend == IoBackend::ALSA;
    NullableOwnPtr<AlsaStream> stream;
    int32_t block = file ? config.block : 1;
    int32_t tx_lead = config.tx_lead;
    if (alsa) {
        block = config.alsa.period_frames;
        auto created = TRY(AlsaStream::create(config.alsa, config.device_rate));
        tx_lead = created.buffer_frames();   // the playback queue after every write of the steady state (alsa_stream.h: Start); see tx_lead() in sample_io.h
        auto owned = TRY(OwnPtr<AlsaStream>::create_from(std::move(created)));
        stream.set(std::move(owned));
        if (static_cast<int64_t>(config.rx_ring_samples) < 2 * static_cast<int64_t>(block))
            return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("SampleIo ALSA: the RX ring must hold at least two periods")};
    }
    if (file && (config.device_rate < 1 || config.block < 1))
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("SampleIo FILE: device_rate and block must be positive")};
    if (file && static_cast<int64_t>(config.rx_ring_samples) < 2 * static_cast<int64_t>(config.block))
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("SampleIo FILE: the RX ring must hold at least two blocks")};
    auto tx = TRY(TxRing::create(config.tx_ring_samples, DeviceSample(tx_lead)));   // the read position starts at the lead: the first tx_lead samples of the device queue are the prefill
    auto rx_block = TRY(Buffer<Cf>::create(block));
    auto tx_block = TRY(Buffer<Cf>::create(block));
    if (file && config.rx_path[0] != 0) {
        rx_fd = open(config.rx_path, O_RDONLY | O_CLOEXEC);
        if (rx_fd < 0)
            return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("SampleIo FILE: cannot open the RX file %s (errno %d)", config.rx_path, errno)};
    }
    if (file && config.tx_path[0] != 0) {
        tx_fd = open(config.tx_path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
        if (tx_fd < 0) {
            const int32_t saved = errno;   // errno is the C interface's int
            if (rx_fd >= 0)
                close(rx_fd);
            return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("SampleIo FILE: cannot open the TX file %s (errno %d)", config.tx_path, saved)};
        }
    }
    if (tx_fd >= 0 && tx_lead > 0) {   // the modelled device queue: tx_lead zero samples first, so that file sample i is ring position i (the instant the sample is at the output)
        for (int32_t i = 0; i < tx_block.size(); i++)
            tx_block[i] = Cf(0.0f, 0.0f);
        for (int32_t left = tx_lead; left > 0;) {
            const int32_t n = left < tx_block.size() ? left : static_cast<int32_t>(tx_block.size());
            const size_t bytes = static_cast<size_t>(n) * sizeof(Cf);
            if (write(tx_fd, tx_block.data(), bytes) != static_cast<ssize_t>(bytes)) {
                if (rx_fd >= 0)
                    close(rx_fd);
                close(tx_fd);
                return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("SampleIo FILE: cannot write the TX file prefix (errno %d)", errno)};
            }
            left -= n;
        }
    }
    auto map = TRY(OwnPtr<CounterTimeMapCell>::create_from(CounterTimeMapCell()));
    auto rx_tap = TRY(Buffer<Cf>::create(config.rx_tap_samples));
    auto tx_tap = TRY(Buffer<Cf>::create(config.tx_tap_samples));
    auto tx_tap_words = TRY(Buffer<int32_t>::create(alsa ? 2 * static_cast<ptrdiff_t>(config.tx_tap_samples) : 0));
    return SampleIo(config, std::move(rx), std::move(tx), std::move(rx_block), std::move(tx_block), rx_fd, tx_fd, tx_lead, std::move(stream), std::move(map), std::move(rx_tap), std::move(tx_tap),
                    std::move(tx_tap_words));
}

bool SampleIo::push_rx(Span<const Cf> samples) {
    switch (m_backend) {
        case IoBackend::NONE:
        case IoBackend::FILE:   // the I/O thread's own push (service()); a second pusher is a programming error of the caller
        case IoBackend::ALSA:   // likewise (service_alsa())
            if (m_rx.write(samples) != samples.size()) {
                if (samples.size() > 0)
                    m_rx_overflows.fetch_add(1, std::memory_order_relaxed);
                return false;
            }
            m_counter.fetch_add(samples.size(), std::memory_order_release);
            return true;
    }
    return false;
}

void SampleIo::pull_tx(Span<Cf> out) { m_tx.read(out); }

void SampleIo::skip_tx(DeviceSample position) { m_tx.skip_to(position); }

// The next RX block into m_rx_block. false: the file ended (a partial block at its end is dropped).
ErrorOr<bool> SampleIo::read_block() {
    if (m_rx_fd < 0) {
        for (int32_t i = 0; i < m_block; i++)
            m_rx_block[i] = Cf(0.0f, 0.0f);   // the stream of silence
        return true;
    }
    const size_t want = static_cast<size_t>(m_block) * sizeof(Cf);
    uint8_t* bytes = reinterpret_cast<uint8_t*>(m_rx_block.data());   // the C interface of read(2)
    size_t have = 0;
    bool wrapped_empty = false;   // a wrap that read nothing: an empty file must not loop for ever
    while (have < want) {
        const ssize_t n = read(m_rx_fd, bytes + have, want - have);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("SampleIo FILE: reading the RX file failed (errno %d)", errno)};
        }
        if (n == 0) {
            if (!m_loop || wrapped_empty)
                return false;
            if (lseek(m_rx_fd, 0, SEEK_SET) < 0)
                return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("SampleIo FILE: rewinding the RX file failed (errno %d)", errno)};
            wrapped_empty = true;
            continue;
        }
        wrapped_empty = false;
        have += static_cast<size_t>(n);
    }
    return true;
}

ErrorOr<IoServiceStatus> SampleIo::service() {
    MODULE_ASSERT(m_backend != IoBackend::NONE, "SampleIo::service needs the FILE or ALSA back end");
    if (m_backend == IoBackend::ALSA)
        return service_alsa();
    if (m_ended.load(std::memory_order_acquire))
        return IoServiceStatus::ENDED;
    if (!m_have_block) {
        const bool got = TRY(read_block());
        if (!got) {
            m_ended.store(true, std::memory_order_release);
            return IoServiceStatus::ENDED;
        }
        m_have_block = true;
    }
    if (m_realtime) {
        // a device delivers a block when its last sample has been clocked in: period k ends at t0 + (k + 1) * block / rate
        const int64_t k = m_periods.load(std::memory_order_relaxed);
        if (m_t0_ns == 0)
            m_t0_ns = monotonic_ns();
        sleep_until_ns(m_t0_ns + (k + 1) * static_cast<int64_t>(m_block) * 1000000000 / static_cast<int64_t>(m_device_rate));
    }
    if (!m_realtime && static_cast<int64_t>(m_rx.capacity()) - m_rx.available() < static_cast<int64_t>(m_block))
        return IoServiceStatus::WAITING;   // as fast as possible: wait for the consumer, the block stays (not an overflow: nothing was lost)
    // real time: a device does not wait; a block without room is lost and counted (rx_overflows), the TX side goes on
    const bool pushed = push_rx(m_rx_block.const_span());
    if (pushed)
        tap_rx(m_rx_block.const_span());
    m_have_block = false;
    // the stamp of the counter-to-time map (only when the counter moved): real time = the scheduled end of the period (the time a device would have delivered it), else the
    // time of the push
    if (pushed)
        stamp(m_realtime ? m_t0_ns + (m_periods.load(std::memory_order_relaxed) + 1) * static_cast<int64_t>(m_block) * 1000000000 / static_cast<int64_t>(m_device_rate)
                         : monotonic_ns());
    m_tx.read(m_tx_block.span());
    if (m_mute.load(std::memory_order_acquire)) {
        for (int32_t i = 0; i < m_block; i++)
            m_tx_block[i] = Cf(0.0f, 0.0f);
    }
    add_tx_offset(m_tx_block.span());
    tap_tx(m_tx_block.const_span(), Span<const int32_t>());
    if (m_tx_fd >= 0) {
        const size_t bytes = static_cast<size_t>(m_block) * sizeof(Cf);
        const ssize_t n = write(m_tx_fd, m_tx_block.data(), bytes);
        if (n != static_cast<ssize_t>(bytes))
            m_tx_write_errors.fetch_add(1, std::memory_order_relaxed);
    }
    m_periods.fetch_add(1, std::memory_order_relaxed);
    return IoServiceStatus::MOVED;
}

ErrorOr<void> SampleIo::open_stream() {
    if (m_backend != IoBackend::ALSA) {
        m_open_state.store(static_cast<uint8_t>(StreamOpenState::READY), std::memory_order_release);
        return ErrorOr<void>();
    }
    if (m_stream_open)
        return Error{ErrorCode::CALL_ORDER, String::from_literal("SampleIo: the stream is open already")};
    ErrorCode failed_code = ErrorCode::CALL_ORDER;
    bool failed = false;
    {   // String is reference counted without atomics (base/string.h): the message is shared with the facade thread only through the stored Error, and the I/O thread lets go
        // of its own copy BEFORE it publishes the state (the release store below orders it), so that no count is touched by two threads at once
        auto started = m_alsa.get()->start();
        if (started.is_error()) {
            failed = true;
            failed_code = started.error().code();
            auto kept = OwnPtr<Error>::create_from(Error(started.error()));
            if (!kept.is_error())
                m_open_error.set(kept.release_value());
        }
    }
    if (failed) {
        m_open_state.store(static_cast<uint8_t>(StreamOpenState::FAILED), std::memory_order_release);
        return Error(failed_code);   // the message stays in the stored Error (open_error())
    }
    m_stream_open = true;
    m_phase.store(static_cast<uint8_t>(m_alsa.get()->phase()), std::memory_order_release);
    m_open_state.store(static_cast<uint8_t>(StreamOpenState::READY), std::memory_order_release);
    return ErrorOr<void>();
}

void SampleIo::close_stream() {
    if (m_backend != IoBackend::ALSA || !m_stream_open)
        return;
    m_alsa.get()->stop();
    m_stream_open = false;
}

StreamCounters SampleIo::stream_counters() const {
    StreamCounters c{};
    c.xruns_capture = m_xruns_capture.load(std::memory_order_relaxed);
    c.xruns_playback = m_xruns_playback.load(std::memory_order_relaxed);
    c.suspends = m_suspends.load(std::memory_order_relaxed);
    c.clock_losses = m_clock_losses.load(std::memory_order_relaxed);
    c.restarts = c.xruns_capture + c.xruns_playback + c.suspends + c.clock_losses;
    c.gap_frames = m_gap_frames.load(std::memory_order_relaxed);
    c.tx_frames_lost = m_tx_frames_lost.load(std::memory_order_relaxed);
    c.short_reads = m_short_reads.load(std::memory_order_relaxed);
    c.phase = static_cast<SlotPhase>(m_phase.load(std::memory_order_acquire));
    return c;
}

// The TX LO correction (tx_level.h): c is added to every sample that goes out, the idle zeros and the muted stream included (the leakage is there without data). This is
// the only arithmetic the I/O thread does on the TX stream (one add per component in the conversion copy). A component above TX_CLIP_FS is counted, never hidden: the TX
// path scales every burst to the headroom, so the count stays 0 unless that is bypassed. Without a correction nothing is touched.
void SampleIo::add_tx_offset(Span<Cf> block) {
    if (!m_tx_offset)
        return;
    const float limit = static_cast<float>(TX_CLIP_FS);
    float peak = m_tx_max_component.load(std::memory_order_relaxed);
    int64_t clipped = 0;
    for (int32_t i = 0; i < block.size(); i++) {
        const float re = block[i].real() + m_tx_dc_i;
        const float im = block[i].imag() + m_tx_dc_q;
        block[i] = Cf(re, im);
        const float a = std::fabs(re);
        const float b = std::fabs(im);
        if (a > peak)
            peak = a;
        if (b > peak)
            peak = b;
        if (a > limit || b > limit)
            clipped++;
    }
    m_tx_max_component.store(peak, std::memory_order_relaxed);
    if (clipped > 0)
        m_tx_clipped.fetch_add(clipped, std::memory_order_relaxed);
}

// The debugging tap: a plain copy of what fits (the buffers were allocated at create(); nothing is allocated or written to a file here).
void SampleIo::tap_rx(Span<const Cf> samples) {
    const int64_t room = static_cast<int64_t>(m_rx_tap.size()) - m_rx_tap_n;
    if (room <= 0)
        return;
    const int64_t n = static_cast<int64_t>(samples.size()) < room ? static_cast<int64_t>(samples.size()) : room;
    memcpy(m_rx_tap.data() + m_rx_tap_n, samples.data(), static_cast<size_t>(n) * sizeof(Cf));
    m_rx_tap_n += n;
}

void SampleIo::tap_tx(Span<const Cf> samples, Span<const int32_t> words) {
    const int64_t room = static_cast<int64_t>(m_tx_tap.size()) - m_tx_tap_n;
    if (room <= 0)
        return;
    const int64_t n = static_cast<int64_t>(samples.size()) < room ? static_cast<int64_t>(samples.size()) : room;
    memcpy(m_tx_tap.data() + m_tx_tap_n, samples.data(), static_cast<size_t>(n) * sizeof(Cf));
    if (static_cast<int64_t>(words.size()) >= 2 * n && m_tx_tap_words.size() > 0)
        memcpy(m_tx_tap_words.data() + 2 * m_tx_tap_n, words.data(), static_cast<size_t>(2 * n) * sizeof(int32_t));
    m_tx_tap_n += n;
}

namespace {

// Writes `bytes` bytes to <prefix><suffix> (created, truncated).
ErrorOr<void> write_tap_file(const char* prefix, const char* suffix, const void* data, size_t bytes) {
    String path = String::format("%s%s", prefix, suffix);
    const int32_t fd = open(path.chars(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd < 0)
        return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("SampleIo tap: cannot open %s (errno %d)", path.chars(), errno)};
    const uint8_t* bytes_in = static_cast<const uint8_t*>(data);   // the C interface of write(2)
    size_t done = 0;
    while (done < bytes) {
        const ssize_t n = write(fd, bytes_in + done, bytes - done);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0) {
            const int32_t saved = errno;
            close(fd);
            return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("SampleIo tap: writing %s failed (errno %d)", path.chars(), saved)};
        }
        done += static_cast<size_t>(n);
    }
    close(fd);
    return {};
}

}  // namespace

ErrorOr<void> SampleIo::write_taps(const char* path_prefix) const {
    if (m_rx_tap.size() > 0)
        TRY(write_tap_file(path_prefix, "_rx.cf32", m_rx_tap.data(), static_cast<size_t>(m_rx_tap_n) * sizeof(Cf)));
    if (m_tx_tap.size() > 0)
        TRY(write_tap_file(path_prefix, "_tx.cf32", m_tx_tap.data(), static_cast<size_t>(m_tx_tap_n) * sizeof(Cf)));
    if (m_tx_tap_words.size() > 0)
        TRY(write_tap_file(path_prefix, "_txwords.s32", m_tx_tap_words.data(), static_cast<size_t>(2 * m_tx_tap_n) * sizeof(int32_t)));
    return {};
}

void SampleIo::stamp(int64_t mono_ns) {
    // mono_ns 0 means "never published": a clock that reads 0 (a fake) is moved to 1 so that the map is valid
    m_map.ref().cell.publish(CounterTimeMap{m_counter.load(std::memory_order_acquire), mono_ns > 0 ? mono_ns : 1});
}

// One period of the ALSA stream: the I/O thread only copies (the conversion of the words is part of the stream's read and write).
ErrorOr<IoServiceStatus> SampleIo::service_alsa() {
    MODULE_ASSERT(m_stream_open, "SampleIo::service: open_stream() first");
    NonNull<AlsaStream> stream = m_alsa.get();
    auto read = TRY(stream->read_period(m_rx_block.span()));
    m_short_reads.store(stream->short_reads(), std::memory_order_relaxed);
    if (read.status == PeriodStatus::NO_DATA)
        return IoServiceStatus::NO_DATA;
    if (read.status == PeriodStatus::FAULT)
        return recover(read.fault);
    // a device does not wait: a period without room in the RX ring is lost and counted (rx_overflows), the TX side goes on
    if (push_rx(m_rx_block.const_span())) {
        tap_rx(m_rx_block.const_span());
        stamp(stream->last_read_end_ns());   // the capture read of this period returned then (before the playback write)
    }
    m_tx.read(m_tx_block.span());
    if (m_mute.load(std::memory_order_acquire)) {
        for (int32_t i = 0; i < m_tx_block.size(); i++)
            m_tx_block[i] = Cf(0.0f, 0.0f);
    }
    add_tx_offset(m_tx_block.span());
    auto written = TRY(stream->write_period(m_tx_block.const_span()));
    if (written.status == PeriodStatus::FAULT)
        return recover(written.fault);
    tap_tx(m_tx_block.const_span(), stream->last_written_words());
    m_periods.fetch_add(1, std::memory_order_relaxed);
    return IoServiceStatus::MOVED;
}

// A fault: count it, check the restart budget, restart the stream, fill the gap in the RX stream with zeros (so that the counter and the RX stream stay tied to the time
// that passed: a TX placement by device sample keeps its meaning) and discard the TX samples of the gap (they did not go out).
ErrorOr<IoServiceStatus> SampleIo::recover(StreamFault fault) {
    NonNull<AlsaStream> stream = m_alsa.get();
    switch (fault) {
        case StreamFault::CAPTURE_XRUN: m_xruns_capture.fetch_add(1, std::memory_order_relaxed); break;
        case StreamFault::PLAYBACK_XRUN: m_xruns_playback.fetch_add(1, std::memory_order_relaxed); break;
        case StreamFault::SUSPENDED: m_suspends.fetch_add(1, std::memory_order_relaxed); break;
        case StreamFault::CLOCK_LOSS: m_clock_losses.fetch_add(1, std::memory_order_relaxed); break;
    }
    const int64_t now = stream->now_ns();
    const int32_t slots = m_restart_limit + 1;
    if (m_restart_count >= m_restart_limit) {
        const int64_t oldest = m_restart_times[(m_restart_count - m_restart_limit) % slots];   // the restart `limit` restarts ago
        if (now - oldest < static_cast<int64_t>(m_restart_window_ms) * 1000000)
            return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("SampleIo ALSA: %d restarts inside %d ms (last fault %s): the stream is given up", m_restart_limit + 1,
                                                                       m_restart_window_ms, status_name(fault))};
    }
    m_restart_times[m_restart_count % slots] = now;
    m_restart_count++;
    const int64_t last_read = stream->last_read_end_ns();
    TRY(stream->restart());
    m_phase.store(static_cast<uint8_t>(stream->phase()), std::memory_order_release);
    const int64_t after = stream->now_ns();
    int64_t lost = last_read > 0 ? (after - last_read) * static_cast<int64_t>(m_device_rate) / 1000000000 : 0;
    if (lost < 0)
        lost = 0;
    m_gap_frames.fetch_add(lost, std::memory_order_relaxed);
    m_tx_frames_lost.fetch_add(lost, std::memory_order_relaxed);
    const int32_t period = static_cast<int32_t>(m_rx_block.size());
    for (int32_t i = 0; i < period; i++)
        m_rx_block[i] = Cf(0.0f, 0.0f);
    for (int64_t left = lost; left > 0;) {
        const int32_t n = left < period ? static_cast<int32_t>(left) : period;
        (void)push_rx(Span<const Cf>(m_rx_block.data(), n));   // counted as an overflow when the ring has no room
        m_tx.read(Span<Cf>(m_tx_block.data(), n));             // the samples that were due in the gap: gone
        left -= n;
    }
    if (lost > 0)
        stamp(after);   // the counter now includes the gap (a gap that could not be pushed leaves the old pair); the restart has finished at `after`
    m_last_fault = StreamFaultRecord{fault, lost, m_restart_count, stream->phase(), counter()};
    return IoServiceStatus::RECOVERED;
}

}  // namespace modem

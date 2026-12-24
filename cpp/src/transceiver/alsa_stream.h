// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The ALSA I2S stream of the SampleIo back end (task 0097 G.1; moved from cpp-spike/src/i2s_duplex.cpp: setup_stream, the linked start with the prefill, the read-then-write
// period loop, the short-read loop, the xrun / suspend recovery, the slot-phase marker probe and the one-word correction). It does the device side only: one capture
// period in as complex samples, one playback period out; the rings, the counter and the thread are SampleIo's and worker_threads'. Every operating-system call goes through
// the injected table AlsaOs (alsa_os.h).
// What one stream is: a capture and a playback PCM (the Pi's HAT: the two directions of one card, two device names), linked so that one start triggers both (when the link is
// refused the two are started one after the other: `linked()` says which), S32_LE, two channels, MSB aligned (full scale 2^31, docs/hardware/i2s-file-format.md), I and Q in the
// slots by `order`. ALSA is asked for `alsa_rate` (the dummy rate of the slave overlay); the real device rate is the caller's: nothing here assumes 150 or 192 kS/s.
// Start (start() and restart()): drop, prepare, prefill the whole playback buffer (silence, or the marker pattern when the phase check runs), start. The stream is then in its
// steady state: one period read, one period written, for ever; the playback queue holds exactly buffer_frames() frames after every write (start leaves
// buffer frames queued, each cycle reads one period, which the clock consumed from the queue, and writes one back): a frame written now is played buffer_frames() frames
// after the capture position of the write. The owner of the rings therefore hands this stream the samples for counter + buffer_frames() (SampleIo's tx_lead). The same holds
// after every restart (the same prefill) and after the slot-phase probe (it reads and writes one period per cycle). The delay of the chain is measured with that prefill,
// docs/hardware/sx1255-interface.md.
// Waiting: every read and write waits with a time-out (wait_timeout_ms), never blocks for ever: a stopped clock (the chip's enable toggle interrupts BCLK and WS, HAT group 3) is
// seen as CLOCK_LOSS after stall_limit_ms, and the I/O thread sees its stop flag between the calls. The frames received are also counted against time (threading-model.md
// 6a): over every window of clock_window_ms the stream must deliver the device rate x the time, less clock_tolerance_permille; a deficit is a CLOCK_LOSS (a short capture that
// ends without an error is never passed on as a stream).
// Slot phase (threading-model.md 6, sx1255-interface.md 4c): after every start the check named in the configuration runs. MARKER_LOOPBACK plays a marker pattern (slot 0
// 0xA5, slot 1 0x5A, a frame counter in the low bits) and reads it back through a wired or digital loopback (the spike's marker pattern); phase 1 (the capture shifted by one
// 32-bit slot: I and Q swapped and skewed) is corrected once by dropping one word of the capture stream (the spike's one-word correction, 20 of 20 starts) and checked again;
// a phase that stays wrong or cannot be decided is an Error, never a pass. NOT_CHECKED runs no check and says so (phase() = NOT_CHECKED): the HAT's stream in slave mode had a
// static phase in 1200 starts (task 0086) but no known pattern comes back without the chip's TX on, so the product's absolute check (the TX LO offset tone, then a known tone)
// is a start-up step with the front end, not part of the device stream. The check sees the TX x RX phase together in a loopback; only the RX side is corrected.
#ifndef MODEM_TRANSCEIVER_ALSA_STREAM_H
#define MODEM_TRANSCEIVER_ALSA_STREAM_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/span.h"
#include "forward.h"
#include "transceiver/alsa_os.h"
#include "transceiver/stream_fault.h"

namespace modem {

static constexpr int32_t ALSA_NAME_MAX = 64;
static constexpr int32_t ALSA_RESTART_LIMIT_MAX = 16;

enum class SlotOrder : uint8_t { I_FIRST, Q_FIRST };
const char* status_name(SlotOrder order);

enum class SlotPhaseCheck : uint8_t { NOT_CHECKED, MARKER_LOOPBACK };
const char* status_name(SlotPhaseCheck check);

struct AlsaStreamConfig {
    AlsaOs os = {};                     // the table; every pointer must be set (create() refuses an incomplete one)
    char capture_device[ALSA_NAME_MAX] = {};
    char playback_device[ALSA_NAME_MAX] = {};
    int32_t alsa_rate = 0;              // the rate asked of ALSA (the dummy rate of the slave overlay); the device rate is SampleIoConfig::device_rate
    int32_t period_frames = 128;        // one read and one write per period (the spike's 128 at 150 / 192 kS/s: 0.85 / 0.67 ms)
    int32_t buffer_frames = 0;          // 0 = 20 ms of alsa_rate rounded down to whole periods (the spike's --buffer-ms 20: 3840 frames at 192000); else a multiple of the period
    SlotOrder order = SlotOrder::I_FIRST;
    SlotPhaseCheck phase_check = SlotPhaseCheck::NOT_CHECKED;
    bool warm_up = false;               // start and stop the linked stream once before the real start (threading-model.md 6: W2 after a block reset)
    int32_t wait_timeout_ms = 20;       // one wait for a period (a period is about 1 ms)
    int32_t stall_limit_ms = 200;       // no frame for this long: CLOCK_LOSS
    int32_t clock_window_ms = 1000;     // the window of the frames-against-time count
    int32_t clock_tolerance_permille = 20;   // a deficit beyond this (and two periods) in a window is CLOCK_LOSS
    int32_t restart_limit = 8;          // 1 .. ALSA_RESTART_LIMIT_MAX: more restarts than this inside restart_window_ms and the stream is given up (an Error)
    int32_t restart_window_ms = 10000;
};

enum class PeriodStatus : uint8_t {
    DONE,       // one whole period moved
    NO_DATA,    // the wait timed out before a whole period was there (capture): call again; a frame already read is kept
    FAULT,      // the stream broke: `fault` says how; the caller restarts it
};
const char* status_name(PeriodStatus status);

struct PeriodResult {
    PeriodStatus status;
    StreamFault fault;      // valid for FAULT
};

class AlsaStream {
public:
    // Errors: an incomplete table, a rate / period / buffer / tolerance / limit out of range, an empty device name, a device rate below 1, out of memory.
    static ErrorOr<AlsaStream> create(const AlsaStreamConfig& config, int32_t device_rate);
    AlsaStream(AlsaStream&& other);   // set-up only
    ~AlsaStream();                    // stops the stream (drop, close)
    AlsaStream(const AlsaStream&) = delete;
    AlsaStream& operator=(const AlsaStream&) = delete;
    AlsaStream& operator=(AlsaStream&&) = delete;

    // Opens both devices, sets the parameters, links, starts the stream and runs the phase check; returns with the stream in its steady state. Errors: CALL_ORDER (running
    // already), SYSTEM_CALL_FAILED (a device cannot be opened, refuses the parameters, cannot start; the message names the step and the errno; the phase check failed or could
    // not decide). Nothing stays open after an error.
    ErrorOr<void> start();
    // After a fault: the same start sequence on the open devices (a suspended device is resumed first). Errors as start(), and CALL_ORDER when not running.
    ErrorOr<void> restart();
    // Drop and close; idempotent.
    void stop();
    bool running() const { return m_running; }
    bool linked() const { return m_linked; }

    // One capture period into `out` (out.size() == period_frames). The device words are shifted by the correction when it is active and converted by `order`.
    ErrorOr<PeriodResult> read_period(Span<std::complex<float>> out);
    // One playback period from `in` (in.size() == period_frames), clamped to full scale.
    ErrorOr<PeriodResult> write_period(Span<const std::complex<float>> in);

    // The device words of the last write_period() (2 per frame, in the slot order: exactly what went to the playback device); for the debugging tap of SampleIo.
    Span<const int32_t> last_written_words() const { return m_out_words.const_span(); }

    int32_t period_frames() const { return m_config.period_frames; }
    int32_t buffer_frames() const { return m_buffer; }
    int32_t device_rate() const { return m_device_rate; }
    SlotPhase phase() const { return m_phase; }
    int64_t short_reads() const { return m_short_reads; }
    // The monotonic time at which the last capture period was complete (0 before the first); the gap after a restart is counted from it.
    int64_t last_read_end_ns() const { return m_last_read_end_ns; }
    int64_t now_ns() const { return m_config.os.now_ns(); }

private:
    AlsaStream(const AlsaStreamConfig& config, int32_t device_rate, int32_t buffer, Buffer<int32_t>&& raw, Buffer<int32_t>&& shifted, Buffer<int32_t>&& carry, Buffer<int32_t>&& out_words,
               Buffer<int32_t>&& probe);
    ErrorOr<void> open_devices();
    void close_devices();
    ErrorOr<void> begin_stream(bool probe_pattern);   // drop, prepare, prefill, start
    ErrorOr<void> run_probe(SlotPhase* result_phase);
    ErrorOr<void> start_and_check();
    ErrorOr<PeriodResult> read_raw();                  // one period of device words into m_raw
    ErrorOr<PeriodResult> write_words(Span<const int32_t> words);
    bool shift_in();                                   // m_raw -> m_shifted by the correction; false: the period was swallowed (the first one after the drop)
    void fill_marker(Span<int32_t> words);
    StreamFault fault_of(int64_t error) const;         // -EPIPE / -ESTRPIPE / other (other: not a fault: the caller returns an Error)
    Error device_error(const char* step, int64_t error) const;
    void reset_clock(int64_t now);

    AlsaStreamConfig m_config;
    int32_t m_device_rate, m_buffer;
    int64_t m_cap, m_play;       // handles, 0 = closed
    bool m_running, m_linked, m_ever_started;
    bool m_rx_drop;              // the one-word correction is active
    bool m_have_carry;
    SlotPhase m_phase;
    int32_t m_partial;           // frames of the current capture period already in m_raw
    int64_t m_marker_frame;      // the marker pattern's frame counter
    int64_t m_last_progress_ns, m_last_read_end_ns, m_last_write_progress_ns;
    int64_t m_window_start_ns, m_window_frames;
    int64_t m_short_reads;
    bool m_suspended;
    Buffer<int32_t> m_raw, m_shifted, m_carry, m_out_words, m_probe;   // device words (2 per frame)
};

}  // namespace modem

#endif

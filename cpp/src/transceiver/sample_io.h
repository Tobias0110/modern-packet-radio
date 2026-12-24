// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The sample I/O of the BurstTransceiver layer (task 0096 A; burst-transceiver-design.md part 1): the RX ring, the TX ring and the device counter, and the
// back end that moves samples between the rings and the device. A back end is one value of a closed enum and a `switch` where they differ (reply-20261217.md
// section 3). NONE (task 0096): nothing moves by itself, the caller (step mode) is the I/O thread: it pushes the samples a device would have delivered
// and pulls the samples the device would have played. FILE (task 0097 C.2, for the PC tests and the soak): service() is one period of the I/O thread: it reads
// `block` RX samples (complex64 raw at the device rate; an empty path is silence) from the file, in real time (the period ends when a device at `device_rate`
// would have delivered it) or as fast as the RX ring takes them (no room: nothing is read, WAITING), pushes them, and pulls `block` TX samples from the TX
// ring (written to the TX file, complex64, or discarded) so that the TX read position follows the counter like a duplex stream. At the end of a file that
// does not loop the stream ENDS (a file is finite; a device never ends): the counter stops, service() returns ENDED. set_mute(true) makes the TX
// samples that go out silence (shutdown: a burst on the air is cut); the TX read position still advances. ALSA (task 0097 G.1, alsa_stream.h): the I/O thread's
// period is one capture period read from the device, pushed into the RX ring, and one TX period pulled from the TX ring and written to the device (silence where
// nothing is placed: the stream never stops while the facade runs, requirement 10); it only copies and converts (no DSP). The I/O thread's loop calls open_stream()
// first (the stream is opened, started and checked by the thread that then runs it, with the product's placement) and close_stream() when it is told to stop; the
// facade's start() waits for open_state() (READY, or FAILED with open_error()) and returns only then: the stream runs and the slot phase check that is configured passed.
// A fault of the stream (xrun, suspend, lost clock) is recovered by a restart of the stream inside service(), the gap in the RX stream is filled with zeros (the counter
// stays tied to the time that passed) and the TX samples of the gap are discarded; service() returns RECOVERED and take_fault() hands the record to the I/O
// thread's loop, which posts the critical STREAM_FAULT event. More restarts than the configured limit inside the window end the stream with an Error. No code
// here assumes a device rate: the rings
// are sized in samples by the caller. The RX rate adapter is the first stage of RxStage and the TX rate adapter belongs to TxPath (they work at the core
// rate side of the rings' neighbours); both are listed in review package 0096.
// The device counter is the number of RX samples delivered so far (the position of the next RX sample); in a duplex stream (worker mode) the TX ring's read position is
// counter + tx_lead(): the I/O thread pulls the samples for ring positions [counter + lead, counter + lead + period) and hands them to the device, which has `lead` frames
// queued ahead (the prefill), so that ring position p is at the device's output when the counter equals p. The time base of every position in the TX ring, of the front
// end's due samples, of the own-transmission marks and of the ACK timing is therefore the counter's. In step mode the two positions are independent (the TX ring has its
// own read position, lead 0).
#ifndef MODEM_TRANSCEIVER_SAMPLE_IO_H
#define MODEM_TRANSCEIVER_SAMPLE_IO_H

#include <atomic>
#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/closed_types.h"
#include "base/pointers.h"
#include "base/span.h"
#include "forward.h"
#include "transceiver/alsa_stream.h"
#include "transceiver/counter_time_map.h"
#include "transceiver/sample_ring.h"
#include "transceiver/stream_fault.h"

namespace modem {

enum class IoBackend : uint8_t { NONE, FILE, ALSA };
const char* status_name(IoBackend backend);

// Paths are fixed buffers (a configuration is copied around and String cannot be assigned); the longest path is IO_PATH_MAX - 1 characters.
static constexpr int32_t IO_PATH_MAX = 256;
// Copies `text` (NUL-terminated) into `dest`; false when it does not fit (nothing is written then).
bool set_io_path(char (&dest)[IO_PATH_MAX], const char* text);

// What one service() call did (FILE back end).
enum class IoServiceStatus : uint8_t {
    MOVED,     // one period: `block` RX samples in, `block` TX samples out
    WAITING,   // as fast as possible and the RX ring has no room for the next block: nothing moved, call again
    ENDED,     // the RX file ended (no loop): nothing more will move
    NO_DATA,   // ALSA: no whole period within the wait time-out: nothing moved, call again (the stop flag is looked at between the calls)
    RECOVERED, // ALSA: the stream broke and was restarted: take_fault() says how; the RX stream carries the gap as zeros
};
const char* status_name(IoServiceStatus status);

struct SampleIoConfig {
    IoBackend backend;
    int32_t rx_ring_samples;   // capacity of the RX ring (at least the decided cap of 0.5 s of device samples, the caller's rate)
    int32_t tx_ring_samples;   // capacity of the TX ring (at least the longest burst at the device rate plus the lead)
    // FILE back end only (ignored by NONE):
    int32_t device_rate = 0;   // samples per second of the stream (the real-time pacing)
    int32_t block = 0;         // samples per period (RX ring capacity at least twice this)
    char rx_path[IO_PATH_MAX] = {};   // complex64 raw at the device rate; empty = an endless stream of silence (NUL-terminated text, set_io_path())
    char tx_path[IO_PATH_MAX] = {};   // the TX stream as complex64; empty = discarded
    bool realtime = false;     // false = as fast as the ring takes the samples
    bool loop = false;         // the RX file starts again at its end (the counter keeps counting)
    // The TX lead (task 0097, the TX time base): the TX ring's read position is counter + tx_lead, so that a sample placed at ring position p comes out at the antenna side of the
    // device when the RX counter equals p (up to the chain delay of the chip, which stays in the hardware profile). FILE: this value (default 0 = the stream is read at the counter,
    // bit-identical to the former behaviour; the PC tests use a nonzero value to model a latency; the TX file then starts with tx_lead zero samples, the queue of the modelled
    // device, so that file sample i is ring position i). ALSA: must be 0 here, the stream sets it (the playback frames queued ahead of the capture: AlsaStream's prefill, the
    // buffer, see tx_lead()). NONE (step mode): 0.
    int32_t tx_lead = 0;
    // ALSA back end only: the devices, the periods and the checks (device_rate above is the real rate; block is not used: the period is alsa.period_frames; the RX ring
    // must hold at least two periods)
    AlsaStreamConfig alsa = {};
    // The SX1255 TX LO correction (task 0097 E.4, tx_level.h): a constant offset in full-scale units added to EVERY TX sample that goes out (placed bursts, idle silence and
    // the muted stream alike) at the conversion copy of the FILE and ALSA back ends; 0 = none (then the stream is bit-identical to one without this feature). The
    // step-mode pull (NONE) never adds it. The caller keeps |c| <= TX_DC_MAX (TransceiverConfig is checked in create()); the clip counter counts the output components above
    // TX_CLIP_FS (the TX path scales the bursts so that none occurs).
    float tx_dc_i = 0.0f;
    float tx_dc_q = 0.0f;
    // Debugging tap (task 0097, the first TX burst through the cable loop): the first rx_tap_samples RX samples that were pushed (device rate, as converted) and the first
    // tx_tap_samples TX samples that went out (after the offset add) are copied into memory buffers allocated at create() (0 = off, nothing allocated; cost 8 bytes per RX sample,
    // 8 bytes per TX sample, and for the ALSA back end 8 bytes per TX sample for the int32 device words). The I/O thread does one plain copy per period, no file I/O; the buffers
    // are written out by write_taps() after the I/O thread has stopped. A tap is never part of the product configuration. Tap sample j of the TX tap is ring position tx_lead + j (the samples the I/O thread handed to the device; the prefill is not in it).
    int32_t rx_tap_samples = 0;
    int32_t tx_tap_samples = 0;
};

enum class StreamOpenState : uint8_t { PENDING, READY, FAILED };
const char* status_name(StreamOpenState state);

// What the last recovery did (service() returned RECOVERED).
struct StreamFaultRecord {
    StreamFault fault;
    int64_t lost_frames;        // frames of the RX stream replaced by zeros (the time from the last whole period to the restart)
    int64_t restarts;           // restarts so far
    SlotPhase phase;            // the slot phase of the restarted stream
    DeviceSample counter;       // the device counter after the gap
};

// The stream's counters (ALSA; all zero for the other back ends).
struct StreamCounters {
    int64_t xruns_capture, xruns_playback, suspends, clock_losses, restarts;
    int64_t gap_frames;          // RX frames replaced by zeros
    int64_t tx_frames_lost;      // TX frames of the gaps that did not go out
    int64_t short_reads;         // capture reads that returned fewer frames than asked (completed)
    SlotPhase phase;
};

class SampleIo {
public:
    // Errors: a capacity below 1 (SIZE_OUT_OF_RANGE), out of memory.
    static ErrorOr<SampleIo> create(const SampleIoConfig& config);
    SampleIo(SampleIo&& other);   // set-up only
    ~SampleIo();
    SampleIo(const SampleIo&) = delete;
    SampleIo& operator=(const SampleIo&) = delete;
    SampleIo& operator=(SampleIo&&) = delete;

    // The I/O side. NONE: called by the step-mode caller. false = the RX ring had no room for all of `samples` (nothing written, rx_overflows() counted).
    bool push_rx(Span<const std::complex<float>> samples);
    void pull_tx(Span<std::complex<float>> out);
    void skip_tx(DeviceSample position);
    DeviceSample counter() const { return DeviceSample(m_counter.load(std::memory_order_acquire)); }
    int64_t rx_overflows() const { return m_rx_overflows.load(std::memory_order_relaxed); }

    // FILE back end, the I/O thread only: one period (see the file comment). Errors: reading the RX file failed (SYSTEM_CALL_FAILED); a failing TX file write is
    // counted (tx_write_errors) and the stream goes on.
    ErrorOr<IoServiceStatus> service();
    // Any thread: the shutdown mutes the stream that goes out; the I/O side sees it at its next period.
    void set_mute(bool mute) { m_mute.store(mute, std::memory_order_release); }
    // The I/O thread: starts the device stream (FILE and NONE: nothing to do) and publishes the result in open_state(). Errors: AlsaStream::start's; CALL_ORDER when it is open
    // already. close_stream() ends the stream (the thread's last act).
    ErrorOr<void> open_stream();
    void close_stream();
    StreamOpenState open_state() const { return static_cast<StreamOpenState>(m_open_state.load(std::memory_order_acquire)); }
    // After open_state() == FAILED: the reason (call once; from the thread that saw FAILED).
    Error open_error() const { return m_open_error.is_null() ? Error(ErrorCode::OUT_OF_MEMORY) : Error(m_open_error.get().ref()); }
    // The I/O thread, after service() returned RECOVERED: the record of that recovery.
    StreamFaultRecord last_fault() const { return m_last_fault; }
    StreamCounters stream_counters() const;
    // The I/O thread's loop marks the stream dead when it gave the stream up (an Error); the TX thread then puts the front end into its safe state (the device counter no
    // longer advances, so no action that is due by the counter would ever be carried out).
    void mark_dead() { m_dead.store(true, std::memory_order_release); }
    bool dead() const { return m_dead.load(std::memory_order_acquire); }
    bool ended() const { return m_ended.load(std::memory_order_acquire); }   // FILE: the RX file ended
    int64_t periods() const { return m_periods.load(std::memory_order_relaxed); }
    int64_t tx_write_errors() const { return m_tx_write_errors.load(std::memory_order_relaxed); }
    // The corrected TX stream (tx_dc_i / tx_dc_q not both 0): the output components above TX_CLIP_FS counted (a sample is never altered by the count), and the largest
    // output component seen (0 without a correction: nothing is measured then).
    int64_t tx_clipped() const { return m_tx_clipped.load(std::memory_order_relaxed); }
    float tx_max_component() const { return m_tx_max_component.load(std::memory_order_relaxed); }

    // The tap (SampleIoConfig::rx_tap_samples / tx_tap_samples): call only when the I/O thread is not running. Writes <prefix>_rx.cf32 (the RX samples, complex64 little endian),
    // <prefix>_tx.cf32 (the TX samples as float, complex64) and, for the ALSA back end, <prefix>_txwords.s32 (the int32 words that went to the device, slot 0 then slot 1 of
    // every frame); a file whose tap is off is not written. Errors: SYSTEM_CALL_FAILED.
    ErrorOr<void> write_taps(const char* path_prefix) const;
    int64_t rx_tapped() const { return m_rx_tap_n; }
    int64_t tx_tapped() const { return m_tx_tap_n; }

    // The counter-to-time mapping (counter_time_map.h; stamp convention and error bound there): published by the I/O thread once per period (FILE and ALSA; step mode
    // publishes nothing), read by the TX thread's front end. Valid from the first completed period.
    NonNull<const SeqlockCell<CounterTimeMap>> time_map() const { return NonNull<const SeqlockCell<CounterTimeMap>>(m_map.ref().cell); }

    // The rings, for their consumers and producers (the stages hold them as NonNull).
    RxRing& rx_ring() { return m_rx; }
    TxRing& tx_ring() { return m_tx; }
    IoBackend backend() const { return m_backend; }
    // The TX lead in device samples (SampleIoConfig::tx_lead; ALSA: the playback buffer). In worker mode the TX ring's read position is device_counter() + tx_lead(), always: a
    // burst can only be placed at a start >= counter + tx_lead, and ring position p is at the device's output when the counter equals p. 0 in step mode.
    DeviceSampleCount tx_lead() const { return DeviceSampleCount(m_tx_lead); }

private:
    SampleIo(const SampleIoConfig& config, RxRing&& rx, TxRing&& tx, Buffer<std::complex<float>>&& rx_block, Buffer<std::complex<float>>&& tx_block, int32_t rx_fd,
             int32_t tx_fd, int32_t tx_lead, NullableOwnPtr<AlsaStream>&& alsa, OwnPtr<CounterTimeMapCell>&& map, Buffer<std::complex<float>>&& rx_tap, Buffer<std::complex<float>>&& tx_tap,
             Buffer<int32_t>&& tx_tap_words);
    ErrorOr<bool> read_block();   // the next RX block into m_rx_block; false = the file ended
    ErrorOr<IoServiceStatus> service_alsa();
    ErrorOr<IoServiceStatus> recover(StreamFault fault);
    void add_tx_offset(Span<std::complex<float>> block);   // the I/O thread: adds the correction to one period of TX samples and counts (no-op without one)
    void tap_rx(Span<const std::complex<float>> samples);   // the I/O thread: copies into the tap while there is room
    void tap_tx(Span<const std::complex<float>> samples, Span<const int32_t> words);   // words: empty for FILE
    void stamp(int64_t mono_ns);   // publishes (the counter now, mono_ns) into the map; the I/O thread only

    IoBackend m_backend;
    int32_t m_tx_lead;
    RxRing m_rx;
    TxRing m_tx;
    std::atomic<int64_t> m_counter;
    std::atomic<int64_t> m_rx_overflows;
    // FILE back end
    int32_t m_device_rate, m_block;
    bool m_realtime, m_loop;
    Buffer<std::complex<float>> m_rx_block, m_tx_block;
    int32_t m_rx_fd, m_tx_fd;   // -1: none (silence / discard)
    Buffer<std::complex<float>> m_rx_tap, m_tx_tap;   // the debugging tap (empty = off)
    Buffer<int32_t> m_tx_tap_words;                   // ALSA only: the device words of the TX samples in m_tx_tap (2 per sample)
    int64_t m_rx_tap_n, m_tx_tap_n;                   // samples stored so far (the I/O thread writes; read after it stopped)
    bool m_have_block;          // the block in m_rx_block waits for room in the ring
    int64_t m_t0_ns;            // real time: the monotonic time of the first period (0 before it)
    std::atomic<int64_t> m_periods, m_tx_write_errors;
    float m_tx_dc_i, m_tx_dc_q;
    bool m_tx_offset;
    std::atomic<int64_t> m_tx_clipped;
    std::atomic<float> m_tx_max_component;
    std::atomic<bool> m_ended, m_mute, m_dead;
    // ALSA back end
    NullableOwnPtr<AlsaStream> m_alsa;
    OwnPtr<CounterTimeMapCell> m_map;   // the I/O thread is its one writer
    int32_t m_restart_limit, m_restart_window_ms;
    int64_t m_restart_times[ALSA_RESTART_LIMIT_MAX + 1];   // the monotonic times of the last restarts (a ring of limit + 1)
    int64_t m_restart_count;                               // restarts so far (the ring's write position)
    StreamFaultRecord m_last_fault;                        // the I/O thread's own
    std::atomic<int64_t> m_xruns_capture, m_xruns_playback, m_suspends, m_clock_losses, m_gap_frames, m_tx_frames_lost, m_short_reads;
    std::atomic<uint8_t> m_phase;
    bool m_stream_open;
    std::atomic<uint8_t> m_open_state;
    NullableOwnPtr<Error> m_open_error;   // written by the I/O thread before it stores FAILED
};

}  // namespace modem

#endif

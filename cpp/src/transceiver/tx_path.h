// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The TX path of the BurstTransceiver layer (task 0096 A; burst-transceiver-design.md parts 1, 7, 8; design note 4): the one place that decides and
// sends the receiver's ACK (decision 1 of reply-20261217.md: the TX thread decides and owns the answered table), builds the bursts, places them in the TX
// ring at their device sample and switches the front end around them. Pure decision logic stays in exchange/ (decide_ack, ack_header, ack_timing).
//   ACK path: the requests of the RX stage and of the decode worker (two queues, one producer each) are taken oldest source first (the RX stage's queue
//   first), each judged under ONE Settings value (taken from the SeqlockCell when the request is taken). An ACK starts at
//   max(burst end + max(ceil(TA / 2), minimum ACK delay), request.ready + decode latency model) (design note 4.4; ack_timing()); it is built from the
//   header of ack_header() by BurstBuilder, converted to the device rate by the TX rate adapter (the burst alone, from phase 0) and placed in the TX ring
//   at that start. An ACK that cannot be placed (a burst of ours is on the air there, or the position is behind the ring's read position) is dropped,
//   counted and reported as an event (design note 4.4). An ACK started after the bound of ack_timing() is counted late and sent all the same.
//   Job path (step 1): a data burst of Python (submit_burst) is built and placed at its own `start`.
//   Exchange path (step 2, task 0097 D.2; design note step 2, design part 7): a job with `exchange` set is the first transmission of an exchange that this class carries out
//   with ExchangeSender (the pure state machine of exchange/): it builds and places every transmission (the codewords the ACK reports missing, the repeat after a time-out),
//   takes the ACK bursts the RX stage decoded (ReceivedAckQueue) and the RX stage's frontier (SeqlockCell), and posts ONE critical EXCHANGE_DONE event when the exchange
//   is over. One exchange at a time: while it runs, the next job stays in the job queue (TxJobQueue::peek), plain jobs behind it included (order kept). Event order of one
//   service() pass: the frontier is read FIRST, then every queued ACK is delivered (on_ack), THEN the frontier is applied (on_frontier): an ACK that ended inside the ACK
//   slot but was decoded later is never timed out by mistake (exchange_sender.h, order rule). The exchange runs on the TX thread's counter: a repeat starts at
//   max(ExchangeSender's earliest start, the first sample at which the front end can be ready): the repeat after an ACK or a time-out is placed as soon as the RX side has
//   delivered the event (the detection lag of the receiver is a real part of the exchange time, see the review package), never in the past.
//   The probe and the data burst after it are two jobs: the second names the first (TxJob::after_id) and starts at its free_at without listen-before-talk.
//   Front end and own-transmission marking (task 0097 D.3, D.4): for every burst placed the TX path (1) posts the interval [start - the larger lead, end + tail) to the RX
//   stage (OwnTxMarkQueue) BEFORE the burst is placed, (2) places it, (3) queues the front-end actions: driver on at start - driver_lead, PA on at start - pa_lead (PA fitted
//   only), PA off and driver off at end + tail. The windows of two bursts never overlap: a burst whose window starts before the previous window's end is refused
//   (counted front_end_busy, reported like a burst that overlaps one already placed): the driver is never switched off inside a burst and never stays on outside a window.
//   An ACK of ours that follows an own data burst closer than lead + tail is dropped for that reason (the driver is not merged into one window: with the numbers of the
//   hardware profile this window is about a millisecond against a turn-around of 14 ms, so the case is a collision of ours anyway).
// Step mode drives service() from the call; the TX thread of worker mode (a later task) calls it in a loop: one code path.
#ifndef MODEM_TRANSCEIVER_TX_PATH_H
#define MODEM_TRANSCEIVER_TX_PATH_H

#include <cstdint>

#include "base/buffer.h"
#include "base/closed_types.h"
#include "base/pointers.h"
#include "base/seqlock_cell.h"
#include "dsp/tx_rate_adapter.h"
#include "exchange/answer_table.h"
#include "exchange/exchange_sender.h"
#include "exchange/settings.h"
#include "forward.h"
#include "transceiver/event.h"
#include "transceiver/front_end.h"
#include "transceiver/tx_job.h"
#include "tx/burst.h"

namespace modem {

// The decoded end of a received ACK lies up to this many device samples before its physical end (task 0097 D.5: measured about 165, the tests allow 250).
static constexpr int64_t ACK_END_TOLERANCE = 256;

struct TxPathConfig {
    int32_t device_rate;                // for the TX rate adapter (192000, 150000, 200000)
    int32_t answer_table_capacity;      // entries of the answered table (1 .. ANSWER_TABLE_MAX_CAPACITY)
    int32_t front_end_log_capacity;
    // The leads and the tail are hardware profile values in device samples (0 in the tests of step 1). Numbers and sources (task 0097 D.4): the driver lead is the SPI write
    // + the 0.2 ms settling of the driver switch measured in task 0091 (analysis/results/lo_into_rx_0091/driver_settle.json: on and settled within 0.2 ms) + a margin
    // (the SPI write time is measured in part E of task 0097; the front end's timing ring reports it); the PA lead has NO measured value: the HAT's PA stage U4 is always
    // powered (hat-datasheet-notes.md section 2) and only the chip's TX supply (GPIO22) is switched; the product's switchable PA stage is not chosen, its requirement is
    // "on and settled within the 7.1 ms turn-around budget" (tx-level-plan.md 8.6). Until it is measured the PA lead is a configuration value, not a constant. Both leads must
    // fit inside the turn-around (checked by the caller of the configuration, not here).
    DeviceSampleCount driver_lead;      // TX driver on this long before a burst's first sample
    DeviceSampleCount pa_lead;          // PA on this long before a burst's first sample (pa_fitted only)
    DeviceSampleCount tail;             // switched off this long after a burst's last sample
    bool pa_fitted;
    bool mark_own_tx = true;            // task 0097 D.3: tell the RX stage about every own transmission (false: the layer hears itself; the loop check of part E.3)
    // The one fixed TX scale (task 0098 G, tx_level.h): every burst is multiplied by this constant (device rate, after the TX rate adapter); 0 = off, untouched.
    double scale = 0.0;
    // The TX lead of the sample I/O (sample_io.h tx_lead(); 0 in step mode): the ring's read position is counter + tx_lead, and every position in this class (burst starts, the
    // front end's due samples, the marks) is in the counter's time base, the instant at which the sample is at the device's output. A start before the read position
    // (counter + tx_lead) is too late (BEFORE_READ_POSITION); earliest_start() takes the lead out of the read position before it adds the front-end lead.
    DeviceSampleCount tx_lead = DeviceSampleCount();
};

// Task 0098 B: the guard (device samples, about one I/O period) a moved ACK keeps ahead of the read position when the position has run past its start while it was built; doubled per try, at most this many tries.
constexpr int32_t ACK_PLACE_TRIES = 8;
constexpr int64_t ACK_PLACE_GUARD_SAMPLES = 128;

// The counters of the TX path (one writer: the TX thread); decisions[] is indexed by AckStatus.
static constexpr int32_t ACK_STATUS_COUNT = 16;
struct TxPathCounters {
    int64_t decisions[ACK_STATUS_COUNT];
    int64_t acks_sent;
    int64_t acks_late;
    int64_t acks_dropped_busy;          // not placed: a burst of ours is on the air at that position
    int64_t acks_moved_late;            // task 0098 B: the planned start was behind the ring's read position: placed at the earliest writable sample, counted (never dropped for that)
    int64_t acks_dropped_capacity;      // not placed: beyond the ring's capacity
    int64_t jobs_built;
    int64_t jobs_refused;               // not placed (position, overlap, capacity) or not buildable
    int64_t build_errors;
    // task 0097 D.2 - D.4
    int64_t front_end_busy;             // a burst refused because its front-end window would start before the previous window's end
    int64_t mark_queue_full;            // a burst refused because the RX stage could not be told about it (a transmission the receiver would hear)
    int64_t own_marks_posted;
    int64_t own_marks_unused;           // a mark posted for a burst that was then not placed (the RX stage blanks a span in which nothing was sent)
    int64_t exchanges_started;
    int64_t exchanges_done;             // EXCHANGE_DONE events posted
    int64_t exchanges_cancelled;        // of them with a cancel cause
    int64_t exchange_transmissions;     // bursts placed by exchanges (first transmissions and repeats)
    int64_t rx_acks_taken;              // ACK bursts taken from the RX stage
    int64_t rx_acks_unmatched;          // of them taken while no exchange was waiting
    int64_t bursts_scaled;              // task 0097 E.4: bursts scaled to the headroom limit (0 while the limit is off)
};

// One transmission placed by an exchange (task 0097 D.5, a diagnostic for the step-mode loop harness, like the front end's log): where it starts and ends in the TX stream,
// which codewords of the job it carries and how many user bytes. The last TRANSMISSION_LOG_CAPACITY are kept; transmissions_logged() counts every one since creation.
struct TransmissionRecord {
    DeviceSample start;
    DeviceSample end;               // the first sample after the burst
    int64_t job_id;
    uint16_t codeword_mask;
    int32_t n_user;
};
static constexpr int32_t TRANSMISSION_LOG_CAPACITY = 64;
struct TransmissionLog {
    TransmissionRecord records[TRANSMISSION_LOG_CAPACITY];
    int64_t count;
};

// What happened to the last job the path took (step mode reads it right after service(); worker mode has the ERROR event).
enum class TxJobOutcome : uint8_t { PLACED, BUILD_FAILED, TOO_LATE, OVERLAPS, BEYOND_RING };

class TxPath {
public:
    // Errors: those of the parts (table, builder, adapter, front end).
    static ErrorOr<TxPath> create(const TxPathConfig& config, NonNull<const SeqlockCell<Settings>> settings, NonNull<AckRequestQueue> from_rx,
                                  NonNull<AckRequestQueue> from_decode, NonNull<TxJobQueue> jobs, NonNull<TxRing> ring, NonNull<EventQueue> events);
    // The same with a front end the caller built (the HAT back end of task 0097 E.1; its log capacity is the caller's). The TX path owns it from here on.
    static ErrorOr<TxPath> create(const TxPathConfig& config, NonNull<const SeqlockCell<Settings>> settings, NonNull<AckRequestQueue> from_rx,
                                  NonNull<AckRequestQueue> from_decode, NonNull<TxJobQueue> jobs, NonNull<TxRing> ring, NonNull<EventQueue> events, FrontEnd&& front_end);
    TxPath(TxPath&& other);
    TxPath(const TxPath&) = delete;
    TxPath& operator=(const TxPath&) = delete;
    TxPath& operator=(TxPath&&) = delete;

    // One bounded unit of work: every ACK request that is queued, then every job that is queued. `counter` = the device counter now (the time stamp of
    // events about jobs). Errors only for what is not air data (an out-of-memory cannot happen after create; a builder error is counted).
    ErrorOr<void> service(DeviceSample counter);

    // Step mode's decode latency model (burst-transceiver-design.md part 4, question 8): device samples added to `ready` of every request from now on.
    void set_decode_latency(DeviceSampleCount latency) { m_latency = latency; }
    DeviceSampleCount decode_latency() const { return m_latency; }

    // Shutdown of worker mode (task 0097 C.1): the front end into its safe state, PA off (when fitted) and TX driver off, both due at `now`; an exchange that runs ends with
    // an EXCHANGE_DONE event (CANCELLED, cause SHUTDOWN). Called by the facade after the TX thread has stopped, by the TX thread itself when the stream is dead, and by the
    // facade when start() fails. The HAT back end carries the OFF actions out at once (FrontEnd::flush: queued ON actions are dropped); calling it again is harmless.
    void switch_off(DeviceSample now);

    // The HAT front end in the TX thread's loop (task 0097 E.1; the RECORDING back end: nothing is queued, so these do nothing). The TX thread sleeps until
    // front_end_next_due_ns() (bounded by its own slice), then calls run_front_end(); a stream that is dead calls flush_front_end() instead (no ON action may run any more).
    int64_t front_end_next_due_ns() { return m_front_end.next_due_mono_ns(); }
    FrontEndRunResult run_front_end() { return m_front_end.run_due(); }
    void flush_front_end() { (void)m_front_end.flush(); }

    // The links to the RX stage (task 0097 D.2, D.3): the received ACKs and the frontier in, the own-transmission marks out. Set-up only, before the first service(). Without
    // them an exchange job is refused (CALL_ORDER) and no mark is posted (the benches that run the stages without the facade).
    void set_exchange_links(NonNull<ReceivedAckQueue> acks, NonNull<OwnTxMarkQueue> marks, NonNull<const SeqlockCell<DeviceSample>> frontier);

    // The checks the binding makes before it hands a job over (style guide 7.3): the job builds (core_length), and an exchange job passes check_exchange_job with the
    // fields the job owns (seq, peer, mode, rate, probe) taken from the job, its codeword sizes add up to n_user, and the links are set. Errors as those of the parts.
    ErrorOr<void> check_job(const TxJob& job) const;
    bool exchange_active() const { return m_ex_active; }
    // The next device sample at which the TX path has something to do on its own (task 0098 F.1, for the step driver: it must not feed the RX stream past it, so the TX path is served
    // at that sample): the end of the ACK slot of an exchange that waits for its ACK (the time-out is judged from there), the start of the job that waits in the queue. False: nothing.
    bool next_event(DeviceSample& out) const;
    const ExchangeSender& exchange_sender() const { return m_sender; }
    // The first sample at which a burst started now can have its front end ready: max(counter, TX read position - tx_lead, the end of the last window) + the larger lead, and never before the TX read position (counter + tx_lead).
    DeviceSample earliest_start(DeviceSample counter) const;
    // The earliest start of an ACK that must not be dropped for its position: max(TX read position, counter + the front end's lead); see handle_ack_request.
    DeviceSample ack_floor(DeviceSample counter) const;

    // Length of the burst of `job` at the core rate and at the device rate, as build() will produce it; an error for a job the builder refuses.
    ErrorOr<int32_t> core_length(const TxJob& job) const;
    int32_t device_length(int32_t core_length) const { return static_cast<int32_t>(m_adapter.output_length(core_length)); }
    // Largest burst at the device rate (the TX ring has to hold it).
    ErrorOr<int32_t> max_device_length() const;

    const TxPathCounters& counters() const { return m_counters; }
    TxJobOutcome last_job_outcome() const { return m_last_job; }
    const FrontEnd& front_end() const { return m_front_end; }
    int64_t transmissions_logged() const { return m_tx_log.count; }
    // The record with this running number (0 = the first transmission placed); an index that is not in the last TRANSMISSION_LOG_CAPACITY (or not yet logged) aborts (fatal).
    TransmissionRecord transmission(int64_t index) const;
    const AnswerTable& answered() const { return m_table; }

private:
    TxPath(const TxPathConfig& config, NonNull<const SeqlockCell<Settings>> settings, NonNull<AckRequestQueue> from_rx, NonNull<AckRequestQueue> from_decode,
           NonNull<TxJobQueue> jobs, NonNull<TxRing> ring, NonNull<EventQueue> events, AnswerTable&& table, BurstBuilder&& builder, TxRateAdapter&& adapter,
           FrontEnd&& front_end, Buffer<std::complex<float>>&& core, Buffer<std::complex<float>>&& device);

    void handle_ack_request(const AckRequest& request, DeviceSample counter);
    void handle_job(const TxJob& job, DeviceSample counter);
    // the exchange (task 0097 D.2)
    void service_exchange(DeviceSample counter);
    void begin_exchange(TxJob job, DeviceSample counter);
    void drive(ExchangeAction action, DeviceSample counter);
    ExchangeCancel transmit(const ExchangeAction& action, DeviceSample counter, DeviceSample& end);
    void finish(const ExchangeAction& action, DeviceSample counter);
    void post_unstarted(const TxJob& job, ExchangeCancel cancel, DeviceSample counter);
    void post_error(ErrorCode code, int64_t value, DeviceSample sample);
    ErrorOr<int64_t> build_device(const Header& header, bool has_payload, uint8_t mode, uint8_t rate, Span<const uint8_t> user);
    DeviceSampleCount lead_max() const;
    static void normalise_exchange(TxJob& job);
    // Places the device-rate burst at `start` and switches the front end around it; returns the ring's status.
    void apply_scale(int64_t n_device);   // m_device[0, n_device) times the one fixed scale (no-op when off)
    TxPlaceStatus place_and_switch(DeviceSample start, Span<const std::complex<float>> device_samples);
    void post_status(StatusCode code, int64_t value, DeviceSample sample);

    TxPathConfig m_config;
    NonNull<const SeqlockCell<Settings>> m_settings;
    NonNull<AckRequestQueue> m_from_rx;
    NonNull<AckRequestQueue> m_from_decode;
    NonNull<TxJobQueue> m_jobs;
    NonNull<TxRing> m_ring;
    NonNull<EventQueue> m_events;
    AnswerTable m_table;
    BurstBuilder m_builder;
    TxRateAdapter m_adapter;
    FrontEnd m_front_end;
    Buffer<std::complex<float>> m_core;     // the longest burst at the core rate
    Buffer<std::complex<float>> m_device;   // and at the device rate
    DeviceSampleCount m_latency;
    TxPathCounters m_counters;
    TxJobOutcome m_last_job = TxJobOutcome::PLACED;
    // the front end's window (D.4) and the links (D.2, D.3)
    bool m_window_valid = false;
    DeviceSample m_window_end;          // end + tail of the last burst placed
    Nullable<ReceivedAckQueue> m_acks;
    Nullable<OwnTxMarkQueue> m_marks;
    Nullable<const SeqlockCell<DeviceSample>> m_frontier;
    // the exchange in progress and the last one that ended
    ExchangeSender m_sender;
    bool m_ex_active = false;
    TxJob m_ex_job{};
    int32_t m_ex_placed = 0;
    ExchangeCancel m_ex_cancel = ExchangeCancel::NONE;
    DeviceSample m_ex_first_start;
    DeviceSample m_ex_last_end;
    TransmissionLog m_tx_log{};
    bool m_last_valid = false;
    int64_t m_last_id = 0;
    bool m_last_success = false;
    DeviceSample m_last_free_at;
    bool m_ex_waiting = false;          // the exchange waits for its ACK: m_ex_deadline = the end of the slot (next_event)
    DeviceSample m_ex_deadline;
};

}  // namespace modem

#endif

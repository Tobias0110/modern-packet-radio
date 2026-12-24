// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The BurstTransceiver layer's facade (task 0096 B; burst-transceiver-design.md parts 1, 4, 5; style guide 7.2): composes the subsystem classes and nothing
// else: SampleIo (rings, counter), RxStage, DecodeWorker (with the DecodeQueue), TxPath (with FrontEnd), the EventQueue, and the Settings cell. It owns no DSP
// and decides nothing. Two modes (task 0097 C):
//   STEP (task 0096): threadless, the caller is the I/O thread and drives the stages (the step_* calls below). start() and stop() are refused.
//   WORKER: start() creates the four threads (WorkerThreads: I/O, TX, decode worker, RX core) with the placement of the configuration, in the order of design part 2:
//     memory locked (only when configured), event queue (exists), decode worker, RX stage, TX path, SampleIo last. The step_* calls are refused. submit_burst only
//     queues the job (the TX thread builds and places it; a refusal arrives as an ERROR event with the job's id). Time stamps are the I/O thread's device counter.
//     stop() in the order of design part 2: new calls refused (STOPPED); the TX thread stops (jobs not yet taken are cancelled and counted; a burst placed in the TX ring
//     and not yet started is cancelled by the muted stream and counted); the front end is switched to its safe state (PA off, driver off); the stream stops (I/O
//     thread joined); the RX thread stops (RX samples left in the ring are counted); the decode worker finishes the bursts that wait and stops; the events and results
//     nobody has fetched are counted (counters(): undelivered_*). The stream stops only here (requirement 10); events can still be polled after stop().
//   Life cycle: CREATED -> RUNNING -> STOPPED, one way. A second start() or a start() after stop() is CALL_ORDER. A start() that fails (the operating system
//   refuses the placement or the memory lock) unwinds what it started and leaves the object STOPPED. The destructor stops a running object. A running object is
//   never moved. Operating state and job queue calls (set_settings, submit_burst) work in CREATED and RUNNING and are refused (CALL_ORDER) after stop().
//   step_push_rx(samples): the samples enter the RX ring; every complete block goes through RxStage, then DecodeWorker until it is idle, then TxPath (the ACK
//     requests of that block), in that order (design part 4). Each block is one unit: the time stamp of a result and of an ACK request is the device counter
//     at the end of that block. The counter (device_counter()) counts the samples pushed; the position of the next block is block-aligned.
//   step_pull_tx(out): the TX ring from its read position on: the ACKs and the bursts of submit_burst where they were placed, silence elsewhere.
//   step_skip_tx(position): moves the TX read position forward without delivering samples (the step clock of a harness that does not play the silence).
//     While nothing is placed ahead of the read position, the TX read position also follows the RX counter after every push (a duplex stream).
// Operating state (Settings) is set by set_settings(): one new value published through a SeqlockCell, and a critical SETTINGS_APPLIED event whose
// valid_from is the device counter at publication. Time stamps are plain device sample positions at the Python boundary (the binding converts).
#ifndef MODEM_TRANSCEIVER_BURST_TRANSCEIVER_H
#define MODEM_TRANSCEIVER_BURST_TRANSCEIVER_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/closed_types.h"
#include "base/pointers.h"
#include "base/seqlock_cell.h"
#include "base/span.h"
#include "exchange/settings.h"
#include "forward.h"
#include "transceiver/decode_queue.h"
#include "transceiver/event.h"
#include "transceiver/exchange_links.h"
#include "transceiver/rx_stage.h"
#include "transceiver/sample_io.h"
#include "transceiver/tx_job.h"
#include "transceiver/tx_path.h"
#include "transceiver/worker_threads.h"

namespace modem {

enum class TransceiverMode : uint8_t { STEP, WORKER };
const char* status_name(TransceiverMode mode);

enum class TransceiverState : uint8_t { CREATED, RUNNING, STOPPED };
const char* status_name(TransceiverState state);

// Configuration: fixed at creation (changing any of it means a new object, style guide 7.3). Nothing here assumes a device rate.
struct TransceiverConfig {
    TransceiverMode mode = TransceiverMode::STEP;
    RxConfig rx;                                        // device rate, block, scan, gate, buffers, decode path
    int32_t decode_waiting = DECODE_QUEUE_WAITING_DEFAULT;
    int32_t answer_table_capacity = 16;
    int32_t ack_queue_depth = 8;                        // per deciding thread
    int32_t tx_job_depth = 4;
    // The critical event ring of each producer is sized from its bound (review package 0096, C; task 0097 D.2): at most 2 critical events per burst on air, at most 27
    // bursts per second at the shortest burst (RX_HDR_SAMPLES core samples = 36.7 ms), a consumer that polls at least every 2 s: 2 x 27 x 2 = 108, plus a reserve of 148
    // for errors and SETTINGS_APPLIED calls = 256. Step 2 adds ONE critical event, EXCHANGE_DONE, to the TX_PATH ring, and it does not raise the bound: every burst on air
    // is one of ours or not, and the TX path posts per burst of ours either ACK_SENT (the receiver's ACK) or, at the END of an exchange, EXCHANGE_DONE (one per exchange,
    // an exchange has at least one burst on air and a repeat is a further burst, so at most one per burst), plus at most one ERROR or STATUS for it; a burst of a peer causes
    // no event of this ring. The ACK_SENT and the EXCHANGE_DONE of one burst cannot both occur (an ACK is not an exchange). An exchange that ends without a transmission
    // (job refused, chain job cancelled, placement refused: EXCHANGE_DONE and ERROR, two events, no burst on air) is bounded by what the caller submits: the bound assumes
    // at most one job per 36.7 ms (27 per second), the rate at which it could send the shortest burst; a caller that submits faster fills the ring, which then keeps one
    // sticky EVENTS_LOST record (counted, never blocking). Unchanged capacity 256; the number of extra critical events per exchange is 1 (EXCHANGE_DONE).
    int32_t event_critical_capacity = 256;
    int32_t event_bulk_capacity = 256;
    // The result slots of a producer are sized from a bound (task 0097 A.4, like the critical ring): a consumer that polls at least every poll_interval_s
    // (2 s) and the shortest burst that carries user bytes (found by trying every mode and rate with one user byte) finish at most
    // ceil(poll_interval_s x core rate / shortest burst) + 1 bursts between two polls; that many slots, at least RX_RESULT_SLOTS_DEFAULT.
    double poll_interval_s = 2.0;
    // The core-rate stream buffer of the RX stage in samples; 0 = derived from the configuration (rx_y_cap_for: longest burst + scan lead + lag cap, times a margin).
    int64_t y_cap = 0;
    int32_t result_slots = 0;                           // per producer; 0 = from the bound above
    double rx_ring_seconds = 0.5;                       // RX ring length (at least the decided cap of 0.5 s)
    int32_t front_end_log = 64;
    // TX side (hardware profile values in device samples; 0 in step 1)
    DeviceSampleCount driver_lead;
    DeviceSampleCount pa_lead;
    DeviceSampleCount tail;
    bool pa_fitted = false;
    // The front end (task 0097 E.1): RECORDING = a log only (step mode, the PC tests); HAT = the SX1255's TX driver bit through SPI and the HAT's PA control through the GPIO
    // character device, carried out by the TX thread at the due samples (worker mode only). `hat` holds the device paths (fixed buffers, set_io_path()), allow_tx (the TX
    // bits are refused unless true), use_pa and the SPI speed; its device_rate is filled from rx.device_rate at creation. pa_fitted must equal hat.use_pa (else create()
    // refuses: a PA action without PA control would fail). `front_end_os`: the table of operating-system calls; all null = the product's front_end_os_real() (a test sets a
    // fake). create() OPENS the devices (SPI: the chip's mode register is checked; GPIO: the PA lines are requested and held low): a HAT front end is configured, not
    // started by start(). The library reads no environment: every path comes from here.
    FrontEndBackend front_end_backend = FrontEndBackend::RECORDING;
    HatFrontEndConfig hat = {};
    FrontEndOs front_end_os = {};
    bool mark_own_tx = true;      // task 0097 D.3: the TX path marks every own transmission for the RX stage (false: the receiver hears itself, the check of part E.3)
    int32_t own_mark_depth = 8;   // the mark queue's capacity
    int32_t received_ack_depth = 8;   // the queue of received ACKs
    // Worker mode (task 0097 C): the threads' placement (placement_none() = inherit, the PC tests; placement_product() = threading-model.md section 2), the polling
    // period of an idle thread, and the sample back end (FILE: the PC tests; ALSA: the HAT; STEP needs NONE, WORKER needs FILE or ALSA).
    WorkerPlacement placement;
    int32_t idle_sleep_us = 200;
    IoBackend io_backend = IoBackend::NONE;
    // ALSA back end (task 0097 G.1): the devices, the periods and the checks (alsa_stream.h); the table of ALSA calls is part of it (alsa_os_real() for the product, a fake in
    // the tests). The stream's rate is rx.device_rate (the real device rate); alsa.alsa_rate is what ALSA is asked for. The start timeout bounds start(): the stream is opened,
    // started and checked by the I/O thread and start() returns when that has finished.
    AlsaStreamConfig io_alsa = {};
    int32_t io_start_timeout_ms = 10000;
    char io_rx_path[IO_PATH_MAX] = {};   // FILE: complex64 raw at the device rate; empty = silence (set_io_path())
    char io_tx_path[IO_PATH_MAX] = {};   // FILE: the TX stream as complex64; empty = discarded (it starts with io_tx_lead zero samples: file sample i is ring position i)
    int32_t io_tx_lead = 0;       // FILE: the modelled playback latency in device samples (sample_io.h tx_lead); 0 = none. ALSA derives its own
    bool io_realtime = false;     // FILE: pace the stream at the device rate (else as fast as the RX ring takes it)
    bool io_loop = false;         // FILE: the RX file starts again at its end
    // The SX1255 TX LO correction (task 0097 E.4; tx_level.h, docs/hardware/sx1255-tx-calibration.md section 1; the numbers come from tools/hat_txcal_lookup.py): a constant
    // offset (full-scale units per component, |c| <= TX_DC_MAX) added by the I/O side to EVERY sample that goes out, idle silence included, in worker mode (FILE and ALSA);
    // 0 = none. Step mode never adds it (step_pull_tx stays the pure burst stream, the loop tables stay identical). tx_peak_limit (0 < p <= TX_CLIP_FS = 0.98) is the peak
    // per component the signal may have; the TX path scales every burst to min(p, TX_CLIP_FS - |c_I|, TX_CLIP_FS - |c_Q|) when that is below TX_CLIP_FS (in step mode too:
    // the scaling belongs to the burst, the offset to the stream); the defaults leave everything bit-identical. create() refuses values outside these ranges.
    float tx_dc_i = 0.0f;
    float tx_dc_q = 0.0f;
    float tx_scale = 0.0f;
    // Debugging tap of the sample I/O (sample_io.h: SampleIoConfig::rx_tap_samples / tx_tap_samples; memory 8 bytes per tapped RX sample, 8 per TX sample and, ALSA, 8 more per TX
    // sample for the device words; 0 = off, nothing allocated). Written by write_taps() after stop().
    int32_t io_rx_tap_samples = 0;
    int32_t io_tx_tap_samples = 0;
};

// The counters of the layer (a snapshot read without a lock; the values may be from slightly different moments).
struct TransceiverCounters {
    TxPathCounters tx;
    FrontEndStats front_end;                    // the HAT front end's counters (zero for RECORDING): executed, failed, lateness, SPI block times
    int64_t front_end_error_events;             // ERROR events posted by the TX thread for failed front-end actions (worker mode, live)
    bool driver_on;                             // the SX1255 TX driver bit as the front end wrote it last
    int64_t jobs_submitted, jobs_queue_full;
    int64_t rx_overflows;                               // RX ring had no room (step_push_rx splits its input, so 0 unless a block is larger than the ring)
    int64_t blocks;
    int64_t rx_edges_own, rx_own_marks, rx_own_marks_late, rx_received_acks_posted, rx_received_acks_dropped;
    int64_t rx_edges, rx_candidates, rx_header_failed, rx_probes, rx_burst_dropped_busy, rx_ack_requests_posted, rx_ack_requests_dropped, rx_result_slots_full;
    int64_t worker_decoded, worker_failed, worker_ack_requests_posted, worker_ack_requests_dropped, worker_result_slots_full;
    uint64_t events_posted[PRODUCER_COUNT];
    uint64_t events_bulk_dropped[PRODUCER_COUNT];
    uint64_t events_critical_lost[PRODUCER_COUNT];
    uint64_t settings_generation;
    // worker mode (0 in step mode): the threads' own counters and what the shutdown found
    int64_t rx_errors, tx_passes, tx_errors, decode_errors;
    int64_t io_periods, io_tx_write_errors, io_ended;
    int64_t io_tx_lead;                         // the TX lead in device samples: the TX read position is counter + this (ALSA: the playback buffer; FILE: io_tx_lead; 0 in step mode)
    int64_t io_tx_clipped;                      // output components above TX_CLIP_FS after the offset (0 unless the headroom rule is bypassed)
    float io_tx_max_component;                  // the largest output component with the correction (0 without one)
    StreamCounters io_stream;                   // ALSA: xruns, suspends, clock losses, restarts, the gaps, the slot phase (all zero for FILE)
    int64_t rx_ring_available;                  // RX samples in the ring now
    int64_t jobs_cancelled_at_stop;             // jobs that were queued and not taken by the TX thread
    int64_t tx_samples_cancelled_at_stop;       // samples placed in the TX ring and not yet played
    int64_t rx_samples_left_at_stop;            // RX samples in the ring that the RX thread did not process
    int64_t undelivered_events_at_stop;         // events nobody had polled
    int64_t undelivered_results_at_stop;        // result slots nobody had released
};

// QUEUED: accepted (in step mode: built and placed). QUEUE_FULL: the job queue had no room. The REFUSED values (step mode, where the job is carried out at
// once; in worker mode the refusal arrives later as an ERROR event with the job id): the job was taken but cannot go out.
enum class SubmitStatus : uint8_t { QUEUED, QUEUE_FULL, REFUSED_BUILD, REFUSED_TOO_LATE, REFUSED_OVERLAPS, REFUSED_BEYOND_RING };
const char* status_name(SubmitStatus status);
bool status_succeeded(SubmitStatus status);

struct SubmitResult {
    SubmitStatus status;
    int64_t id;               // the burst's id (-1 when not queued)
    int32_t core_samples;     // the burst's length at the core rate
    int32_t device_samples;   // and at the device rate (what step_pull_tx delivers for it)
};

class BurstTransceiver {
public:
    // Errors: the parts' (rate adapter design, sizes, memory), a placement outside its ranges, the back end that does not fit the mode (NOT_SUPPORTED: STEP needs NONE,
    // WORKER needs FILE or ALSA).
    static ErrorOr<BurstTransceiver> create(const TransceiverConfig& config);
    BurstTransceiver(BurstTransceiver&& other);   // set-up only
    ~BurstTransceiver();                          // defined where the parts are complete types
    BurstTransceiver(const BurstTransceiver&) = delete;
    BurstTransceiver& operator=(const BurstTransceiver&) = delete;
    BurstTransceiver& operator=(BurstTransceiver&&) = delete;

    // ---- life cycle (WORKER mode; both return CALL_ORDER in step mode)
    // start(): see the file comment. Errors: CALL_ORDER (running already, stopped, or step mode), SYSTEM_CALL_FAILED (the memory lock or a thread refused by the
    // operating system; the message names the thread and the placement; ALSA: a device that cannot be opened or refuses the parameters, a slot phase that is wrong after the
    // correction or cannot be decided, no result within io_start_timeout_ms). start() returns only when the stream runs and the configured check passed (slot_phase() says what was
    // checked).
    ErrorOr<void> start();
    // stop(): idempotent, never fails once running.
    ErrorOr<void> stop();
    // The debugging tap (io_rx_tap_samples / io_tx_tap_samples): writes <prefix>_rx.cf32, <prefix>_tx.cf32 and (ALSA) <prefix>_txwords.s32. Callable after stop() (worker mode)
    // or in CREATED; CALL_ORDER while the threads run.
    ErrorOr<void> write_taps(const char* path_prefix) const;
    TransceiverState state() const { return m_state; }
    // Worker mode, running: the file stream has ended, every block has been processed, no burst waits or is in decode and no ACK request waits: the whole input has
    // been handled (a harness waits for this before it reads the results of a finite file).
    bool drained() const;
    // ALSA: the slot-phase check's outcome of the stream that runs (NOT_CHECKED when none is configured or for FILE).
    SlotPhase slot_phase() const;

    // ---- operating state
    // The current Settings (a copy); set_settings() checks (check_settings), publishes and posts SETTINGS_APPLIED; returns the generation.
    Settings settings() const;
    ErrorOr<uint64_t> set_settings(const Settings& settings);

    // ---- calls
    // A data burst for the TX path, placed in the TX stream at job.start (the facade assigns job.id). QUEUE_FULL when the job queue is full.
    ErrorOr<SubmitResult> submit_burst(TxJob job);
    // Step mode only: in worker mode step_push_rx returns CALL_ORDER and the others abort (the binding checks the mode first, style 7.3). Errors: an RX step failed
    // (the chain's); the TX path's.
    ErrorOr<void> step_push_rx(Span<const std::complex<float>> samples);
    void step_pull_tx(Span<std::complex<float>> out);
    void step_skip_tx(DeviceSample position);
    // Step mode's decode latency model (design part 4): device samples added to the time a decision is ready.
    void step_set_decode_latency(DeviceSampleCount latency);

    DeviceSample device_counter() const;
    DeviceSample tx_position() const;
    // Step mode (task 0098 F.1): the next device sample at which the TX path has something to do (TxPath::next_event); false when nothing. The step driver feeds no further than that.
    bool next_tx_event(DeviceSample& out) const;
    // One poll call: all pending events, in device-sample order (EventQueue::poll). The user bytes of a BURST_RECEIVED are read with result_user() and
    // the slot released with release_result() (the binding does both inside its poll).
    int32_t poll_events(Span<Event> out);
    ErrorOr<bool> wait_events(int32_t timeout_ms);
    Span<const uint8_t> result_user(const Event& event) const;
    void release_result(const Event& event);

    TransceiverCounters counters() const;
    const TxPath& tx_path() const { return m_tx.ref(); }
    const RxStage& rx_stage() const { return m_rx.ref(); }
    const TransceiverConfig& config() const { return m_config; }   // the values as resolved at creation (y_cap, result_slots)
    int32_t block() const { return m_config.rx.block; }
    int32_t adapter_up() const;     // the RX adapter's L and M (core samples per device sample = L / M)
    int32_t adapter_down() const;

private:
    // The published Settings: a SeqlockCell cannot move, so the holder is moved (set-up only) by publishing its value into a new cell.
    struct SettingsHolder {
        SeqlockCell<Settings> cell;
        explicit SettingsHolder(const Settings& initial) : cell(initial) {}
        SettingsHolder(SettingsHolder&& other) : cell(other.cell.read().value) {}
    };
    BurstTransceiver(const TransceiverConfig& config, OwnPtr<SettingsHolder>&& settings, OwnPtr<SampleIo>&& io, OwnPtr<EventQueue>&& events,
                     OwnPtr<DecodeQueue>&& decode_queue, OwnPtr<AckRequestQueue>&& rx_acks, OwnPtr<AckRequestQueue>&& decode_acks, OwnPtr<TxJobQueue>&& jobs,
                     OwnPtr<ExchangeLinks>&& links, OwnPtr<RxStage>&& rx, OwnPtr<DecodeWorker>&& worker, OwnPtr<TxPath>&& tx, OwnPtr<Buffer<std::complex<float>>>&& block,
                     NullableOwnPtr<WorkerThreads>&& threads);
    ErrorOr<void> run_blocks();
    void unwind_start(bool locked);

    TransceiverConfig m_config;
    OwnPtr<SettingsHolder> m_settings;
    OwnPtr<SampleIo> m_io;
    OwnPtr<EventQueue> m_events;
    OwnPtr<DecodeQueue> m_decode_queue;
    OwnPtr<AckRequestQueue> m_rx_acks;
    OwnPtr<AckRequestQueue> m_decode_acks;
    OwnPtr<TxJobQueue> m_jobs;
    OwnPtr<ExchangeLinks> m_links;   // received ACKs, own-transmission marks and the frontier between the RX stage and the TX path (task 0097 D.2, D.3)
    OwnPtr<RxStage> m_rx;
    OwnPtr<DecodeWorker> m_worker;
    OwnPtr<TxPath> m_tx;
    OwnPtr<Buffer<std::complex<float>>> m_block;   // one block read from the RX ring (heap: the RX thread of worker mode keeps a view of it)
    int64_t m_consumed;                    // device samples handed to RxStage so far (the end of the last block)
    int64_t m_blocks;
    int64_t m_jobs_submitted, m_jobs_queue_full;
    int64_t m_next_id;
    Settings m_current;                    // the authoritative copy
    NullableOwnPtr<WorkerThreads> m_threads;   // worker mode only (created with the object, started by start())
    TransceiverState m_state;                  // the caller's thread only
    bool m_locked;                             // mlockall is in effect (undone by stop())
    int64_t m_jobs_cancelled, m_tx_cancelled, m_rx_left, m_undelivered_events, m_undelivered_results;   // set by stop()
};

}  // namespace modem

#endif

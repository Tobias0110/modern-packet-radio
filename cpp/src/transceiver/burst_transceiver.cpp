// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/burst_transceiver.h"

#include <sys/mman.h>

#include <cerrno>
#include <cstring>
#include <utility>

#include "base/check.h"
#include "base/string.h"
#include "transceiver/ack_request_queue.h"
#include "transceiver/decode_worker.h"
#include "transceiver/event_queue.h"
#include "transceiver/monotonic_clock.h"
#include "transceiver/sample_io.h"
#include "transceiver/tx_job_queue.h"
#include "transceiver/tx_level.h"

namespace modem {

typedef std::complex<float> Cf;

const char* status_name(TransceiverMode mode) {
    switch (mode) {
        case TransceiverMode::STEP: return "STEP";
        case TransceiverMode::WORKER: return "WORKER";
    }
    return "UNKNOWN_TRANSCEIVER_MODE";
}

const char* status_name(TransceiverState state) {
    switch (state) {
        case TransceiverState::CREATED: return "CREATED";
        case TransceiverState::RUNNING: return "RUNNING";
        case TransceiverState::STOPPED: return "STOPPED";
    }
    return "UNKNOWN_TRANSCEIVER_STATE";
}

const char* status_name(SubmitStatus status) {
    switch (status) {
        case SubmitStatus::QUEUED: return "QUEUED";
        case SubmitStatus::REFUSED_BUILD: return "REFUSED_BUILD";
        case SubmitStatus::REFUSED_TOO_LATE: return "REFUSED_TOO_LATE";
        case SubmitStatus::REFUSED_OVERLAPS: return "REFUSED_OVERLAPS";
        case SubmitStatus::REFUSED_BEYOND_RING: return "REFUSED_BEYOND_RING";
        case SubmitStatus::QUEUE_FULL: return "QUEUE_FULL";
    }
    return "UNKNOWN_SUBMIT_STATUS";
}

bool status_succeeded(SubmitStatus status) { return status == SubmitStatus::QUEUED; }

namespace {

// The Settings a new object starts with: no ACKs, one placeholder local call, every time zero (the answered-table expiry is one sample: zero is refused).
Settings initial_settings() {
    Settings s{};
    s.acks_enabled = false;
    s.n_local_calls = 1;
    s.answer_expiry = DeviceSampleCount(1);
    return s;
}

// The front end of the configuration: the recording log, or the HAT back end on the operating system's devices.
ErrorOr<FrontEnd> make_front_end(const TransceiverConfig& config, NonNull<const SeqlockCell<CounterTimeMap>> map) {
    if (config.front_end_backend == FrontEndBackend::RECORDING)
        return FrontEnd::create(FrontEndBackend::RECORDING, config.front_end_log);
    HatFrontEndConfig hat = config.hat;
    hat.device_rate = config.rx.device_rate;
    FrontEndOs os = config.front_end_os;
    const bool none_set = os.open_device == nullptr && os.close_device == nullptr && os.control == nullptr && os.now_ns == nullptr && os.sleep_until_ns == nullptr;
    if (none_set)
        os = front_end_os_real();
    else if (os.open_device == nullptr || os.close_device == nullptr || os.control == nullptr || os.now_ns == nullptr || os.sleep_until_ns == nullptr)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("BurstTransceiver: front_end_os is partly set (all null = the real table)")};
    return FrontEnd::create_hat(hat, os, map, config.front_end_log);
}

}  // namespace

BurstTransceiver::BurstTransceiver(const TransceiverConfig& config, OwnPtr<SettingsHolder>&& settings, OwnPtr<SampleIo>&& io, OwnPtr<EventQueue>&& events,
                                   OwnPtr<DecodeQueue>&& decode_queue, OwnPtr<AckRequestQueue>&& rx_acks, OwnPtr<AckRequestQueue>&& decode_acks,
                                   OwnPtr<TxJobQueue>&& jobs, OwnPtr<ExchangeLinks>&& links, OwnPtr<RxStage>&& rx, OwnPtr<DecodeWorker>&& worker, OwnPtr<TxPath>&& tx, OwnPtr<Buffer<Cf>>&& block,
                                   NullableOwnPtr<WorkerThreads>&& threads)
    : m_config(config),
      m_settings(std::move(settings)),
      m_io(std::move(io)),
      m_events(std::move(events)),
      m_decode_queue(std::move(decode_queue)),
      m_rx_acks(std::move(rx_acks)),
      m_decode_acks(std::move(decode_acks)),
      m_jobs(std::move(jobs)),
      m_links(std::move(links)),
      m_rx(std::move(rx)),
      m_worker(std::move(worker)),
      m_tx(std::move(tx)),
      m_block(std::move(block)),
      m_consumed(0),
      m_blocks(0),
      m_jobs_submitted(0),
      m_jobs_queue_full(0),
      m_next_id(1),
      m_current(initial_settings()),
      m_threads(std::move(threads)),
      m_state(TransceiverState::CREATED),
      m_locked(false),
      m_jobs_cancelled(0),
      m_tx_cancelled(0),
      m_rx_left(0),
      m_undelivered_events(0),
      m_undelivered_results(0) {}

BurstTransceiver::~BurstTransceiver() {
    if (m_state == TransceiverState::RUNNING) {
        auto result = stop();
        if (result.is_error()) {   // stop() cannot fail once running; the check keeps the result honest
        }
    }
}

BurstTransceiver::BurstTransceiver(BurstTransceiver&& other)
    : m_config(other.m_config),
      m_settings(std::move(other.m_settings)),
      m_io(std::move(other.m_io)),
      m_events(std::move(other.m_events)),
      m_decode_queue(std::move(other.m_decode_queue)),
      m_rx_acks(std::move(other.m_rx_acks)),
      m_decode_acks(std::move(other.m_decode_acks)),
      m_jobs(std::move(other.m_jobs)),
      m_links(std::move(other.m_links)),
      m_rx(std::move(other.m_rx)),
      m_worker(std::move(other.m_worker)),
      m_tx(std::move(other.m_tx)),
      m_block(std::move(other.m_block)),
      m_consumed(other.m_consumed),
      m_blocks(other.m_blocks),
      m_jobs_submitted(other.m_jobs_submitted),
      m_jobs_queue_full(other.m_jobs_queue_full),
      m_next_id(other.m_next_id),
      m_current(other.m_current),
      m_threads(std::move(other.m_threads)),
      m_state(other.m_state),
      m_locked(other.m_locked),
      m_jobs_cancelled(other.m_jobs_cancelled),
      m_tx_cancelled(other.m_tx_cancelled),
      m_rx_left(other.m_rx_left),
      m_undelivered_events(other.m_undelivered_events),
      m_undelivered_results(other.m_undelivered_results) {
    MODULE_ASSERT(other.m_state != TransceiverState::RUNNING, "a running BurstTransceiver is never moved");
    other.m_state = TransceiverState::STOPPED;   // the moved-from shell stops nothing
}

ErrorOr<BurstTransceiver> BurstTransceiver::create(const TransceiverConfig& requested) {
    TransceiverConfig config = requested;   // resolved below (y_cap, result_slots)
    if (config.mode == TransceiverMode::STEP && config.io_backend != IoBackend::NONE)
        return Error{ErrorCode::NOT_SUPPORTED, String::from_literal("BurstTransceiver: step mode needs the NONE sample back end")};
    if (config.mode == TransceiverMode::WORKER && config.io_backend != IoBackend::FILE && config.io_backend != IoBackend::ALSA)
        return Error{ErrorCode::NOT_SUPPORTED, String::from_literal("BurstTransceiver: worker mode needs the FILE or ALSA sample back end")};
    if (config.front_end_backend == FrontEndBackend::HAT) {
        if (config.mode != TransceiverMode::WORKER)
            return Error{ErrorCode::NOT_SUPPORTED, String::from_literal("BurstTransceiver: the HAT front end needs worker mode (it is driven by the TX thread from the I/O thread's time map)")};
        if (config.pa_fitted != config.hat.use_pa)
            return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("BurstTransceiver: pa_fitted must equal hat.use_pa")};
    }
    if (!tx_level_valid(config.tx_dc_i, config.tx_dc_q) || !(config.tx_scale >= 0.0f && config.tx_scale <= 100.0f))
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("BurstTransceiver: tx_dc_i / tx_dc_q outside +-0.9 FS or tx_scale outside [0, 100]")};
    if (config.io_start_timeout_ms < 100)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("BurstTransceiver: io_start_timeout_ms below 100")};
    if (config.mode == TransceiverMode::WORKER)
        TRY(check_placement(config.placement));
    if (config.rx_ring_seconds < 0.5)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("BurstTransceiver: rx_ring_seconds below the decided cap of 0.5 s")};
    auto settings = TRY(OwnPtr<SettingsHolder>::create_from(SettingsHolder(initial_settings())));
    // the sizes of the rings follow from the rate and the longest burst (the TX path states it); the RX ring holds at least two blocks
    auto adapter = TRY(TxRateAdapter::create(config.rx.device_rate));
    auto builder = TRY(BurstBuilder::create(MAX_USER_BYTES, KAISER_BETA));
    const int32_t longest_core = TRY(builder.max_burst_length());
    const int64_t longest_device = adapter.output_length(longest_core);
    int64_t rx_samples = static_cast<int64_t>(config.rx_ring_seconds * static_cast<double>(config.rx.device_rate));
    if (rx_samples < 2 * static_cast<int64_t>(config.rx.block))
        rx_samples = 2 * static_cast<int64_t>(config.rx.block);
    SampleIoConfig io_config{config.io_backend, static_cast<int32_t>(rx_samples), static_cast<int32_t>(longest_device + 4 * static_cast<int64_t>(config.rx.device_rate))};
    io_config.device_rate = config.rx.device_rate;
    io_config.block = config.rx.block;
    memcpy(io_config.rx_path, config.io_rx_path, sizeof io_config.rx_path);
    memcpy(io_config.tx_path, config.io_tx_path, sizeof io_config.tx_path);
    io_config.realtime = config.io_realtime;
    io_config.loop = config.io_loop;
    io_config.tx_lead = config.io_tx_lead;
    io_config.alsa = config.io_alsa;
    io_config.tx_dc_i = config.tx_dc_i;   // the step-mode sample back end (NONE) never adds it
    io_config.tx_dc_q = config.tx_dc_q;
    io_config.rx_tap_samples = config.io_rx_tap_samples;
    io_config.tx_tap_samples = config.io_tx_tap_samples;
    auto io_value = TRY(SampleIo::create(io_config));
    auto io = TRY(OwnPtr<SampleIo>::create_from(std::move(io_value)));
    auto events_value = TRY(EventQueue::create(EventQueueConfig{config.event_critical_capacity, config.event_bulk_capacity}));
    auto events = TRY(OwnPtr<EventQueue>::create_from(std::move(events_value)));
    auto decode_queue_value = TRY(DecodeQueue::create(DecodeQueueConfig{config.decode_waiting, BURST_BUF_SAMPLES}));
    auto decode_queue = TRY(OwnPtr<DecodeQueue>::create_from(std::move(decode_queue_value)));
    auto rx_acks_value = TRY(AckRequestQueue::create(config.ack_queue_depth));
    auto rx_acks = TRY(OwnPtr<AckRequestQueue>::create_from(std::move(rx_acks_value)));
    auto decode_acks_value = TRY(AckRequestQueue::create(config.ack_queue_depth));
    auto decode_acks = TRY(OwnPtr<AckRequestQueue>::create_from(std::move(decode_acks_value)));
    auto jobs_value = TRY(TxJobQueue::create(config.tx_job_depth));
    auto jobs = TRY(OwnPtr<TxJobQueue>::create_from(std::move(jobs_value)));
    auto received_value = TRY(ReceivedAckQueue::create(config.received_ack_depth));
    auto marks_value = TRY(OwnTxMarkQueue::create(config.own_mark_depth));
    auto links = TRY(OwnPtr<ExchangeLinks>::create_from(ExchangeLinks(std::move(received_value), std::move(marks_value))));
    RxConfig rx_config = config.rx;
    rx_config.worker_decode = true;
    if (config.y_cap <= 0)
        config.y_cap = rx_y_cap_for(config.rx, 3 * RX_CORE_RATE);   // the receiver decodes bursts of at most 3 s (ADR 0026)
    rx_config.y_cap = config.y_cap;
    // result slots from the bound of the poll interval and the shortest burst with user bytes
    int32_t shortest = INT32_MAX;
    for (int32_t mode = 0; mode < N_MODES; mode++) {
        for (int32_t rate = 0; rate < 3; rate++) {
            auto length = builder.burst_length(true, mode, rate, 1);
            if (!length.is_error() && length.value() < shortest)
                shortest = length.value();
        }
    }
    MODULE_ASSERT(shortest < INT32_MAX, "a burst with user bytes has a length");
    const int64_t bound = static_cast<int64_t>(config.poll_interval_s * static_cast<double>(RX_CORE_RATE) / static_cast<double>(shortest)) + 2;
    if (config.result_slots <= 0)
        config.result_slots = static_cast<int32_t>(bound > RX_RESULT_SLOTS_DEFAULT ? bound : RX_RESULT_SLOTS_DEFAULT);
    const int32_t slots = config.result_slots;
    if (slots > RESULT_SLOTS_MAX)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("BurstTransceiver: the result slots of the poll interval exceed RESULT_SLOTS_MAX")};
    rx_config.result_slots = slots;   // the product path: the layer's decode goes through the DecodeQueue and the DecodeWorker
    auto rx_value = TRY(RxStage::create(rx_config, Nullable<DecodeQueue>(decode_queue.ref()), NonNull<EventQueue>(events.ref()), NonNull<AckRequestQueue>(rx_acks.ref())));
    rx_value.set_exchange_links(NonNull<ReceivedAckQueue>(links->acks), NonNull<OwnTxMarkQueue>(links->marks), NonNull<SeqlockCell<DeviceSample>>(links->frontier));
    auto rx = TRY(OwnPtr<RxStage>::create_from(std::move(rx_value)));
    const DecodeWorkerConfig worker_config{config.rx.device_rate, config.rx.v3b, config.rx.dc_fit, slots};
    auto worker_value = TRY(DecodeWorker::create(worker_config, NonNull<DecodeQueue>(decode_queue.ref()), NonNull<EventQueue>(events.ref()),
                                                 NonNull<AckRequestQueue>(decode_acks.ref())));
    auto worker = TRY(OwnPtr<DecodeWorker>::create_from(std::move(worker_value)));
    TxPathConfig tx_config{config.rx.device_rate, config.answer_table_capacity, config.front_end_log, config.driver_lead, config.pa_lead, config.tail, config.pa_fitted};
    tx_config.tx_lead = io->tx_lead();
    tx_config.mark_own_tx = config.mark_own_tx;
    tx_config.scale = config.tx_scale > 0.0f ? static_cast<double>(config.tx_scale) : tx_fixed_scale(config.tx_dc_i, config.tx_dc_q);
    auto front_end = TRY(make_front_end(config, io->time_map()));
    auto tx_value = TRY(TxPath::create(tx_config, NonNull<const SeqlockCell<Settings>>(settings->cell), NonNull<AckRequestQueue>(rx_acks.ref()),
                                       NonNull<AckRequestQueue>(decode_acks.ref()), NonNull<TxJobQueue>(jobs.ref()), NonNull<TxRing>(io->tx_ring()),
                                       NonNull<EventQueue>(events.ref()), std::move(front_end)));
    tx_value.set_exchange_links(NonNull<ReceivedAckQueue>(links->acks), NonNull<OwnTxMarkQueue>(links->marks), NonNull<const SeqlockCell<DeviceSample>>(links->frontier));
    auto tx = TRY(OwnPtr<TxPath>::create_from(std::move(tx_value)));
    auto block_value = TRY(Buffer<Cf>::create(config.rx.block));
    auto block = TRY(OwnPtr<Buffer<Cf>>::create_from(std::move(block_value)));   // on the heap: the RX thread keeps a view of it
    NullableOwnPtr<WorkerThreads> threads;
    if (config.mode == TransceiverMode::WORKER) {
        // every part has a stable address (OwnPtr); the facade moves only the owners
        const WorkerParts parts{NonNull<SampleIo>(io), NonNull<RxStage>(rx), NonNull<DecodeWorker>(worker), NonNull<DecodeQueue>(decode_queue),
                                NonNull<TxPath>(tx), NonNull<EventQueue>(events), NonNull<Buffer<Cf>>(block), config.idle_sleep_us};
        auto threads_value = TRY(WorkerThreads::create(config.placement, parts));
        auto threads_owner = TRY(OwnPtr<WorkerThreads>::create_from(std::move(threads_value)));
        threads.set(std::move(threads_owner));
    }
    return BurstTransceiver(config, std::move(settings), std::move(io), std::move(events), std::move(decode_queue), std::move(rx_acks), std::move(decode_acks),
                            std::move(jobs), std::move(links), std::move(rx), std::move(worker), std::move(tx), std::move(block), std::move(threads));
}

// Undoes a start() that failed half way: the threads that run are stopped in the reverse order, the memory is unlocked, the object is STOPPED.
void BurstTransceiver::unwind_start(bool locked) {
    NonNull<WorkerThreads> threads = m_threads.get();
    threads->stop(WorkerThread::IO);
    threads->stop(WorkerThread::TX);
    threads->stop(WorkerThread::RX);
    threads->stop(WorkerThread::DECODE);
    m_io->set_mute(true);
    m_tx->switch_off(m_io->counter());   // the front end is in its safe state (the HAT's driver and PA off), also when the TX thread never ran
    if (locked)
        munlockall();
    m_state = TransceiverState::STOPPED;
}

ErrorOr<void> BurstTransceiver::start() {
    if (m_config.mode != TransceiverMode::WORKER)
        return Error{ErrorCode::CALL_ORDER, String::from_literal("BurstTransceiver: start() on a step-mode object")};
    if (m_state != TransceiverState::CREATED)
        return Error{ErrorCode::CALL_ORDER, String::format("BurstTransceiver: start() in state %s (one start per object)", status_name(m_state))};
    NonNull<WorkerThreads> threads = m_threads.get();
    // 1. memory locked (only when configured): everything is allocated by now; a refusal (RLIMIT_MEMLOCK) is an Error, not a silent fallback
    bool locked = false;
    if (m_config.placement.lock_memory) {
        if (mlockall(MCL_CURRENT | MCL_FUTURE) != 0) {
            const int32_t saved = errno;   // the C interface's int
            m_state = TransceiverState::STOPPED;
            return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("BurstTransceiver: mlockall failed: %s (the memlock limit of the process)", strerror(saved))};
        }
        locked = true;
        m_locked = true;
    }
    // 2. the event queue exists since create(); 3. decode worker, 4. RX stage, 5. TX path, 6. SampleIo last (the stream starts when every consumer is ready)
    static constexpr WorkerThread ORDER[WORKER_THREAD_COUNT] = {WorkerThread::DECODE, WorkerThread::RX, WorkerThread::TX, WorkerThread::IO};
    for (int32_t i = 0; i < WORKER_THREAD_COUNT; i++) {
        auto started = threads->start(ORDER[i]);
        if (started.is_error()) {
            unwind_start(locked);
            m_locked = false;
            return Error(started.error());
        }
    }
    // 7. the stream: opened, started and checked by the I/O thread; start() returns when that has finished (the slot phase is verified, or its check was not asked for)
    const int64_t deadline = monotonic_ns() + static_cast<int64_t>(m_config.io_start_timeout_ms) * 1000000;
    while (m_io->open_state() == StreamOpenState::PENDING && monotonic_ns() < deadline)
        sleep_for_ns(500000);
    const StreamOpenState opened = m_io->open_state();
    if (opened != StreamOpenState::READY) {
        Error reason = opened == StreamOpenState::FAILED
                           ? m_io->open_error()
                           : Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("BurstTransceiver: the sample stream did not start within %d ms", m_config.io_start_timeout_ms)};
        unwind_start(locked);
        m_locked = false;
        return Error(reason);
    }
    // the HAT front end converts a due sample with the I/O thread's map: it is valid after the first period (an action before that would run at once)
    if (m_config.front_end_backend == FrontEndBackend::HAT) {
        while (!m_io->time_map()->read().value.valid() && monotonic_ns() < deadline && m_io->open_state() == StreamOpenState::READY && !m_io->dead())
            sleep_for_ns(500000);
        if (!m_io->time_map()->read().value.valid()) {
            unwind_start(locked);
            m_locked = false;
            return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("BurstTransceiver: no first period (counter-to-time map) within %d ms", m_config.io_start_timeout_ms)};
        }
    }
    m_state = TransceiverState::RUNNING;
    return ErrorOr<void>();
}

ErrorOr<void> BurstTransceiver::write_taps(const char* path_prefix) const {
    if (m_state == TransceiverState::RUNNING)
        return Error{ErrorCode::CALL_ORDER, String::from_literal("BurstTransceiver::write_taps: stop() first (the I/O thread fills the tap)")};
    return m_io->write_taps(path_prefix);
}

SlotPhase BurstTransceiver::slot_phase() const { return m_io->stream_counters().phase; }

ErrorOr<void> BurstTransceiver::stop() {
    if (m_config.mode != TransceiverMode::WORKER)
        return Error{ErrorCode::CALL_ORDER, String::from_literal("BurstTransceiver: stop() on a step-mode object")};
    if (m_state != TransceiverState::RUNNING) {
        m_state = TransceiverState::STOPPED;   // never started, or stopped already: nothing runs
        return ErrorOr<void>();
    }
    // design part 2: (1) new calls are refused from here on
    m_state = TransceiverState::STOPPED;
    NonNull<WorkerThreads> threads = m_threads.get();
    // (2) the TX path: the thread stops (no new burst is placed); jobs it has not taken are cancelled and counted
    threads->stop(WorkerThread::TX);
    TxJob job;
    while (m_jobs->pop(job))
        m_jobs_cancelled++;
    // a burst placed and not yet started, or on the air, is cut by the muted stream (its samples are counted); the front end goes to its safe state
    m_io->set_mute(true);
    const int64_t placed_ahead = m_io->tx_ring().placed_end().index() - m_io->tx_ring().read_position().index();
    m_tx_cancelled = placed_ahead > 0 ? placed_ahead : 0;
    m_tx->switch_off(m_io->counter());
    // (3) the stream stops
    threads->stop(WorkerThread::IO);
    // (4) the RX thread, then the decode worker (the waiting bursts are decoded first), each joined; the RX samples that were never processed are counted
    threads->stop(WorkerThread::RX);
    m_rx_left = m_io->rx_ring().available();
    threads->stop(WorkerThread::DECODE);
    // the results nobody has fetched are counted (they stay readable until the object is freed)
    m_undelivered_events = m_events->pending();
    m_undelivered_results = static_cast<int64_t>(m_config.result_slots - m_rx->result_slots().free_slots()) + static_cast<int64_t>(m_config.result_slots - m_worker->result_slots().free_slots());
    // (5) memory: unlocked here, freed by the destructor
    if (m_locked) {
        munlockall();
        m_locked = false;
    }
    return ErrorOr<void>();
}

bool BurstTransceiver::drained() const {
    if (m_config.mode != TransceiverMode::WORKER || m_state != TransceiverState::RUNNING)
        return false;
    NonNull<WorkerThreads> threads = m_threads.get();
    const RxPublished rx = threads->rx_published();
    const DecodePublished dec = threads->decode_published();
    return m_io->ended() && rx.blocks * static_cast<int64_t>(m_config.rx.block) == m_io->counter().index() && m_decode_queue->waiting() == 0 &&
           dec.stats.decoded + dec.stats.failed == m_decode_queue->pushed() && m_rx_acks->size() == 0 && m_decode_acks->size() == 0 && m_jobs->size() == 0;
}

Settings BurstTransceiver::settings() const { return m_current; }

ErrorOr<uint64_t> BurstTransceiver::set_settings(const Settings& settings) {
    if (m_state == TransceiverState::STOPPED)
        return Error{ErrorCode::CALL_ORDER, String::from_literal("BurstTransceiver: set_settings after stop()")};
    TRY(check_settings(settings));
    m_current = settings;
    const uint64_t generation = m_settings->cell.publish(settings);
    Event event{};
    event.kind = EventKind::SETTINGS_APPLIED;
    event.producer = Producer::FACADE;
    event.sample = m_io->counter();
    event.settings.generation = generation;
    event.settings.valid_from = m_io->counter();
    m_events->post(Producer::FACADE, event);
    return generation;
}

ErrorOr<SubmitResult> BurstTransceiver::submit_burst(TxJob job) {
    if (m_state == TransceiverState::STOPPED)
        return Error{ErrorCode::CALL_ORDER, String::from_literal("BurstTransceiver: submit_burst after stop()")};
    TRY(m_tx->check_job(job));   // builds, and for an exchange job the checks of the exchange (the caller learns of a bad job here, not as an event)
    const int32_t core = TRY(m_tx->core_length(job));
    job.id = m_next_id;
    if (!m_jobs->push(job)) {
        m_jobs_queue_full++;
        return SubmitResult{SubmitStatus::QUEUE_FULL, -1, core, m_tx->device_length(core)};
    }
    m_next_id++;
    m_jobs_submitted++;
    if (m_config.mode == TransceiverMode::WORKER)
        return SubmitResult{SubmitStatus::QUEUED, job.id, core, m_tx->device_length(core)};   // the TX thread builds and places it; a refusal is an ERROR event with the id
    TRY(m_tx->service(m_io->counter()));   // step mode: the job is built and placed now (nothing runs in the background)
    if (m_jobs->size() > 0)   // an exchange is running: the job waits in the queue (TxPath::service) and goes out when it is over, in step mode with the next blocks
        return SubmitResult{SubmitStatus::QUEUED, job.id, core, m_tx->device_length(core)};
    switch (m_tx->last_job_outcome()) {
        case TxJobOutcome::PLACED: break;
        case TxJobOutcome::BUILD_FAILED: return SubmitResult{SubmitStatus::REFUSED_BUILD, job.id, core, m_tx->device_length(core)};
        case TxJobOutcome::TOO_LATE: return SubmitResult{SubmitStatus::REFUSED_TOO_LATE, job.id, core, m_tx->device_length(core)};
        case TxJobOutcome::OVERLAPS: return SubmitResult{SubmitStatus::REFUSED_OVERLAPS, job.id, core, m_tx->device_length(core)};
        case TxJobOutcome::BEYOND_RING: return SubmitResult{SubmitStatus::REFUSED_BEYOND_RING, job.id, core, m_tx->device_length(core)};
    }
    return SubmitResult{SubmitStatus::QUEUED, job.id, core, m_tx->device_length(core)};
}

ErrorOr<void> BurstTransceiver::run_blocks() {
    const int64_t block = m_config.rx.block;
    while (m_io->rx_ring().available() >= block) {
        const int32_t got = m_io->rx_ring().read(m_block->span());
        MODULE_ASSERT(got == m_block->size(), "RX ring read of one block");
        m_consumed += block;
        m_blocks++;
        const DeviceSample after(m_consumed);
        TRY(m_rx->process_block(m_block->const_span(), after));
        while (m_worker->service() == DecodeServiceStatus::DECODED) {
        }
        // a duplex stream: with nothing placed ahead, the TX position follows the counter (a placed burst is never skipped)
        if (m_io->tx_ring().placed_end() <= m_io->tx_ring().read_position())
            m_io->skip_tx(after);
        TRY(m_tx->service(after));
    }
    return ErrorOr<void>();
}

ErrorOr<void> BurstTransceiver::step_push_rx(Span<const Cf> samples) {
    if (m_config.mode != TransceiverMode::STEP)
        return Error{ErrorCode::CALL_ORDER, String::from_literal("BurstTransceiver: step_push_rx on a worker-mode object")};
    if (m_state == TransceiverState::STOPPED)
        return Error{ErrorCode::CALL_ORDER, String::from_literal("BurstTransceiver: step_push_rx after stop()")};
    const int64_t room = m_io->rx_ring().capacity();
    int64_t at = 0;
    while (at < samples.size()) {
        // push no more than one block less than the ring holds, then drain: the ring never overflows however long the input
        const int64_t take = samples.size() - at < room - m_config.rx.block ? samples.size() - at : room - m_config.rx.block;
        if (!m_io->push_rx(samples.slice(static_cast<ptrdiff_t>(at), static_cast<ptrdiff_t>(take))))
            return Error{ErrorCode::ABOVE_CAPACITY, String::from_literal("step_push_rx: the RX ring has no room")};
        at += take;
        TRY(run_blocks());
    }
    return ErrorOr<void>();
}

void BurstTransceiver::step_pull_tx(Span<Cf> out) {
    MODULE_ASSERT(m_config.mode == TransceiverMode::STEP, "step_pull_tx on a worker-mode object");
    m_io->pull_tx(out);
}

void BurstTransceiver::step_skip_tx(DeviceSample position) {
    MODULE_ASSERT(m_config.mode == TransceiverMode::STEP, "step_skip_tx on a worker-mode object");
    m_io->skip_tx(position);
}

void BurstTransceiver::step_set_decode_latency(DeviceSampleCount latency) {
    MODULE_ASSERT(m_config.mode == TransceiverMode::STEP, "step_set_decode_latency on a worker-mode object");
    m_tx->set_decode_latency(latency);
}

DeviceSample BurstTransceiver::device_counter() const { return m_io->counter(); }

DeviceSample BurstTransceiver::tx_position() const { return m_io->tx_ring().read_position(); }

bool BurstTransceiver::next_tx_event(DeviceSample& out) const { return m_tx->next_event(out); }

int32_t BurstTransceiver::poll_events(Span<Event> out) { return m_events->poll(out); }

ErrorOr<bool> BurstTransceiver::wait_events(int32_t timeout_ms) { return m_events->wait(timeout_ms); }

Span<const uint8_t> BurstTransceiver::result_user(const Event& event) const {
    if (event.kind != EventKind::BURST_RECEIVED || event.burst.slot < 0 || event.burst.n_user <= 0)
        return Span<const uint8_t>();
    return event.producer == Producer::RX_STAGE ? m_rx->result_slots().view(event.burst.slot, event.burst.n_user)
                                                : m_worker->result_slots().view(event.burst.slot, event.burst.n_user);
}

void BurstTransceiver::release_result(const Event& event) {
    if (event.kind != EventKind::BURST_RECEIVED || event.burst.slot < 0)
        return;
    if (event.producer == Producer::RX_STAGE)
        m_rx->result_slots().release(event.burst.slot);
    else
        m_worker->result_slots().release(event.burst.slot);
}

int32_t BurstTransceiver::adapter_up() const { return m_rx->adapter().up(); }

int32_t BurstTransceiver::adapter_down() const { return m_rx->adapter().down(); }

TransceiverCounters BurstTransceiver::counters() const {
    TransceiverCounters c{};
    // worker mode: each thread's published copy (a plain counter of a stage is written by its thread; the copy is the last one published, also after the threads
    // were joined); step mode: the stages directly
    const bool live = m_config.mode == TransceiverMode::WORKER;
    RxStats rx_stats{};
    DecodeWorkerStats worker_stats{};
    if (!live) {
        rx_stats = m_rx->stats();
        worker_stats = m_worker->stats();
        c.tx = m_tx->counters();
        c.blocks = m_blocks;
        c.front_end = m_tx->front_end().stats();
        c.driver_on = m_tx->front_end().driver_on();
    } else {
        NonNull<WorkerThreads> threads = m_threads.get();
        const RxPublished rx = threads->rx_published();
        const DecodePublished dec = threads->decode_published();
        const TxPublished tx = threads->tx_published();
        rx_stats = rx.stats;
        worker_stats = dec.stats;
        c.tx = tx.counters;
        c.blocks = rx.blocks;
        c.rx_errors = rx.errors;
        c.tx_passes = tx.passes;
        c.tx_errors = tx.errors;
        c.decode_errors = dec.errors;
        c.front_end_error_events = tx.front_end_error_events;
        // after stop() the threads are joined and stop() itself switched the front end off: read the front end directly (the last published copy is older than the shutdown)
        const bool joined = m_state != TransceiverState::RUNNING;
        c.front_end = joined ? m_tx->front_end().stats() : tx.front_end;
        c.driver_on = joined ? m_tx->front_end().driver_on() : tx.driver_on;
    }
    if (m_config.mode == TransceiverMode::WORKER) {
        c.io_periods = m_io->periods();
        c.io_tx_write_errors = m_io->tx_write_errors();
        c.io_tx_lead = m_io->tx_lead().count();
        c.io_tx_clipped = m_io->tx_clipped();
        c.io_tx_max_component = m_io->tx_max_component();
        c.io_ended = m_io->ended() ? 1 : 0;
        c.io_stream = m_io->stream_counters();
        c.rx_ring_available = m_io->rx_ring().available();
        c.jobs_cancelled_at_stop = m_jobs_cancelled;
        c.tx_samples_cancelled_at_stop = m_tx_cancelled;
        c.rx_samples_left_at_stop = m_rx_left;
        c.undelivered_events_at_stop = m_undelivered_events;
        c.undelivered_results_at_stop = m_undelivered_results;
    }
    c.jobs_submitted = m_jobs_submitted;
    c.jobs_queue_full = m_jobs_queue_full;
    c.rx_overflows = m_io->rx_overflows();
    c.rx_edges_own = rx_stats.edges_own;
    c.rx_own_marks = rx_stats.own_marks;
    c.rx_own_marks_late = rx_stats.own_marks_late;
    c.rx_received_acks_posted = rx_stats.received_acks_posted;
    c.rx_received_acks_dropped = rx_stats.received_acks_dropped;
    c.rx_edges = rx_stats.edges;
    c.rx_candidates = rx_stats.candidates;
    c.rx_header_failed = rx_stats.header_failed;
    c.rx_probes = rx_stats.probes;
    c.rx_burst_dropped_busy = rx_stats.burst_dropped_busy;
    c.rx_ack_requests_posted = rx_stats.ack_requests_posted;
    c.rx_ack_requests_dropped = rx_stats.ack_requests_dropped;
    c.rx_result_slots_full = rx_stats.result_slots_full;
    c.worker_decoded = worker_stats.decoded;
    c.worker_failed = worker_stats.failed;
    c.worker_ack_requests_posted = worker_stats.ack_requests_posted;
    c.worker_ack_requests_dropped = worker_stats.ack_requests_dropped;
    c.worker_result_slots_full = worker_stats.result_slots_full;
    for (int32_t p = 0; p < PRODUCER_COUNT; p++) {
        const Producer producer = static_cast<Producer>(p);
        c.events_posted[p] = m_events->posted(producer);
        c.events_bulk_dropped[p] = m_events->bulk_dropped(producer);
        c.events_critical_lost[p] = m_events->critical_lost(producer);
    }
    c.settings_generation = m_settings->cell.read().generation;
    return c;
}

}  // namespace modem

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/tx_path.h"

#include <cmath>

#include <complex>
#include <cstring>
#include <utility>

#include "base/check.h"
#include "base/string.h"
#include "exchange/ack_decision.h"
#include "exchange/ack_timing.h"
#include "modem_constants.h"
#include "transceiver/ack_request_queue.h"
#include "transceiver/event.h"
#include "transceiver/event_queue.h"
#include "transceiver/own_tx_mark.h"
#include "transceiver/own_tx_mark_queue.h"
#include "transceiver/received_ack.h"
#include "transceiver/received_ack_queue.h"
#include "transceiver/sample_ring.h"
#include "transceiver/tx_job_queue.h"
#include "tx/burst_stages.h"

namespace modem {

typedef std::complex<float> Cf;

static_assert(ACK_STATUS_COUNT == static_cast<int32_t>(AckStatus::NO_SINGLE_CODEWORD_LOST) + 1, "decisions[] has one counter per AckStatus value");

TxPath::TxPath(const TxPathConfig& config, NonNull<const SeqlockCell<Settings>> settings, NonNull<AckRequestQueue> from_rx, NonNull<AckRequestQueue> from_decode,
               NonNull<TxJobQueue> jobs, NonNull<TxRing> ring, NonNull<EventQueue> events, AnswerTable&& table, BurstBuilder&& builder, TxRateAdapter&& adapter,
               FrontEnd&& front_end, Buffer<Cf>&& core, Buffer<Cf>&& device)
    : m_config(config),
      m_settings(settings),
      m_from_rx(from_rx),
      m_from_decode(from_decode),
      m_jobs(jobs),
      m_ring(ring),
      m_events(events),
      m_table(std::move(table)),
      m_builder(std::move(builder)),
      m_adapter(std::move(adapter)),
      m_front_end(std::move(front_end)),
      m_core(std::move(core)),
      m_device(std::move(device)),
      m_latency(),
      m_counters() {}

TxPath::TxPath(TxPath&& other)
    : m_config(other.m_config),
      m_settings(other.m_settings),
      m_from_rx(other.m_from_rx),
      m_from_decode(other.m_from_decode),
      m_jobs(other.m_jobs),
      m_ring(other.m_ring),
      m_events(other.m_events),
      m_table(std::move(other.m_table)),
      m_builder(std::move(other.m_builder)),
      m_adapter(std::move(other.m_adapter)),
      m_front_end(std::move(other.m_front_end)),
      m_core(std::move(other.m_core)),
      m_device(std::move(other.m_device)),
      m_latency(other.m_latency),
      m_counters(other.m_counters),
      m_last_job(other.m_last_job),
      m_window_valid(other.m_window_valid),
      m_window_end(other.m_window_end),
      m_acks(other.m_acks),
      m_marks(other.m_marks),
      m_frontier(other.m_frontier),
      m_sender(other.m_sender),
      m_ex_active(other.m_ex_active),
      m_ex_job(other.m_ex_job),
      m_ex_placed(other.m_ex_placed),
      m_ex_cancel(other.m_ex_cancel),
      m_ex_first_start(other.m_ex_first_start),
      m_ex_last_end(other.m_ex_last_end),
      m_tx_log(other.m_tx_log),
      m_last_valid(other.m_last_valid),
      m_last_id(other.m_last_id),
      m_last_success(other.m_last_success),
      m_last_free_at(other.m_last_free_at),
      m_ex_waiting(other.m_ex_waiting),
      m_ex_deadline(other.m_ex_deadline) {}

TransmissionRecord TxPath::transmission(int64_t index) const {
    if (index < 0 || index >= m_tx_log.count || index < m_tx_log.count - TRANSMISSION_LOG_CAPACITY)
        fatal("TxPath::transmission: index outside the log");
    return m_tx_log.records[index % TRANSMISSION_LOG_CAPACITY];
}

ErrorOr<TxPath> TxPath::create(const TxPathConfig& config, NonNull<const SeqlockCell<Settings>> settings, NonNull<AckRequestQueue> from_rx,
                               NonNull<AckRequestQueue> from_decode, NonNull<TxJobQueue> jobs, NonNull<TxRing> ring, NonNull<EventQueue> events) {
    auto front_end = TRY(FrontEnd::create(FrontEndBackend::RECORDING, config.front_end_log_capacity));
    return create(config, settings, from_rx, from_decode, jobs, ring, events, std::move(front_end));
}

ErrorOr<TxPath> TxPath::create(const TxPathConfig& config, NonNull<const SeqlockCell<Settings>> settings, NonNull<AckRequestQueue> from_rx,
                               NonNull<AckRequestQueue> from_decode, NonNull<TxJobQueue> jobs, NonNull<TxRing> ring, NonNull<EventQueue> events, FrontEnd&& front_end) {
    auto table = TRY(AnswerTable::create(config.answer_table_capacity));
    auto builder = TRY(BurstBuilder::create(MAX_USER_BYTES, KAISER_BETA));
    auto adapter = TRY(TxRateAdapter::create(config.device_rate));
    const int32_t longest = TRY(builder.max_burst_length());
    auto core = TRY(Buffer<Cf>::create(longest));
    auto device = TRY(Buffer<Cf>::create(adapter.output_length(longest)));
    return TxPath(config, settings, from_rx, from_decode, jobs, ring, events, std::move(table), std::move(builder), std::move(adapter), std::move(front_end),
                  std::move(core), std::move(device));
}

ErrorOr<int32_t> TxPath::core_length(const TxJob& job) const {
    return m_builder.burst_length(job.has_payload, job.mode, job.rate, job.has_payload ? job.n_user : 1);
}

ErrorOr<int32_t> TxPath::max_device_length() const {
    const int32_t longest = TRY(m_builder.max_burst_length());
    return static_cast<int32_t>(m_adapter.output_length(longest));
}

void TxPath::post_status(StatusCode code, int64_t value, DeviceSample sample) {
    Event event{};
    event.kind = EventKind::STATUS;
    event.producer = Producer::TX_PATH;
    event.sample = sample;
    event.status.code = code;
    event.status.value = value;
    m_events->post(Producer::TX_PATH, event);
}

DeviceSampleCount TxPath::lead_max() const {
    const DeviceSampleCount pa = m_config.pa_fitted ? m_config.pa_lead : DeviceSampleCount();
    return m_config.driver_lead > pa ? m_config.driver_lead : pa;
}

// The earliest start of an ACK that is not placed behind another window (task 0098 B): the TX read position (counter + tx_lead in worker mode) and, when there is a TX lead, the front end's lead after the
// counter, so that the driver / PA ON action of the ACK is not due in the past either. The window of an earlier transmission of ours is not part of it (an ACK on top of our own burst stays a busy drop).
DeviceSample TxPath::ack_floor(DeviceSample counter) const {
    const DeviceSample read = m_ring->read_position();
    if (m_config.tx_lead.count() == 0)
        return read;   // step mode (the harness pulls the TX stream by sample): the counter is not the stream's wall clock, a start before it is not too late; as before task 0098
    const DeviceSample after_lead = counter + lead_max();
    return after_lead > read ? after_lead : read;
}

DeviceSample TxPath::earliest_start(DeviceSample counter) const {
    DeviceSample base = counter;
    const DeviceSample read = m_ring->read_position();
    const DeviceSample read_at_counter = read - m_config.tx_lead;   // the ring's read position is counter + tx_lead in worker mode; the lead is not a front-end lead
    if (read_at_counter > base)
        base = read_at_counter;
    if (m_window_valid && m_window_end > base)
        base = m_window_end;
    const DeviceSample start = base + lead_max();
    return start < read ? read : start;   // a burst can not be placed before the read position
}

void TxPath::set_exchange_links(NonNull<ReceivedAckQueue> acks, NonNull<OwnTxMarkQueue> marks, NonNull<const SeqlockCell<DeviceSample>> frontier) {
    m_acks = acks;
    m_marks = marks;
    m_frontier = frontier;
}

// Order (task 0097 D.3, D.4): (1) the status checks that do not change anything (behind the read position; the window of the front end), (2) the mark for the RX stage,
// (3) the ring, (4) the front end's actions. The actions are queued in due order and never taken back: the window check keeps every ON after the previous OFF.
TxPlaceStatus TxPath::place_and_switch(DeviceSample start, Span<const Cf> device_samples) {
    if (start < m_ring->read_position())
        return TxPlaceStatus::BEFORE_READ_POSITION;
    const DeviceSampleCount lead = lead_max();
    const DeviceSample window_start = start - lead;
    if (m_window_valid && window_start < m_window_end) {
        m_counters.front_end_busy++;
        return TxPlaceStatus::OVERLAPS_PLACED;
    }
    const DeviceSample end = start + DeviceSampleCount(device_samples.size());
    const DeviceSample window_end = end + m_config.tail;
    const bool mark = m_config.mark_own_tx && !m_marks.is_null();
    if (mark) {
        if (!m_marks.get()->push(OwnTxMark{window_start, window_end})) {
            m_counters.mark_queue_full++;
            return TxPlaceStatus::OVERLAPS_PLACED;
        }
        m_counters.own_marks_posted++;
    }
    const TxPlaceStatus status = m_ring->place(start, device_samples);
    if (status != TxPlaceStatus::PLACED) {
        if (mark)
            m_counters.own_marks_unused++;
        return status;
    }
    // the front end around the burst (requirement 2, part 7): driver (and PA) on before the first sample, off after the last one plus the tail; the earlier ON first
    const DeviceSample driver_on = start - m_config.driver_lead;
    const DeviceSample pa_on = start - m_config.pa_lead;
    if (m_config.pa_fitted && pa_on < driver_on) {
        m_front_end.perform(FrontEndAction::PA_ON, pa_on);
        m_front_end.perform(FrontEndAction::TX_DRIVER_ON, driver_on);
    } else {
        m_front_end.perform(FrontEndAction::TX_DRIVER_ON, driver_on);
        if (m_config.pa_fitted)
            m_front_end.perform(FrontEndAction::PA_ON, pa_on);
    }
    if (m_config.pa_fitted)
        m_front_end.perform(FrontEndAction::PA_OFF, window_end);
    m_front_end.perform(FrontEndAction::TX_DRIVER_OFF, window_end);
    m_window_valid = true;
    m_window_end = window_end;
    return status;
}

void TxPath::switch_off(DeviceSample now) {
    if (m_ex_active) {
        m_ex_cancel = ExchangeCancel::SHUTDOWN;
        finish(m_sender.cancel(now), now);
    }
    if (m_config.pa_fitted)
        m_front_end.perform(FrontEndAction::PA_OFF, now);
    m_front_end.perform(FrontEndAction::TX_DRIVER_OFF, now);
    (void)m_front_end.flush();   // the HAT back end: the OFF actions now, the ON actions that were not yet due dropped (RECORDING: nothing queued)
}

void TxPath::handle_ack_request(const AckRequest& request, DeviceSample counter) {
    const SeqlockCell<Settings>::Snapshot snapshot = m_settings->read();   // one burst is judged under one Settings value
    const Settings& settings = snapshot.value;
    const AckDecision decision = decide_ack(request.candidate, m_table, settings);
    m_counters.decisions[static_cast<int32_t>(decision.status)]++;
    if (!decision.succeeded())
        return;
    const Header header = ack_header(request.candidate, decision, settings);
    const AckTiming timing = ack_timing(request.candidate, settings);
    const DeviceSample ready = request.ready + m_latency;
    const DeviceSample planned = ready > timing.earliest_start ? ready : timing.earliest_start;
    // Never drop an ACK for its position (task 0098 B): a start behind the ring's read position (counter + tx_lead: the playback buffer is already ahead) moves to the earliest
    // sample that can still be written, with the front end's lead kept (earliest_start). It is counted and reported; a late start is judged against the bound as any other.
    DeviceSample start = planned;
    bool moved = planned < ack_floor(counter);
    if (moved)
        start = ack_floor(counter);
    auto length = m_builder.burst_length(false, 0, 0, 1);
    if (length.is_error()) {
        m_counters.build_errors++;
        return;
    }
    const int32_t n_core = length.value();
    auto info = m_builder.build_burst(header, false, 0, 0, Span<const uint8_t>(), burst_render_defaults(), m_core.span().slice(0, n_core));
    if (info.is_error()) {
        m_counters.build_errors++;
        return;
    }
    const int64_t n_device = m_adapter.output_length(n_core);
    m_adapter.resample(m_core.const_span().slice(0, n_core), 0, m_device.span().slice(0, n_device));
    apply_scale(n_device);
    TxPlaceStatus placed = place_and_switch(start, m_device.const_span().slice(0, n_device));
    // The read position keeps moving while the ACK is built (the I/O thread): when it has passed the start again, the start follows it with a guard that doubles per try
    // (ACK_PLACE_GUARD_SAMPLES first, at most ACK_PLACE_TRIES tries; place_and_switch checks the position before it changes anything, so a try leaves no trace).
    DeviceSampleCount guard = DeviceSampleCount(ACK_PLACE_GUARD_SAMPLES);
    for (int32_t attempt = 0; placed == TxPlaceStatus::BEFORE_READ_POSITION && attempt < ACK_PLACE_TRIES; attempt++) {
        start = ack_floor(counter) + guard;   // the live read position and the front end's lead (both kept)
        guard = guard + guard;
        moved = true;
        placed = place_and_switch(start, m_device.const_span().slice(0, n_device));
    }
    if (placed != TxPlaceStatus::PLACED) {
        if (placed == TxPlaceStatus::OVERLAPS_PLACED) {
            m_counters.acks_dropped_busy++;
            post_status(StatusCode::ACK_DROPPED_TX_BUSY, start.index(), start);
        } else {
            m_counters.acks_dropped_capacity++;
            Event event{};
            event.kind = EventKind::ERROR;
            event.producer = Producer::TX_PATH;
            event.sample = start;
            event.error.code = placed == TxPlaceStatus::BEFORE_READ_POSITION ? ErrorCode::CALL_ORDER : ErrorCode::ABOVE_CAPACITY;
            event.error.origin = Producer::TX_PATH;
            event.error.value = start.index();
            m_events->post(Producer::TX_PATH, event);
        }
        return;
    }
    const bool late = ack_is_late(request.candidate, start, settings);
    m_counters.acks_sent++;
    if (moved)
        m_counters.acks_moved_late++;
    if (late)
        m_counters.acks_late++;
    Event event{};
    event.kind = EventKind::ACK_SENT;
    event.producer = Producer::TX_PATH;
    event.sample = start;
    event.ack.decision = decision.status;
    event.ack.ack_dest = header.dest;
    event.ack.seq = header.seq;
    event.ack.bitmap = header.ack;
    event.ack.sinr_code = header.sinr;
    event.ack.burst_end = request.candidate.burst_end;
    event.ack.ack_start = start;
    event.ack.ack_end = start + DeviceSampleCount(n_device);
    event.ack.late = late;
    event.ack.planned_start = planned;
    event.ack.ready = ready;
    event.ack.decided = counter;
    event.ack.moved_late = moved;
    m_events->post(Producer::TX_PATH, event);
}

void TxPath::handle_job(const TxJob& job, DeviceSample counter) {
    auto length = core_length(job);
    if (length.is_error()) {
        m_counters.jobs_refused++;
        m_counters.build_errors++;
        m_last_job = TxJobOutcome::BUILD_FAILED;
        return;
    }
    const int32_t n_core = length.value();
    const Span<const uint8_t> user = job.has_payload ? Span<const uint8_t>(job.user, job.n_user) : Span<const uint8_t>();
    auto info = m_builder.build_burst(job.header, job.has_payload, job.has_payload ? job.mode : 0, job.has_payload ? job.rate : 0, user, burst_render_defaults(),
                                      m_core.span().slice(0, n_core));
    if (info.is_error()) {
        m_counters.jobs_refused++;
        m_counters.build_errors++;
        m_last_job = TxJobOutcome::BUILD_FAILED;
        return;
    }
    const int64_t n_device = m_adapter.output_length(n_core);
    m_adapter.resample(m_core.const_span().slice(0, n_core), 0, m_device.span().slice(0, n_device));
    apply_scale(n_device);
    const TxPlaceStatus placed = place_and_switch(job.start, m_device.const_span().slice(0, n_device));
    if (placed != TxPlaceStatus::PLACED) {
        m_counters.jobs_refused++;
        m_last_job = placed == TxPlaceStatus::BEFORE_READ_POSITION ? TxJobOutcome::TOO_LATE
                     : placed == TxPlaceStatus::OVERLAPS_PLACED    ? TxJobOutcome::OVERLAPS
                                                                    : TxJobOutcome::BEYOND_RING;
        Event event{};
        event.kind = EventKind::ERROR;
        event.producer = Producer::TX_PATH;
        event.sample = counter;
        event.error.code = placed == TxPlaceStatus::BEYOND_CAPACITY ? ErrorCode::ABOVE_CAPACITY : ErrorCode::CALL_ORDER;
        event.error.origin = Producer::TX_PATH;
        event.error.value = job.id;
        m_events->post(Producer::TX_PATH, event);
        return;
    }
    m_last_job = TxJobOutcome::PLACED;
    m_counters.jobs_built++;
}

void TxPath::post_error(ErrorCode code, int64_t value, DeviceSample sample) {
    Event event{};
    event.kind = EventKind::ERROR;
    event.producer = Producer::TX_PATH;
    event.sample = sample;
    event.error.code = code;
    event.error.origin = Producer::TX_PATH;
    event.error.value = value;
    m_events->post(Producer::TX_PATH, event);
}

// ---- the exchange (task 0097 D.2) ------------------------------------------------------------------------------------------------------------------------------------

// One source per quantity: the job's own fields win over what the caller left in `ex`.
void TxPath::normalise_exchange(TxJob& job) {
    job.ex.seq = job.header.seq;
    job.ex.peer = job.header.dest;
    job.ex.probe = !job.has_payload;
    job.ex.mode = job.has_payload ? job.mode : 0;
    job.ex.rate = job.has_payload ? job.rate : 0;
}

ErrorOr<void> TxPath::check_job(const TxJob& job) const {
    TRY(core_length(job));
    if (!job.exchange)
        return {};
    if (m_acks.is_null())
        return Error{ErrorCode::CALL_ORDER, String::from_literal("TxPath: an exchange job needs the links to the RX stage (set_exchange_links)")};
    TxJob checked = job;
    normalise_exchange(checked);
    TRY(check_exchange_job(checked.ex));
    int32_t total = 0;
    for (int32_t c = 0; c < checked.ex.n_codewords; c++)
        total += checked.ex.codeword_bytes[c];
    if (job.has_payload && total != job.n_user)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("TxPath: the codeword sizes of the exchange add up to %d bytes, the job has %d user bytes", total, job.n_user)};
    if (job.after_id < 0 || job.max_lateness < DeviceSampleCount())
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("TxPath: after_id or max_lateness is negative")};
    return {};
}

// The one fixed TX scale (task 0098 G, tx_level.h): every burst (ACK, job, exchange transmission) is multiplied by the same constant, so the mean power follows the mode's
// constellation and not a per-burst peak normalisation; the constant is derived from the worst peak of any mode and the room the offset needs. Off (0): untouched, bit-identical.
void TxPath::apply_scale(int64_t n_device) {
    if (m_config.scale <= 0.0)
        return;
    const float gain = static_cast<float>(m_config.scale);
    for (int64_t i = 0; i < n_device; i++)
        m_device[static_cast<int32_t>(i)] *= gain;
    m_counters.bursts_scaled++;
}

ErrorOr<int64_t> TxPath::build_device(const Header& header, bool has_payload, uint8_t mode, uint8_t rate, Span<const uint8_t> user) {
    const int32_t n_core = TRY(m_builder.burst_length(has_payload, has_payload ? mode : 0, has_payload ? rate : 0, has_payload ? static_cast<int32_t>(user.size()) : 1));
    TRY(m_builder.build_burst(header, has_payload, has_payload ? mode : 0, has_payload ? rate : 0, user, burst_render_defaults(), m_core.span().slice(0, n_core)));
    const int64_t n_device = m_adapter.output_length(n_core);
    m_adapter.resample(m_core.const_span().slice(0, n_core), 0, m_device.span().slice(0, n_device));
    apply_scale(n_device);
    return n_device;
}

// An exchange that never started (the job is refused, or a chain job is cancelled): EXCHANGE_DONE with CANCELLED and no transmission.
void TxPath::post_unstarted(const TxJob& job, ExchangeCancel cancel, DeviceSample counter) {
    Event event{};
    event.kind = EventKind::EXCHANGE_DONE;
    event.producer = Producer::TX_PATH;
    event.sample = counter;
    event.exchange.job_id = job.id;
    event.exchange.status = ExchangeStatus::CANCELLED;
    event.exchange.cancel = cancel;
    event.exchange.sinr_code = 255;
    event.exchange.first_start = job.start;
    event.exchange.last_end = job.start;
    event.exchange.free_at = counter;
    m_events->post(Producer::TX_PATH, event);
    m_counters.exchanges_started++;
    m_counters.exchanges_done++;
    m_counters.exchanges_cancelled++;
    m_last_valid = true;
    m_last_id = job.id;
    m_last_success = false;
    m_last_free_at = counter;
}

void TxPath::begin_exchange(TxJob job, DeviceSample counter) {
    m_last_job = TxJobOutcome::PLACED;   // what submit_burst reads in step mode: a refusal below sets its cause
    normalise_exchange(job);
    auto checked = check_job(job);
    if (checked.is_error()) {
        m_counters.jobs_refused++;
        m_last_job = TxJobOutcome::BUILD_FAILED;
        post_error(checked.error().code(), job.id, counter);
        post_unstarted(job, ExchangeCancel::JOB_REFUSED, counter);
        return;
    }
    DeviceSample not_before = job.start;
    if (job.after_id != 0) {
        if (!m_last_valid || m_last_id != job.after_id || !m_last_success) {
            post_unstarted(job, ExchangeCancel::CHAIN_PREDECESSOR, counter);
            return;
        }
        const DeviceSample earliest = earliest_start(counter);
        not_before = earliest > m_last_free_at ? earliest : m_last_free_at;
        if (not_before - m_last_free_at > job.max_lateness) {
            post_unstarted(job, ExchangeCancel::CHAIN_LATE, counter);
            return;
        }
    }
    const SeqlockCell<Settings>::Snapshot snapshot = m_settings->read();
    auto first = m_sender.start(job.ex, not_before, snapshot.value);
    if (first.is_error()) {
        m_counters.jobs_refused++;
        post_error(first.error().code(), job.id, counter);
        post_unstarted(job, ExchangeCancel::JOB_REFUSED, counter);
        return;
    }
    m_ex_active = true;
    m_ex_job = job;
    m_ex_placed = 0;
    m_ex_cancel = ExchangeCancel::NONE;
    m_ex_first_start = job.start;
    m_ex_last_end = job.start;
    m_counters.exchanges_started++;
    drive(first.value(), counter);
}

// Carries out what the state machine asks for until it waits for the ACK or is done.
void TxPath::drive(ExchangeAction action, DeviceSample counter) {
    for (;;) {
        switch (action.step) {
            case ExchangeStep::WAIT_ACK:
                m_ex_waiting = true;
                m_ex_deadline = action.at;
                return;
            case ExchangeStep::DONE:
                finish(action, counter);
                return;
            case ExchangeStep::TRANSMIT: {
                DeviceSample end;
                const ExchangeCancel cancel = transmit(action, counter, end);
                if (cancel != ExchangeCancel::NONE) {
                    m_ex_cancel = cancel;
                    action = m_sender.cancel(counter);
                } else {
                    action = m_sender.on_transmitted(end);
                }
                break;
            }
        }
    }
}

// One transmission of the exchange: the bytes of the codewords in the mask, placed at the action's `at` (the first transmission exactly there, like a plain job; a repeat
// at the first sample the front end can be ready if `at` has passed). `end` = the first sample after the burst (the air end: the tail of the front end is not on the air).
ExchangeCancel TxPath::transmit(const ExchangeAction& action, DeviceSample counter, DeviceSample& end) {
    const TxJob& job = m_ex_job;
    uint8_t user[MAX_USER_BYTES];
    int32_t n_user = 0;
    int32_t offset = 0;
    for (int32_t c = 0; c < job.ex.n_codewords; c++) {
        const int32_t size = job.ex.codeword_bytes[c];
        if (((action.codeword_mask >> c) & 1) != 0) {
            memcpy(user + n_user, job.user + offset, static_cast<size_t>(size));
            n_user += size;
        }
        offset += size;
    }
    if (job.has_payload && n_user < 1) {   // max(1, ...) of the Python n_send: a mask that selects nothing cannot occur (the state machine repeats at least one codeword)
        post_error(ErrorCode::SIZE_OUT_OF_RANGE, job.id, counter);
        return ExchangeCancel::PLACEMENT_REFUSED;
    }
    DeviceSample start = action.at;
    if (m_ex_placed > 0) {
        const DeviceSample earliest = earliest_start(counter);
        if (earliest > start)
            start = earliest;
    }
    auto built = build_device(job.header, job.has_payload, job.mode, job.rate, Span<const uint8_t>(user, job.has_payload ? n_user : 0));
    if (built.is_error()) {
        m_counters.build_errors++;
        m_counters.jobs_refused++;
        m_last_job = TxJobOutcome::BUILD_FAILED;
        post_error(built.error().code(), job.id, counter);
        return ExchangeCancel::PLACEMENT_REFUSED;
    }
    const int64_t n_device = built.value();
    const TxPlaceStatus placed = place_and_switch(start, m_device.const_span().slice(0, n_device));
    if (placed != TxPlaceStatus::PLACED) {
        m_counters.jobs_refused++;
        m_last_job = placed == TxPlaceStatus::BEFORE_READ_POSITION ? TxJobOutcome::TOO_LATE : placed == TxPlaceStatus::OVERLAPS_PLACED ? TxJobOutcome::OVERLAPS : TxJobOutcome::BEYOND_RING;
        post_error(placed == TxPlaceStatus::BEYOND_CAPACITY ? ErrorCode::ABOVE_CAPACITY : ErrorCode::CALL_ORDER, job.id, counter);
        return ExchangeCancel::PLACEMENT_REFUSED;
    }
    if (m_ex_placed == 0)
        m_ex_first_start = start;
    m_ex_placed++;
    m_counters.exchange_transmissions++;
    end = start + DeviceSampleCount(n_device);
    TransmissionRecord& record = m_tx_log.records[m_tx_log.count % TRANSMISSION_LOG_CAPACITY];
    record.start = start;
    record.end = end;
    record.job_id = job.id;
    record.codeword_mask = action.codeword_mask;
    record.n_user = job.has_payload ? n_user : 0;
    m_tx_log.count++;
    m_ex_last_end = end;
    return ExchangeCancel::NONE;
}

void TxPath::finish(const ExchangeAction& action, DeviceSample counter) {
    const ExchangeOutcome& outcome = m_sender.outcome();
    Event event{};
    event.kind = EventKind::EXCHANGE_DONE;
    event.producer = Producer::TX_PATH;
    event.sample = counter;
    event.exchange.job_id = m_ex_job.id;
    event.exchange.status = action.status;
    event.exchange.cancel = m_ex_cancel;
    event.exchange.transmissions = m_ex_placed;
    event.exchange.confirmed_mask = outcome.confirmed_mask;
    event.exchange.sinr_code = outcome.sinr_code;
    event.exchange.late_acks = outcome.late_acks;
    event.exchange.first_start = m_ex_first_start;
    event.exchange.last_end = m_ex_last_end;
    event.exchange.free_at = outcome.free_at;
    m_events->post(Producer::TX_PATH, event);
    m_counters.exchanges_done++;
    if (m_ex_cancel != ExchangeCancel::NONE)
        m_counters.exchanges_cancelled++;
    m_last_valid = true;
    m_last_id = m_ex_job.id;
    m_last_success = m_ex_cancel == ExchangeCancel::NONE && status_succeeded(action.status);
    m_last_free_at = outcome.free_at;
    m_ex_active = false;
    m_ex_waiting = false;
}

bool TxPath::next_event(DeviceSample& out) const {
    bool found = false;
    if (m_ex_active && m_ex_waiting) {
        out = m_ex_deadline;
        found = true;
    }
    TxJob job;
    if (m_jobs->peek(job) && (!found || job.start < out)) {
        out = job.start;
        found = true;
    }
    return found;
}

// The frontier is read FIRST, then the queued ACKs are delivered, then the frontier is applied (exchange_sender.h, order rule; exchange_links.h, why the order is safe).
void TxPath::service_exchange(DeviceSample counter) {
    if (m_acks.is_null())
        return;
    const DeviceSample frontier = m_frontier.get()->read().value;
    ReceivedAck ack;
    while (m_acks.get()->pop(ack)) {
        m_counters.rx_acks_taken++;
        if (!m_ex_active) {
            m_counters.rx_acks_unmatched++;
            continue;
        }
        const ExchangeAction action = m_sender.on_ack(ack.header, ack.end);
        if (action.is_new)
            drive(action, counter);
    }
    if (m_ex_active) {
        // Detection of the time-out only (task 0097 D.5): the frontier is about burst STARTS (every burst that starts before it is delivered). An ACK that ends inside the slot started at
        // least one ACK air time before the bound (minus ACK_END_TOLERANCE: the decoded end is about 165 samples before the physical end), so when the frontier + that
        // distance passes the bound no ACK that could still count is outstanding. The bound, the margin and every on-air timing are unchanged; the time-out is only found earlier.
        const DeviceSampleCount ack_air = m_settings->read().value.ack_duration;
        const DeviceSampleCount ahead = ack_air > DeviceSampleCount(ACK_END_TOLERANCE) ? ack_air - DeviceSampleCount(ACK_END_TOLERANCE) : DeviceSampleCount();
        const ExchangeAction action = m_sender.on_frontier(frontier + ahead);
        if (action.is_new)
            drive(action, counter);
    }
}

ErrorOr<void> TxPath::service(DeviceSample counter) {
    service_exchange(counter);
    AckRequest request;
    while (m_from_rx->pop(request))
        handle_ack_request(request, counter);
    while (m_from_decode->pop(request))
        handle_ack_request(request, counter);
    TxJob job;
    while (m_jobs->peek(job)) {
        if (m_ex_active)
            break;   // one exchange at a time; the next job (an exchange or not) and the ones behind it wait in the queue, in order
        m_jobs->discard_front();
        if (job.exchange)
            begin_exchange(job, counter);
        else
            handle_job(job, counter);
    }
    return ErrorOr<void>();
}

}  // namespace modem

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/rx_stage.h"

#include <cstring>
#include <utility>

#include "base/check.h"
#include "base/error_or.h"
#include "base/seqlock_cell.h"
#include "base/string.h"
#include "frame/header.h"
#include "rx/power_edges.h"
#include "rx/refine.h"
#include "transceiver/ack_request_queue.h"
#include "transceiver/burst_report.h"
#include "transceiver/decode_queue.h"
#include "transceiver/event_queue.h"
#include "transceiver/own_tx_mark.h"
#include "transceiver/own_tx_mark_queue.h"
#include "transceiver/received_ack.h"
#include "transceiver/received_ack_queue.h"

namespace modem {

int64_t rx_y_cap_for(const RxConfig& config, int64_t longest_burst_core) {
    const int64_t kept = 4 * RX_KEEP_Z;
    const int64_t burst = longest_burst_core + (BURST_BUF_SAMPLES - 3 * RX_CORE_RATE);
    const int64_t block_core = (static_cast<int64_t>(config.block) * RX_CORE_RATE + config.device_rate - 1) / config.device_rate;
    const int64_t scan = static_cast<int64_t>(config.scan_ms * 0.001 * static_cast<double>(RX_CORE_RATE)) + 4 * RX_LOOK_Z + 2 * block_core;
    const int64_t lag = static_cast<int64_t>(RX_LAG_CAP_S * static_cast<double>(RX_CORE_RATE));
    const int64_t content = static_cast<int64_t>(static_cast<double>(kept + burst + scan + lag) * RX_Y_CAP_MARGIN);
    return content + RX_COMPACT_SLACK + 4 * static_cast<int64_t>(config.block);
}

namespace {
typedef std::complex<float> Cf;

int64_t min_n0(const SearchCandidate& c) {
    int64_t m = c.cells[0].n0;
    for (int32_t i = 1; i < c.n_cells; i++)
        m = m < c.cells[i].n0 ? m : c.cells[i].n0;
    return m;
}

int64_t max_n0(const SearchCandidate& c) {
    int64_t m = c.cells[0].n0;
    for (int32_t i = 1; i < c.n_cells; i++)
        m = m > c.cells[i].n0 ? m : c.cells[i].n0;
    return m;
}
}  // namespace

RxStage::RxStage(const RxConfig& config, NonNull<EventQueue> events, NonNull<AckRequestQueue> ack_requests, Nullable<DecodeQueue> decode_queue, RateAdapter&& adapter, DcRemover&& dc,
                 Blanker&& blanker, FusedFilter&& filter, IdleSearch&& idle, Demodulator&& demod, Buffer<Cf>&& y, Buffer<Cf>&& z, Buffer<Cf>&& ad_out, Buffer<BlankEvent>&& ev,
                 Buffer<int64_t>&& edges, ResultSlots&& slots, int32_t scan_z, int32_t win_w)
    : m_cfg(config), m_events(events), m_ack_requests(ack_requests), m_decode_queue(decode_queue), m_adapter(std::move(adapter)), m_dc(std::move(dc)), m_blanker(std::move(blanker)),
      m_filter(std::move(filter)), m_idle(std::move(idle)), m_demod(std::move(demod)), m_y(std::move(y)), m_z(std::move(z)), m_ad_out(std::move(ad_out)), m_ev(std::move(ev)),
      m_edges(std::move(edges)), m_slots(std::move(slots)), m_pend(), m_n_pend(0), m_y_count(0), m_z_count(0), m_scan_a(0), m_yf_count(0), m_busy_end(0), m_last_done_n0(0),
      m_scan_z(scan_z), m_win_w(win_w), m_measuring(false), m_st(), m_y_base(0), m_z_base(0), m_ad_count(0), m_dc_on(config.dc_remove), m_counter(), m_cpu_clock(nullptr),
      m_wall_clock(nullptr) {}

RxStage::RxStage(RxStage&&) = default;

ErrorOr<RxStage> RxStage::create(const RxConfig& config, Nullable<DecodeQueue> decode_queue, NonNull<EventQueue> events, NonNull<AckRequestQueue> ack_requests) {
    if (config.block < 64 || config.block > 65536)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("rx stage: block %d outside 64 .. 65536", config.block)};
    if (!(config.scan_ms >= 1.0 && config.scan_ms <= 1000.0))
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("rx stage: scan period %.3f ms outside 1 .. 1000", config.scan_ms)};
    if (config.worker_decode && decode_queue.is_null())
        return Error{ErrorCode::CALL_ORDER, String::format("rx stage: worker_decode needs a decode queue")};
    const int32_t win_w = edge_window_length(8.0);
    const int32_t scan_z = static_cast<int32_t>(config.scan_ms * 1e-3 * 56600.0);
    RateAdapter adapter = TRY(RateAdapter::create(config.device_rate, config.block));
    DcRemover dc = TRY(DcRemover::create());
    Blanker blanker = TRY(Blanker::create(BLANKER_CHANNEL_OFFSET_HZ));
    FusedFilter filter = TRY(FusedFilter::create(16384));
    IdleSearch idle = TRY(IdleSearch::create(scan_z + 2 * win_w + 64, config.gate));
    // worker mode: the stage's instance only probes (header, burst end), never decodes a payload of any size
    Demodulator demod = TRY(config.worker_decode ? Demodulator::create(4096) : Demodulator::create());
    demod.set_v3b(config.v3b);
    demod.set_dc_fit(config.dc_fit);
    Buffer<Cf> y = TRY(Buffer<Cf>::create(config.y_cap));
    Buffer<Cf> z = TRY(Buffer<Cf>::create(fused_length(static_cast<int32_t>(config.y_cap)) + 64));
    Buffer<Cf> ad_out = TRY(Buffer<Cf>::create(config.block * 2 + 16));
    Buffer<BlankEvent> ev = TRY(Buffer<BlankEvent>::create(blanker_event_capacity(config.block * 2 + 16)));
    Buffer<int64_t> edges = TRY(Buffer<int64_t>::create((scan_z + 2 * win_w) / (win_w + 1) + 16));
    ResultSlots slots = TRY(ResultSlots::create(config.result_slots));
    if (adapter.block_capacity(config.block) > ad_out.size())
        return Error{ErrorCode::SIZE_MISMATCH, String::format("rx stage: adapter output capacity")};
    // the page faults do not belong in a timed loop
    for (ptrdiff_t i = 0; i < y.size(); i++)
        y[i] = Cf(0.0f, 0.0f);
    for (ptrdiff_t i = 0; i < z.size(); i++)
        z[i] = Cf(0.0f, 0.0f);
    idle.reset_counters();
    return RxStage(config, events, ack_requests, decode_queue, std::move(adapter), std::move(dc), std::move(blanker), std::move(filter), std::move(idle), std::move(demod), std::move(y),
                   std::move(z), std::move(ad_out), std::move(ev), std::move(edges), std::move(slots), scan_z, win_w);
}

void RxStage::set_clock(RxClock cpu, RxClock wall) {
    m_cpu_clock = cpu;
    m_wall_clock = wall;
}

void RxStage::add_cpu(int32_t category, uint64_t t0, uint64_t t1) {
    const double dt = static_cast<double>(t1 - t0) * 1e-9;
    if (m_measuring) {
        m_st.cpu[category] += dt;
        m_st.calls[category]++;
    }
    if (dt > m_st.max_call[category])
        m_st.max_call[category] = dt;
}

// task 0092 A (a): a range the chain knows a burst covers (the DC estimate skips it)
void RxStage::dc_exclude(int64_t lo, int64_t hi) {
    if (m_dc_on)
        m_dc.exclude(lo, hi);
}

void RxStage::dc_note_burst(const BurstResult& r) {
    dc_exclude(r.start - DC_GUARD, r.start + (r.header_ok ? r.burst_samples : static_cast<int64_t>(DC_EDGE_HOLD)) + DC_GUARD);
}

// the frontier of the DC estimate: no edge before 4 (scan_a + W) is still unknown, and no pending candidate's samples are passed
void RxStage::dc_commit() {
    if (!m_dc_on)
        return;
    int64_t frontier = 4 * (m_scan_a + m_win_w) - DC_GUARD;
    for (int32_t i = 0; i < m_n_pend; i++) {
        const int64_t lo = min_n0(m_pend[i].cand) - REFINE_WINDOW_BEFORE - DC_GUARD;
        frontier = frontier < lo ? frontier : lo;
    }
    m_dc.commit(frontier);
}

void RxStage::drop_pending(int32_t i) {
    for (int32_t j = i; j + 1 < m_n_pend; j++)
        m_pend[j] = m_pend[j + 1];
    m_n_pend--;
}

void RxStage::post_status(StatusCode code, int64_t value) {
    Event event{};
    event.kind = EventKind::STATUS;
    event.producer = Producer::RX_STAGE;
    event.sample = m_counter;
    event.status.code = code;
    event.status.value = value;
    m_events->post(Producer::RX_STAGE, event);
}

// The event of a final result; the user bytes of a decoded payload go into a result slot of the stage (the reader of the event releases it).
void RxStage::post_burst_event(const BurstResult& r, Nullable<const Demodulator> dm) {
    Event event{};
    event.kind = EventKind::BURST_RECEIVED;
    event.producer = Producer::RX_STAGE;
    event.sample = m_counter;
    event.burst = make_burst_event(r, m_counter);
    if (!dm.is_null() && r.status == DemodStatus::PAYLOAD_DECODED && r.user_bytes > 0) {
        const int32_t n = r.user_bytes < MAX_USER_BYTES ? r.user_bytes : MAX_USER_BYTES;
        const int32_t slot = m_slots.acquire();
        if (slot >= 0) {
            memcpy(m_slots.writable(slot).data(), dm.get()->user().data(), static_cast<size_t>(n));
            m_slots.publish(slot);
            event.burst.n_user = n;
            event.burst.slot = slot;
        } else {
            m_st.result_slots_full++;
            post_status(StatusCode::RESULT_SLOTS_FULL, m_st.result_slots_full);
        }
    }
    m_events->post(Producer::RX_STAGE, event);
}

void RxStage::post_ack_request(const BurstResult& r, Nullable<const Demodulator> dm) {
    if (!is_ack_candidate(r))
        return;
    AckRequest request{};
    request.candidate = make_ack_candidate(r, dm.is_null() ? Span<const uint8_t>() : dm.get()->user(), m_adapter.device_position(CoreSample(r.start + r.burst_samples)));
    request.ready = m_counter;
    if (m_ack_requests->push(request)) {
        m_st.ack_requests_posted++;
    } else {
        m_st.ack_requests_dropped++;
        post_status(StatusCode::ACK_REQUEST_QUEUE_FULL, m_st.ack_requests_dropped);
    }
}

// An ACK burst (good header CRC, type ACK) for the exchange of the TX path, with its end on the device clock (the same conversion as AckCandidate::burst_end).
void RxStage::post_received_ack(const BurstResult& r) {
    if (m_received_acks.is_null() || !r.header_ok || !r.header.crc_ok || r.header.type != TYPE_ACK)
        return;
    ReceivedAck ack{};
    ack.header = r.header;
    ack.end = m_adapter.device_position(CoreSample(r.start + r.burst_samples));
    if (m_received_acks.get()->push(ack))
        m_st.received_acks_posted++;
    else
        m_st.received_acks_dropped++;
}

void RxStage::result(const Demodulator& dm, const BurstResult& r) {
    post_burst_event(r, NonNull<const Demodulator>(dm));
    post_ack_request(r, NonNull<const Demodulator>(dm));
    post_received_ack(r);
}

void RxStage::set_exchange_links(NonNull<ReceivedAckQueue> acks, NonNull<OwnTxMarkQueue> marks, NonNull<SeqlockCell<DeviceSample>> frontier) {
    m_received_acks = acks;
    m_marks = marks;
    m_frontier = frontier;
}

// The marks of the TX path (before any sample of the block is processed: the TX path posts a mark before it places the burst, so it is always here first).
void RxStage::take_marks() {
    if (m_marks.is_null())
        return;
    OwnTxMark mark;
    while (m_marks.get()->pop(mark)) {
        m_st.own_marks++;
        if (mark.from < m_prev_counter)
            m_st.own_marks_late++;
        const int64_t from = m_adapter.core_position(mark.from).index();
        const int64_t to = m_adapter.core_position(mark.to).index();
        if (m_n_own == MAX_OWN_SPANS) {   // the oldest one goes: every later edge is behind it in a stream that is processed in order, in practice
            m_st.own_marks_overflow++;
            for (int32_t i = 0; i + 1 < m_n_own; i++)
                m_own[i] = m_own[i + 1];
            m_n_own--;
        }
        m_own[m_n_own].lo = from - REFINE_WINDOW_BEFORE;
        m_own[m_n_own].hi = to;
        m_n_own++;
        if (m_cfg.own_tx_dc_exclude)
            dc_exclude(from - DC_GUARD, to + DC_GUARD);
    }
}

bool RxStage::in_own_span(int64_t edge) const {
    for (int32_t i = 0; i < m_n_own; i++)
        if (edge >= m_own[i].lo && edge < m_own[i].hi)
            return true;
    return false;
}

// See the header: the device sample up to which no ACK is still to come. Monotone (the minimum can move back only by a candidate that starts earlier than the
// frontier, which the rule of the edge window excludes; the maximum with the last value keeps it a frontier).
void RxStage::publish_frontier() {
    if (m_frontier.is_null())
        return;
    int64_t core = 4 * (m_scan_a + m_win_w);
    if (core > m_y_count)   // before the first scan (the edge window of the stream start) the frontier cannot be beyond the stream
        core = m_y_count;
    for (int32_t i = 0; i < m_n_pend; i++) {
        if (m_pend[i].stage != 0)
            continue;
        const int64_t lo = min_n0(m_pend[i].cand) - REFINE_WINDOW_BEFORE;
        core = core < lo ? core : lo;
    }
    const DeviceSample frontier = m_adapter.device_position(CoreSample(core));
    if (frontier > m_frontier_pub) {
        m_frontier_pub = frontier;
        m_frontier.get()->publish(frontier);
    }
}

void RxStage::unfinished(const BurstResult& r) {
    post_burst_event(r, Nullable<const Demodulator>());
    post_ack_request(r, Nullable<const Demodulator>());
}

// RX thread, burst complete in the stream (y_count >= p.need): copy the samples the decoder reads into a free slot and queue it
void RxStage::push_burst(const Pending& p) {
    const NonNull<DecodeQueue> queue = m_decode_queue.get();
    const uint64_t a = clock_cpu();
    // the demodulator reads [n0 - REFINE_WINDOW_BEFORE, ...) in refine and [start - RX_PAD, burst end + RX_PAD] in the stages; 64 samples of margin below
    int64_t lo = min_n0(p.cand) - REFINE_WINDOW_BEFORE;
    if (p.probe_start - RX_PAD < lo)
        lo = p.probe_start - RX_PAD;
    lo -= 64;
    if (lo < 0)
        lo = 0;
    if (lo < m_y_base)
        lo = m_y_base;   // compact() keeps everything a pending candidate reads (KEEP margins); a stage that was compacted further cannot copy what is gone
    const int64_t hi = p.need;
    const int64_t n = hi - lo;
    if (n > queue->slot_capacity() || n <= 0) {
        m_st.burst_too_big++;
        return;
    }
    bool dropped = false;
    const int32_t slot = queue->begin_push(dropped);
    if (dropped) {
        m_st.burst_dropped_busy++;
        post_status(StatusCode::BURST_DROPPED_BUSY, m_st.burst_dropped_busy);
    }
    memcpy(static_cast<void*>(queue->slot_samples(slot).data()), static_cast<const void*>(m_y.data() + (lo - m_y_base)), static_cast<size_t>(n) * sizeof(Cf));
    DecodeJob job{};
    job.candidate = p.cand;
    job.first = lo;
    job.count = n;
    job.ready = m_counter;
    job.pushed_stamp = m_wall_clock == nullptr ? 0 : m_wall_clock();
    queue->commit_push(slot, job);
    const int32_t waiting = queue->waiting();
    if (waiting > m_st.queue_max_waiting)
        m_st.queue_max_waiting = waiting;
    add_cpu(C_COPY, a, clock_cpu());
}

// one call of the demodulator on the stream so far, timed; the result is final when the burst is complete or the burst has no payload.
// Worker mode: the call on this thread is only the header probe (small instance, answers header and burst end), the burst is then queued for the worker.
void RxStage::decode_service() {
    const bool worker = m_cfg.worker_decode;
    int32_t i = 0;
    while (i < m_n_pend) {
        const NonNull<Pending> p(m_pend[i]);
        if (m_y_count < p->need)
            break;   // later candidates are later in time
        if (worker && p->stage == 1) {   // the whole burst is in the stream: queue it
            push_burst(p.ref());
            m_last_done_n0 = p->last_n0;
            drop_pending(i);
            continue;
        }
        const uint64_t c0 = clock_cpu();
        auto r_or = m_demod.demodulate(Span<const Cf>(m_y.data(), static_cast<ptrdiff_t>(m_y_count - m_y_base)), m_y_base, p->cand);
        const uint64_t c1 = clock_cpu();
        if (r_or.is_error()) {
            Event event{};
            event.kind = EventKind::ERROR;
            event.producer = Producer::RX_STAGE;
            event.sample = m_counter;
            event.error.code = r_or.error().code();
            event.error.origin = Producer::RX_STAGE;
            event.error.value = p->cand.edge;
            m_events->post(Producer::RX_STAGE, event);
            add_cpu(C_DEMOD_FAIL, c0, c1);
            m_st.other_status++;
            drop_pending(i);
            continue;
        }
        const BurstResult r = r_or.release_value();
        if (r.status != DemodStatus::NO_HEADER)
            dc_note_burst(r);   // task 0092 A (a): every burst whose header stage ran (r.start is the refined start)
        if (worker && r.header_ok && r.has_payload && (r.status == DemodStatus::PAYLOAD_TRUNCATED || r.status == DemodStatus::PAYLOAD_TOO_LONG)) {
            add_cpu(C_PROBE, c0, c1);   // header known, burst end known: the payload is the worker's
            m_st.probes++;
            m_busy_end = r.start + r.burst_samples;
            p->probe_start = r.start;
            p->stage = 1;
            p->need = burst_read_end(r);
            if (m_y_count >= p->need)
                continue;   // the whole burst is already in the stream: queue it now
            i++;
            continue;
        }
        switch (r.status) {
            case DemodStatus::HEADER_ONLY:
                add_cpu(C_DEMOD_ACK, c0, c1);
                m_busy_end = r.start + r.burst_samples;
                m_last_done_n0 = p->last_n0;
                result(m_demod, r);
                drop_pending(i);
                break;
            case DemodStatus::PAYLOAD_DECODED:   // single-thread mode, or worker mode and a burst so short that the small probe instance decodes it whole (payload segment <= 4096 samples)
                add_cpu(C_DEMOD_DATA, c0, c1);
                if (worker)
                    m_st.probe_decoded++;
                m_busy_end = r.start + r.burst_samples;
                m_last_done_n0 = p->last_n0;
                result(m_demod, r);
                drop_pending(i);
                break;
            case DemodStatus::PAYLOAD_TRUNCATED:
                add_cpu(C_PROBE, c0, c1);
                m_st.probes++;
                m_busy_end = r.start + r.burst_samples;
                p->need = burst_read_end(r);
                if (p->stage == 1) {
                    p->need = m_y_count + 4096;   // the burst end was estimated too early: the next block
                    m_st.truncated_retries++;
                }
                p->stage = 1;
                if (m_y_count >= p->need)
                    continue;   // the whole burst is already in the stream (the thread is behind): decode now, same candidate
                i++;
                break;
            case DemodStatus::NO_HEADER:
                add_cpu(C_DEMOD_FAIL, c0, c1);
                if (m_y_count < p->last_n0 + 4 * RX_HDR_SAMPLES && p->stage == 0) {
                    p->need = m_y_count + 4096;
                    m_st.no_header_retries++;
                    i++;
                } else {
                    m_st.other_status++;
                    drop_pending(i);
                }
                break;
            case DemodStatus::HEADER_FAILED:
                add_cpu(C_DEMOD_FAIL, c0, c1);
                m_st.header_failed++;
                unfinished(r);
                drop_pending(i);
                break;
            case DemodStatus::PAYLOAD_TOO_LONG:            // single-thread mode, or a burst longer than the worker instance
            case DemodStatus::PAYLOAD_BAD_FIELDS:
            case DemodStatus::HEADER_EQ_NOT_TRAINABLE:     // task 0089 A.3: the five causes of the former HEADER_ / PAYLOAD_NOT_DECODABLE, listed so that
            case DemodStatus::HEADER_POSITIONS_OUTSIDE:    // a new status value must be placed here (the event carries the value itself)
            case DemodStatus::PAYLOAD_EQ_NOT_TRAINABLE:
            case DemodStatus::PAYLOAD_CLOCK_NOT_ESTIMABLE:
            case DemodStatus::PAYLOAD_POSITIONS_OUTSIDE:
                add_cpu(C_DEMOD_FAIL, c0, c1);
                m_st.other_status++;
                unfinished(r);
                drop_pending(i);
                break;
        }
    }
}

void RxStage::add_candidate(const SearchCandidate& c) {
    const int64_t n0 = max_n0(c);
    dc_exclude(min_n0(c) - REFINE_WINDOW_BEFORE - DC_GUARD, n0 + RX_HDR_SAMPLES + RX_PAD);   // task 0092 A (a)
    if (m_n_pend > 0) {   // merge rule of detect() against the last pending candidate (the Pending entries are not a contiguous SearchCandidate list: a two-entry list is built)
        const NonNull<Pending> last(m_pend[m_n_pend - 1]);
        if (last->stage == 0) {
            SearchCandidate list[2];
            list[0] = last->cand;
            list[1] = c;
            const int32_t n = BurstSearch::merge_candidate(Span<SearchCandidate>(list, 2), 1, c);
            if (n == 1) {   // replaced the last entry
                last->cand = list[0];
                last->last_n0 = max_n0(last->cand);
                last->need = last->last_n0 + RX_HDR_SAMPLES + RX_PAD;
                return;
            }
        }
    }
    if (m_last_done_n0 > 0 && n0 > m_last_done_n0 - SEARCH_MERGE_DISTANCE && n0 < m_last_done_n0 + SEARCH_MERGE_DISTANCE)
        return;   // the same burst again
    if (m_n_pend == RX_MAX_PENDING) {
        m_st.dropped_pending++;
        drop_pending(0);
    }
    const NonNull<Pending> p(m_pend[m_n_pend++]);
    p->cand = c;
    p->stage = 0;
    p->last_n0 = n0;
    p->need = n0 + RX_HDR_SAMPLES + RX_PAD;
    m_st.candidates++;
}

// the idle chain on the z windows that are complete: edges -> ranking -> gate -> search -> candidate (rule 1: one edge per call)
ErrorOr<void> RxStage::scan_service() {
    const int32_t w = m_win_w, s = m_scan_z;
    while (m_z_count >= m_scan_a + s + 2 * w + RX_LOOK_Z) {
        uint64_t a = clock_cpu();
        auto ne = TRY(m_idle.search().window_edges(Span<const Cf>(m_z.data() + (m_scan_a - m_z_base), s + 2 * w), m_scan_a, m_edges.span()));
        add_cpu(C_EDGES, a, clock_cpu());
        const Span<const Cf> zall(m_z.data(), static_cast<ptrdiff_t>(m_z_count - m_z_base));
        for (int32_t k = 0; k < ne.count; k++) {
            const int64_t edge = m_edges[k];
            const int64_t rel = edge / 4 - m_scan_a;
            if (rel < w || rel >= w + s)
                continue;   // owned by the neighbouring window
            m_st.edges++;
            if (in_own_span(edge)) {   // task 0097 D.3: an edge in an own transmission (the header comment says what is blanked)
                m_st.edges_own++;
                continue;
            }
            dc_exclude(edge - DC_GUARD, edge + DC_EDGE_HOLD);   // task 0092 A (a): whatever the edge becomes
            if (edge < m_busy_end) {
                m_st.edges_skipped_busy++;
                continue;
            }
            Ranking rk;
            a = clock_cpu();
            const bool ranked = m_idle.search().rank_hypotheses(zall, m_z_base, edge / 4, rk);
            const uint64_t c = clock_cpu();
            if (!ranked) {
                add_cpu(C_RANKGATE, a, c);
                m_st.edges_unranked++;
                continue;
            }
            IdleEdgeInfo info;
            const bool passes = m_idle.gate_edge(zall, m_z_base, edge, rk, info);
            add_cpu(C_RANKGATE, a, clock_cpu());
            if (!passes) {
                m_st.gated++;
                continue;
            }
            SearchCandidate cand;
            memset(static_cast<void*>(&cand), 0, sizeof cand);
            cand.edge = edge;
            a = clock_cpu();
            auto found = m_idle.search().search_ranked(zall, m_z_base, edge, rk, cand.cell_span(), cand.n_cells);
            add_cpu(C_SEARCH, a, clock_cpu());
            m_st.searched++;
            if (found.is_error())
                return found.release_error();
            if (found.release_value() && cand.n_cells > 0 && cand.cells[0].rho >= SEARCH_COH_THRESHOLD)
                add_candidate(cand);
        }
        m_scan_a += s;
    }
    return {};
}

ErrorOr<void> RxStage::process_block(Span<const Cf> device_block, DeviceSample counter_after) {
    m_counter = counter_after;
    take_marks();
    uint64_t a = clock_cpu();
    const int32_t n_ad = TRY(m_adapter.advance(device_block, m_ad_out.span()));
    uint64_t b = clock_cpu();
    add_cpu(C_ADAPTER, a, b);
    if (m_dc_on)
        m_dc.subtract(Span<Cf>(m_ad_out.data(), n_ad), m_ad_count);   // task 0092 A (a): before the blanker
    m_ad_count += n_ad;
    const int64_t y_used = m_y_count - m_y_base;
    const BlankerOutput bo = TRY(m_blanker.advance(Span<const Cf>(m_ad_out.data(), n_ad), m_y.span().slice(y_used, m_y.size() - y_used), m_ev.span()));
    a = clock_cpu();
    add_cpu(C_BLANKER, b, a);
    if (m_dc_on)
        m_dc.accumulate(Span<const Cf>(m_y.data() + y_used, bo.samples), m_y_count);
    m_y_count += bo.samples;
    m_st.blanker_events += bo.events;
    const int32_t chunk = 16384;
    while (m_yf_count < m_y_count) {
        const int32_t len = static_cast<int32_t>(m_y_count - m_yf_count < chunk ? m_y_count - m_yf_count : chunk);
        const int32_t nz = TRY(m_filter.advance(Span<const Cf>(m_y.data() + (m_yf_count - m_y_base), len), m_z.span().slice(m_z_count - m_z_base, fused_block_capacity(len))));
        m_z_count += nz;
        m_yf_count += len;
    }
    b = clock_cpu();
    add_cpu(C_FILTER, a, b);
    TRY(scan_service());
    decode_service();
    dc_commit();
    {   // the own spans no later edge can reach are forgotten; the frontier is published after every ACK of this block is in the queue
        const int64_t first_edge = 4 * (m_scan_a + m_win_w);
        int32_t kept = 0;
        for (int32_t i = 0; i < m_n_own; i++)
            if (m_own[i].hi > first_edge)
                m_own[kept++] = m_own[i];
        m_n_own = kept;
    }
    publish_frontier();
    m_prev_counter = counter_after;
    if (m_cfg.compact && m_y_count - m_y_base > m_cfg.y_cap - 4 * m_cfg.block - RX_COMPACT_SLACK)
        compact();
    if (m_y_count - m_y_base > m_cfg.y_cap - 4 * m_cfg.block)
        return Error{ErrorCode::ABOVE_CAPACITY, String::format("rx stage: stream buffer full (compaction off or a candidate pins old samples)")};
    return {};
}

// Drops the samples no later call reads. Kept: z from RX_KEEP_Z before the scan window on, y from 4 x that and from the earliest sample a pending candidate's
// demodulate() can read (refine look-behind, RX_PAD, a margin). A test checks that a compacted run gives the same events as one without compaction.
void RxStage::compact() {
    int64_t keep_z = m_scan_a - RX_KEEP_Z;
    int64_t keep_y = 4 * keep_z;
    for (int32_t i = 0; i < m_n_pend; i++) {
        int64_t lo = min_n0(m_pend[i].cand);
        lo -= REFINE_WINDOW_BEFORE + RX_PAD + 8192;   // single-thread mode: the refined start lies near the cells (probe_start is a worker-mode field)
        keep_y = keep_y < lo ? keep_y : lo;
    }
    keep_z = keep_z < keep_y / 4 ? keep_z : keep_y / 4;
    keep_y = 4 * keep_z;
    if (keep_z <= m_z_base || keep_y <= m_y_base)
        return;
    const int64_t dy = keep_y - m_y_base, dz = keep_z - m_z_base;
    memmove(static_cast<void*>(m_y.data()), static_cast<const void*>(m_y.data() + dy), static_cast<size_t>(m_y_count - keep_y) * sizeof(Cf));
    memmove(static_cast<void*>(m_z.data()), static_cast<const void*>(m_z.data() + dz), static_cast<size_t>(m_z_count - keep_z) * sizeof(Cf));
    m_y_base = keep_y;
    m_z_base = keep_z;
}

}  // namespace modem

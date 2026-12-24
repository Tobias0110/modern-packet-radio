// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "exchange/exchange_sender.h"

#include <cstdint>

#include "base/check.h"
#include "base/closed_types.h"
#include "base/error_or.h"
#include "base/string.h"
#include "exchange/ack_decision.h"
#include "exchange/ack_timing.h"
#include "frame/header.h"
#include "frame/payload.h"
#include "modem_constants.h"

namespace modem {

namespace {

// n_user of a transmission of the codewords in `mask`: the full burst sends the job's user bytes, a repeat max(1, the sum of the sizes sent)
// (tnc/radio_ack.py run_exchange n_send; attempt_airtime)
int32_t user_bytes_of(const ExchangeJob& job, uint16_t mask) {
    int32_t sum = 0;
    for (int32_t c = 0; c < job.n_codewords; c++)
        if ((mask >> c) & 1)
            sum += job.codeword_bytes[c];
    return sum > 0 ? sum : 1;
}

uint16_t all_codewords_mask(int32_t n) { return static_cast<uint16_t>(n >= 16 ? 0xFFFFu : (1u << n) - 1u); }

int32_t count_bits(uint16_t mask) {
    int32_t n = 0;
    for (int32_t c = 0; c < 16; c++)
        n += (mask >> c) & 1;
    return n;
}

}  // namespace

const char* status_name(ExchangeStatus status) {
    switch (status) {
        case ExchangeStatus::ACKED: return "ACKED";
        case ExchangeStatus::SENT: return "SENT";
        case ExchangeStatus::GAVE_UP_MISSING: return "GAVE_UP_MISSING";
        case ExchangeStatus::GAVE_UP_NO_ACK: return "GAVE_UP_NO_ACK";
        case ExchangeStatus::GAVE_UP_ACK_LATE: return "GAVE_UP_ACK_LATE";
        case ExchangeStatus::UNREACHABLE_NO_ACK: return "UNREACHABLE_NO_ACK";
        case ExchangeStatus::UNREACHABLE_ACK_LATE: return "UNREACHABLE_ACK_LATE";
        case ExchangeStatus::CANCELLED: return "CANCELLED";
    }
    return "UNKNOWN";
}

bool status_succeeded(ExchangeStatus status) { return status == ExchangeStatus::ACKED || status == ExchangeStatus::SENT; }

ErrorOr<void> check_exchange_job(const ExchangeJob& job) {
    if (job.n_codewords < 0 || job.n_codewords > MAX_CODEWORDS)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("exchange job: %d codewords, 0 .. %d allowed", job.n_codewords, MAX_CODEWORDS)};
    if (job.probe != (job.n_codewords == 0))
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("exchange job: %d codewords for a %s (a probe has none, a data burst at least one)",
                                                                 job.n_codewords, job.probe ? "probe" : "data burst")};
    if (job.retry_max < 0)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("exchange job: retry limit %d is negative", job.retry_max)};
    if (job.probe_slack < DeviceSampleCount())
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("exchange job: probe slack %lld samples is negative", static_cast<long long>(job.probe_slack.count()))};
    if (job.ack_requested && job.peer == AddressHash(BROADCAST))
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("exchange job: an ACK is requested from the broadcast address")};
    if (job.probe)
        return {};
    if (job.mode >= N_MODES || job.rate >= PAYLOAD_RATES_COUNT)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("exchange job: mode %u, rate %u: ladder modes 0 .. %d, rates 0 .. %d",
                                                                 static_cast<unsigned>(job.mode), static_cast<unsigned>(job.rate), N_MODES - 1,
                                                                 static_cast<int>(PAYLOAD_RATES_COUNT) - 1)};
    int32_t total = 0;
    for (int32_t c = 0; c < job.n_codewords; c++) {
        if (job.codeword_bytes[c] < 1 || job.codeword_bytes[c] > MAX_USER_BYTES)
            return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("exchange job: codeword %d has %d user bytes", c, job.codeword_bytes[c])};
        total += job.codeword_bytes[c];
    }
    if (total > MAX_USER_BYTES)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("exchange job: %d user bytes, at most %d", total, MAX_USER_BYTES)};
    return {};
}

ExchangeSender::ExchangeSender()
    : m_state(State::IDLE), m_job{}, m_settings{}, m_ack_requested(false), m_attempts(0), m_pending_mask(0), m_sent_mask(0), m_deadline(), m_action{},
      m_outcome{}, m_ignored_acks(0) {}

ExchangeAction ExchangeSender::unchanged() const {
    ExchangeAction a = m_action;
    a.is_new = false;
    return a;
}

DeviceSampleCount ExchangeSender::half_turnaround() const { return DeviceSampleCount((m_settings.turnaround.count() + 1) / 2); }

ErrorOr<ExchangeAction> ExchangeSender::start(const ExchangeJob& job, DeviceSample not_before, const Settings& settings) {
    MODULE_ASSERT(!active(), "ExchangeSender::start while an exchange is active");
    TRY(check_exchange_job(job));
    TRY(check_settings(settings));
    m_job = job;
    m_settings = settings;
    m_ack_requested = job.ack_requested || job.probe;
    m_attempts = 0;
    m_pending_mask = all_codewords_mask(job.n_codewords);
    m_sent_mask = 0;
    m_outcome = ExchangeOutcome{};
    m_outcome.sinr_code = 255;
    return transmit_action(not_before);
}

// TxExchange.next_codewords: the pending codewords are the next transmission
ExchangeAction ExchangeSender::transmit_action(DeviceSample not_before) {
    m_sent_mask = m_pending_mask;
    m_outcome.transmissions++;
    ExchangeAction a{};
    a.step = ExchangeStep::TRANSMIT;
    a.is_new = true;
    a.at = not_before;
    a.codeword_mask = m_sent_mask;
    a.n_codewords = count_bits(m_sent_mask);
    if (!m_job.probe) {
        a.n_user_bytes = user_bytes_of(m_job, m_sent_mask);
        auto length = payload_length(a.n_user_bytes);
        if (length.is_error())
            fatal("ExchangeSender: payload_length of a checked job failed");   // check_exchange_job bounded the total
        a.header_length = length.value();
    }
    m_state = State::TRANSMIT_DUE;
    m_action = a;
    return a;
}

ExchangeAction ExchangeSender::done(ExchangeStatus status, DeviceSample free_at) {
    m_outcome.status = status;
    m_outcome.confirmed_mask = m_job.ack_requested ? static_cast<uint16_t>(all_codewords_mask(m_job.n_codewords) & ~m_pending_mask) : 0;
    m_outcome.free_at = free_at;
    m_state = State::DONE;
    ExchangeAction a{};
    a.step = ExchangeStep::DONE;
    a.is_new = true;
    a.at = free_at;
    a.status = status;
    m_action = a;
    return a;
}

// TxExchange._failed (attempts + 1; above retry_max: gave up), with the time of the repeat from run_exchange
ExchangeAction ExchangeSender::fail(ExchangeStatus give_up_status, DeviceSample next_not_before) {
    m_attempts++;
    if (m_attempts > m_job.retry_max)
        return done(give_up_status, next_not_before);
    return transmit_action(next_not_before);
}

ExchangeAction ExchangeSender::on_transmitted(DeviceSample burst_end) {
    MODULE_ASSERT(m_state == State::TRANSMIT_DUE, "ExchangeSender::on_transmitted without a transmission due");
    if (!m_ack_requested)
        return done(ExchangeStatus::SENT, burst_end + half_turnaround());   // TxExchange.on_sent_without_ack; run_exchange t_end = t + ta_s / 2
    Header h = header_defaults();   // what the time-out reads of the burst: mode, rate and length (a probe is header-only: no decode term)
    h.mode = m_job.probe ? static_cast<uint8_t>(NO_PAYLOAD) : m_job.mode;
    h.rate = m_job.rate;
    h.length = static_cast<uint16_t>(m_action.header_length);
    m_deadline = burst_end + late_ack_bound(h, m_settings);
    m_state = State::WAITING;
    ExchangeAction a{};
    a.step = ExchangeStep::WAIT_ACK;
    a.is_new = true;
    a.at = m_deadline;
    m_action = a;
    return a;
}

ExchangeAction ExchangeSender::on_ack(const Header& ack, DeviceSample ack_end) {
    bool ours = m_state == State::WAITING && ack.crc_ok && ack.type == TYPE_ACK && ack.dest == m_job.sender && ack.seq == m_job.seq;
    if (ours) {
        const SourceAddress source = source_address(ack);
        ours = source.succeeded() && source.hash == m_job.peer;
    }
    if (!ours) {
        m_ignored_acks++;
        return unchanged();
    }
    const DeviceSampleCount slack = m_job.probe ? m_job.probe_slack : DeviceSampleCount();
    const bool probe = m_job.probe;
    if (ack_end > m_deadline) {   // run_exchange: ta / 2 + extra + ACK later than the time-out = lost ACK; the sender waits out the slot
        m_outcome.late_acks++;
        return fail(probe ? ExchangeStatus::UNREACHABLE_ACK_LATE : ExchangeStatus::GAVE_UP_ACK_LATE, m_deadline + slack);
    }
    m_outcome.sinr_code = ack.sinr;
    // TxExchange.on_ack: the j-th codeword sent is confirmed by bit j
    uint16_t still_pending = 0;
    int32_t j = 0;
    for (int32_t c = 0; c < m_job.n_codewords; c++) {
        if (((m_sent_mask >> c) & 1) == 0)
            continue;
        if (((ack.ack >> j) & 1) == 0)
            still_pending = static_cast<uint16_t>(still_pending | (1u << c));
        j++;
    }
    m_pending_mask = still_pending;
    const DeviceSample next = ack_end + half_turnaround() + slack;
    if (m_pending_mask == 0)
        return done(ExchangeStatus::ACKED, next);
    return fail(ExchangeStatus::GAVE_UP_MISSING, next);
}

ExchangeAction ExchangeSender::on_frontier(DeviceSample frontier) {
    if (m_state != State::WAITING || !(frontier > m_deadline))
        return unchanged();
    const DeviceSampleCount slack = m_job.probe ? m_job.probe_slack : DeviceSampleCount();
    return fail(m_job.probe ? ExchangeStatus::UNREACHABLE_NO_ACK : ExchangeStatus::GAVE_UP_NO_ACK, m_deadline + slack);   // TxExchange.on_timeout
}

ExchangeAction ExchangeSender::cancel(DeviceSample now) {
    if (!active())
        return unchanged();
    return done(ExchangeStatus::CANCELLED, now);
}

}  // namespace modem

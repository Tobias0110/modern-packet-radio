// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The sender's side of one exchange (step 2 of the cut, design note docs/cpp-port/design-note-receiver-ack-20261212.md; design part 7; task 0097 D.1):
// the C++ form of tnc/radio_ack.py TxExchange and the sender half of run_exchange. One job (a data burst with its codewords, or a header-only probe)
// is carried out inside the turn-around: first transmission, the wait for the ACK, the repeat of the codewords the ACK reports missing, the repeat of
// everything when the header or the ACK is lost, the end after retry_max repeats. Python keeps deciding what is sent and when an exchange may start
// (start() takes the earliest start sample); a probe and the data burst that follows it are two jobs (tnc/radiolink.py _exchange runs
// run_exchange once per burst, the probe is its own burst), chained by the caller without a new listen-before-talk.
// Pure state machine: no thread, no clock, no allocation, no virtual call. Time is the device sample counter (stream time): the caller tells it where
// its own burst ended (on_transmitted), where a received ACK ended (on_ack) and how far the stream is complete (on_frontier). Every call returns the
// next action; the caller (TxPath) carries it out. Nothing here reads a clock or the RX chain.
// Time-out (decision of 2026-11-26: in stream time): the ACK slot of a transmission ends at burst end + late_ack_bound of ITS header (tnc/hwprofile.py
// HwProfile.ack_timeout_for with the n_user of that transmission, ack_timing.h); an ACK that ENDS after it is lost (tnc/radio_ack.py run_exchange,
// "late_acks"): the same path as no ACK. The ACK slot is judged against the frontier (on_frontier): the stream position up to which every received
// burst is decoded and delivered, so that an ACK that ended inside the slot but is decoded later is not timed out by mistake (the caller's frontier is
// its RX position minus the longest detection lag; stated in the review package).
// Times of the repeats follow run_exchange: after an ACK, burst end + TA + ACK-slot extra + ACK = ACK end + TA / 2 (rounded up); after a time-out,
// burst end + the bound; a header-only probe adds job.probe_slack on both paths. Air data (an ACK that is not ours, a late one) never aborts: it is
// ignored and counted, or it is the late path. Calling an event in a state where the caller cannot be (on_transmitted without a transmission due)
// is a programming error (MODULE_ASSERT).
// Detection (task 0097 D.5): on_frontier takes the position the caller judges the time-out against. TxPath passes the burst-START frontier plus (ACK air time - ACK_END_TOLERANCE),
// because an ACK that ends in time started that early: only the moment the time-out is DETECTED moves earlier; the bound, the margin and the repeat's start (at the bound) do not change.
// Order rule for the caller (TxPath): deliver every received ACK record that is already queued (on_ack) BEFORE calling on_frontier with a position past
// the bound. An ACK that ends after the bound can only be decoded once the stream is past the bound; if the frontier is applied first, the time-out
// fires, the repeat is scheduled, and the late ACK that follows is ignored and counted (ignored_acks), so GAVE_UP_ACK_LATE and late_acks would never
// occur. With the right order a late ACK is seen as late (the same repeat time, the cause recorded).
#ifndef MODEM_EXCHANGE_EXCHANGE_SENDER_H
#define MODEM_EXCHANGE_EXCHANGE_SENDER_H

#include <cstdint>

#include "base/closed_types.h"
#include "exchange/settings.h"
#include "forward.h"
#include "modem_constants.h"

namespace modem {

// The outcome of an exchange, one value per cause (style guide 4.4; Python status in brackets). Success (status_succeeded): ACKED, SENT.
enum class ExchangeStatus : uint8_t {
    ACKED,                  // every codeword confirmed (acked)
    SENT,                   // no ACK requested: one transmission (sent)
    GAVE_UP_MISSING,        // retry limit reached, the last ACK reported codewords missing (gave_up)
    GAVE_UP_NO_ACK,         // retry limit reached, the last ACK slot passed without an ACK: header or ACK lost (gave_up)
    GAVE_UP_ACK_LATE,       // retry limit reached, the last ACK ended after the time-out (gave_up)
    UNREACHABLE_NO_ACK,     // probe: no ACK in any of its tries (unreachable)
    UNREACHABLE_ACK_LATE,   // probe: the last ACK ended after the time-out (unreachable)
    CANCELLED,              // cancel(): the caller ended the exchange (shutdown, a job not started); not in Python
};
const char* status_name(ExchangeStatus status);
bool status_succeeded(ExchangeStatus status);

// What the caller does next.
enum class ExchangeStep : uint8_t {
    TRANSMIT,   // transmit the burst described by the action, its first sample at or after `at`; then call on_transmitted
    WAIT_ACK,   // nothing to send: wait for on_ack; no ACK ending after `at` counts (call on_frontier with the stream position as it advances)
    DONE,       // the exchange is over: `status`; the channel is the exchange's until `at` (Python t_end)
};

struct ExchangeAction {
    ExchangeStep step;
    bool is_new;                    // false: the event changed nothing (an ACK that is not ours, the frontier inside the slot); this is the current action again and must not be carried out twice
    DeviceSample at;                // TRANSMIT: earliest first sample; WAIT_ACK: the end of the ACK slot (the late bound); DONE: the channel is free from here
    uint16_t codeword_mask;         // TRANSMIT: bit c = codeword c of the job (indices into the original burst, ascending, like TxExchange.next_codewords)
    int32_t n_codewords;            // TRANSMIT: number of bits in codeword_mask
    int32_t n_user_bytes;           // TRANSMIT: user bytes of this transmission (the codewords' bytes, at least 1; run_exchange n_send); 0 for a probe
    int32_t header_length;          // TRANSMIT: the header's length field of this transmission (payload_length(n_user_bytes)); 0 for a probe
    ExchangeStatus status;          // DONE
};

// One burst job of Python (design note 3.3: codewords, mode and rate, destination, sequence number, ACK wanted, retry limit, probe or not).
struct ExchangeJob {
    uint16_t seq;                           // the sequence number of the burst; the ACK carries it, repeats reuse it
    AddressHash sender;                     // frame_v1.address_hash of the full call the burst is sent under: the destination of the ACK we wait for
    AddressHash peer;                       // destination hash of the burst: the ACK's source hash is the same value (the call that was addressed)
    uint8_t mode;                           // ladder mode of the data burst (the decode time of the time-out); ignored for a probe
    uint8_t rate;                           // payload symbol-rate index 0 / 1 / 2
    bool probe;                             // header-only probe (tnc.ratestart): no codewords, always acknowledged, no decode term in the time-out
    bool ack_requested;                     // Burst.ack_requested; a probe is always acknowledged (run_exchange: burst.ack_requested or probe)
    int32_t retry_max;                      // repeats after the first transmission (TxExchange.retry_max; a probe: tries - 1)
    int32_t n_codewords;                    // 0 for a probe, else 1 .. MAX_CODEWORDS
    int32_t codeword_bytes[MAX_CODEWORDS];  // user bytes of every codeword, the offset field included (Burst.sizes)
    DeviceSampleCount probe_slack;          // HwProfile.probe_slack_s in samples, added to every wait of a probe exchange (0 in every preset)
};

// The checks the binding makes before it hands a job to C++ (style guide 7.3). Errors: n_codewords outside 0 .. MAX_CODEWORDS, or 0 for a data
// burst, or not 0 for a probe (SIZE_OUT_OF_RANGE); a codeword of less than 1 byte, a total above MAX_USER_BYTES (the burst is too long to send:
// payload_length), a mode outside the ladder or a rate above 2 for a data burst, a negative retry_max or probe_slack, a BROADCAST peer
// with ack_requested (nobody answers a broadcast; ARGUMENT_OUT_OF_RANGE).
ErrorOr<void> check_exchange_job(const ExchangeJob& job);

// What the exchange tells Python when it is over (tnc/radio_ack.py BurstResult). Valid from the DONE action on.
struct ExchangeOutcome {
    ExchangeStatus status;
    int32_t transmissions;      // BurstResult.transmissions (retries = transmissions - 1)
    uint16_t confirmed_mask;    // BurstResult.acked_cw: bit c = codeword c is known received (every codeword when ACKED); 0 without an ACK request
    uint8_t sinr_code;          // the report of the last matching ACK that counted (header.sinr), 255 = none
    DeviceSample free_at;       // Outcome.t_end
    int32_t late_acks;          // matching ACKs that ended after the time-out (Outcome.late_acks)
};

class ExchangeSender {
public:
    ExchangeSender();   // idle

    // Starts the exchange; the settings are copied (TA, the minimum ACK delay, the decode model: the profile as the sender believes it for this peer).
    // Returns the first TRANSMIT (all codewords, at or after not_before). Errors: those of check_exchange_job, check_settings. A call while an
    // exchange is active is a programming error (MODULE_ASSERT).
    ErrorOr<ExchangeAction> start(const ExchangeJob& job, DeviceSample not_before, const Settings& settings);

    // The transmission that start() or an earlier event asked for ended at burst_end (the first sample after the burst, the tail included).
    // Without an ACK request the exchange is over (DONE, SENT, free from burst_end + TA / 2: run_exchange t_end); otherwise WAIT_ACK until
    // burst_end + the bound of this transmission's header. Only valid after a TRANSMIT (MODULE_ASSERT).
    ExchangeAction on_transmitted(DeviceSample burst_end);

    // A received ACK burst (header decoded, ack_end = the first sample after it). An ACK that is not for this exchange (not a type-ACK header with a
    // good CRC, another destination, source or sequence number, or no transmission waiting for one) is ignored and the current action returned. A
    // matching ACK that ends after the bound is the late path (counted): the same as a time-out, the repeat at the bound. A matching ACK in time
    // updates the pending codewords with its bitmap (bit j = the j-th codeword of the last transmission, TxExchange.on_ack): none missing = ACKED
    // (DONE, free from ack_end + TA / 2), else the repeat at ack_end + TA / 2 or, past retry_max, GAVE_UP_MISSING.
    ExchangeAction on_ack(const Header& ack, DeviceSample ack_end);

    // The stream is complete up to `frontier`. While waiting, frontier > the bound means no ACK arrived in time: the time-out path (the repeat at the
    // bound, or GAVE_UP_NO_ACK / UNREACHABLE_NO_ACK). In every other state the current action is returned unchanged.
    ExchangeAction on_frontier(DeviceSample frontier);

    // Ends an active exchange: DONE with CANCELLED, free at `now`. Idle: nothing happens.
    ExchangeAction cancel(DeviceSample now);

    bool active() const { return m_state != State::IDLE && m_state != State::DONE; }
    const ExchangeOutcome& outcome() const { return m_outcome; }       // meaningful when the last action was DONE
    int64_t ignored_acks() const { return m_ignored_acks; }            // ACKs that were not for the exchange in progress (interleaved sources, repeats), since construction

private:
    enum class State : uint8_t { IDLE, TRANSMIT_DUE, WAITING, DONE };

    ExchangeAction unchanged() const;
    ExchangeAction transmit_action(DeviceSample not_before);
    ExchangeAction fail(ExchangeStatus give_up_status, DeviceSample next_not_before);   // TxExchange._failed
    ExchangeAction done(ExchangeStatus status, DeviceSample free_at);
    DeviceSampleCount half_turnaround() const;

    State m_state;
    ExchangeJob m_job;
    Settings m_settings;
    bool m_ack_requested;
    int32_t m_attempts;             // TxExchange.attempts: failed attempts so far
    uint16_t m_pending_mask;        // TxExchange.pending
    uint16_t m_sent_mask;           // TxExchange.sent, the transmission in flight
    DeviceSample m_deadline;        // end of the ACK slot of the transmission in flight
    ExchangeAction m_action;        // the last action returned
    ExchangeOutcome m_outcome;
    int64_t m_ignored_acks;
};

}  // namespace modem

#endif

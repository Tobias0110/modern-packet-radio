// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The events of the BurstTransceiver layer (task 0096 C; burst-transceiver-design.md part 5.3, reply-20261217.md answer 5, requirements item 12). Plain records, no pointer:
// each producing thread posts them into its own ring of the EventQueue, in a critical or a bulk class; Python sees only one poll call (style guide 7.3).
// Time stamps are device sample positions (DeviceSample); the RX chain's own positions (CoreSample) are kept where the harness needs them (a received
// burst's start and end in the chain's stream). A struct per kind, all inside one Event (no union): the records are small against the ring sizes.
#ifndef MODEM_TRANSCEIVER_EVENT_H
#define MODEM_TRANSCEIVER_EVENT_H

#include <cstdint>

#include "base/closed_types.h"
#include "exchange/ack_decision.h"
#include "exchange/exchange_sender.h"
#include "forward.h"
#include "frame/header.h"
#include "rx/demodulator.h"
#include "transceiver/stream_fault.h"

namespace modem {

// The producing threads (and the facade's calls); one ring pair each. Order = the order of the rings in the EventQueue.
enum class Producer : uint8_t { RX_STAGE = 0, DECODE_WORKER = 1, TX_PATH = 2, SAMPLE_IO = 3, FACADE = 4 };
static constexpr int32_t PRODUCER_COUNT = 5;
const char* producer_name(Producer producer);

enum class EventKind : uint8_t {
    EVENTS_LOST,        // critical: events could not be queued (sticky record, delivered first by the next poll)
    SETTINGS_APPLIED,   // critical
    ACK_SENT,           // critical
    EXCHANGE_DONE,      // critical (task 0097 D.2): the outcome of an exchange of the TX path
    ERROR,              // critical
    BURST_RECEIVED,     // bulk
    STATUS,             // bulk
    STREAM_FAULT,       // critical (task 0097 G.1): the I2S stream broke and was restarted (appended: the numbering of the earlier kinds is unchanged)
};
const char* event_kind_name(EventKind kind);

enum class EventClass : uint8_t { CRITICAL, BULK };
EventClass event_class(EventKind kind);   // the class of a kind: EVENTS_LOST, SETTINGS_APPLIED, ACK_SENT, EXCHANGE_DONE, ERROR, STREAM_FAULT critical; BURST_RECEIVED, STATUS bulk

// One final result of the RX chain (the record of modem_server's EVENTS): the header fields only when header_ok (value-initialised otherwise), the
// user bytes of a decoded payload stay in a result slot of the producer (slot, n_user) until the consumer releases it.
struct BurstReceivedEvent {
    DemodStatus status;
    bool header_ok;
    Header header;
    uint8_t n_codewords;
    uint16_t cw_ok;             // bit j = the CRC of codeword j was correct
    CoreSample start;           // refined start in the RX chain's stream
    CoreSample end;             // start + burst samples; CoreSample(-1) when the burst length is not known
    DeviceSample done;          // the device counter at the end of the block whose processing produced the result
    double sinr_pay_db;
    double sinr_hdr_db;
    double sinr_pilot_db;
    double cfo_hz;
    double sfo_ppm;
    int32_t n_erased;
    int32_t n_user;             // user bytes in the slot (0 = none)
    int32_t slot;               // result slot of the producer, -1 = none
};

// The receiver's ACK was queued for the air (design note 4.7). All positions are device samples of this station's counter.
struct AckSentEvent {
    AckStatus decision;         // which rule answered (ANSWER_*)
    AddressHash ack_dest;       // destination hash of the ACK (the data burst's full source call)
    uint16_t seq;               // sequence of the acknowledged burst
    uint16_t bitmap;            // the ACK's bitmap
    uint8_t sinr_code;          // the ACK's SINR report byte
    DeviceSample burst_end;     // end of the acknowledged burst
    DeviceSample ack_start;     // start of the ACK in the TX stream
    DeviceSample ack_end;       // ack_start + the ACK's samples
    bool late;                  // started after the bound of design note 4.4 (counted; sent all the same)
    DeviceSample planned_start; // the start the timing rules computed; differs from ack_start only when moved_late (task 0098 B)
    DeviceSample decided;       // the TX path's counter when it handled the request: ack_start - decided is the TX output latency (the read position's lead or the front end's lead, whichever is larger)
    DeviceSample ready;         // the decode-ready sample of the burst plus the layer's decode latency (the earliest the ACK could be known); ack_start - max(planned_start, ready) is the TX output latency seen on air
    bool moved_late;            // the planned start was behind the TX read position (counter + tx_lead): the ACK went out at the earliest writable sample instead of being dropped
};

// Why an exchange ended without having run to its end (one value per cause; NONE = it ran, `status` of the event says how it ended).
enum class ExchangeCancel : uint8_t {
    NONE,
    PLACEMENT_REFUSED,      // a transmission could not be placed (behind the read position, overlapping, front end busy, ring or mark queue full, not buildable): also an ERROR event with the job id
    JOB_REFUSED,            // the job did not pass the checks (an ERROR event with the job id)
    CHAIN_PREDECESSOR,      // after_id: the exchange it continues did not end successfully, or is not the last one that ended
    CHAIN_LATE,             // after_id: the start would be later than free_at + max_lateness
    SHUTDOWN,               // stop(): the layer was stopped while the exchange ran
};
const char* status_name(ExchangeCancel cancel);

// The outcome of an exchange (task 0097 D.2; tnc/radio_ack.py BurstResult / Outcome): posted once per exchange job, when the exchange is over. Positions are device
// samples. For an exchange without an ACK request (status SENT) the event is posted when the only transmission has been placed, with free_at in the future.
struct ExchangeDoneEvent {
    int64_t job_id;             // the id submit_burst returned
    ExchangeStatus status;
    ExchangeCancel cancel;
    int32_t transmissions;      // bursts placed (BurstResult.transmissions; retries = transmissions - 1)
    uint16_t confirmed_mask;    // bit c = codeword c is known received (every codeword when ACKED)
    uint8_t sinr_code;          // the SINR report of the last ACK that counted, 255 = none
    int32_t late_acks;          // matching ACKs that ended after the time-out
    DeviceSample first_start;   // start of the first transmission (job start); the exchange's t0
    DeviceSample last_end;      // the first sample after the last transmission placed
    DeviceSample free_at;       // the channel is the exchange's until here (Outcome.t_end)
};

// The I2S stream broke (task 0097 G.1; alsa_stream.h) and was restarted by the I/O thread: a CRITICAL event of the SAMPLE_IO producer, because the RX stream has a gap (filled with
// zeros: `lost_frames` of them) and the TX stream lost the samples of the gap, which a consumer must see (the counters of counters() hold the totals; a bulk event may be dropped).
// Ring bound: the I/O thread restarts at most `restart_limit` (8) times inside `restart_window_ms` (10 s), then gives the stream up with ONE ERROR event; so at most
// 9 events of this kind per 10 s, 2 s of polling hold at most 9 of them: far inside the 148 reserved for errors, the ring of the SAMPLE_IO producer posts nothing else.
struct StreamFaultEvent {
    StreamFault fault;
    SlotPhase phase;            // the slot phase of the restarted stream (NOT_CHECKED when no check is configured)
    int64_t lost_frames;        // RX frames replaced by zeros (the time from the last whole period to the restart, at the device rate)
    int64_t restarts;           // restarts so far
};

struct SettingsAppliedEvent {
    uint64_t generation;        // SeqlockCell generation of the new Settings
    DeviceSample valid_from;    // the device counter at publication: a decision that starts after this event uses the new set
};

struct ErrorEvent {
    ErrorCode code;
    Producer origin;
    int64_t value;              // a number that belongs to the error (a position, a count); 0 if none
};

enum class StatusCode : uint8_t {
    BURST_DROPPED_BUSY,         // a waiting burst was dropped because the decode worker was busy
    ACK_REQUEST_QUEUE_FULL,
    RESULT_SLOTS_FULL,
    TX_QUEUE_FULL,
    ACK_DROPPED_TX_BUSY,        // an ACK was dropped because a data burst of ours was on the air (design note 4.4)
    ACK_NOT_WANTED,             // reserved for counters mirrored as events: not used in step 1
};
const char* status_code_name(StatusCode code);

struct StatusEvent {
    StatusCode code;
    int64_t value;
};

// What EVENTS_LOST says: `count` events of the producer `lost` were not queued between `first` and `last` (device samples).
struct EventsLostEvent {
    Producer lost;
    uint64_t count;
    DeviceSample first;
    DeviceSample last;
};

struct Event {
    EventKind kind;
    Producer producer;
    DeviceSample sample;        // the time stamp the poll orders by
    BurstReceivedEvent burst;
    AckSentEvent ack;
    ExchangeDoneEvent exchange;
    SettingsAppliedEvent settings;
    ErrorEvent error;
    StatusEvent status;
    EventsLostEvent lost;
    StreamFaultEvent stream;
};

}  // namespace modem

#endif

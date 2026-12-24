// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/event.h"

namespace modem {

const char* producer_name(Producer producer) {
    switch (producer) {
    case Producer::RX_STAGE: return "RX_STAGE";
    case Producer::DECODE_WORKER: return "DECODE_WORKER";
    case Producer::TX_PATH: return "TX_PATH";
    case Producer::SAMPLE_IO: return "SAMPLE_IO";
    case Producer::FACADE: return "FACADE";
    }
    return "UNKNOWN_PRODUCER";
}

const char* event_kind_name(EventKind kind) {
    switch (kind) {
    case EventKind::EVENTS_LOST: return "EVENTS_LOST";
    case EventKind::SETTINGS_APPLIED: return "SETTINGS_APPLIED";
    case EventKind::ACK_SENT: return "ACK_SENT";
    case EventKind::EXCHANGE_DONE: return "EXCHANGE_DONE";
    case EventKind::ERROR: return "ERROR";
    case EventKind::BURST_RECEIVED: return "BURST_RECEIVED";
    case EventKind::STATUS: return "STATUS";
    case EventKind::STREAM_FAULT: return "STREAM_FAULT";
    }
    return "UNKNOWN_EVENT_KIND";
}

EventClass event_class(EventKind kind) {
    switch (kind) {
    case EventKind::EVENTS_LOST:
    case EventKind::SETTINGS_APPLIED:
    case EventKind::ACK_SENT:
    case EventKind::EXCHANGE_DONE:
    case EventKind::ERROR:
    case EventKind::STREAM_FAULT:
        return EventClass::CRITICAL;
    case EventKind::BURST_RECEIVED:
    case EventKind::STATUS:
        return EventClass::BULK;
    }
    return EventClass::BULK;
}

const char* status_name(ExchangeCancel cancel) {
    switch (cancel) {
    case ExchangeCancel::NONE: return "NONE";
    case ExchangeCancel::PLACEMENT_REFUSED: return "PLACEMENT_REFUSED";
    case ExchangeCancel::JOB_REFUSED: return "JOB_REFUSED";
    case ExchangeCancel::CHAIN_PREDECESSOR: return "CHAIN_PREDECESSOR";
    case ExchangeCancel::CHAIN_LATE: return "CHAIN_LATE";
    case ExchangeCancel::SHUTDOWN: return "SHUTDOWN";
    }
    return "UNKNOWN_EXCHANGE_CANCEL";
}

const char* status_code_name(StatusCode code) {
    switch (code) {
    case StatusCode::BURST_DROPPED_BUSY: return "BURST_DROPPED_BUSY";
    case StatusCode::ACK_REQUEST_QUEUE_FULL: return "ACK_REQUEST_QUEUE_FULL";
    case StatusCode::RESULT_SLOTS_FULL: return "RESULT_SLOTS_FULL";
    case StatusCode::TX_QUEUE_FULL: return "TX_QUEUE_FULL";
    case StatusCode::ACK_DROPPED_TX_BUSY: return "ACK_DROPPED_TX_BUSY";
    case StatusCode::ACK_NOT_WANTED: return "ACK_NOT_WANTED";
    }
    return "UNKNOWN_STATUS_CODE";
}

}  // namespace modem

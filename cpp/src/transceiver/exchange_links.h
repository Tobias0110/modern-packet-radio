// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The three links between the RX stage and the TX path that the sender's exchange and the own-transmission marking need (task 0097 D.2, D.3; style guide 7.2: subsystems
// coupled through queues, operating state through a SeqlockCell). The facade owns one object and hands NonNull views to both sides (RxStage::set_exchange_links,
// TxPath::set_exchange_links).
//   acks      RX stage -> TX path: every ACK burst the RX stage decodes (ReceivedAck), single producer, single consumer.
//   marks     TX path -> RX stage: the interval of every own transmission (OwnTxMark), posted before the burst is placed in the TX ring.
//   frontier  RX stage -> TX path: the device sample up to which every received burst that could be an ACK is decoded and delivered (RxStage::publish_frontier says how it is
//             computed). ONE writer (the RX thread); the TX thread reads it FIRST, then drains `acks`, then judges time-outs: the RX stage pushes an ACK before it publishes a
//             frontier that lies behind that ACK's candidate, so a frontier the TX thread has read implies that every ACK ending before it is already in the queue.
#ifndef MODEM_TRANSCEIVER_EXCHANGE_LINKS_H
#define MODEM_TRANSCEIVER_EXCHANGE_LINKS_H

#include <utility>

#include "base/closed_types.h"
#include "base/seqlock_cell.h"
#include "forward.h"
#include "transceiver/own_tx_mark_queue.h"
#include "transceiver/received_ack_queue.h"

namespace modem {

struct ExchangeLinks {
    ReceivedAckQueue acks;
    OwnTxMarkQueue marks;
    SeqlockCell<DeviceSample> frontier;

    ExchangeLinks(ReceivedAckQueue&& ack_queue, OwnTxMarkQueue&& mark_queue) : acks(std::move(ack_queue)), marks(std::move(mark_queue)), frontier(DeviceSample(0)) {}
    // Set-up only (a SeqlockCell cannot move: the value is published into a new cell, like the settings holder of the facade).
    ExchangeLinks(ExchangeLinks&& other) : acks(std::move(other.acks)), marks(std::move(other.marks)), frontier(other.frontier.read().value) {}
    ExchangeLinks(const ExchangeLinks&) = delete;
    ExchangeLinks& operator=(const ExchangeLinks&) = delete;
    ExchangeLinks& operator=(ExchangeLinks&&) = delete;
};

}  // namespace modem

#endif

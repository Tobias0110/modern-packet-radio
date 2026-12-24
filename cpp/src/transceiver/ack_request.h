// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// A request to the TX path to decide and send the receiver's ACK (design note 4.5, burst-transceiver-design.md part 8: the deciding threads post a
// candidate, the TX thread calls decide_ack and owns the answered table). One fixed-size record, no pointer.
#ifndef MODEM_TRANSCEIVER_ACK_REQUEST_H
#define MODEM_TRANSCEIVER_ACK_REQUEST_H

#include "base/closed_types.h"
#include "exchange/ack_decision.h"
#include "forward.h"

namespace modem {

struct AckRequest {
    AckCandidate candidate;
    DeviceSample ready;     // the device counter at which the result was final (the end of the block / call that produced it) + the decode latency model
};

}  // namespace modem

#endif

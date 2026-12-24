// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// A received ACK burst for the TX path (task 0097 D.2; design note 4.5 / part 7 "Sender's exchange": the ACK arriving for our burst is just another received
// header-only burst; the RX stage posts it to the TX thread). One fixed-size record, no pointer.
#ifndef MODEM_TRANSCEIVER_RECEIVED_ACK_H
#define MODEM_TRANSCEIVER_RECEIVED_ACK_H

#include "base/closed_types.h"
#include "forward.h"
#include "frame/header.h"

namespace modem {

// The header of a burst with a good header CRC and type ACK, and the device sample after its last sample (the burst's refined start plus its length, converted to the
// device clock like AckCandidate::burst_end). The RX stage posts one for every such burst it decodes, whoever it is for: the exchange of the TX path judges it.
struct ReceivedAck {
    Header header;
    DeviceSample end;
};

}  // namespace modem

#endif

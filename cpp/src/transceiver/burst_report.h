// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// What a final burst result becomes in the layer's records (task 0096 A.1 / A.3): the BURST_RECEIVED event (the record of modem_server's EVENTS) and the
// receiver's ACK candidate. One definition used by the RX stage (results final on the RX thread) and the decode worker (results of the queued bursts), so
// that both produce the same records (the equivalence test of rx_stage.test.cpp compares them). Plain functions, no state.
#ifndef MODEM_TRANSCEIVER_BURST_REPORT_H
#define MODEM_TRANSCEIVER_BURST_REPORT_H

#include <cstdint>

#include "base/closed_types.h"
#include "base/span.h"
#include "exchange/ack_decision.h"
#include "forward.h"
#include "transceiver/event.h"

namespace modem {

// bit j = the CRC of codeword j was correct
uint16_t codeword_mask(const BurstResult& result);

// The event record of a result: the header fields only when header_ok (value-initialised otherwise: the record depends only on the input), `done` as given,
// no user bytes (n_user 0, slot -1; the caller fills them when it keeps the bytes in a result slot).
BurstReceivedEvent make_burst_event(const BurstResult& result, DeviceSample done);

// True when the result asks the receiver's ACK decision: a valid header (header_ok) of type DATA. An ACK burst or a failed header never does.
bool is_ack_candidate(const BurstResult& result);

// The candidate of rule 1-7 of the ACK decision (design note 4.1): header, whether the payload was demodulated (status PAYLOAD_DECODED), the codeword
// mask, the first OFFSET_BYTES user bytes of codeword 0 when its CRC was correct (`user` = the demodulator's user bytes of this burst, empty when none),
// the three SINRs (NaN when not measured) and `burst_end`, the device sample of the burst end.
AckCandidate make_ack_candidate(const BurstResult& result, Span<const uint8_t> user, DeviceSample burst_end);

}  // namespace modem

#endif

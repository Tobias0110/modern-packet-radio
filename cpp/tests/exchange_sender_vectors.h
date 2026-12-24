// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Vector checker for the sender's side of the exchange (task 0097 D.1): kind "exchange_sender" (tools/gen_cpp_exchange_sender_vectors.py). Test code
// only; called by vectors.test.cpp.
#ifndef MODEM_TESTS_EXCHANGE_SENDER_VECTORS_H
#define MODEM_TESTS_EXCHANGE_SENDER_VECTORS_H

#include "vector_reader.h"

namespace modem_test {

// kind "exchange_sender": every scenario is one exchange of tnc.radio_ack.run_exchange on a scripted environment. The ExchangeSender replays it
// action by action: start, then per transmission on_transmitted, noise ACKs that are not for the exchange (must change nothing), the real event (an
// ACK with its bitmap, a late ACK, the frontier passing the time-out, nothing for a burst without an ACK request) and the next action. Codeword
// masks, user bytes, header lengths, the event kinds and the outcome (status, transmissions, confirmed codewords, late ACKs, the last report) must
// be those of Python exactly; the times (ACK slot end, next start, channel free) within the file's tolerance_samples.
void check_exchange_sender(const JsonValue& root, const char* path);

}  // namespace modem_test

#endif

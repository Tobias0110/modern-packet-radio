// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The marking of an own transmission (task 0097 D.3; burst-transceiver-design.md part 7 "Own-transmission marking", review-package-0096.md item 8): the TX path
// tells the RX stage which device samples it transmits in, so that the receiver does not hear itself. One fixed-size record, no pointer.
#ifndef MODEM_TRANSCEIVER_OWN_TX_MARK_H
#define MODEM_TRANSCEIVER_OWN_TX_MARK_H

#include "base/closed_types.h"
#include "forward.h"

namespace modem {

// [from, to) in device samples of this station's counter: the first sample of the front-end window (the earlier of the driver and the PA switch-on, i.e. the burst's
// start minus the larger lead) up to the last sample plus the tail at which the front end is switched off. Posted by the TX path BEFORE the burst is placed in the TX
// ring, so the RX stage always knows it before the samples of the burst can arrive.
struct OwnTxMark {
    DeviceSample from;
    DeviceSample to;
};

}  // namespace modem

#endif

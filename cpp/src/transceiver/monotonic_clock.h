// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The monotonic clock of the layer's threads (task 0097 C): CLOCK_MONOTONIC in nanoseconds and the two sleeps the thread loops use. The system calls are
// the C interface at the call (style guide 2.7); a sleep interrupted by a signal ends early (the loops re-test their conditions anyway).
#ifndef MODEM_TRANSCEIVER_MONOTONIC_CLOCK_H
#define MODEM_TRANSCEIVER_MONOTONIC_CLOCK_H

#include <cstdint>

namespace modem {

int64_t monotonic_ns();
void sleep_for_ns(int64_t duration_ns);
void sleep_until_ns(int64_t time_ns);   // absolute CLOCK_MONOTONIC time; a time in the past returns at once

}  // namespace modem

#endif

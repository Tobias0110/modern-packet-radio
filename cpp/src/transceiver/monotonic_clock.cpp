// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/monotonic_clock.h"

#include <time.h>

namespace modem {

namespace {
constexpr int64_t NS_PER_S = 1000000000;
}

int64_t monotonic_ns() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<int64_t>(ts.tv_sec) * NS_PER_S + static_cast<int64_t>(ts.tv_nsec);
}

void sleep_until_ns(int64_t time_ns) {
    timespec ts;
    ts.tv_sec = static_cast<time_t>(time_ns / NS_PER_S);
    ts.tv_nsec = static_cast<long>(time_ns % NS_PER_S);   // clock_nanosleep's type (long)
    clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &ts, nullptr);
}

void sleep_for_ns(int64_t duration_ns) {
    if (duration_ns > 0)
        sleep_until_ns(monotonic_ns() + duration_ns);
}

}  // namespace modem

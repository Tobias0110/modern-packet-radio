// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The operating-system calls of the HAT front end (task 0097 E.1): open a character device, close it, a control call (ioctl), the monotonic clock and a sleep until
// an absolute time. They are plain function pointers in one value (style guide 5.7: a dependency injected at configuration, no virtual functions, no lambdas), so that
// the tests of the SPI frames, of the PA control state machine and of the timing run against a fake chip and a fake clock; front_end_os_real() is the product's table.
// Return values: open_device gives the file descriptor (>= 0) or the negative errno; control gives 0 or the negative errno; the descriptor / request / argument are the
// kernel's (spidev.h, gpio.h). The library reads no environment: the device paths come from the configuration.
#ifndef MODEM_TRANSCEIVER_FRONT_END_OS_H
#define MODEM_TRANSCEIVER_FRONT_END_OS_H

#include <cstdint>

#include "base/func_pointer.h"

namespace modem {

struct FrontEndOs {
    FuncPointer<int32_t(const char* path)> open_device;                                  // O_RDWR | O_CLOEXEC
    FuncPointer<void(int32_t fd)> close_device;
    FuncPointer<int32_t(int32_t fd, uint64_t request, void* argument)> control;          // ioctl
    FuncPointer<int64_t()> now_ns;                                                       // CLOCK_MONOTONIC (the clock of the I/O thread's mapping)
    FuncPointer<void(int64_t time_ns)> sleep_until_ns;                                   // absolute CLOCK_MONOTONIC time
};

FrontEndOs front_end_os_real();

}  // namespace modem

#endif

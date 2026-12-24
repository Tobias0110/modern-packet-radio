// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/front_end_os.h"

#include <errno.h>
#include <fcntl.h>
#include <sys/ioctl.h>
#include <unistd.h>

#include "transceiver/monotonic_clock.h"

namespace modem {

namespace {

int32_t real_open(const char* path) {
    const int fd = ::open(path, O_RDWR | O_CLOEXEC);   // the C interface at the call (style guide 2.7)
    return fd >= 0 ? static_cast<int32_t>(fd) : -static_cast<int32_t>(errno);
}

void real_close(int32_t fd) { ::close(fd); }

int32_t real_control(int32_t fd, uint64_t request, void* argument) {
    for (;;) {
        const int result = ::ioctl(fd, static_cast<unsigned long>(request), argument);   // the request type of the C interface
        if (result >= 0)
            return 0;
        if (errno != EINTR)
            return -static_cast<int32_t>(errno);
    }
}

}  // namespace

FrontEndOs front_end_os_real() { return FrontEndOs{real_open, real_close, real_control, monotonic_ns, sleep_until_ns}; }

}  // namespace modem

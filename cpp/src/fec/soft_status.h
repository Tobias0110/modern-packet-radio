// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Status of the soft-value stages (soft demapper, quantiser, header and payload decoders), task 0085 section A.
#ifndef MODEM_FEC_SOFT_STATUS_H
#define MODEM_FEC_SOFT_STATUS_H

#include <cstdint>

namespace modem {

// Success: VALID. ERASED = a soft value, the quantiser scale or a noise variance is not finite (or a variance is not positive): the codeword carries no
// usable soft information. That is a property of the received data, not a programming error; the stage that finds it writes zeros to its output.
enum class SoftStatus : uint8_t { VALID, ERASED };

const char* status_name(SoftStatus status);
bool status_succeeded(SoftStatus status);

// The quantiser scale of one codeword. With ERASED the scale is 0 and must not be used.
struct SoftScale {
    SoftStatus status;
    double scale;
    bool succeeded() const { return status_succeeded(status); }
};

}  // namespace modem

#endif

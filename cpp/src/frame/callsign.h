// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Callsign (cpp-style-guide.md 3.8 section 2.5, reply-20261217.md section 5; task 0095 E.1): the eight bytes of a callsign field of the frame
// header as they are on the air (upper case, space padded: Header.pack), a small value struct compared as a whole. It replaces the byte arrays of
// Header.source, LocalCall.base and the answered table's entry. The bytes are compared as they are (no case folding, no stripping): a sender
// writes the same bytes for one call every time. == and != are written by hand (C++17 cannot generate them); no order, no arithmetic.
#ifndef MODEM_FRAME_CALLSIGN_H
#define MODEM_FRAME_CALLSIGN_H

#include <cstdint>

#include "forward.h"
#include "modem_constants.h"

namespace modem {

struct Callsign {
    uint8_t bytes[CALLSIGN_FIELD_LEN];
};

inline bool operator==(const Callsign& a, const Callsign& b) {
    for (int32_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        if (a.bytes[i] != b.bytes[i])
            return false;
    return true;
}

inline bool operator!=(const Callsign& a, const Callsign& b) { return !(a == b); }

}  // namespace modem

#endif

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Tool code only (never linked into the library): the environment variable MODEM_V3B = 0 | 1 switches the V3b equaliser (rx/v3b.h) of the Demodulators a tool creates;
// unset (or anything else) keeps the default RX_EQ_V3B_DEFAULT. It is how the loop scripts (sim/iqloop starts modem_server) and the benches compare the receiver with and
// without V3b without a change of their own (task 0091 V.2 / V.5).
#ifndef MODEM_TOOLS_V3B_ENV_H
#define MODEM_TOOLS_V3B_ENV_H

#include <cstdlib>

#include "rx/demodulator.h"

namespace modem_tool {

// the value for a setting that starts as `current` (a library setting such as RxConfig::v3b: the library never reads the environment)
inline bool v3b_from_environment(bool current) {
    const char* value = getenv("MODEM_V3B");
    if (value != nullptr && (value[0] == '0' || value[0] == '1') && value[1] == '\0')
        return value[0] == '1';
    return current;
}

inline void v3b_from_environment(modem::Demodulator& demod) {
    const char* value = getenv("MODEM_V3B");
    if (value != nullptr && (value[0] == '0' || value[0] == '1') && value[1] == '\0')
        demod.set_v3b(value[0] == '1');
}

}  // namespace modem_tool

#endif

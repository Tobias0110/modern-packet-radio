// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Tool code only (never linked into the library), as v3b_env.h: the environment switches of the receiver DC removal of task 0092 A for the chain a tool builds
// (the RxStage of cpp/src/transceiver/rx_stage.h, configured through rx_env.h) and its Demodulators. MODEM_DC = 0 | 1 sets both parts; MODEM_DC_STAGE = 0 | 1 (the stage (a), DcRemover in the chain) and
// MODEM_DC_FIT = 0 | 1 (the regressor (b) in the payload retraining, Demodulator::set_dc_fit) override it part by part. Unset (or any other value) keeps the
// defaults RX_DC_REMOVE_DEFAULT / RX_DC_FIT_DEFAULT. The loop scripts compare the receiver with and without it this way, without a change of their own.
#ifndef MODEM_TOOLS_DC_ENV_H
#define MODEM_TOOLS_DC_ENV_H

#include <cstdlib>

#include "rx/demodulator.h"

namespace modem_tool {

// -1 = not set, else 0 / 1
inline int dc_env_value(const char* name) {
    const char* value = getenv(name);
    if (value != nullptr && (value[0] == '0' || value[0] == '1') && value[1] == '\0')
        return value[0] - '0';
    return -1;
}

inline int dc_env_part(const char* part) {
    const int own = dc_env_value(part);
    return own >= 0 ? own : dc_env_value("MODEM_DC");
}

inline bool dc_stage_from_environment(bool current) {
    const int v = dc_env_part("MODEM_DC_STAGE");
    return v >= 0 ? v == 1 : current;
}

inline bool dc_fit_from_environment(bool current) {
    const int v = dc_env_part("MODEM_DC_FIT");
    return v >= 0 ? v == 1 : current;
}

inline void dc_fit_from_environment(modem::Demodulator& demod) {
    const int v = dc_env_part("MODEM_DC_FIT");
    if (v >= 0)
        demod.set_dc_fit(v == 1);
}

}  // namespace modem_tool

#endif

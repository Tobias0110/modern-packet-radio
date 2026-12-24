// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Tool code only (never linked into the library): the environment switches MODEM_V3B / MODEM_DC / MODEM_DC_STAGE / MODEM_DC_FIT (v3b_env.h, dc_env.h) put into
// the RxConfig of the RxStage a tool builds. The library does not read environment variables (task 0096 A.1); the tools do, here, and pass the result in.
#ifndef MODEM_TOOLS_RX_ENV_H
#define MODEM_TOOLS_RX_ENV_H

#include "dc_env.h"
#include "transceiver/rx_stage.h"
#include "v3b_env.h"

namespace modem_tool {

inline void rx_config_from_environment(modem::RxConfig& config) {
    config.v3b = v3b_from_environment(config.v3b);                 // MODEM_V3B = 0 | 1
    config.dc_remove = dc_stage_from_environment(config.dc_remove);   // MODEM_DC / MODEM_DC_STAGE = 0 | 1
    config.dc_fit = dc_fit_from_environment(config.dc_fit);        // MODEM_DC / MODEM_DC_FIT = 0 | 1
}

}  // namespace modem_tool

#endif

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The TX level rules of the SX1255 TX LO correction (task 0097 E.4; docs/hardware/sx1255-tx-calibration.md section 1): the correction is a constant complex offset
// c = I + jQ (full-scale units, 1.0 per component) added to every TX sample by the I/O side, and the signal keeps the headroom max(|I|, |Q|) <= TX_CLIP_FS including the
// offset. Every burst is multiplied by the same constant scale below (task 0098 G; before: each burst was normalised to a peak limit, so the mean power differed by mode).
#ifndef MODEM_TRANSCEIVER_TX_LEVEL_H
#define MODEM_TRANSCEIVER_TX_LEVEL_H

#include <cmath>

namespace modem {

static constexpr double TX_CLIP_FS = 0.98;   // a sample, offset included, stays at or below this per component (txcal_stream.CLIP_FS)
static constexpr double TX_DC_MAX = 0.9;     // a correction outside this box is not reachable / not written (the calibration document)
static constexpr double TX_LEVEL_EPS = 1e-6; // the configuration holds floats: 0.98f is 0.98 + 2e-8, and must count as the default

// The largest peak per component of any burst at unit scale (the builder's output through the TX rate adapter at 150 kS/s), measured over the vector set of task 0098 G
// (modes 0-10 x rates 0-2, payloads of 1 / 60 / 400 / 1500 bytes, header-only ACK and probe bursts; cpp/tools/tx_scale_levels, analysis/results/update86_0098/g_tx_scale.md):
// 0.4699 (mode 9); rounded up by 2 % for the spread between payloads. The burst of the highest peak-to-mean ratio decides the one scale.
static constexpr double TX_WORST_PEAK_UNIT = 0.48;

// True when the offset is usable: |c_I|, |c_Q| <= TX_DC_MAX (NaN fails).
inline bool tx_level_valid(double dc_i, double dc_q) { return std::fabs(dc_i) <= TX_DC_MAX && std::fabs(dc_q) <= TX_DC_MAX; }

// The offset is in use (the I/O side adds it; the clipping check runs).
inline bool tx_offset_active(double dc_i, double dc_q) { return dc_i != 0.0 || dc_q != 0.0; }

// ONE scale for every burst and mode (task 0098 G, owner 2026-12-20: the mean power is the same in every mode; the 25 W target is mean power): the largest scale at which the
// burst of the highest peak (TX_WORST_PEAK_UNIT) plus the offset stays at or below TX_CLIP_FS per component: (TX_CLIP_FS - max(|c_I|, |c_Q|)) / TX_WORST_PEAK_UNIT, with a margin
// of 1e-6 so that the float sum stays below the limit. 0 = no scaling (no offset: the default stream stays bit-identical, the loop tables and the step-mode vectors too).
inline double tx_fixed_scale(double dc_i, double dc_q) {
    if (!tx_offset_active(dc_i, dc_q))
        return 0.0;
    const double room = TX_CLIP_FS - (std::fabs(dc_i) > std::fabs(dc_q) ? std::fabs(dc_i) : std::fabs(dc_q));
    return room * (1.0 - TX_LEVEL_EPS) / TX_WORST_PEAK_UNIT;
}

}  // namespace modem

#endif

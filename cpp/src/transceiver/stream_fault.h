// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// What breaks the continuity of the I2S stream (task 0097 G.1): the back end recovers from each of them (restart of the stream, the gap filled with silence in the RX stream) and
// reports it as a critical STREAM_FAULT event and in the counters.
#ifndef MODEM_TRANSCEIVER_STREAM_FAULT_H
#define MODEM_TRANSCEIVER_STREAM_FAULT_H

#include <cstdint>

namespace modem {

enum class StreamFault : uint8_t {
    CAPTURE_XRUN,    // the capture overran (-EPIPE on a read): samples were lost
    PLAYBACK_XRUN,   // the playback underran (-EPIPE on a write): the TX stream had a hole
    SUSPENDED,       // -ESTRPIPE: the device was suspended
    CLOCK_LOSS,      // no frame for the stall limit, or fewer frames than the clock says by more than the tolerance (the chip's enable toggle stops the clocks, HAT group 3)
};
const char* status_name(StreamFault fault);

// The outcome of the slot-phase check of the stream that runs now (alsa_stream.h: what the check is and does).
enum class SlotPhase : uint8_t { NOT_CHECKED, VERIFIED, CORRECTED };
const char* status_name(SlotPhase phase);

}  // namespace modem

#endif

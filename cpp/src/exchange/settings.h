// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The operating state of the receiver's ACK decision (design note docs/cpp-port/design-note-receiver-ack-20261212.md section 5; task 0093 D.5):
// one plain value, set as a whole by its owner. No setter, no thread, no publishing here: the BurstTransceiver layer publishes copies of it
// (docs/cpp-port/burst-transceiver-design.md part 5.2, a proposal waiting for Matthias's answer). Times are device samples, DeviceSampleCount (porting guide 7, style guide 5.11):
// Python converts the seconds of tnc/hwprofile.py and tnc/limits.py with the device rate before it hands the value over.
#ifndef MODEM_EXCHANGE_SETTINGS_H
#define MODEM_EXCHANGE_SETTINGS_H

#include <cstdint>

#include "base/closed_types.h"
#include "forward.h"
#include "frame/callsign.h"
#include "modem_constants.h"

namespace modem {

// One local call of the station (tnc/radiolink.py local_calls: the primary, the aux calls, aliases). The canonical text and its hash are made in
// Python (tnc/callsign.py address, sounder/frame_v1.py address_hash, split); C++ receives the hash and the two header fields an ACK sent under this
// call carries (frame_v1.ack_for: the base in the source field, the SSID code in byte 19).
struct LocalCall {
    AddressHash address_hash;   // frame_v1.address_hash of the full call; never BROADCAST (callsign_hash maps 0xFFFF to 0xFFFE)
    Callsign base;              // the source field as Header.pack writes it: upper case, space padded (callsign.split()[0])
    SsidCode ssid_code;         // callsign.split()[1]: 0 .. MAX_SSID_CODE
};

// The receiver's own decode model and the sender's rule A (task 0094 C; tnc/hwprofile.py HwProfile decode_c0_s, decode_c1_s_per_bit,
// decode_c2_s_per_symbol, decode_streaming, ack_ready_k, ack_margin_total_s), converted by Python to device samples. The decode-ready time of a burst
// is f = c0 + c1 x information bits + c2[rate] x symbols (HwProfile.decode_ready_s; streaming: the counts of the tail codeword); the sender waits
// TA + ACK + margin + max(0, g - TA / 2) after the end of its burst, g = max(TA / 2, minimum ACK delay, f x (1 + k)) (HwProfile.ack_timeout_for).
// All zero = no decode model (the protocol profile: the time-out of a decode time of zero).
struct DecodeModel {
    float c0;                                       // samples
    float c1_per_bit;                               // samples per information bit (8 x bytes on the air, the CRC-32 of each codeword included)
    float c2_per_symbol[PAYLOAD_RATES_COUNT];        // samples per symbol (training + payload with pilots) at payload rate index 0 / 1 / 2
    bool streaming;                                 // the counts of the tail codeword only (HwProfile.decode_streaming)
    float k;                                        // relative margin of the sender's expectation (ack_ready_k)
    DeviceSampleCount margin;                       // m, the absolute margin of the sender's time-out (ack_margin_total_s)
    DeviceSampleCount tx_output_latency;            // task 0098 C.3 (HwProfile.tx_output_latency_s): the receiver's ACK is on the air no earlier than its decode-ready time + this: g = max(.., f x (1 + k) + this)
};

struct Settings {
    bool acks_enabled;                          // rule 1 (design note 4.2): off = no ACK at all
    bool answer_header_only;                    // rule 4 (decision 7b): Python computes it from the ARDOP state, LISTEN and ENABLEPINGACK
    int32_t n_local_calls;                      // 1 .. MAX_LOCAL_CALLS
    LocalCall local_calls[MAX_LOCAL_CALLS];     // [0] the primary, then the aux calls; entries from n_local_calls on are not read
    DeviceSampleCount min_ack_delay;            // the minimum-ACK-delay setting (tnc/limits.py ACK_DELAY_RANGE_S, 0 .. 0.5 s)
    DeviceSampleCount turnaround;               // TA of the active hardware profile (HwProfile.ta_s)
    DeviceSampleCount ack_duration;             // air time of the header-only ACK burst (HwProfile.ack_s)
    DecodeModel decode;                         // the receiver's own decode model with k and m of the sender's rule (late-ACK bound, task 0094 C)
    DeviceSampleCount answer_expiry;            // an answered-table entry older than this counts as absent (design note 4.1)
};

// The checks the binding makes before it hands a Settings to C++ (style guide 7.3), in one place so that the binding and the tests use the same rules.
// Errors: n_local_calls outside 1 .. MAX_LOCAL_CALLS (SIZE_OUT_OF_RANGE); a local call whose hash is BROADCAST, whose SSID code is above
// MAX_SSID_CODE or whose base has a byte above 0x7F; two local calls with the same hash; a negative time; answer_expiry zero; a decode-model value
// that is not finite or negative (ARGUMENT_OUT_OF_RANGE). The C++ code that reads a Settings does not check it again (style guide 4.6: input from
// Python never reaches an abort because the binding checks first); an n_local_calls out of range would read outside local_calls and aborts there
// (fatal). The ranges of tnc/limits.py (DECODE_C0_RANGE_S etc.) are Python's checks of the profile; C++ needs only what keeps its arithmetic defined.
ErrorOr<void> check_settings(const Settings& settings);

}  // namespace modem

#endif

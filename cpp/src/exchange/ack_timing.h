// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// When the receiver's ACK to a burst may start, and when it counts as late (design note docs/cpp-port/design-note-receiver-ack-20261212.md section
// 4.4, decision 7c; task 0093 D.4, per burst since task 0094 C). The late bound of a burst is the end of the sender's ACK slot as the sender computes
// it (tnc/hwprofile.py HwProfile.ack_timeout_for, rule A of task 0069) with the receiver's own decode model and the k and m of the sender's rule
// (Settings::decode). An ACK is late when its END passes that bound (task 0094 C, the lead's decision: the sender's rule, tnc/radio_ack.py
// run_exchange loses an ACK whose end is after its time-out). Plain functions of a burst and a settings snapshot: no
// thread, no allocation. Times are device samples: positions DeviceSample, distances DeviceSampleCount (style guide 5.11).
#ifndef MODEM_EXCHANGE_ACK_TIMING_H
#define MODEM_EXCHANGE_ACK_TIMING_H

#include <cstdint>

#include "base/closed_types.h"
#include "forward.h"

namespace modem {

// HwProfile.decode_ready_s(mode, rate, n_user) of the burst with this header, in device samples: c0 + c1 x information bits + c2[rate] x symbols,
// with the counts of analysis.decode_model_0069.work (bits = 8 x the header's length; symbols = TRAIN_LEN + the payload block with its pilots;
// model.streaming: the bits and data symbols of the tail codeword). The counts come from the header's mode and length alone (Python passes the user
// bytes, from which the same length follows: frame_v1.payload_length). 0 for a header without a payload (a header-only burst: the sender's
// probe time-out has no decode term, tnc/radio_ack.py run_exchange). Air data, so nothing aborts: a rate index of 3 (no payload rate) takes the
// largest c2 of the three; a length of more than MAX_CODEWORDS codewords is counted as it is.
float decode_ready(const Header& header, const DecodeModel& model);

// HwProfile.ack_timeout_for(burst, n_user, min_ack_delay) in device samples from the end of the burst: TA + ACK + m + max(0, g - TA / 2) with
// g = max(TA / 2, settings.min_ack_delay, decode_ready x (1 + k)). TA, ACK, m and the minimum ACK delay are the integer samples of Settings; the
// decode term is rounded to the nearest sample once (tests: within one sample of Python's value rounded to samples, over the 198 cells of the decode
// fit). The decode term is limited to 2^40 samples (about 66 days at 192 kS/s), so that no finite model can overflow the sum.
DeviceSampleCount late_ack_bound(const Header& header, const Settings& settings);

// Earliest start and late bound of the ACK to `burst` (note 4.4).
struct AckTiming {
    DeviceSample earliest_start;   // burst_end + max(ceil(TA / 2), min_ack_delay): HwProfile.ack_floor and the minimum ACK delay
    DeviceSample late_after;       // burst_end + late_ack_bound(header) - ack_duration: the latest start whose ACK ends inside the sender's time-out; an ACK
                                   // that starts later is counted late (not cut off; it is sent all the same)
};
AckTiming ack_timing(const AckCandidate& burst, const Settings& settings);

// true when an ACK that starts at ack_start is late for `burst`: ack_start + ack_duration > burst_end + late_ack_bound (= ack_start > late_after).
bool ack_is_late(const AckCandidate& burst, DeviceSample ack_start, const Settings& settings);

}  // namespace modem

#endif

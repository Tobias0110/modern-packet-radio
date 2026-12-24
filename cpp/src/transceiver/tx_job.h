// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// A burst for the TX path (submit_burst): what the sender's exchange needs to build one burst (design note 3.3). Python decides what is sent and when;
// `start` is the device sample at which the first sample of the burst is placed in the TX stream.
// Task 0097 D.2: a job is either a PLAIN burst (exchange false: built and placed at `start`, nothing more: the step 1 job) or the first transmission of an EXCHANGE
// (exchange true: the TX path carries out the whole exchange, ExchangeSender: the repeats of the codewords the ACK reports missing, the repeat after a time-out,
// the outcome as an EXCHANGE_DONE event). One source per quantity: seq, the destination (peer), mode, rate and "probe" (= no payload) of an exchange are the job's own
// fields (header.seq, header.dest, mode, rate, has_payload); the TX path copies them into `ex`, whatever the caller left there. The user bytes of the job are the codewords
// one after the other (ex.codeword_bytes[c] bytes each, n_user in all); a repeat sends the bytes of the codewords still missing.
#ifndef MODEM_TRANSCEIVER_TX_JOB_H
#define MODEM_TRANSCEIVER_TX_JOB_H

#include <cstdint>

#include "base/closed_types.h"
#include "exchange/exchange_sender.h"
#include "forward.h"
#include "frame/header.h"
#include "modem_constants.h"

namespace modem {

struct TxJob {
    Header header;                  // type, source, dest, seq, ack, sinr, src_ssid; mode / rate / length are set by the builder from the fields below
    bool has_payload;
    uint8_t mode;                   // payload mode id (ignored without a payload)
    uint8_t rate;                   // payload rate index (ignored without a payload)
    int32_t n_user;                 // user bytes (0 without a payload)
    uint8_t user[MAX_USER_BYTES];
    DeviceSample start;
    int64_t id;                     // chosen by the facade; returned by submit_burst
    bool exchange;                  // true: the first transmission of an exchange described by `ex`
    ExchangeJob ex;                 // exchange only: sender, ack_requested, retry_max, n_codewords, codeword_bytes, probe_slack (the rest is taken from the job's fields)
    // The data burst that follows a probe (exchange only): after_id != 0 names the job it continues (the probe's id); it starts at the probe's free_at (the exchange's
    // t_end, after the ACK and the turn-around) with NO listen-before-talk, at the first sample at which the front end can be ready, and is cancelled (CANCELLED,
    // cause CHAIN_*) when the named exchange did not end successfully, is not the last one that ended, or the start would be more than max_lateness after free_at.
    int64_t after_id;
    DeviceSampleCount max_lateness;
};

}  // namespace modem

#endif

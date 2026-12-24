// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/burst_report.h"

#include <cstring>

#include "frame/header.h"
#include "modem_constants.h"
#include "rx/demodulator.h"

namespace modem {

uint16_t codeword_mask(const BurstResult& result) {
    uint16_t mask = 0;
    for (int32_t i = 0; i < result.n_codewords && i < MAX_CODEWORDS; i++)
        if (result.cw_ok[i] != 0)
            mask = static_cast<uint16_t>(mask | (1u << i));
    return mask;
}

BurstReceivedEvent make_burst_event(const BurstResult& result, DeviceSample done) {
    BurstReceivedEvent event{};
    const Header none{};   // value-initialised: every field zero
    event.status = result.status;
    event.header_ok = result.header_ok;
    event.header = result.header_ok ? result.header : none;
    event.n_codewords = static_cast<uint8_t>(result.n_codewords);
    event.cw_ok = codeword_mask(result);
    event.start = CoreSample(result.start);
    event.end = CoreSample(result.burst_samples > 0 ? result.start + result.burst_samples : -1);
    event.done = done;
    event.sinr_pay_db = result.sinr_pay_db;
    event.sinr_hdr_db = result.sinr_hdr_db;
    event.sinr_pilot_db = result.sinr_pay_pilot_db;
    event.cfo_hz = result.cfo_hz;
    event.sfo_ppm = result.sfo_ppm;
    event.n_erased = result.n_erased;
    event.n_user = 0;
    event.slot = -1;
    return event;
}

bool is_ack_candidate(const BurstResult& result) { return result.header_ok && result.header.type == TYPE_DATA; }

AckCandidate make_ack_candidate(const BurstResult& result, Span<const uint8_t> user, DeviceSample burst_end) {
    AckCandidate candidate{};
    candidate.header = result.header;
    candidate.payload_demodulated = result.status == DemodStatus::PAYLOAD_DECODED;
    candidate.cw_ok = candidate.payload_demodulated ? codeword_mask(result) : 0;
    if ((candidate.cw_ok & 1u) != 0 && user.size() >= OFFSET_BYTES)
        memcpy(candidate.codeword0_head, user.data(), OFFSET_BYTES);
    candidate.sinr_payload_db = result.sinr_pay_db;
    candidate.sinr_pilot_db = result.sinr_pay_pilot_db;
    candidate.sinr_header_db = result.sinr_hdr_db;
    candidate.burst_end = burst_end;
    return candidate;
}

}  // namespace modem

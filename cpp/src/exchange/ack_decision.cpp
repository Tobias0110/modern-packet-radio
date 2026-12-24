// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "exchange/ack_decision.h"

#include <cmath>

#include "base/check.h"
#include "base/error_or.h"
#include "base/span.h"
#include "exchange/answer_table.h"
#include "exchange/settings.h"
#include "frame/payload.h"

namespace modem {

namespace {

// the longest full-call text: 8 field bytes, '-', two digits
static constexpr int32_t SOURCE_CALL_MAX = CALLSIGN_FIELD_LEN + 3;
static_assert(SOURCE_CALL_MAX <= CALLSIGN_HASH_MAX_LENGTH, "the full source call fits callsign_hash's limit");

// bytes Python's str.strip() removes from an ASCII string (as callsign_text and callsign_hash use)
bool is_white(uint8_t c) { return (c >= 9 && c <= 13) || (c >= 28 && c <= 32); }

AckDecision make_decision(AckStatus status, int32_t local_call, AddressHash ack_dest) {
    AckDecision d;
    d.status = status;
    d.local_call = local_call;
    d.ack_dest = ack_dest;
    return d;
}

// codewords of a burst with a payload of `length` bytes on the air (frame_v1.codeword_sizes); 0 without a payload
int32_t codewords_of(const Header& header) { return header_has_payload(header) ? codeword_count(header.length) : 0; }

}  // namespace

const char* status_name(AckStatus status) {
    switch (status) {
        case AckStatus::ANSWER_HEADER_ONLY:
            return "ANSWER_HEADER_ONLY";
        case AckStatus::ANSWER_REPEAT:
            return "ANSWER_REPEAT";
        case AckStatus::ANSWER_FLAG:
            return "ANSWER_FLAG";
        case AckStatus::ANSWER_CODEWORD0_LOST:
            return "ANSWER_CODEWORD0_LOST";
        case AckStatus::NO_ACKS_DISABLED:
            return "NO_ACKS_DISABLED";
        case AckStatus::NO_HEADER:
            return "NO_HEADER";
        case AckStatus::NO_NOT_DATA:
            return "NO_NOT_DATA";
        case AckStatus::NO_SSID_INVALID:
            return "NO_SSID_INVALID";
        case AckStatus::NO_SOURCE_NOT_ASCII:
            return "NO_SOURCE_NOT_ASCII";
        case AckStatus::NO_PAYLOAD_INVALID:
            return "NO_PAYLOAD_INVALID";
        case AckStatus::NO_PAYLOAD_OVER_CAPACITY:
            return "NO_PAYLOAD_OVER_CAPACITY";
        case AckStatus::NO_BROADCAST:
            return "NO_BROADCAST";
        case AckStatus::NO_NOT_ADDRESSED:
            return "NO_NOT_ADDRESSED";
        case AckStatus::NO_HEADER_ONLY_REFUSED:
            return "NO_HEADER_ONLY_REFUSED";
        case AckStatus::NO_FLAG_CLEAR:
            return "NO_FLAG_CLEAR";
        case AckStatus::NO_SINGLE_CODEWORD_LOST:
            return "NO_SINGLE_CODEWORD_LOST";
    }
    fatal("status_name: value outside the enum");
}

bool status_succeeded(AckStatus status) {
    switch (status) {
        case AckStatus::ANSWER_HEADER_ONLY:
        case AckStatus::ANSWER_REPEAT:
        case AckStatus::ANSWER_FLAG:
        case AckStatus::ANSWER_CODEWORD0_LOST:
            return true;
        case AckStatus::NO_ACKS_DISABLED:
        case AckStatus::NO_HEADER:
        case AckStatus::NO_NOT_DATA:
        case AckStatus::NO_SSID_INVALID:
        case AckStatus::NO_SOURCE_NOT_ASCII:
        case AckStatus::NO_PAYLOAD_INVALID:
        case AckStatus::NO_PAYLOAD_OVER_CAPACITY:
        case AckStatus::NO_BROADCAST:
        case AckStatus::NO_NOT_ADDRESSED:
        case AckStatus::NO_HEADER_ONLY_REFUSED:
        case AckStatus::NO_FLAG_CLEAR:
        case AckStatus::NO_SINGLE_CODEWORD_LOST:
            return false;
    }
    fatal("status_succeeded: value outside the enum");
}

const char* status_name(SourceAddressStatus status) {
    switch (status) {
        case SourceAddressStatus::VALID:
            return "VALID";
        case SourceAddressStatus::SSID_OUT_OF_RANGE:
            return "SSID_OUT_OF_RANGE";
        case SourceAddressStatus::NOT_ASCII:
            return "NOT_ASCII";
    }
    fatal("status_name: value outside the enum");
}

bool status_succeeded(SourceAddressStatus status) {
    switch (status) {
        case SourceAddressStatus::VALID:
            return true;
        case SourceAddressStatus::SSID_OUT_OF_RANGE:
        case SourceAddressStatus::NOT_ASCII:
            return false;
    }
    fatal("status_succeeded: value outside the enum");
}

// frame_v1.address_hash(header.source_call): callsign_hash(format_call(source.strip().upper(), src_ssid)). The field is stripped at its end here;
// callsign_hash strips the start and upper-cases (the same text: format_call appends to the stripped base, and the SSID text has no white space).
SourceAddress source_address(const Header& header) {
    SourceAddress out;
    out.hash = AddressHash();
    if (header_ssid_status(header) != SsidStatus::VALID) {
        out.status = SourceAddressStatus::SSID_OUT_OF_RANGE;
        return out;
    }
    uint8_t text[SOURCE_CALL_MAX];
    int32_t n = CALLSIGN_FIELD_LEN;
    while (n > 0 && is_white(header.source.bytes[n - 1]))
        n--;
    for (int32_t i = 0; i < n; i++) {
        if (header.source.bytes[i] > 0x7F) {
            out.status = SourceAddressStatus::NOT_ASCII;
            return out;
        }
        text[i] = header.source.bytes[i];
    }
    // tnc/callsign.py ssid_text: '' for 0, '1'..'15', 'A'..'Z' for 16..41
    const int32_t code = header.src_ssid.value();
    if (code != 0) {
        text[n++] = '-';
        if (code >= 16) {
            text[n++] = static_cast<uint8_t>('A' + code - 16);
        } else {
            if (code >= 10)
                text[n++] = '1';
            text[n++] = static_cast<uint8_t>('0' + code % 10);
        }
    }
    auto hash = callsign_hash(Span<const uint8_t>(text, n));
    // impossible by construction: every byte is ASCII (checked above) and n <= SOURCE_CALL_MAX <= CALLSIGN_HASH_MAX_LENGTH (static_assert)
    if (hash.is_error())
        fatal("source_address: callsign_hash refused a checked text");
    out.status = SourceAddressStatus::VALID;
    out.hash = hash.value();
    return out;
}

AckDecision decide_ack(const AckCandidate& candidate, AnswerTable& table, const Settings& settings) {
    // guards the reads of local_calls below; the binding checks it first (check_settings), so Python never reaches it
    if (settings.n_local_calls < 1 || settings.n_local_calls > MAX_LOCAL_CALLS)
        fatal("decide_ack: n_local_calls outside 1 .. MAX_LOCAL_CALLS");
    const Header h = candidate.header;
    // rule 1
    if (!settings.acks_enabled)
        return make_decision(AckStatus::NO_ACKS_DISABLED, -1, AddressHash());
    // rule 2: a valid data header whose source can be answered
    if (!h.crc_ok)
        return make_decision(AckStatus::NO_HEADER, -1, AddressHash());
    if (h.type != TYPE_DATA)
        return make_decision(AckStatus::NO_NOT_DATA, -1, AddressHash());
    const SourceAddress source = source_address(h);
    if (source.status == SourceAddressStatus::SSID_OUT_OF_RANGE)
        return make_decision(AckStatus::NO_SSID_INVALID, -1, AddressHash());
    if (source.status == SourceAddressStatus::NOT_ASCII)
        return make_decision(AckStatus::NO_SOURCE_NOT_ASCII, -1, AddressHash());
    const bool header_only = h.mode == NO_PAYLOAD;
    if (!header_only && !header_has_payload(h))
        return make_decision(AckStatus::NO_PAYLOAD_INVALID, -1, AddressHash());
    const int32_t n_codewords = codewords_of(h);
    if (n_codewords > MAX_CODEWORDS)
        return make_decision(AckStatus::NO_PAYLOAD_OVER_CAPACITY, -1, AddressHash());
    // rule 3 (decision 7a): one of our full calls, never a broadcast
    if (h.dest == AddressHash(BROADCAST))
        return make_decision(AckStatus::NO_BROADCAST, -1, AddressHash());
    int32_t local = -1;
    for (int32_t i = 0; i < settings.n_local_calls && local < 0; i++)
        if (settings.local_calls[i].address_hash == h.dest)
            local = i;
    if (local < 0)
        return make_decision(AckStatus::NO_NOT_ADDRESSED, -1, AddressHash());
    AckStatus status;
    if (header_only) {   // rule 4 (decision 7b)
        if (!settings.answer_header_only)
            return make_decision(AckStatus::NO_HEADER_ONLY_REFUSED, local, source.hash);
        status = AckStatus::ANSWER_HEADER_ONLY;
    } else if (table.contains(h, candidate.burst_end, settings.answer_expiry)) {   // rule 5
        status = AckStatus::ANSWER_REPEAT;
    } else if (candidate.payload_demodulated && (candidate.cw_ok & uint32_t{1}) != 0) {   // rule 6: pack.ack_requested(codeword0)
        // codeword 0 has codeword_size(length, 0) - CRC_BYTES user bytes; fewer than OFFSET_BYTES: Python's ack_requested is False
        const bool long_enough = codeword_size(h.length, 0) - CRC_BYTES >= OFFSET_BYTES;
        const uint32_t offset = static_cast<uint32_t>(candidate.codeword0_head[0]) << 8 | candidate.codeword0_head[1];
        if (!long_enough || (offset & ACK_FLAG) == 0)
            return make_decision(AckStatus::NO_FLAG_CLEAR, local, source.hash);
        status = AckStatus::ANSWER_FLAG;
    } else {   // rule 7: RxAssembly.ack_wanted without codeword 0
        if (n_codewords <= 1)
            return make_decision(AckStatus::NO_SINGLE_CODEWORD_LOST, local, source.hash);
        status = AckStatus::ANSWER_CODEWORD0_LOST;
    }
    table.record(h, candidate.burst_end, settings.answer_expiry);
    return make_decision(status, local, source.hash);
}

// frame_v1.ack_for with the values of rx_v1.ack_for_burst
Header ack_header(const AckCandidate& candidate, const AckDecision& decision, const Settings& settings) {
    MODULE_ASSERT(decision.succeeded(), "ack_header: the decision does not answer");
    // guards the read of local_calls; a decision that answers always has an index below n_local_calls
    if (decision.local_call < 0 || decision.local_call >= settings.n_local_calls || decision.local_call >= MAX_LOCAL_CALLS)
        fatal("ack_header: local call index out of range");
    const Header h = candidate.header;
    const LocalCall call = settings.local_calls[decision.local_call];
    Header ack = header_defaults();
    ack.type = TYPE_ACK;
    ack.source = call.base;
    ack.src_ssid = call.ssid_code;
    ack.dest = decision.ack_dest;
    ack.seq = h.seq;
    double sinr = NAN;
    if (header_has_payload(h)) {
        if (candidate.payload_demodulated) {
            const int32_t n = codewords_of(h);   // at most MAX_CODEWORDS: decide_ack answered
            ack.ack = static_cast<uint16_t>(n >= 16 ? candidate.cw_ok : candidate.cw_ok & ((uint32_t{1} << n) - uint32_t{1}));
            sinr = std::isfinite(candidate.sinr_payload_db) ? candidate.sinr_payload_db : candidate.sinr_pilot_db;
        }
    } else {
        sinr = candidate.sinr_header_db;
    }
    ack.sinr = sinr_code(sinr);   // 255 for NaN and infinities
    return ack;
}

}  // namespace modem

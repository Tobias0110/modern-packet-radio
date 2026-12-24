// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The receiver's ACK decision (step 1 of the cut, design note docs/cpp-port/design-note-receiver-ack-20261212.md section 4; task 0093 D.1-D.3):
// whether to answer a received burst (rules 1-7 of note 4.2, in that order), and the header of the ACK (note 4.3, sounder/frame_v1.py ack_for with
// the values of analysis/rx_v1.py ack_for_burst). Python reference: tnc/radio_ack.py RxAssembly.ack_wanted (rules 4, 6, 7); rules 1-3 and 5 are the
// note's. Plain functions of the burst result, the answered table and a settings snapshot: no thread, no lock, no allocation (style guide 7.1).
// Everything here comes from the air, so every refusal is a status (style guide 4.4), never an error or an abort.
#ifndef MODEM_EXCHANGE_ACK_DECISION_H
#define MODEM_EXCHANGE_ACK_DECISION_H

#include <cstdint>

#include "base/closed_types.h"
#include "forward.h"
#include "frame/header.h"
#include "modem_constants.h"

namespace modem {

// What the receiver knows of one decoded burst when its result is final (note 4.1). Filled by the receiver; one fixed-size record, no pointer.
struct AckCandidate {
    Header header;                          // as decoded; header.crc_ok false = the header was not decoded
    bool payload_demodulated;               // the payload was demodulated (rx_v1: "cw_ok" in the record); false: nothing acknowledged, no SINR report
    uint16_t cw_ok;                         // bit j = the CRC of codeword j of this burst was correct (only read when payload_demodulated)
    uint8_t codeword0_head[OFFSET_BYTES];   // the first user bytes of codeword 0 (its offset field, tnc/pack.py); read only when bit 0 of cw_ok is set
    double sinr_payload_db;                 // rx_v1 sinr_pay_db (SINR of the re-encoded payload); NaN = not measured
    double sinr_pilot_db;                   // rx_v1 sinr_pay_pilot_db; NaN = not measured
    double sinr_header_db;                  // rx_v1 sinr_hdr_db; NaN = not measured
    DeviceSample burst_end;                 // device sample index of the end of the burst
};

// One value per cause (style guide 4.4). Success (status_succeeded): an ACK is to be sent (the ANSWER_* values).
enum class AckStatus : uint8_t {
    ANSWER_HEADER_ONLY,         // rule 4: header-only data burst (mode NO_PAYLOAD) and Settings::answer_header_only
    ANSWER_REPEAT,              // rule 5: (source, sequence) is in the answered table
    ANSWER_FLAG,                // rule 6: codeword 0 decoded with the ACK flag set
    ANSWER_CODEWORD0_LOST,      // rule 7: codeword 0 not decoded, more than one codeword
    NO_ACKS_DISABLED,           // rule 1
    NO_HEADER,                  // rule 2: the header's CRC failed
    NO_NOT_DATA,                // rule 2: type is not TYPE_DATA (an ACK is never answered)
    NO_SSID_INVALID,            // rule 2: byte 19 above MAX_SSID_CODE (task 0093 A.2: an invalid header, never acknowledged)
    NO_SOURCE_NOT_ASCII,        // rule 2: a source byte above 0x7F; the ACK's destination (the hash of the full source call) cannot be formed
    NO_PAYLOAD_INVALID,         // rule 2: not header-only, but no payload either (mode 11 .. 14, or length at most CRC_BYTES)
    NO_PAYLOAD_OVER_CAPACITY,   // rule 2: the length needs more than MAX_CODEWORDS codewords (the ACK bitmap has 16 bits)
    NO_BROADCAST,               // rule 3: destination BROADCAST (decision 7a: never answered)
    NO_NOT_ADDRESSED,           // rule 3: the destination is not the hash of a local call
    NO_HEADER_ONLY_REFUSED,     // rule 4: header-only data burst, Settings::answer_header_only false
    NO_FLAG_CLEAR,              // rule 6: codeword 0 decoded, its ACK flag is clear (or it has fewer than OFFSET_BYTES user bytes)
    NO_SINGLE_CODEWORD_LOST,    // rule 7: codeword 0 not decoded and the burst has one codeword
};
const char* status_name(AckStatus status);
bool status_succeeded(AckStatus status);

struct AckDecision {
    AckStatus status;
    int32_t local_call;     // index into Settings::local_calls of the call that was addressed; -1 before rule 3 decided it
    AddressHash ack_dest;   // destination hash of the ACK: frame_v1.address_hash of the burst's full source call (valid from rule 3 on)
    bool succeeded() const { return status_succeeded(status); }
};

// Rules 1-7 of note 4.2 in that order, the first that applies decides; a burst answered under rules 4-7 enters the table (with
// Settings::answer_expiry deciding which entries are free). Rule 3 compares the destination with Settings::local_calls[i].address_hash (the hashes
// Python made); rule 5 looks the source up with now = candidate.burst_end; rule 6 tests ACK_FLAG on codeword 0's first OFFSET_BYTES user bytes,
// big endian (tnc/pack.py ack_requested). settings.n_local_calls outside 1 .. MAX_LOCAL_CALLS aborts (fatal: the binding checks it first,
// check_settings).
AckDecision decide_ack(const AckCandidate& candidate, AnswerTable& table, const Settings& settings);

// frame_v1.ack_for(header, cw_ok, source, sinr) with the values of rx_v1.ack_for_burst: type ACK, source = the base and SSID code of the local call
// that was addressed, destination = decision.ack_dest, sequence of the burst, bitmap = cw_ok of its codewords (0 when the payload was not
// demodulated or there is none), SINR report = payload SINR, else the pilot SINR (a burst with a payload that was demodulated), the header SINR
// (a burst without a payload), 255 when that value is not finite or the payload was not demodulated. Only for a decision that answers (a
// programming error otherwise: MODULE_ASSERT). The ACK burst itself is BurstBuilder::build_burst of this header without a payload.
Header ack_header(const AckCandidate& candidate, const AckDecision& decision, const Settings& settings);

// The hash of the full source call of a received header (Header.source_call: the source field without surrounding white space, upper case, plus
// '-' and the SSID text when byte 19 is not 0; frame_v1.address_hash of it, with the generated CRC of callsign_hash). Air data: an outcome.
enum class SourceAddressStatus : uint8_t {
    VALID,
    SSID_OUT_OF_RANGE,  // byte 19 above MAX_SSID_CODE (Python: ValueError in format_call)
    NOT_ASCII,          // a byte of the source field above 0x7F (Python: UnicodeEncodeError in callsign_hash)
};
const char* status_name(SourceAddressStatus status);
bool status_succeeded(SourceAddressStatus status);
struct SourceAddress {
    SourceAddressStatus status;
    AddressHash hash;       // valid when status is VALID
    bool succeeded() const { return status_succeeded(status); }
};
SourceAddress source_address(const Header& header);

}  // namespace modem

#endif

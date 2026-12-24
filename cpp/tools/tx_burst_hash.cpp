// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0073 item 3b: SHA-256 of the samples of a fixed grid of bursts (every mode x payload rate x several sizes x three render options, and the
// base-only burst), one line per case: "case <n> <mode> <rate> <size> <render> <sha256>". Run on the tree before and after a change of the render
// code: identical output = bit-identical batch samples. Test tool, not shipped.
// Task 0093 D: `tx_burst_hash --ack` prints instead one line per ACK burst made by the receiver's ACK decision (exchange/ack_decision.h: decide_ack,
// ack_header, then build_burst without a payload), with and without SSIDs: "ack <n> <status> <packed header hex> <sha256>". The default output is
// unchanged. The packed headers are the bytes of frame_v1.ack_for (pinned by cpp/tests/vectors/exchange.json); the digests pin the C++ samples.
#include <cmath>
#include <complex>
#include <cstdio>

#include <cstring>

#include "base/buffer.h"
#include "exchange/ack_decision.h"
#include "exchange/answer_table.h"
#include "exchange/settings.h"
#include "frame/header.h"
#include "frame/payload.h"
#include "modem_constants.h"
#include "sha256.h"
#include "tx/burst.h"
#include "tx_inputs.h"
#include "must.h"

using namespace modem;
typedef std::complex<float> Cf;

namespace {

void set_field(Callsign& field, const char* base) {
    const size_t n = strlen(base);
    for (size_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        field.bytes[i] = i < n ? static_cast<uint8_t>(base[i]) : static_cast<uint8_t>(' ');
}

AddressHash hash_of(const char* text) { return must(callsign_hash(Span<const uint8_t>(reinterpret_cast<const uint8_t*>(text), static_cast<ptrdiff_t>(strlen(text))))); }

int32_t ack_hashes() {
    BurstBuilder builder = must(BurstBuilder::create(1, KAISER_BETA));
    Settings s{};
    s.acks_enabled = true;
    s.answer_header_only = true;
    s.n_local_calls = 3;
    const char* bases[3] = {"OE3BBB", "OE3BBB", "OE3BBB"};
    const uint8_t codes[3] = {0, 1, 18};
    const char* calls[3] = {"OE3BBB", "OE3BBB-1", "OE3BBB-C"};
    for (int32_t i = 0; i < 3; i++) {
        set_field(s.local_calls[i].base, bases[i]);
        s.local_calls[i].ssid_code = SsidCode(codes[i]);
        s.local_calls[i].address_hash = hash_of(calls[i]);
    }
    s.answer_expiry = DeviceSampleCount(8032379);
    // (source base, source SSID code, destination local call, mode (NO_PAYLOAD = header-only), user bytes, cw_ok, header SINR, payload SINR)
    struct Case {
        const char* source;
        uint8_t ssid;
        int32_t local;
        uint8_t mode;
        int32_t n_user;
        uint16_t cw_ok;
        double sinr_header;
        double sinr_payload;
    };
    const Case cases[] = {{"OE3AAA", 0, 0, 6, 1200, 0x5, 15.0, 21.3},  {"OE3AAA", 0, 0, NO_PAYLOAD, 0, 0, 9.75, NAN},
                          {"OE3AAA", 16, 1, 6, 1200, 0x7, 15.0, 21.3}, {"OE3AAA", 1, 2, NO_PAYLOAD, 0, 0, 12.0, NAN},
                          {"OE3TEC", 15, 1, 10, 7936, 0xFFFE, 30.0, 38.5}, {"OE3TEC", 41, 2, 0, 300, 0x1, 2.0, -12.0}};
    int32_t n = 0;
    for (const Case& c : cases) {
        AnswerTable table = must(AnswerTable::create(4));
        AckCandidate cand{};
        cand.header = header_defaults();
        set_field(cand.header.source, c.source);
        cand.header.src_ssid = SsidCode(c.ssid);
        cand.header.dest = s.local_calls[c.local].address_hash;
        cand.header.seq = static_cast<uint16_t>(4700 + n);
        cand.header.mode = c.mode;
        cand.header.length = static_cast<uint16_t>(c.mode == NO_PAYLOAD ? 0 : must(payload_length(c.n_user)));
        cand.header.crc_ok = true;
        cand.payload_demodulated = c.mode != NO_PAYLOAD;
        cand.cw_ok = c.cw_ok;
        cand.codeword0_head[0] = 0x80;
        cand.sinr_payload_db = c.sinr_payload;
        cand.sinr_pilot_db = NAN;
        cand.sinr_header_db = c.sinr_header;
        const AckDecision d = decide_ack(cand, table, s);
        if (!d.succeeded()) {
            printf("ack %d %s not answered\n", n, status_name(d.status));
            return 1;
        }
        const Header ack = ack_header(cand, d, s);
        uint8_t packed[HEADER_BYTES];
        if (header_pack(ack, Span<uint8_t>(packed, HEADER_BYTES)).is_error())
            return 1;
        char hex[2 * HEADER_BYTES + 1];
        for (int32_t i = 0; i < HEADER_BYTES; i++)
            snprintf(hex + 2 * i, 3, "%02x", packed[i]);
        Buffer<Cf> out = must(Buffer<Cf>::create(must(builder.burst_length(false, 0, 0, 0))));
        if (builder.build_burst(ack, false, 0, 0, Span<const uint8_t>(), burst_render_defaults(), out.span()).is_error())
            return 1;
        const String digest = modem_test::sha256_hex(Span<const uint8_t>(reinterpret_cast<const uint8_t*>(out.data()), static_cast<size_t>(out.size()) * sizeof(Cf)));
        printf("ack %d %s %s %s\n", n, status_name(d.status), hex, digest.chars());
        n++;
    }
    return 0;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc == 2 && strcmp(argv[1], "--ack") == 0)
        return ack_hashes();
    if (argc != 1) {
        fprintf(stderr, "usage: tx_burst_hash [--ack]\n");
        return 2;
    }
    BurstBuilder builder = must(BurstBuilder::create(MAX_USER_BYTES, KAISER_BETA));
    const int32_t sizes[] = {1, 137, 496, 497, 2048, MAX_USER_BYTES};
    int32_t n_case = 0;
    for (int32_t render_id = 0; render_id < 3; render_id++) {
        BurstRender render = burst_render_defaults();
        if (render_id == 1) {
            render.ramp_symbols = 8;
            render.ramp_shape = RampShape::HANN_SQUARED;
        } else if (render_id == 2) {
            render.rms_dbfs = -20.0;
        }
        for (int32_t mode = -1; mode < N_MODES; mode++) {
            for (int32_t rate = 0; rate < (mode < 0 ? 1 : 3); rate++) {
                for (int32_t size : sizes) {
                    if (mode < 0 && size != sizes[0])
                        continue;
                    const bool has_payload = mode >= 0;
                    Header h = header_defaults();
                    h.type = TYPE_DATA;
                    h.seq = static_cast<uint16_t>(n_case);
                    const uint8_t call[6] = {'O', 'E', '3', 'T', 'E', 'C'};
                    if (!header_set_source(h, Span<const uint8_t>(call, 6)).has_value())
                        return 1;
                    const int32_t n_user = has_payload ? size : 0;
                    Buffer<uint8_t> user = must(Buffer<uint8_t>::create(n_user > 0 ? n_user : 1));
                    modem_test::fill_user_gen(1000 + static_cast<uint32_t>(n_case), user.slice(0, n_user));
                    auto len = builder.burst_length(has_payload, has_payload ? mode : 0, rate, n_user);
                    if (len.is_error())
                        return 1;
                    Buffer<Cf> out = must(Buffer<Cf>::create(len.value()));
                    auto built = builder.build_burst(h, has_payload, has_payload ? mode : 0, rate, user.slice(0, n_user), render, out.span());
                    if (built.is_error()) {
                        printf("case %d error\n", n_case);
                        return 1;
                    }
                    const String digest = modem_test::sha256_hex(Span<const uint8_t>(reinterpret_cast<const uint8_t*>(out.data()), static_cast<size_t>(out.size()) * sizeof(Cf)));
                    printf("case %d %d %d %d %d %s\n", n_case, mode, rate, n_user, render_id, digest.chars());
                    n_case++;
                }
            }
        }
    }
    return 0;
}

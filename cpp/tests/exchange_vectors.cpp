// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// kind "exchange" of cpp/tests/vectors/exchange.json (tools/gen_cpp_exchange_vectors.py, task 0093 D). Test code only.
#include "exchange_vectors.h"

#include <cmath>
#include <complex>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "base/buffer.h"
#include "exchange/ack_decision.h"
#include "exchange/ack_timing.h"
#include "exchange/answer_table.h"
#include "exchange/settings.h"
#include "frame/header.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "tx/burst.h"

using namespace test_framework;

namespace modem_test {

using modem::AckCandidate;
using modem::AddressHash;
using modem::DeviceSample;
using modem::DeviceSampleCount;
using modem::SsidCode;
using modem::AckDecision;
using modem::AnswerTable;
using modem::Header;
using modem::Settings;
using modem::Span;
typedef std::complex<float> Cf;

namespace {

Buffer<uint8_t> hex(const JsonValue& v) { return assert_ok("hex string of the vector file", hex_to_bytes(v.as_string())); }

std::string str(const JsonValue& v) { return std::string(v.as_string().chars()); }

Header header_from(const JsonValue& hex_value, bool crc_ok) {
    const Buffer<uint8_t> bytes = hex(hex_value);
    assert_equals("header bytes", HEADER_BYTES, bytes.size());
    Header h;
    modem::header_unpack(bytes.const_span(), h);
    h.crc_ok = crc_ok;
    return h;
}

// raw source field + byte 19 (the rest default)
Header header_with_source(const JsonValue& field_hex, int64_t ssid, int64_t seq) {
    const Buffer<uint8_t> field = hex(field_hex);
    assert_equals("source field bytes", CALLSIGN_FIELD_LEN, field.size());
    Header h = modem::header_defaults();
    for (int32_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        h.source.bytes[i] = field[i];
    h.src_ssid = SsidCode(static_cast<uint8_t>(ssid));
    h.seq = static_cast<uint16_t>(seq);
    return h;
}

Settings settings_from(const JsonValue& s) {
    Settings out{};
    out.acks_enabled = s.get("acks_enabled").as_bool();
    out.answer_header_only = s.get("answer_header_only").as_bool();
    const JsonValue calls = s.get("local_calls");
    assert_true("1 .. MAX_LOCAL_CALLS local calls in the file", calls.count() >= 1 && calls.count() <= MAX_LOCAL_CALLS);
    out.n_local_calls = calls.count();
    for (int32_t i = 0; i < calls.count(); i++) {
        const JsonValue c = calls.at(i);
        out.local_calls[i].address_hash = AddressHash(static_cast<uint16_t>(c.get("hash").as_int()));
        const Buffer<uint8_t> base = hex(c.get("base_hex"));
        assert_equals("base bytes", CALLSIGN_FIELD_LEN, base.size());
        for (int32_t k = 0; k < CALLSIGN_FIELD_LEN; k++)
            out.local_calls[i].base.bytes[k] = base[k];
        out.local_calls[i].ssid_code = SsidCode(static_cast<uint8_t>(c.get("ssid").as_int()));
    }
    out.min_ack_delay = DeviceSampleCount(s.get("min_ack_delay").as_int());
    out.turnaround = DeviceSampleCount(s.get("turnaround").as_int());
    out.ack_duration = DeviceSampleCount(s.get("ack_duration").as_int());
    const JsonValue d = s.get("decode");
    out.decode.c0 = static_cast<float>(d.get("c0").as_number());
    out.decode.c1_per_bit = static_cast<float>(d.get("c1_per_bit").as_number());
    const JsonValue c2 = d.get("c2_per_symbol");
    assert_equals("c2 values in the file", static_cast<int32_t>(PAYLOAD_RATES_COUNT), c2.count());
    for (int32_t r = 0; r < c2.count(); r++)
        out.decode.c2_per_symbol[r] = static_cast<float>(c2.at(r).as_number());
    out.decode.streaming = d.get("streaming").as_bool();
    out.decode.k = static_cast<float>(d.get("k").as_number());
    out.decode.margin = DeviceSampleCount(d.get("margin").as_int());
    out.decode.tx_output_latency = DeviceSampleCount(d.get("tx_output_latency").as_int());
    out.answer_expiry = DeviceSampleCount(s.get("answer_expiry").as_int());
    return out;
}

double number_or_nan(const JsonValue& v) { return v.type() == JsonType::NULL_VALUE ? NAN : v.as_number(); }

AckCandidate candidate_from(const JsonValue& c) {
    AckCandidate out{};
    out.header = header_from(c.get("header_hex"), c.get("crc_ok").as_bool());
    out.payload_demodulated = c.get("payload_demodulated").as_bool();
    out.cw_ok = static_cast<uint16_t>(c.get("cw_ok").as_int());
    const Buffer<uint8_t> head = hex(c.get("cw0_hex"));
    assert_equals("codeword 0 head bytes", OFFSET_BYTES, head.size());
    for (int32_t i = 0; i < OFFSET_BYTES; i++)
        out.codeword0_head[i] = head[i];
    const JsonValue sinr = c.get("sinr");
    out.sinr_payload_db = number_or_nan(sinr.at(0));
    out.sinr_pilot_db = number_or_nan(sinr.at(1));
    out.sinr_header_db = number_or_nan(sinr.at(2));
    out.burst_end = DeviceSample(c.get("end").as_int());
    return out;
}

// the packed ACK header of an answered decision against the stored bytes
bool ack_bytes_equal(const AckCandidate& c, const AckDecision& d, const Settings& s, const JsonValue& expected_hex) {
    const Header ack = modem::ack_header(c, d, s);
    uint8_t packed[HEADER_BYTES];
    assert_no_error("header_pack of the ACK", modem::header_pack(ack, Span<uint8_t>(packed, HEADER_BYTES)));
    const Buffer<uint8_t> expected = hex(expected_hex);
    return expected.size() == HEADER_BYTES && memcmp(packed, expected.const_span().data(), HEADER_BYTES) == 0;
}

void check_constants(const JsonValue& k) {
    expect_equals("ACK_FLAG", k.get("ACK_FLAG").as_int(), ACK_FLAG);
    expect_equals("OFFSET_BYTES", k.get("OFFSET_BYTES").as_int(), OFFSET_BYTES);
    expect_equals("MAX_SSID_CODE", k.get("MAX_SSID_CODE").as_int(), MAX_SSID_CODE);
    expect_equals("MAX_LOCAL_CALLS", k.get("MAX_LOCAL_CALLS").as_int(), MAX_LOCAL_CALLS);
    expect_equals("BROADCAST", k.get("BROADCAST").as_int(), BROADCAST);
}

int32_t check_source_addresses(const JsonValue& rows) {
    int32_t differs = 0;
    for (int32_t i = 0; i < rows.count(); i++) {
        const JsonValue r = rows.at(i);
        const Header h = header_with_source(r.get("field_hex"), r.get("ssid").as_int(), 1);
        const modem::SourceAddress a = modem::source_address(h);
        const std::string where = "source address " + std::to_string(i) + " (field " + str(r.get("field_hex")) + ", SSID " + std::to_string(r.get("ssid").as_int()) + ")";
        expect_equals(where + ": status", str(r.get("status")), std::string(modem::status_name(a.status)));
        if (a.succeeded() && r.get("hash").is_valid())
            expect_equals(where + ": hash of the text as received", r.get("hash").as_int(), a.hash.value());
        if (r.get("canonical_differs").is_valid())
            differs++;
    }
    return differs;
}

int32_t check_single(const JsonValue& cases, const JsonValue& all_settings) {
    int32_t answered = 0;
    for (int32_t i = 0; i < cases.count(); i++) {
        const JsonValue c = cases.at(i);
        const std::string where = "single case " + std::to_string(i) + " '" + str(c.get("name")) + "'";
        const Settings s = settings_from(all_settings.at(static_cast<int32_t>(c.get("settings").as_int())));
        AnswerTable table = assert_ok("answer table", AnswerTable::create(8));
        const JsonValue before = c.get("table");
        for (int32_t k = 0; k < before.count(); k++) {
            const JsonValue e = before.at(k);
            table.record(header_with_source(e.get("field_hex"), e.get("ssid").as_int(), e.get("seq").as_int()), DeviceSample(e.get("end").as_int()), s.answer_expiry);
        }
        const AckCandidate cand = candidate_from(c.get("candidate"));
        const AckDecision d = modem::decide_ack(cand, table, s);
        expect_equals(where + ": status", str(c.get("status")), std::string(modem::status_name(d.status)));
        expect_equals(where + ": addressed local call", c.get("local_call").as_int(), d.local_call);
        if (d.succeeded() && c.get("ack_hex").is_valid()) {
            answered++;
            expect_true(where + ": ACK header bytes are rx_v1.ack_for_burst's", ack_bytes_equal(cand, d, s, c.get("ack_hex")));
        }
        // recorded now: an entry with this sequence that is still live one expiry after the burst end
        expect_equals(where + ": in the table afterwards", c.get("in_table_after").as_bool(), table.contains(cand.header, cand.burst_end + s.answer_expiry, s.answer_expiry));
    }
    return answered;
}

void check_exchanges(const JsonValue& scenarios, const JsonValue& all_settings, int64_t expected_divergences, int32_t& n_tx, int32_t& n_answers) {
    int64_t divergences = 0;
    for (int32_t i = 0; i < scenarios.count(); i++) {
        const JsonValue sc = scenarios.at(i);
        const Settings s = settings_from(all_settings.at(static_cast<int32_t>(sc.get("settings").as_int())));
        AnswerTable table = assert_ok("answer table", AnswerTable::create(static_cast<int32_t>(sc.get("capacity").as_int())));
        const JsonValue txs = sc.get("transmissions");
        for (int32_t k = 0; k < txs.count(); k++) {
            const JsonValue t = txs.at(k);
            const std::string where = "exchange '" + str(sc.get("name")) + "' transmission " + std::to_string(k);
            const AckCandidate cand = candidate_from(t.get("candidate"));
            const AckDecision d = modem::decide_ack(cand, table, s);
            n_tx++;
            expect_equals(where + ": status of rules 1-7", str(t.get("status")), std::string(modem::status_name(d.status)));
            if (t.get("divergence").is_valid()) {
                divergences++;
                expect_true(where + ": a marked divergence differs from run_exchange", d.succeeded() != t.get("run_exchange").as_bool());
            } else {
                expect_equals(where + ": the answer of run_exchange", t.get("run_exchange").as_bool(), d.succeeded());
            }
            if (d.succeeded()) {
                n_answers++;
                expect_true(where + ": ACK header bytes are rx_v1.ack_for_burst's", ack_bytes_equal(cand, d, s, t.get("ack_hex")));
            }
        }
    }
    expect_equals("transmissions where the rules and run_exchange differ (reported, review package 0093 D)", expected_divergences, divergences);
}

double check_ack_bursts(const JsonValue& bursts) {
    modem::BurstBuilder builder = assert_ok("BurstBuilder", modem::BurstBuilder::create(1, KAISER_BETA));
    double worst = 0.0;
    for (int32_t i = 0; i < bursts.count(); i++) {
        const JsonValue b = bursts.at(i);
        const std::string where = "ACK burst '" + str(b.get("name")) + "'";
        const Header h = header_from(b.get("header_hex"), true);
        uint8_t packed[HEADER_BYTES];
        assert_no_error("header_pack", modem::header_pack(h, Span<uint8_t>(packed, HEADER_BYTES)));
        const Buffer<uint8_t> expected = hex(b.get("header_hex"));
        expect_bits_equal(where + ": packed header", expected.const_span(), Span<const uint8_t>(packed, HEADER_BYTES));
        const int32_t n = static_cast<int32_t>(b.get("n_samples").as_int());
        expect_equals(where + ": burst_length", n, assert_ok("burst_length", builder.burst_length(false, 0, 0, 0)));
        Buffer<Cf> out = assert_ok("Buffer for the ACK burst", Buffer<Cf>::create(n));
        (void)assert_ok(where, builder.build_burst(h, false, 0, 0, Span<const uint8_t>(), modem::burst_render_defaults(), out.span()));
        const int32_t stride = static_cast<int32_t>(b.get("stride").as_int());
        const JsonValue x = b.get("samples");
        assert_equals(where + ": stored samples", 2 * ((n + stride - 1) / stride), x.count());
        double err = 0.0;
        for (int32_t j = 0; j < x.count() / 2; j++) {
            const Cf y = out[j * stride];
            err = std::fmax(err, std::hypot(y.real() - x.at(2 * j).as_number(), y.imag() - x.at(2 * j + 1).as_number()));
        }
        const double rms = b.get("rms").as_number();
        expect_near(where + ": samples against frame_v1.build_burst (error relative to the RMS)", 0.0, err / rms, 1e-5);
        worst = std::fmax(worst, err / rms);
    }
    return worst;
}

// a burst with the stored header that ended at `end`
AckCandidate burst_from(const JsonValue& header_hex_value, int64_t end) {
    AckCandidate c{};
    c.header = header_from(header_hex_value, true);
    c.burst_end = DeviceSample(end);
    return c;
}

void check_timing(const JsonValue& rows, const JsonValue& all_settings) {
    for (int32_t i = 0; i < rows.count(); i++) {
        const JsonValue r = rows.at(i);
        const Settings s = settings_from(all_settings.at(static_cast<int32_t>(r.get("settings").as_int())));
        const AckCandidate b = burst_from(r.get("header_hex"), r.get("burst_end").as_int());
        const modem::AckTiming t = modem::ack_timing(b, s);
        const std::string where = "timing " + str(r.get("profile")) + " min delay " + std::to_string(r.get("min_ack_delay_s").as_number()) + " " + str(r.get("burst"));
        expect_equals(where + ": earliest start", r.get("earliest_start").as_int(), t.earliest_start.index());
        expect_near(where + ": late after, within one sample of HwProfile.ack_timeout_for", static_cast<double>(r.get("late_after").as_int()),
                    static_cast<double>(t.late_after.index()), 1.0);
    }
}

// The per-burst late bound against HwProfile.ack_timeout_for over the 198 cells of the decode fit (task 0094 C.4): within one sample of Python's
// value rounded to samples. Returns the largest |C++ - Python exact| in samples (stated in the review package).
double check_decode_grid(const JsonValue& rows, const JsonValue& all_settings, int32_t& n_exact) {
    double worst = 0.0;
    n_exact = 0;
    for (int32_t i = 0; i < rows.count(); i++) {
        const JsonValue r = rows.at(i);
        const Settings s = settings_from(all_settings.at(static_cast<int32_t>(r.get("settings").as_int())));
        const Header h = header_from(r.get("header_hex"), true);
        const std::string where = "decode grid " + str(r.get("profile")) + " min delay " + std::to_string(r.get("min_ack_delay_s").as_number()) + " mode " +
                                  std::to_string(r.get("mode").as_int()) + " rate " + std::to_string(r.get("rate").as_int()) + " " +
                                  std::to_string(r.get("n_user").as_int()) + " B pass " + std::to_string(r.get("pass").as_int());
        const double f = r.get("f_exact").as_number();
        expect_near(where + ": decode-ready time (samples)", f, static_cast<double>(modem::decode_ready(h, s.decode)), 1e-3 + 1e-6 * f);
        const int64_t bound = modem::late_ack_bound(h, s).count();
        expect_near(where + ": late bound within one sample of ack_timeout_for", static_cast<double>(r.get("late_bound").as_int()), static_cast<double>(bound), 1.0);
        if (bound == r.get("late_bound").as_int())
            n_exact++;
        worst = std::fmax(worst, std::fabs(static_cast<double>(bound) - r.get("late_bound_exact").as_number()));
    }
    return worst;
}

// The 165 cells of the update 81 report: the receiver's own ACK, started at max(earliest start, burst end + its own decode-ready time), is never late.
int32_t check_late_grid(const JsonValue& rows, const JsonValue& all_settings, int64_t& min_slack) {
    int32_t late = 0;
    min_slack = INT64_MAX;
    for (int32_t i = 0; i < rows.count(); i++) {
        const JsonValue r = rows.at(i);
        const Settings s = settings_from(all_settings.at(static_cast<int32_t>(r.get("settings").as_int())));
        const AckCandidate b = burst_from(r.get("header_hex"), 987654321);
        const DeviceSample ready = b.burst_end + DeviceSampleCount(static_cast<int64_t>(std::ceil(static_cast<double>(modem::decode_ready(b.header, s.decode)))));
        const DeviceSample earliest = modem::ack_timing(b, s).earliest_start;
        const DeviceSample start = ready > earliest ? ready : earliest;
        const bool is_late = modem::ack_is_late(b, start, s);   // its end against the bound
        const int64_t slack = ((b.burst_end + modem::late_ack_bound(b.header, s)) - (start + s.ack_duration)).count();
        if (slack < min_slack)
            min_slack = slack;
        expect_true("late grid mode " + std::to_string(r.get("mode").as_int()) + " rate " + std::to_string(r.get("rate").as_int()) + " " +
                        std::to_string(r.get("n_user").as_int()) + " B: the ACK at the receiver's own decode-ready time is not late",
                    !is_late);
        late += is_late ? 1 : 0;
    }
    return late;
}

}  // namespace

Settings exchange_settings_from_json(const JsonValue& settings) { return settings_from(settings); }

void check_exchange(const JsonValue& root, const char* path) {
    check_constants(root.get("constants"));
    const JsonValue all_settings = root.get("settings");
    for (int32_t i = 0; i < all_settings.count(); i++)
        expect_no_error("settings " + std::to_string(i) + " pass check_settings", modem::check_settings(settings_from(all_settings.at(i))));
    const int32_t differs = check_source_addresses(root.get("source_address"));
    const int32_t answered = check_single(root.get("single"), all_settings);
    int32_t n_tx = 0, n_answers = 0;
    check_exchanges(root.get("exchanges"), all_settings, root.get("divergences").as_int(), n_tx, n_answers);
    expect_equals("number of exchange transmissions", root.get("exchange_transmissions").as_int(), n_tx);
    const double worst = check_ack_bursts(root.get("ack_bursts"));
    check_timing(root.get("timing"), all_settings);
    int32_t n_exact = 0;
    const double bound_err = check_decode_grid(root.get("decode_grid"), all_settings, n_exact);
    int64_t min_slack = 0;
    const int32_t late = check_late_grid(root.get("late_grid"), all_settings, min_slack);
    printf("    %s: %d source addresses (%d where Python re-canonicalises), %d single bursts (%d answered), %d exchanges with %d transmissions "
           "(%d answered, %lld divergences from run_exchange), %d ACK bursts (largest error %.3g of the RMS), %d timing rows, decode grid %d rows "
           "(late bound equal to Python's rounded value in %d, largest |C++ - exact| %.3f samples), late grid %d cells (%d late, smallest margin of the ACK's end %lld samples)\n",
           path, root.get("source_address").count(), differs, root.get("single").count(), answered, root.get("exchanges").count(), n_tx, n_answers,
           static_cast<long long>(root.get("divergences").as_int()), root.get("ack_bursts").count(), worst, root.get("timing").count(),
           root.get("decode_grid").count(), n_exact, bound_err, root.get("late_grid").count(), late, static_cast<long long>(min_slack));
}

}  // namespace modem_test

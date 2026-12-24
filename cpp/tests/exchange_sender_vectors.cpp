// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// kind "exchange_sender" of cpp/tests/vectors/exchange_sender.json (tools/gen_cpp_exchange_sender_vectors.py, task 0097 D.1). Test code only.
#include "exchange_sender_vectors.h"

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <string>

#include "base/buffer.h"
#include "exchange/exchange_sender.h"
#include "exchange/settings.h"
#include "exchange_vectors.h"
#include "frame/header.h"
#include "modem_constants.h"
#include "test_framework.h"

using namespace test_framework;

namespace modem_test {

using modem::DeviceSample;
using modem::DeviceSampleCount;
using modem::ExchangeAction;
using modem::ExchangeJob;
using modem::ExchangeSender;
using modem::ExchangeStatus;
using modem::ExchangeStep;
using modem::Header;
using modem::Settings;

namespace {

Header header_of(const JsonValue& hex_value, bool crc_ok) {
    const Buffer<uint8_t> bytes = assert_ok("hex string of the vector file", hex_to_bytes(hex_value.as_string()));
    assert_equals("header bytes", HEADER_BYTES, bytes.size());
    Header h;
    modem::header_unpack(bytes.const_span(), h);
    h.crc_ok = crc_ok;
    return h;
}

ExchangeJob job_from(const JsonValue& j) {
    ExchangeJob job{};
    job.seq = static_cast<uint16_t>(j.get("seq").as_int());
    job.sender = modem::AddressHash(static_cast<uint16_t>(j.get("sender").as_int()));
    job.peer = modem::AddressHash(static_cast<uint16_t>(j.get("peer").as_int()));
    job.mode = static_cast<uint8_t>(j.get("mode").as_int());
    job.rate = static_cast<uint8_t>(j.get("rate").as_int());
    job.probe = j.get("probe").as_bool();
    job.ack_requested = j.get("ack_requested").as_bool();
    job.retry_max = static_cast<int32_t>(j.get("retry_max").as_int());
    const JsonValue sizes = j.get("codeword_bytes");
    job.n_codewords = sizes.count();
    assert_true("at most MAX_CODEWORDS codewords in the file", job.n_codewords <= MAX_CODEWORDS);
    for (int32_t c = 0; c < job.n_codewords; c++)
        job.codeword_bytes[c] = static_cast<int32_t>(sizes.at(c).as_int());
    job.probe_slack = DeviceSampleCount(j.get("probe_slack").as_int());
    return job;
}

const char* step_name(ExchangeStep s) { return s == ExchangeStep::TRANSMIT ? "TRANSMIT" : s == ExchangeStep::WAIT_ACK ? "WAIT_ACK" : "DONE"; }

// the Python number of samples of a distance against the integer the C++ gave, within the file's tolerance
void expect_time(const std::string& where, double python_samples, int64_t cpp_samples, double tolerance) {
    expect_true(where + ": Python " + std::to_string(python_samples) + " samples, C++ " + std::to_string(cpp_samples) + " (tolerance " +
                    std::to_string(tolerance) + ")",
                std::fabs(python_samples - static_cast<double>(cpp_samples)) <= tolerance);
}

void expect_step(const std::string& where, const ExchangeAction& a, ExchangeStep step, bool is_new) {
    expect_equals(where + ": step", std::string(step_name(step)), std::string(step_name(a.step)));
    expect_equals(where + ": is_new", is_new, a.is_new);
}

// one scenario; returns the number of transmissions replayed
int32_t replay(const JsonValue& sc, const JsonValue& all_settings, double tolerance, int32_t& n_noise) {
    const std::string name = std::string(sc.get("name").as_string().chars());
    const Settings settings = exchange_settings_from_json(all_settings.at(static_cast<int32_t>(sc.get("settings").as_int())));
    const ExchangeJob job = job_from(sc.get("job"));
    ExchangeSender sender;
    expect_true(name + ": idle before start", !sender.active());
    const int64_t start = sc.get("start").as_int();
    ExchangeAction a = assert_ok(name + ": start", sender.start(job, DeviceSample(start), settings));
    const JsonValue steps = sc.get("steps");
    int64_t prev_end = start;
    double prev_next = 0.0;
    int32_t replayed = 0;
    for (int32_t i = 0; i < steps.count(); i++) {
        const JsonValue st = steps.at(i);
        const std::string where = name + " transmission " + std::to_string(i);
        const int64_t burst_end = st.get("burst_end").as_int();
        expect_step(where, a, ExchangeStep::TRANSMIT, true);
        expect_true(where + ": active", sender.active());
        expect_equals(where + ": codeword mask", st.get("codeword_mask").as_int(), static_cast<int64_t>(a.codeword_mask));
        expect_equals(where + ": user bytes", st.get("n_user").as_int(), static_cast<int64_t>(a.n_user_bytes));
        expect_equals(where + ": header length", st.get("header_length").as_int(), static_cast<int64_t>(a.header_length));
        if (i == 0)
            expect_equals(where + ": first start", start, a.at.index());
        else
            expect_time(where + ": start of the repeat", prev_next, a.at.index() - prev_end, tolerance);
        replayed++;
        a = sender.on_transmitted(DeviceSample(burst_end));
        const std::string event = std::string(st.get("event").as_string().chars());
        if (event == "none") {
            expect_step(where, a, ExchangeStep::DONE, true);
            expect_equals(where + ": status", std::string("SENT"), std::string(modem::status_name(a.status)));
            expect_time(where + ": channel free after TA / 2", st.get("next_offset").as_number(), a.at.index() - burst_end, tolerance);
            expect_true(where + ": not active after DONE", !sender.active());
            prev_end = burst_end;
            prev_next = st.get("next_offset").as_number();
            continue;
        }
        expect_step(where, a, ExchangeStep::WAIT_ACK, true);
        expect_time(where + ": end of the ACK slot (the late bound)", st.get("bound").as_number(), a.at.index() - burst_end, tolerance);
        const int64_t deadline = a.at.index();
        const JsonValue noise = st.get("noise");
        if (noise.is_valid()) {   // ACKs of other exchanges: ignored, nothing changes
            for (int32_t n = 0; n < noise.count(); n++) {
                const Header h = header_of(noise.at(n).get("header_hex"), noise.at(n).get("crc_ok").as_bool());
                const int64_t before = sender.ignored_acks();
                const ExchangeAction r = sender.on_ack(h, DeviceSample(burst_end + 1000));
                expect_step(where + " noise " + std::to_string(n), r, ExchangeStep::WAIT_ACK, false);
                expect_equals(where + " noise " + std::to_string(n) + ": counted as ignored", before + 1, sender.ignored_acks());
                n_noise++;
            }
        }
        if (event == "timeout") {
            const ExchangeAction r = sender.on_frontier(DeviceSample(deadline));
            expect_step(where + " frontier at the bound", r, ExchangeStep::WAIT_ACK, false);
            a = sender.on_frontier(DeviceSample(deadline + 1));
        } else {
            const Header h = header_of(st.get("ack_hex"), true);
            a = sender.on_ack(h, DeviceSample(burst_end + st.get("ack_end_offset").as_int()));
            if (event == "late_ack")
                expect_true(where + ": the late ACK ends after the bound", burst_end + st.get("ack_end_offset").as_int() > deadline);
            else
                expect_true(where + ": the ACK ends inside the slot", burst_end + st.get("ack_end_offset").as_int() <= deadline);
        }
        expect_true(where + ": the event made a new action", a.is_new);
        expect_time(where + ": next start or channel free", st.get("next_offset").as_number(), a.at.index() - burst_end, tolerance);
        prev_end = burst_end;
        prev_next = st.get("next_offset").as_number();
        if (i + 1 < steps.count())
            expect_step(where, a, ExchangeStep::TRANSMIT, true);
    }
    const JsonValue fin = sc.get("final");
    expect_step(name + " end", a, ExchangeStep::DONE, true);
    expect_true(name + ": not active at the end", !sender.active());
    expect_equals(name + ": status", std::string(fin.get("status").as_string().chars()), std::string(modem::status_name(a.status)));
    const modem::ExchangeOutcome& o = sender.outcome();
    expect_equals(name + ": outcome status", std::string(fin.get("status").as_string().chars()), std::string(modem::status_name(o.status)));
    expect_equals(name + ": transmissions", fin.get("transmissions").as_int(), static_cast<int64_t>(o.transmissions));
    expect_equals(name + ": confirmed codewords", fin.get("confirmed_mask").as_int(), static_cast<int64_t>(o.confirmed_mask));
    expect_equals(name + ": late ACKs", fin.get("late_acks").as_int(), static_cast<int64_t>(o.late_acks));
    expect_equals(name + ": report of the last ACK that counted", fin.get("sinr_last_ack").as_int(), static_cast<int64_t>(o.sinr_code));
    expect_equals(name + ": free_at is the last action's time", a.at.index(), o.free_at.index());
    return replayed;
}

}  // namespace

void check_exchange_sender(const JsonValue& root, const char* path) {
    const JsonValue constants = root.get("constants");
    expect_equals("MAX_CODEWORDS", constants.get("MAX_CODEWORDS").as_int(), static_cast<int64_t>(MAX_CODEWORDS));
    expect_equals("BROADCAST", constants.get("BROADCAST").as_int(), static_cast<int64_t>(BROADCAST));
    const JsonValue all_settings = root.get("settings");
    const double tolerance = root.get("tolerance_samples").as_number();
    const JsonValue scenarios = root.get("scenarios");
    int32_t n_tx = 0;
    int32_t n_noise = 0;
    for (int32_t i = 0; i < scenarios.count(); i++)
        n_tx += replay(scenarios.at(i), all_settings, tolerance, n_noise);
    expect_equals("number of transmissions in the file", root.get("transmissions").as_int(), static_cast<int64_t>(n_tx));
    printf("    %s: %d exchanges, %d transmissions replayed action by action against run_exchange, %d noise ACKs ignored, times within %.1f samples\n", path,
           scenarios.count(), n_tx, n_noise, tolerance);
}

}  // namespace modem_test

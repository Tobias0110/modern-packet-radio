// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "tx_shape_vectors.h"

#include <cmath>
#include <complex>
#include <cstdio>
#include <cstdlib>

#include "base/buffer.h"
#include "fec/bit_packing.h"
#include "frame/header.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "tx/burst.h"
#include "tx/mapper.h"
#include "tx/pilots.h"
#include "tx/pulse.h"
#include "tx/sequences.h"

using namespace test_framework;

namespace modem_test {

using modem::Buffer;
using modem::Header;
using modem::Span;
using modem::String;
typedef std::complex<float> Cf;

namespace {

// Largest deviations seen, reported at the end (the bound itself is checked with expect_near at each comparison)
struct Worst {
    double mapping = 0.0;
    double pilots = 0.0;
    double sequences = 0.0;
    double taps = 0.0;
    double ramps = 0.0;
    double shapes = 0.0;
    double burst_relative = 0.0;   // largest |error| / burst RMS
    double burst_absolute = 0.0;
};

void track(double& worst, double error) {
    if (error > worst)
        worst = error;
}

Buffer<uint8_t> hex_bytes(const JsonValue& v) {
    return assert_ok("hex string of the vector file", hex_to_bytes(v.as_string()));
}

// first n_bits of a hex string of packed bits, one bit per byte
Buffer<uint8_t> hex_bits(const JsonValue& v, int32_t n_bits) {
    const Buffer<uint8_t> bytes = hex_bytes(v);
    Buffer<uint8_t> all = assert_ok("Buffer for the unpacked bits", Buffer<uint8_t>::create(8 * bytes.size()));
    modem::unpack_bits(bytes.const_span(), all.span());
    assert_true("the hex string holds at least n_bits bits", n_bits <= all.size());
    Buffer<uint8_t> bits = assert_ok("Buffer for the first n_bits bits", Buffer<uint8_t>::create(n_bits));
    for (int32_t i = 0; i < n_bits; i++)
        bits[i] = all[i];
    return bits;
}

// [[re, im], ...] (stage files)
Buffer<Cf> pairs(const JsonValue& v) {
    Buffer<Cf> out = assert_ok("Buffer for the complex values", Buffer<Cf>::create(v.count()));
    for (int32_t i = 0; i < v.count(); i++)
        out[i] = Cf(static_cast<float>(v.at(i).at(0).as_number()), static_cast<float>(v.at(i).at(1).as_number()));
    return out;
}

// [re, im, re, im, ...] (this generator)
Buffer<Cf> flat_complex(const JsonValue& v) {
    Buffer<Cf> out = assert_ok("Buffer for the complex values", Buffer<Cf>::create(v.count() / 2));
    for (int32_t i = 0; i < v.count() / 2; i++)
        out[i] = Cf(static_cast<float>(v.at(2 * i).as_number()), static_cast<float>(v.at(2 * i + 1).as_number()));
    return out;
}

Buffer<float> numbers(const JsonValue& v) {
    Buffer<float> out = assert_ok("Buffer for the values", Buffer<float>::create(v.count()));
    for (int32_t i = 0; i < v.count(); i++)
        out[i] = static_cast<float>(v.at(i).as_number());
    return out;
}

// largest |a - b| over two complex arrays of equal size
double max_difference(Span<const Cf> a, Span<const Cf> b) {
    expect_equals("number of values compared", b.size(), a.size());
    double worst = 0.0;
    for (ptrdiff_t i = 0; i < a.size() && i < b.size(); i++)
        worst = std::fmax(worst, std::abs(std::complex<double>(a[i]) - std::complex<double>(b[i])));
    return worst;
}

Header header_of(const JsonValue& f) {
    Header h = modem::header_defaults();
    const String source = f.get("source").as_string();
    expect_true("header_set_source accepts the callsign", modem::header_set_source(h, Span<const uint8_t>(reinterpret_cast<const uint8_t*>(source.chars()), source.length())).has_value());
    h.type = static_cast<uint8_t>(f.get("type").as_int());
    h.version = static_cast<uint8_t>(f.get("version").as_int());
    h.dest = modem::AddressHash(static_cast<uint16_t>(f.get("dest").as_int()));
    h.seq = static_cast<uint16_t>(f.get("seq").as_int());
    h.mode = static_cast<uint8_t>(f.get("mode").as_int());
    h.rate = static_cast<uint8_t>(f.get("rate").as_int());
    h.length = static_cast<uint16_t>(f.get("length").as_int());
    h.ack = static_cast<uint16_t>(f.get("ack").as_int());
    h.sinr = static_cast<uint8_t>(f.get("sinr").as_int());
    h.src_ssid = modem::SsidCode(static_cast<uint8_t>(f.get("src_ssid").as_int()));
    return h;
}

constexpr double SYMBOL_TOLERANCE = 1e-6;   // symbols are unit-energy float32 values: float rounding is 6e-8

// ---------------------------------------------------------------- tx_stages.json
void check_stage_mapper_and_sequences(const JsonValue& stages, Worst& worst) {
    const JsonValue mapping = stages.get("mapping");
    for (int32_t bps = 2; bps <= 6; bps += 2) {
        char key[2] = {static_cast<char>('0' + bps), 0};
        const JsonValue table = mapping.get(key).get("table");
        expect_true("the mapping table has 2^bps entries", table.is_valid() && table.count() == (1 << bps));
        expect_near("corner amplitude of the constellation", mapping.get(key).get("corner_amplitude").as_number(), modem::corner_amplitude(bps), 1e-12);
        for (int32_t i = 0; i < table.count(); i++) {
            const int64_t value = table.at(i).get("bits").as_int();
            uint8_t bits[6];
            for (int32_t j = 0; j < bps; j++)
                bits[j] = static_cast<uint8_t>((value >> (bps - 1 - j)) & 1);
            Cf symbol;
            expect_true("qam_map of one symbol succeeds", modem::qam_map(Span<const uint8_t>(bits, bps), bps, Span<Cf>(&symbol, 1)).has_value());
            const double error = std::abs(std::complex<double>(symbol) - std::complex<double>(table.at(i).get("symbol").at(0).as_number(), table.at(i).get("symbol").at(1).as_number()));
            expect_near("mapped symbol agrees with the Python symbol", 0.0, error, SYMBOL_TOLERANCE);
            track(worst.mapping, error);
        }
    }
    // the symbols of the 11 modes: interleaved bits -> qam_map
    const JsonValue modes = stages.get("modes");
    assert_equals("number of modes", modes.count(), N_MODES);
    for (int32_t i = 0; i < modes.count(); i++) {
        const JsonValue m = modes.at(i);
        const int32_t bps = static_cast<int32_t>(m.get("bits_per_symbol").as_int());
        const int32_t n_bits = static_cast<int32_t>(m.get("n_tx_bits").as_int());
        expect_equals("bits per symbol of the mode", bps, MODE_BITS_PER_SYMBOL[i]);
        const Buffer<uint8_t> bits = hex_bits(m.get("interleaved_hex"), n_bits);
        const Buffer<Cf> expected = pairs(m.get("symbols"));
        Buffer<Cf> got = assert_ok("Buffer for the mapped symbols", Buffer<Cf>::create(modem::qam_symbol_count(n_bits, bps)));
        expect_true("qam_map succeeds", modem::qam_map(bits.const_span(), bps, got.span()).has_value());
        const double error = max_difference(got.const_span(), expected.const_span());
        expect_near("mapped symbols of the mode agree with the Python symbols", 0.0, error, SYMBOL_TOLERANCE);
        track(worst.mapping, error);
    }
    // Frank
    const JsonValue frank = stages.get("frank");
    const Buffer<Cf> preamble = pairs(frank.get("preamble_8x8"));
    Buffer<Cf> got8 = assert_ok("Buffer for the 8 x 8 Frank sequence", Buffer<Cf>::create(64));
    expect_true("frank of the preamble succeeds", modem::frank(FRANK_M, got8.span()).has_value());
    track(worst.sequences, max_difference(got8.const_span(), preamble.const_span()));
    const Buffer<Cf> training = pairs(frank.get("training_6x6"));
    Buffer<Cf> got6 = assert_ok("Buffer for the 6 x 6 Frank sequence", Buffer<Cf>::create(TRAIN_LEN));
    expect_true("frank of the training sequence succeeds", modem::frank(TRAINING_FRANK_M, got6.span()).has_value());
    track(worst.sequences, max_difference(got6.const_span(), training.const_span()));
    expect_true("Frank sequences agree with the Python sequences within the tolerance", worst.sequences <= SYMBOL_TOLERANCE);
    // segment amplitudes
    const JsonValue amplitudes = stages.get("segment_amplitude");
    for (int32_t i = 0; i < amplitudes.count(); i++)
        expect_near("segment amplitude", amplitudes.member_value(i).as_number(), modem::segment_amplitude(static_cast<int32_t>(strtoll(amplitudes.member_key(i).chars(), nullptr, 10))), 1e-15);
    // pilot mask and values
    const JsonValue masks = stages.get("pilot_mask");
    for (int32_t i = 0; i < masks.count(); i++) {
        const JsonValue c = masks.at(i);
        const int32_t n_data = static_cast<int32_t>(c.get("n_data").as_int());
        const int32_t length = static_cast<int32_t>(c.get("length").as_int());
        expect_equals("length of the pilot block", length, modem::pilot_block_length(n_data, PILOT_SPACING));
        Buffer<uint8_t> mask = assert_ok("Buffer for the pilot mask", Buffer<uint8_t>::create(length));
        expect_true("pilot_mask succeeds", modem::pilot_mask(n_data, PILOT_SPACING, mask.span()).has_value());
        const JsonValue indices = c.get("pilot_indices");
        int32_t ones = 0;
        for (int32_t j = 0; j < length; j++)
            ones += mask[j];
        expect_equals("number of pilots in the mask", indices.count(), ones);
        for (int32_t j = 0; j < indices.count(); j++)
            expect_equals("mask at a stored pilot index", 1, mask[indices.at(j).as_int()]);
    }
    const JsonValue values = stages.get("pilot_values");
    for (int32_t i = 0; i < values.count(); i++) {
        const JsonValue c = values.at(i);
        const Buffer<Cf> expected = pairs(c.get("values"));
        Buffer<Cf> got = assert_ok("Buffer for the pilot values", Buffer<Cf>::create(expected.size()));
        expect_true("pilot_values succeeds", modem::pilot_values(static_cast<int32_t>(c.get("bps").as_int()), got.span()).has_value());
        track(worst.pilots, max_difference(got.const_span(), expected.const_span()));
    }
    const JsonValue wrap = stages.get("pilot_values_511_wrap");   // PRBS-9 period: 515 values, the last 5 are listed
    Buffer<Cf> long_run = assert_ok("Buffer for the pilot values over the PRBS period", Buffer<Cf>::create(wrap.get("n").as_int()));
    expect_true("pilot_values over the PRBS period succeeds", modem::pilot_values(static_cast<int32_t>(wrap.get("bps").as_int()), long_run.span()).has_value());
    const Buffer<Cf> tail = pairs(wrap.get("tail5"));
    track(worst.pilots, max_difference(long_run.const_span().slice(long_run.size() - 5, 5), tail.const_span()));
    expect_true("pilot values agree with the Python values within the tolerance", worst.pilots <= SYMBOL_TOLERANCE);
}

// the generic taps / ramp / shape stage vectors
void check_stage_pulse(const JsonValue& stages, const JsonValue& pulse_taps, Worst& worst) {
    const JsonValue taps = pulse_taps.get("taps");
    for (int32_t i = 0; i < taps.count(); i++) {
        const int32_t sps = static_cast<int32_t>(strtoll(taps.member_key(i).chars(), nullptr, 10));
        const JsonValue entry = taps.member_value(i);
        const int32_t n = static_cast<int32_t>(entry.get("n").as_int());
        assert_equals("number of RRC taps", n, modem::rrc_tap_count(sps, RRC_SPAN));
        Buffer<float> got = assert_ok("Buffer for the RRC taps", Buffer<float>::create(n));
        const Buffer<float> plain = numbers(entry.get("plain"));
        expect_true("rrc_taps without a window succeeds", modem::rrc_taps(RRC_ALPHA, sps, RRC_SPAN, 0.0, got.span()).has_value());
        for (int32_t j = 0; j < n; j++) {
            expect_near("RRC tap j without a window", plain[j], got[j], 1e-7);
            track(worst.taps, std::fabs(static_cast<double>(got[j]) - plain[j]));
        }
        const Buffer<float> kaiser = numbers(entry.get("kaiser6"));
        expect_true("rrc_taps with the Kaiser window succeeds", modem::rrc_taps(RRC_ALPHA, sps, RRC_SPAN, KAISER_BETA, got.span()).has_value());
        for (int32_t j = 0; j < n; j++) {
            expect_near("RRC tap j with the Kaiser window", kaiser[j], got[j], 1e-7);
            track(worst.taps, std::fabs(static_cast<double>(got[j]) - kaiser[j]));
        }
    }
    const JsonValue ramp = stages.get("ramp").get("rc_ramp_16");
    Buffer<float> window = assert_ok("Buffer for the ramp window", Buffer<float>::create(ramp.count()));
    modem::ramp_window(modem::RampShape::RAISED_COSINE, window.span());
    for (int32_t i = 0; i < ramp.count(); i++) {
        expect_near("raised-cosine ramp value i", ramp.at(i).as_number(), window[i], 1e-7);
        track(worst.ramps, std::fabs(window[i] - ramp.at(i).as_number()));
    }
    // shape(): 6 symbols at sps 8, Kaiser and plain taps, full convolution
    const JsonValue shape = stages.get("shape");
    const Buffer<Cf> symbols = pairs(shape.get("symbols"));
    const int32_t sps = static_cast<int32_t>(shape.get("sps").as_int());
    Buffer<float> taps_k = assert_ok("Buffer for the RRC taps", Buffer<float>::create(modem::rrc_tap_count(sps, RRC_SPAN)));
    for (int32_t variant = 0; variant < 2; variant++) {
        expect_true("rrc_taps for the shape variant succeeds", modem::rrc_taps(RRC_ALPHA, sps, RRC_SPAN, variant == 0 ? KAISER_BETA : 0.0, taps_k.span()).has_value());
        const Buffer<Cf> expected = pairs(shape.get(variant == 0 ? "default_kaiser" : "plain"));
        Buffer<Cf> got = assert_ok("Buffer for the shaped samples", Buffer<Cf>::create(symbols.size() * sps + taps_k.size() - 1));
        expect_true("shape_add succeeds", modem::shape_add(symbols.const_span(), sps, taps_k.const_span(), got.span()).has_value());
        const double error = max_difference(got.const_span(), expected.const_span());
        expect_near("shaped samples agree with the Python samples", 0.0, error, 1e-6);
        track(worst.shapes, error);
    }
}

// ---------------------------------------------------------------- this generator's own cases
void check_generated_cases(const JsonValue& root, Worst& worst) {
    const JsonValue maps = root.get("mapping");
    for (int32_t i = 0; i < maps.count(); i++) {
        const JsonValue c = maps.at(i);
        const int32_t bps = static_cast<int32_t>(c.get("bps").as_int());
        const int32_t n_bits = static_cast<int32_t>(c.get("n_bits").as_int());
        const Buffer<uint8_t> bits = hex_bits(c.get("bits_hex"), n_bits);
        const Buffer<Cf> expected = flat_complex(c.get("symbols"));
        expect_equals("number of mapped symbols", expected.size(), modem::qam_symbol_count(n_bits, bps));
        Buffer<Cf> got = assert_ok("Buffer for the mapped symbols", Buffer<Cf>::create(expected.size()));
        expect_true("qam_map succeeds", modem::qam_map(bits.const_span(), bps, got.span()).has_value());
        const double error = max_difference(got.const_span(), expected.const_span());
        expect_near("mapped symbols agree with the Python symbols", 0.0, error, SYMBOL_TOLERANCE);
        track(worst.mapping, error);
    }
    const JsonValue pilots = root.get("pilots");
    for (int32_t i = 0; i < pilots.count(); i++) {
        const JsonValue c = pilots.at(i);
        const int32_t bps = static_cast<int32_t>(c.get("bps").as_int());
        const int32_t spacing = static_cast<int32_t>(c.get("spacing").as_int());
        const int32_t n_data = static_cast<int32_t>(c.get("n_data").as_int());
        const Buffer<uint8_t> bits = hex_bits(c.get("bits_hex"), n_data * bps);
        Buffer<Cf> data = assert_ok("Buffer for the data symbols", Buffer<Cf>::create(n_data));
        expect_true("modem::qam_map(bits.const_span(), bps, data.span()).has_value()", modem::qam_map(bits.const_span(), bps, data.span()).has_value());
        const Buffer<Cf> expected = flat_complex(c.get("block"));
        expect_equals("length of the block with pilots", expected.size(), modem::pilot_block_length(n_data, spacing));
        Buffer<Cf> got = assert_ok("Buffer for the block with pilots", Buffer<Cf>::create(expected.size()));
        expect_true("insert_pilots succeeds", modem::insert_pilots(data.const_span(), bps, spacing, got.span()).has_value());
        const double error = max_difference(got.const_span(), expected.const_span());
        expect_near("block with pilots agrees with the Python block", 0.0, error, SYMBOL_TOLERANCE);
        track(worst.pilots, error);
        Buffer<uint8_t> mask = assert_ok("Buffer for the pilot mask", Buffer<uint8_t>::create(expected.size()));
        expect_true("pilot_mask succeeds", modem::pilot_mask(n_data, spacing, mask.span()).has_value());
        const String text = c.get("mask").as_string();
        expect_equals("length of the pilot mask", mask.size(), text.length());
        for (int32_t j = 0; j < mask.size() && j < text.length(); j++)
            expect_equals("pilot mask entry j", text[j] == '1' ? 1 : 0, mask[j]);
    }
    const JsonValue ramps = root.get("ramps");
    for (int32_t i = 0; i < ramps.count(); i++) {
        const JsonValue c = ramps.at(i);
        const String kind = c.get("kind").as_string();
        const modem::RampShape shape = kind.equals(String::from_literal("rc")) ? modem::RampShape::RAISED_COSINE
                                       : kind.equals(String::from_literal("hann2")) ? modem::RampShape::HANN_SQUARED
                                                                                    : modem::RampShape::BLACKMAN;
        const Buffer<float> expected = numbers(c.get("values"));
        Buffer<float> got = assert_ok("Buffer for the ramp window", Buffer<float>::create(expected.size()));
        modem::ramp_window(shape, got.span());
        for (int32_t j = 0; j < got.size(); j++) {
            expect_near("ramp value j", expected[j], got[j], 1e-7);
            track(worst.ramps, std::fabs(static_cast<double>(got[j]) - expected[j]));
        }
    }
    const JsonValue shapes = root.get("shapes");
    for (int32_t i = 0; i < shapes.count(); i++) {
        const JsonValue c = shapes.at(i);
        const int32_t sps = static_cast<int32_t>(c.get("sps").as_int());
        Buffer<float> taps = assert_ok("Buffer for the RRC taps", Buffer<float>::create(modem::rrc_tap_count(sps, RRC_SPAN)));
        expect_true("rrc_taps with the stored Kaiser beta succeeds", modem::rrc_taps(RRC_ALPHA, sps, RRC_SPAN, c.get("kaiser_beta").as_number(), taps.span()).has_value());
        const Buffer<Cf> symbols = flat_complex(c.get("symbols"));
        const Buffer<Cf> expected = flat_complex(c.get("samples"));
        Buffer<Cf> got = assert_ok("Buffer for the shaped samples", Buffer<Cf>::create(expected.size()));
        expect_true("shape_add succeeds", modem::shape_add(symbols.const_span(), sps, taps.const_span(), got.span()).has_value());
        const double error = max_difference(got.const_span(), expected.const_span());
        expect_near("shaped samples agree with the Python samples", 0.0, error, 1e-6);
        track(worst.shapes, error);
    }
}

// ---------------------------------------------------------------- complete bursts
void check_bursts(const JsonValue& root, modem::BurstBuilder& builder, Worst& worst) {
    const JsonValue bursts = root.get("bursts");
    expect_true("the vector file has at least four bursts", bursts.count() >= 4);
    for (int32_t i = 0; i < bursts.count(); i++) {
        const JsonValue b = bursts.at(i);
        const String name = b.get("name").as_string();
        const bool has_payload = b.get("has_payload").as_bool();
        const int32_t mode = static_cast<int32_t>(b.get("mode").as_int());
        const int32_t rate = static_cast<int32_t>(b.get("rate").as_int());
        const Buffer<uint8_t> user = hex_bytes(b.get("user_hex"));
        const Header header = header_of(b.get("header"));
        const int32_t n_samples = static_cast<int32_t>(b.get("n_samples").as_int());
        auto length = builder.burst_length(has_payload, mode, rate, static_cast<int32_t>(user.size()));
        expect_true("burst_length is the stored number of samples", length.has_value() && length.value() == n_samples);
        Buffer<Cf> out = assert_ok("Buffer for the burst", Buffer<Cf>::create(n_samples));
        const modem::BurstInfo info = assert_ok(std::string("build_burst ") + name.chars(),
                                                builder.build_burst(header, has_payload, mode, rate, user.const_span(), modem::burst_render_defaults(), out.span()));
        const JsonValue expected_info = b.get("info");
        expect_equals("info.preamble_peak", expected_info.get("preamble_peak").as_int(), info.preamble_peak);
        expect_equals("info.header_peak", expected_info.get("header_peak").as_int(), info.header_peak);
        if (has_payload) {
            expect_equals("info.training_peak", expected_info.get("training_peak").as_int(), info.training_peak);
            expect_equals("info.payload_peak", expected_info.get("payload_peak").as_int(), info.payload_peak);
        } else {
            expect_equals("info.training_peak", -1, info.training_peak);
            expect_equals("info.payload_peak", -1, info.payload_peak);
        }
        expect_equals("info.n_header", expected_info.get("n_header").as_int(), info.n_header);
        expect_equals("info.n_training", expected_info.get("n_training").as_int(), info.n_training);
        expect_equals("info.n_payload", expected_info.get("n_payload").as_int(), info.n_payload);
        expect_equals("info.n_payload_data", expected_info.get("n_payload_data").as_int(), info.n_payload_data);
        expect_equals("info.length", expected_info.get("length").as_int(), info.length);
        const Buffer<Cf> reference = assert_ok("read the stored burst", read_cf32(b.get("file").as_string().chars()));
        expect_equals("number of samples of the stored burst", n_samples, reference.size());
        const double error = max_difference(out.const_span(), reference.const_span());
        const double rms = b.get("rms").as_number();
        expect_near("burst agrees with the stored burst (error relative to the RMS)", 0.0, error / rms, 1e-5);
        track(worst.burst_relative, error / rms);
        track(worst.burst_absolute, error);
        printf("    burst %-18s %6d samples, mode %2d rate %d: largest error %.3g = %.3g of the RMS %.4f\n", name.chars(), n_samples, mode, rate, error,
               error / rms, rms);
    }
}

}  // namespace

void check_tx_shape(const JsonValue& root, const char* path) {
    Worst worst;
    const JsonValue files = root.get("stage_files");
    const JsonDocument stages = assert_ok("parse the TX stage vectors", JsonDocument::parse_file(files.get("tx_stages").as_string().chars()));
    const JsonDocument taps = assert_ok("parse the pulse tap vectors", JsonDocument::parse_file(files.get("pulse_taps").as_string().chars()));
    check_stage_mapper_and_sequences(stages.root(), worst);
    check_stage_pulse(stages.root(), taps.root(), worst);
    check_generated_cases(root, worst);
    modem::BurstBuilder builder = assert_ok("BurstBuilder", modem::BurstBuilder::create(MAX_USER_BYTES, KAISER_BETA));
    check_bursts(root, builder, worst);
    printf("    %s: largest errors: mapping %.2g, pilots %.2g, Frank %.2g, taps %.2g, ramps %.2g, shapes %.2g, bursts %.3g of the RMS (%.3g absolute)\n", path,
           worst.mapping, worst.pilots, worst.sequences, worst.taps, worst.ramps, worst.shapes, worst.burst_relative, worst.burst_absolute);
}

}  // namespace modem_test

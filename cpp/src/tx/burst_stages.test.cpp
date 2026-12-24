// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "tx/burst_stages.h"

#include <algorithm>
#include <cmath>
#include <cstring>

#include "base/buffer.h"
#include "frame/payload.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "tx/mapper.h"
#include "tx/pilots.h"
#include "tx/sequences.h"

using namespace modem;
using namespace test_framework;
typedef std::complex<float> Cf;

static TestSuite burst_stages_suite("BurstStages", [](Tester& it) {
    it("the burst has the sample counts and the peak positions of the segment definition", [] {
        expect_equals("symbols of the base part of a burst", 260, BURST_BASE_SYMBOLS);
        expect_equals("samples of an ACK burst", 8832, burst_sample_count(0, 0, RRC_SPAN));                           // the ACK burst of sim/vectors/stages
        expect_equals("samples of a burst with 72 payload symbols at 8 samples per symbol", 9504, burst_sample_count(TRAIN_LEN + 72, 8, RRC_SPAN));   // data_16qam34_28k: 36 training + 72 payload symbols (66 data + 6 pilots)
        expect_equals("sample of the preamble peak", 256, burst_preamble_peak(RRC_SPAN));
        expect_equals("sample of the header peak", 2304, burst_header_peak(RRC_SPAN));
        expect_equals("sample of the training peak", 8576, burst_training_peak(RRC_SPAN));
    });
    it("the header segment is the Frank preamble followed by the QPSK header symbols at the segment amplitude", [] {
        uint8_t bits[2 * HEADER_SYMBOLS];
        for (int32_t i = 0; i < 2 * HEADER_SYMBOLS; i++)
            bits[i] = static_cast<uint8_t>((i * 7 + i / 3) & 1);
        Buffer<Cf> scratch = assert_ok("Buffer of the header symbols", Buffer<Cf>::create(HEADER_SYMBOLS));
        Buffer<Cf> out = assert_ok("Buffer of the base symbols", Buffer<Cf>::create(BURST_BASE_SYMBOLS));
        expect_true("header_segment_symbols(Span<const uint8_t>(bits, 2 * HEADER_SYMBOLS), scratch.span(), out.span()).has_value()", header_segment_symbols(Span<const uint8_t>(bits, 2 * HEADER_SYMBOLS), scratch.span(), out.span()).has_value());
        Buffer<Cf> preamble = assert_ok("Buffer of the preamble", Buffer<Cf>::create(PREAMBLE_LEN));
        expect_true("frank(FRANK_M, preamble.span()).has_value()", frank(FRANK_M, preamble.span()).has_value());
        const double amplitude = segment_amplitude(BASE_SPS);
        for (int32_t i = 0; i < PREAMBLE_LEN; i++)
            expect_near("preamble symbol i is the Frank sequence at the segment amplitude", 0.0, std::abs(out[i] - Cf(static_cast<float>(amplitude) * preamble[i])), 1e-6);
        // the header block follows: first symbol a pilot, QPSK data at amplitude sqrt(2) x 1 on the diagonal points
        expect_near("the first header symbol is a pilot at the corner amplitude", amplitude * corner_amplitude(2) * std::sqrt(0.5), std::fabs(out[PREAMBLE_LEN].real()), 1e-6);
        for (int32_t i = PREAMBLE_LEN; i < BURST_BASE_SYMBOLS; i++)
            expect_near("header symbol i has the segment amplitude", amplitude, std::abs(out[i]), 1e-6);   // QPSK points and pilots all have |s| = 1 before the amplitude
        assert_aborts("header_segment_symbols(Span<const uint8_t>(bits, 2 * HEADER_SYMBOLS - 1), scratch.span(), out.span()).is_error()", "header_segment_symbols: span sizes differ from the header constants", [&] { (void)header_segment_symbols(Span<const uint8_t>(bits, 2 * HEADER_SYMBOLS - 1), scratch.span(), out.span()).is_error(); });
        assert_aborts("header_segment_symbols(Span<const uint8_t>(bits, 2 * HEADER_SYMBOLS), scratch.slice(0, 10), out.span()).is_error()", "header_segment_symbols: span sizes differ from the header constants", [&] { (void)header_segment_symbols(Span<const uint8_t>(bits, 2 * HEADER_SYMBOLS), scratch.slice(0, 10), out.span()).is_error(); });
    });
    it("the payload segment is the Frank training followed by the mapped payload, and bad arguments are errors or abort", [] {
        const int32_t mode = 6;   // 16-QAM 3/4
        const int32_t length = 24;
        PayloadLayout layout = assert_ok("payload_layout(length, mode)", payload_layout(length, mode));
        Buffer<uint8_t> bits = assert_ok("Buffer of the coded bits", Buffer<uint8_t>::create(layout.n_coded_bits));
        for (int32_t i = 0; i < bits.size(); i++)
            bits[i] = static_cast<uint8_t>((i % 5 == 0 || i % 7 == 0) ? 1 : 0);
        const int32_t block = pilot_block_length(layout.n_data, PILOT_SPACING);
        Buffer<Cf> scratch = assert_ok("Buffer of the data symbols", Buffer<Cf>::create(layout.n_data));
        Buffer<Cf> out = assert_ok("Buffer of training and payload block", Buffer<Cf>::create(TRAIN_LEN + block));
        expect_equals("data symbols of the payload equal those of the layout", layout.n_data, assert_ok("payload_data_symbols(length, mode)", payload_data_symbols(length, mode)));
        expect_true("payload_segment_symbols(bits.const_span(), length, mode, 8, scratch.span(), out.span()).has_value()", payload_segment_symbols(bits.const_span(), length, mode, 8, scratch.span(), out.span()).has_value());
        Buffer<Cf> training = assert_ok("Buffer of the training symbols", Buffer<Cf>::create(TRAIN_LEN));
        expect_true("frank(TRAINING_FRANK_M, training.span()).has_value()", frank(TRAINING_FRANK_M, training.span()).has_value());
        for (int32_t i = 0; i < TRAIN_LEN; i++)
            expect_near("training symbol i is the Frank sequence at the segment amplitude", 0.0, std::abs(out[i] - static_cast<float>(segment_amplitude(8)) * training[i]), 1e-6);
        // the mean power of the payload block is a_p^2 (unit-energy constellation, pilots at the corner amplitude: slightly above)
        double energy = 0.0;
        for (int32_t i = TRAIN_LEN; i < TRAIN_LEN + block; i++)
            energy += std::norm(out[i]);
        expect_true("mean power of the payload block is a little above a_p^2", energy / block > 0.5 * 0.9 && energy / block < 0.5 * 1.8);
        // the same bits at the other sample rates differ only by the amplitude
        Buffer<Cf> other = assert_ok("Buffer of the segment at 32 samples per symbol", Buffer<Cf>::create(TRAIN_LEN + block));
        expect_true("payload_segment_symbols(bits.const_span(), length, mode, 32, scratch.span(), other.span()).has_value()", payload_segment_symbols(bits.const_span(), length, mode, 32, scratch.span(), other.span()).has_value());
        for (int32_t i = 0; i < other.size(); i++)
            expect_near("symbol i at sps 32 is twice symbol i at sps 8", 0.0, std::abs(other[i] - 2.0f * out[i]), 1e-6);   // sqrt(32 / 16) / sqrt(8 / 16) = 2
        assert_aborts("payload_segment_symbols(bits.slice(0, bits.size() - 1), length, mode, 8, scratch.span(), out.span()).is_error()", "payload_segment_symbols: payload bit count differs from the layout", [&] { (void)payload_segment_symbols(bits.slice(0, bits.size() - 1), length, mode, 8, scratch.span(), out.span()).is_error(); });
        expect_true("payload_segment_symbols(bits.const_span(), length, 11, 8, scratch.span(), out.span()).is_error()", payload_segment_symbols(bits.const_span(), length, 11, 8, scratch.span(), out.span()).is_error());           // mode
        expect_true("payload_segment_symbols(bits.const_span(), length, mode, 0, scratch.span(), out.span()).is_error()", payload_segment_symbols(bits.const_span(), length, mode, 0, scratch.span(), out.span()).is_error());         // sps
        assert_aborts("payload_segment_symbols(bits.const_span(), length, mode, 8, scratch.slice(0, 3), out.span()).is_error()", "payload_segment_symbols: data scratch smaller than the data symbols", [&] { (void)payload_segment_symbols(bits.const_span(), length, mode, 8, scratch.slice(0, 3), out.span()).is_error(); });    // scratch
        assert_aborts("payload_segment_symbols(bits.const_span(), length, mode, 8, scratch.span(), out.slice(0, 5)).is_error()", "payload_segment_symbols: output size is not TRAIN_LEN + the pilot block length", [&] { (void)payload_segment_symbols(bits.const_span(), length, mode, 8, scratch.span(), out.slice(0, 5)).is_error(); });    // output
    });
    it("the ramp shapes the burst edges, the RMS option scales it and bad render arguments are errors", [] {
        Buffer<Cf> base = assert_ok("Buffer of the base symbols", Buffer<Cf>::create(BURST_BASE_SYMBOLS));
        for (int32_t i = 0; i < BURST_BASE_SYMBOLS; i++)
            base[i] = Cf(1.0f, 0.0f);
        Buffer<float> taps = assert_ok("Buffer of the RRC taps", Buffer<float>::create(rrc_tap_count(BASE_SPS, RRC_SPAN)));
        expect_true("rrc_taps(RRC_ALPHA, BASE_SPS, RRC_SPAN, KAISER_BETA, taps.span()).has_value()", rrc_taps(RRC_ALPHA, BASE_SPS, RRC_SPAN, KAISER_BETA, taps.span()).has_value());
        Buffer<float> ramp = assert_ok("Buffer of the ramp", Buffer<float>::create(8 * BASE_SPS));
        const int32_t n = burst_sample_count(0, 0, RRC_SPAN);
        Buffer<Cf> out = assert_ok("Buffer of the burst samples", Buffer<Cf>::create(n));
        BurstRender render = burst_render_defaults();
        expect_equals("default ramp length in symbols", 4, render.ramp_symbols);
        expect_true("the default RMS option is off (NaN)", std::isnan(render.rms_dbfs));
        expect_true("render_burst(base.const_span(), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), RRC_SPAN, render, ramp.span(), out.span()).has_value()", render_burst(base.const_span(), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), RRC_SPAN, render, ramp.span(), out.span()).has_value());
        expect_true("std::abs(out[0]) < 0.01f * std::abs(out[n / 2]) + 1e-3f", std::abs(out[0]) < 0.01f * std::abs(out[n / 2]) + 1e-3f);   // the ramp: first and last sample are almost zero
        expect_true("std::abs(out[n - 1]) < 1e-3f", std::abs(out[n - 1]) < 1e-3f);
        // the ramp shortens the burst edge only: with a ramp of 1 symbol the sample 100 (outside it) is unchanged by the ramp of 8
        Buffer<Cf> other = assert_ok("Buffer of the second burst", Buffer<Cf>::create(n));
        render.ramp_symbols = 8;
        expect_true("render_burst(base.const_span(), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), RRC_SPAN, render, ramp.span(), other.span()).has_value()", render_burst(base.const_span(), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), RRC_SPAN, render, ramp.span(), other.span()).has_value());
        expect_true("std::abs(other[100]) < std::abs(out[100])", std::abs(other[100]) < std::abs(out[100]));                  // inside the longer ramp
        expect_true("other[8 * BASE_SPS + 5] == out[8 * BASE_SPS + 5]", other[8 * BASE_SPS + 5] == out[8 * BASE_SPS + 5]);          // outside both
        // RMS scaling
        render = burst_render_defaults();
        render.rms_dbfs = -20.0;
        expect_true("render_burst(base.const_span(), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), RRC_SPAN, render, ramp.span(), other.span()).has_value()", render_burst(base.const_span(), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), RRC_SPAN, render, ramp.span(), other.span()).has_value());
        double energy = 0.0;
        for (int32_t i = 0; i < n; i++)
            energy += std::norm(other[i]);
        expect_near("RMS of the burst at -20 dBFS", 0.1, std::sqrt(energy / n), 1e-6);
        // errors
        render = burst_render_defaults();
        render.ramp_symbols = 9;   // above span / 2
        expect_true("render_burst(base.const_span(), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), RRC_SPAN, render, ramp.span(), out.span()).is_error()", render_burst(base.const_span(), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), RRC_SPAN, render, ramp.span(), out.span()).is_error());
        render.ramp_symbols = 0;
        expect_true("render_burst(base.const_span(), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), RRC_SPAN, render, ramp.span(), out.span()).is_error()", render_burst(base.const_span(), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), RRC_SPAN, render, ramp.span(), out.span()).is_error());
        render = burst_render_defaults();
        assert_aborts("render_burst(base.const_span(), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), RRC_SPAN, render, ramp.span(), out.slice(0, n - 1)).is_error()", "render_burst: output size differs from the burst sample count", [&] { (void)render_burst(base.const_span(), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), RRC_SPAN, render, ramp.span(), out.slice(0, n - 1)).is_error(); });
        assert_aborts("render_burst(base.slice(0, 10), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), RRC_SPAN, render, ramp.span(), out.span()).is_error()", "render_start: base is not BURST_BASE_SYMBOLS symbols", [&] { (void)render_burst(base.slice(0, 10), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), RRC_SPAN, render, ramp.span(), out.span()).is_error(); });
        assert_aborts("render_burst(base.const_span(), Span<const Cf>(), 0, taps.slice(0, 100), Span<const float>(), RRC_SPAN, render, ramp.span(), out.span()).is_error()", "render_start: tap counts differ from span * sps + 1", [&] { (void)render_burst(base.const_span(), Span<const Cf>(), 0, taps.slice(0, 100), Span<const float>(), RRC_SPAN, render, ramp.span(), out.span()).is_error(); });
        assert_aborts("render_burst(base.const_span(), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), RRC_SPAN, render, ramp.slice(0, 10), out.span()).is_error()", "render_start: ramp scratch smaller than the ramp", [&] { (void)render_burst(base.const_span(), Span<const Cf>(), 0, taps.const_span(), Span<const float>(), RRC_SPAN, render, ramp.slice(0, 10), out.span()).is_error(); });
    });
    it("rendering in blocks of any size gives the samples of render_burst and a block beyond the end is shortened", [] {
        // Task 0073 item 3b at the stage level: render_start / render_block in blocks of 1, 7, 1024 and the whole burst against render_burst for a burst with a
        // payload segment of 90 symbols at sps 16 and ramps of 4 and 8 symbols; the errors of render_start.
        Buffer<Cf> base = assert_ok("Buffer of the base symbols", Buffer<Cf>::create(BURST_BASE_SYMBOLS));
        for (int32_t i = 0; i < BURST_BASE_SYMBOLS; i++)
            base[i] = Cf(0.25f * static_cast<float>(i % 4) - 0.4f, 0.1f * static_cast<float>(i % 3));
        Buffer<Cf> payload = assert_ok("Buffer of 90 payload symbols", Buffer<Cf>::create(90));
        for (int32_t i = 0; i < 90; i++)
            payload[i] = Cf(0.2f * static_cast<float>(i % 5) - 0.4f, 0.15f * static_cast<float>(i % 2) - 0.1f);
        Buffer<float> taps_base = assert_ok("Buffer of the base RRC taps", Buffer<float>::create(rrc_tap_count(BASE_SPS, RRC_SPAN)));
        Buffer<float> taps_payload = assert_ok("Buffer of the payload RRC taps", Buffer<float>::create(rrc_tap_count(16, RRC_SPAN)));
        expect_true("rrc_taps(RRC_ALPHA, BASE_SPS, RRC_SPAN, KAISER_BETA, taps_base.span()).has_value()", rrc_taps(RRC_ALPHA, BASE_SPS, RRC_SPAN, KAISER_BETA, taps_base.span()).has_value());
        expect_true("rrc_taps(RRC_ALPHA, 16, RRC_SPAN, KAISER_BETA, taps_payload.span()).has_value()", rrc_taps(RRC_ALPHA, 16, RRC_SPAN, KAISER_BETA, taps_payload.span()).has_value());
        Buffer<float> ramp = assert_ok("Buffer of the ramp", Buffer<float>::create(8 * BASE_SPS));
        const int32_t n = burst_sample_count(90, 16, RRC_SPAN);
        for (int32_t ramp_symbols : {4, 8}) {
            BurstRender render = burst_render_defaults();
            render.ramp_symbols = ramp_symbols;
            Buffer<Cf> whole = assert_ok("Buffer of the whole burst", Buffer<Cf>::create(n));
            expect_true("render_burst(base.const_span(), payload.const_span(), 16, taps_base.const_span(), taps_payload.const_span(), RRC_SPAN, render, ramp.span(), whole.span()).has_value()", render_burst(base.const_span(), payload.const_span(), 16, taps_base.const_span(), taps_payload.const_span(), RRC_SPAN, render, ramp.span(), whole.span()).has_value());
            for (int32_t block : {1, 7, 1024, n}) {
                auto started = render_start(base.const_span(), payload.const_span(), 16, taps_base.const_span(), taps_payload.const_span(), RRC_SPAN, render, ramp.span());
                assert_true("render_start gives a render state", started.has_value());
                BurstRenderState state = started.release_value();
                Buffer<Cf> joined = assert_ok("Buffer of the joined blocks", Buffer<Cf>::create(n));
                while (render_remaining(state) > 0) {
                    auto got = render_block(state, joined.slice(state.next, std::min(block, render_remaining(state))));
                    assert_true("render_block gives a count", got.has_value());
                }
                expect_true("the joined blocks equal the whole burst", memcmp(whole.data(), joined.data(), static_cast<size_t>(n) * sizeof(Cf)) == 0);
            }
        }
        BurstRender render = burst_render_defaults();
        render.rms_dbfs = -20.0;
        expect_true("render_start(base.const_span(), payload.const_span(), 16, taps_base.const_span(), taps_payload.const_span(), RRC_SPAN, render, ramp.span()).is_error()", render_start(base.const_span(), payload.const_span(), 16, taps_base.const_span(), taps_payload.const_span(), RRC_SPAN, render, ramp.span()).is_error());
        render = burst_render_defaults();
        assert_aborts("render_start(base.const_span(), payload.const_span(), 16, taps_base.const_span(), taps_payload.const_span(), RRC_SPAN, render, ramp.slice(0, 10)).is_error()", "render_start: ramp scratch smaller than the ramp", [&] { (void)render_start(base.const_span(), payload.const_span(), 16, taps_base.const_span(), taps_payload.const_span(), RRC_SPAN, render, ramp.slice(0, 10)).is_error(); });
        // a block larger than what is left is shortened; an empty out writes nothing
        BurstRenderState state = assert_ok("render_start of an ACK burst", render_start(base.const_span(), Span<const Cf>(), 0, taps_base.const_span(), Span<const float>(), RRC_SPAN, render, ramp.span()));
        Buffer<Cf> big = assert_ok("Buffer of the ACK burst and 50 samples more", Buffer<Cf>::create(burst_sample_count(0, 0, RRC_SPAN) + 50));
        expect_equals("an empty block writes no samples", 0, assert_ok("render_block of an empty block", render_block(state, big.slice(0, 0))));
        expect_equals("a block larger than the rest is shortened to the rest", burst_sample_count(0, 0, RRC_SPAN), assert_ok("render_block of a large block", render_block(state, big.span())));
        expect_equals("samples remaining after the last block", 0, render_remaining(state));
    });
});

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "tx/burst.h"

#include <algorithm>
#include <cmath>
#include <cstring>

#include "base/buffer.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "tx_inputs.h"

using namespace modem;
using namespace test_framework;
typedef std::complex<float> Cf;

namespace {

Header data_header(uint16_t seq) {
    Header h = header_defaults();
    h.type = TYPE_DATA;
    h.seq = seq;
    const uint8_t call[6] = {'O', 'E', '3', 'T', 'E', 'C'};
    expect_true("header_set_source(h, Span<const uint8_t>(call, 6)).has_value()", header_set_source(h, Span<const uint8_t>(call, 6)).has_value());
    return h;
}

Buffer<Cf> build(BurstBuilder& builder, const Header& h, bool has_payload, int32_t mode, int32_t rate, int32_t n_user, uint32_t seed, BurstInfo* info) {
    Buffer<uint8_t> user = assert_ok("Buffer of user bytes", Buffer<uint8_t>::create(n_user > 0 ? n_user : 1));
    modem_test::fill_user_gen(seed, user.slice(0, n_user));
    const int32_t n = assert_ok("burst_length", builder.burst_length(has_payload, mode, rate, n_user));
    Buffer<Cf> out = assert_ok("Buffer of the burst samples", Buffer<Cf>::create(n));
    auto built = builder.build_burst(h, has_payload, mode, rate, user.slice(0, n_user), burst_render_defaults(), out.span());
    assert_true("build_burst gives a burst", built.has_value());
    if (info != nullptr)
        *info = built.release_value();
    return out;
}

bool identical(const Buffer<Cf>& a, const Buffer<Cf>& b) {
    return a.size() == b.size() && memcmp(a.data(), b.data(), static_cast<size_t>(a.size()) * sizeof(Cf)) == 0;
}

}  // namespace

static TestSuite burst_suite("Burst", [](Tester& it) {
    it("the builder keeps no state between calls: the same burst is bit-identical after other bursts and on another builder", [] {
        // Rules 1 and 2: the builder keeps nothing between calls. The same burst built before and after other bursts (other modes, rates,
        // lengths) is bit-identical; so is a second builder.
        BurstBuilder builder = assert_ok("BurstBuilder for 1200 user bytes", BurstBuilder::create(1200, KAISER_BETA));
        const Header h = data_header(77);
        const Buffer<Cf> first = build(builder, h, true, 10, 2, 600, 1, nullptr);
        build(builder, h, true, 0, 0, 1200, 2, nullptr);
        build(builder, data_header(3), false, 0, 0, 0, 0, nullptr);
        build(builder, h, true, 6, 1, 33, 3, nullptr);
        const Buffer<Cf> second = build(builder, h, true, 10, 2, 600, 1, nullptr);
        expect_true("the same burst built after other bursts is bit-identical", identical(first, second));
        BurstBuilder other = assert_ok("BurstBuilder for MAX_USER_BYTES", BurstBuilder::create(MAX_USER_BYTES, KAISER_BETA));   // another size changes nothing
        expect_true("a builder of another size gives the same burst", identical(first, build(other, h, true, 10, 2, 600, 1, nullptr)));
    });
    it("a burst of every mode and rate has the segment timing, symbol counts and mean power of the burst definition", [] {
        // All 11 modes x 3 symbol rates: length, segment timing, symbol counts and the energy of the payload segment
        BurstBuilder builder = assert_ok("BurstBuilder for 300 user bytes", BurstBuilder::create(300, KAISER_BETA));
        for (int32_t mode = 0; mode < N_MODES; mode++) {
            for (int32_t rate = 0; rate < 3; rate++) {
                BurstInfo info{};
                const Header h = data_header(static_cast<uint16_t>(mode * 3 + rate));
                const Buffer<Cf> x = build(builder, h, true, mode, rate, 137, 10 + mode, &info);
                expect_equals("burst length equals the length of burst_length", x.size(), info.length);
                expect_equals("samples per symbol of the payload", PAYLOAD_SPS[rate], info.sps_payload);
                expect_equals("mode in the header", mode, info.header.mode);
                expect_equals("rate in the header", rate, info.header.rate);
                expect_equals("payload length in the header (user bytes plus CRC-32)", 137 + CRC_BYTES, info.header.length);
                expect_equals("sample of the training peak", 8576, info.training_peak);
                expect_equals("sample of the payload peak", 8576 + TRAIN_LEN * PAYLOAD_SPS[rate], info.payload_peak);
                expect_equals("payload symbols are the data symbols plus one pilot per 15 and a final pilot", info.n_payload_data + (info.n_payload_data + 14) / 15 + 1, info.n_payload);
                expect_equals("burst length from the segment lengths", 8576 + (44 + info.n_payload) * PAYLOAD_SPS[rate], info.length);   // = Python's burst length for these segments
                // a sample far inside the payload has the power of the payload block: a_p^2 x (mean |symbol|^2 of data and pilots)
                double energy = 0.0;
                const int32_t first = info.payload_peak + 4 * PAYLOAD_SPS[rate];
                const int32_t last = info.payload_peak + (info.n_payload - 4) * PAYLOAD_SPS[rate];
                for (int32_t i = first; i < last; i++)
                    energy += std::norm(x[i]);
                const double mean_power = energy / (last - first);
                // equal mean power in every segment: Es a_p^2 / sps = Es / AMP_REF_SPS = 1/16 (pilots at the corner amplitude add a little)
                expect_true("mean power in the payload segment is about 1/16", mean_power > 0.05 && mean_power < 0.09);
            }
        }
    });
    it("rendering a burst block by block gives exactly the samples and the info of build_burst", [] {
        // Task 0073 item 3b: start_burst + render_block in blocks of 1, 7, 1024 samples, a mixed sequence and the whole burst give exactly the samples of
        // build_burst (memcmp), for payload bursts of several modes / rates / sizes, ramp options and the base-only burst; the info is the same.
        BurstBuilder builder = assert_ok("BurstBuilder for 1200 user bytes", BurstBuilder::create(1200, KAISER_BETA));
        struct Case { bool has_payload; int32_t mode, rate, n_user; };
        const Case cases[] = {{true, 10, 0, 600}, {true, 0, 2, 137}, {true, 6, 1, 1200}, {true, 3, 0, 1}, {false, 0, 0, 0}};
        const int32_t blocks[] = {1, 7, 1024, 0};   // 0 = the whole burst in one block
        int32_t n_case = 0;
        for (const Case& c : cases) {
            for (int32_t ramp_id = 0; ramp_id < 2; ramp_id++) {
                BurstRender render = burst_render_defaults();
                if (ramp_id == 1) {
                    render.ramp_symbols = 8;
                    render.ramp_shape = RampShape::BLACKMAN;
                }
                const Header h = data_header(static_cast<uint16_t>(100 + n_case));
                const int32_t n_user = c.has_payload ? c.n_user : 0;
                Buffer<uint8_t> user = assert_ok("Buffer of user bytes", Buffer<uint8_t>::create(n_user > 0 ? n_user : 1));
                modem_test::fill_user_gen(500 + static_cast<uint32_t>(n_case), user.slice(0, n_user));
                n_case++;
                const int32_t n = assert_ok("burst_length", builder.burst_length(c.has_payload, c.mode, c.rate, n_user));
                Buffer<Cf> batch = assert_ok("Buffer of the batch burst", Buffer<Cf>::create(n));
                auto built = builder.build_burst(h, c.has_payload, c.mode, c.rate, user.slice(0, n_user), render, batch.span());
                assert_true("build_burst gives a burst", built.has_value());
                const BurstInfo batch_info = built.release_value();
                for (int32_t b : blocks) {
                    auto started = builder.start_burst(h, c.has_payload, c.mode, c.rate, user.slice(0, n_user), render);
                    assert_true("start_burst starts a burst", started.has_value());
                    const BurstInfo info = started.release_value();
                    expect_equals("samples remaining before rendering", n, builder.render_remaining());
                    Buffer<Cf> joined = assert_ok("Buffer of the joined blocks", Buffer<Cf>::create(n));
                    int32_t done = 0;
                    while (builder.render_remaining() > 0) {
                        const int32_t want = b > 0 ? b : n;
                        auto got = builder.render_block(joined.slice(done, std::min(want, n - done)));
                        assert_true("render_block gives a count", got.has_value());
                        expect_true("every block renders at least one sample", got.value() > 0);
                        done += got.value();
                    }
                    expect_equals("blocks add up to the burst length", n, done);
                    expect_true("the joined blocks equal the batch burst", identical(batch, joined));
                    expect_equals("burst length of the block rendering", batch_info.length, info.length);
                    expect_equals("training peak of the block rendering", batch_info.training_peak, info.training_peak);
                    expect_equals("payload symbols of the block rendering", batch_info.n_payload, info.n_payload);
                    expect_equals("codewords of the block rendering", batch_info.n_codewords, info.n_codewords);
                    Buffer<Cf> beyond = assert_ok("Buffer of 4 samples", Buffer<Cf>::create(4));
                    auto after = builder.render_block(beyond.span());
                    expect_true("a finished render state gives no more samples", after.has_value() && after.value() == 0);   // finished: nothing more
                }
                // blocks of changing size (1, 7, 1024, 33 ... until the end), also joined bit-identically
                assert_ok("start_burst", builder.start_burst(h, c.has_payload, c.mode, c.rate, user.slice(0, n_user), render));
                Buffer<Cf> mixed = assert_ok("Buffer of the mixed blocks", Buffer<Cf>::create(n));
                const int32_t sizes[] = {1, 7, 1024, 33, 2, 500};
                int32_t done = 0;
                for (int32_t k = 0; done < n; k++) {
                    auto got = builder.render_block(mixed.slice(done, std::min(sizes[k % 6], n - done)));
                    assert_true("render_block gives a count", got.has_value());
                    done += got.value();
                }
                expect_true("blocks of changing size equal the batch burst", identical(batch, mixed));
            }
        }
        // the RMS scaling needs the whole burst: not available block by block, applied by the batch call
        BurstRender scaled = burst_render_defaults();
        scaled.rms_dbfs = -20.0;
        const Header h = data_header(9);
        Buffer<uint8_t> user = assert_ok("Buffer of 10 user bytes", Buffer<uint8_t>::create(10));
        modem_test::fill_user_gen(9, user.span());
        expect_true("block rendering with the RMS option is an error", builder.start_burst(h, true, 10, 0, user.const_span(), scaled).is_error());
        expect_equals("after a failed start_burst no burst is in flight", 0, builder.render_remaining());
        const int32_t n = assert_ok("burst_length", builder.burst_length(true, 10, 0, 10));
        Buffer<Cf> out = assert_ok("Buffer of the burst samples", Buffer<Cf>::create(n));
        expect_true("builder.build_burst(h, true, 10, 0, user.const_span(), scaled, out.span()).has_value()", builder.build_burst(h, true, 10, 0, user.const_span(), scaled, out.span()).has_value());
        double energy = 0.0;
        for (int32_t i = 0; i < n; i++)
            energy += std::norm(out[i]);
        expect_near("RMS of the burst at -20 dBFS", 0.1, std::sqrt(energy / n), 1e-6);
    });
    it("render_block with no burst in flight is a call-order error", [] {
        BurstBuilder builder = assert_ok("BurstBuilder for 100 user bytes", BurstBuilder::create(100, KAISER_BETA));
        Buffer<Cf> out = assert_ok("Buffer of 4 samples", Buffer<Cf>::create(4));
        expect_equals("nothing remains before the first start_burst", 0, builder.render_remaining());
        assert_aborts("render_block before start_burst", "BurstBuilder::render_block with no burst in flight (start_burst first)", [&] { (void)builder.render_block(out.span()).is_error(); });
        BurstRender scaled = burst_render_defaults();
        scaled.rms_dbfs = -20.0;
        expect_true("a failed start_burst", builder.start_burst(data_header(1), false, 0, 0, Span<const uint8_t>(), scaled).is_error());
        assert_aborts("render_block after a failed start_burst", "BurstBuilder::render_block with no burst in flight (start_burst first)", [&] { (void)builder.render_block(out.span()).is_error(); });
    }).tag("debug");
    it("an ACK burst has no training and payload, the RMS option scales it and a plain RRC builder differs", [] {
        BurstBuilder builder = assert_ok("BurstBuilder for 100 user bytes", BurstBuilder::create(100, KAISER_BETA));
        Header h = header_defaults();
        h.type = TYPE_ACK;
        h.ack = 0x0003;
        h.seq = 9;
        h.sinr = 98;
        BurstInfo info{};
        const Buffer<Cf> x = build(builder, h, false, 0, 0, 0, 0, &info);
        expect_equals("samples of an ACK burst", 8832, x.size());
        expect_equals("an ACK burst has no payload mode", NO_PAYLOAD, info.header.mode);
        expect_equals("an ACK burst has payload length 0", 0, info.header.length);
        expect_equals("an ACK burst has no training peak", -1, info.training_peak);
        expect_equals("an ACK burst has no payload peak", -1, info.payload_peak);
        expect_equals("an ACK burst has no training symbols", 0, info.n_training);
        expect_equals("an ACK burst has the base samples per symbol", BASE_SPS, info.sps_payload);
        // RMS option
        BurstRender render = burst_render_defaults();
        render.rms_dbfs = -12.0;
        Buffer<Cf> scaled = assert_ok("Buffer of the scaled burst", Buffer<Cf>::create(x.size()));
        expect_true("builder.build_burst(h, false, 0, 0, Span<const uint8_t>(), render, scaled.span()).has_value()", builder.build_burst(h, false, 0, 0, Span<const uint8_t>(), render, scaled.span()).has_value());
        double energy = 0.0;
        for (int32_t i = 0; i < scaled.size(); i++)
            energy += std::norm(scaled[i]);
        expect_near("RMS of the burst at -12 dBFS", std::pow(10.0, -12.0 / 20.0), std::sqrt(energy / scaled.size()), 1e-6);
        // plain RRC builder: a different burst of the same length
        BurstBuilder plain = assert_ok("plain RRC BurstBuilder", BurstBuilder::create(100, 0.0));
        const Buffer<Cf> p = build(plain, h, false, 0, 0, 0, 0, nullptr);
        expect_equals("a plain RRC burst has the same length", x.size(), p.size());
        expect_true("a plain RRC burst differs from the Kaiser burst", !identical(p, x));
    });
    it("burst lengths follow the mode and rate and bad arguments are errors", [] {
        expect_true("BurstBuilder::create(0, KAISER_BETA).is_error()", BurstBuilder::create(0, KAISER_BETA).is_error());
        expect_true("BurstBuilder::create(MAX_USER_BYTES + 1, KAISER_BETA).is_error()", BurstBuilder::create(MAX_USER_BYTES + 1, KAISER_BETA).is_error());
        BurstBuilder builder = assert_ok("BurstBuilder for 500 user bytes", BurstBuilder::create(500, KAISER_BETA));
        expect_true("builder.burst_length(true, 11, 0, 100).is_error()", builder.burst_length(true, 11, 0, 100).is_error());      // mode
        expect_true("builder.burst_length(true, 0, 3, 100).is_error()", builder.burst_length(true, 0, 3, 100).is_error());       // rate
        expect_true("builder.burst_length(true, 0, 0, 0).is_error()", builder.burst_length(true, 0, 0, 0).is_error());         // empty payload
        expect_true("builder.burst_length(true, 0, 0, MAX_USER_BYTES + 1).is_error()", builder.burst_length(true, 0, 0, MAX_USER_BYTES + 1).is_error());
        expect_equals("burst length without payload ignores mode, rate and size", 8832, assert_ok("burst_length without payload", builder.burst_length(false, 99, 99, -5)));   // ignored without payload
        // the largest burst: QPSK 1/2 at 7.08 ksym/s
        const int32_t longest = assert_ok("max_burst_length", builder.max_burst_length());
        expect_equals("the longest burst is QPSK 1/2 at 7.08 ksym/s", assert_ok("burst_length(true, 0, 2, 500)", builder.burst_length(true, 0, 2, 500)), longest);
        for (int32_t mode = 1; mode < N_MODES; mode++)
            expect_true("no mode gives a burst longer than the longest", assert_ok("burst_length(true, mode, 2, 500)", builder.burst_length(true, mode, 2, 500)) <= longest);
        // build_burst errors
        Header h = data_header(1);
        Buffer<uint8_t> user = assert_ok("Buffer of 600 user bytes", Buffer<uint8_t>::create(600));
        Buffer<Cf> out = assert_ok("Buffer of the longest burst", Buffer<Cf>::create(longest));
        const int32_t n = assert_ok("burst_length(true, 10, 0, 100)", builder.burst_length(true, 10, 0, 100));
        expect_true("builder.build_burst(h, true, 10, 0, user.slice(0, 100), burst_render_defaults(), out.slice(0, n)).has_value()", builder.build_burst(h, true, 10, 0, user.slice(0, 100), burst_render_defaults(), out.slice(0, n)).has_value());
        expect_true("builder.build_burst(h, true, 10, 0, user.slice(0, 501), burst_render_defaults(), out.span()).is_error()", builder.build_burst(h, true, 10, 0, user.slice(0, 501), burst_render_defaults(), out.span()).is_error());            // above max_user_bytes
        expect_true("builder.build_burst(h, true, 10, 0, user.slice(0, 0), burst_render_defaults(), out.span()).is_error()", builder.build_burst(h, true, 10, 0, user.slice(0, 0), burst_render_defaults(), out.span()).is_error());              // empty
        expect_true("builder.build_burst(h, true, 12, 0, user.slice(0, 100), burst_render_defaults(), out.slice(0, n)).is_error()", builder.build_burst(h, true, 12, 0, user.slice(0, 100), burst_render_defaults(), out.slice(0, n)).is_error());       // mode
        h.ack = 3;   // a data frame carries ack = 0
        expect_true("builder.build_burst(h, true, 10, 0, user.slice(0, 100), burst_render_defaults(), out.slice(0, n)).is_error()", builder.build_burst(h, true, 10, 0, user.slice(0, 100), burst_render_defaults(), out.slice(0, n)).is_error());
        h = data_header(1);
        BurstRender render = burst_render_defaults();
        render.ramp_symbols = 12;
        expect_true("builder.build_burst(h, true, 10, 0, user.slice(0, 100), render, out.slice(0, n)).is_error()", builder.build_burst(h, true, 10, 0, user.slice(0, 100), render, out.slice(0, n)).is_error());
    });
    it("an output of the wrong size aborts (a programming error)", [] {
        BurstBuilder builder = assert_ok("BurstBuilder for 500 user bytes", BurstBuilder::create(500, KAISER_BETA));
        const int32_t longest = assert_ok("max_burst_length", builder.max_burst_length());
        Header h = data_header(1);
        Buffer<uint8_t> user = assert_ok("Buffer of 600 user bytes", Buffer<uint8_t>::create(600));
        Buffer<Cf> out = assert_ok("Buffer of the longest burst", Buffer<Cf>::create(longest));
        const int32_t n = assert_ok("burst_length(true, 10, 0, 100)", builder.burst_length(true, 10, 0, 100));
        assert_aborts("build_burst into one sample too few", "BurstBuilder::build_burst: output size differs from burst_length()", [&] {
            (void)builder.build_burst(h, true, 10, 0, user.slice(0, 100), burst_render_defaults(), out.slice(0, n - 1)).is_error();
        });
    });
});

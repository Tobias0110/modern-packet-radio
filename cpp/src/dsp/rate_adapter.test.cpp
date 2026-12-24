// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "dsp/rate_adapter.h"

#include <cmath>
#include <cstdio>
#include <cstring>
#include <string>

#include "base/buffer.h"
#include "base/closed_types.h"
#include "dsp/rate_adapter_kernel.h"
#include "modem_constants.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

const int32_t RATES[3] = {192000, 150000, 200000};

Buffer<Cf> noise(int32_t n, uint32_t seed) {
    Buffer<Cf> x = assert_ok("Buffer<Cf> of n elements", Buffer<Cf>::create(n));
    uint32_t s = seed;
    for (int32_t i = 0; i < n; i++) {
        s = s * uint32_t{1664525} + uint32_t{1013904223};
        const float re = static_cast<float>(static_cast<int32_t>(s)) / 2147483648.0f;
        s = s * uint32_t{1664525} + uint32_t{1013904223};
        x[i] = Cf(re, static_cast<float>(static_cast<int32_t>(s)) / 2147483648.0f);
    }
    return x;
}

RateAdapter make(int32_t rate, int32_t max_block) {
    return assert_ok("rate adapter for the io rate", RateAdapter::create(rate, max_block));
}

// the whole input through advance() in blocks of `block`; returns the number of outputs written into out
int32_t run_blocks(RateAdapter& a, const Buffer<Cf>& x, int32_t block, Buffer<Cf>& out) {
    int32_t produced = 0;
    for (int32_t pos = 0; pos < x.size(); pos += block) {
        const int32_t len = x.size() - pos < block ? x.size() - pos : block;
        auto got = a.advance(Span<const Cf>(x.data() + pos, len), out.span().slice(produced, out.size() - produced));
        assert_true("advance of one block succeeds", got.has_value());
        produced += got.value();
    }
    return produced;
}

}  // namespace

static TestSuite rate_adapter_suite("RateAdapter", [](Tester& it) {
    it("the design has the up and down factors, table size, rate relation, symmetry and delay of each io rate", [] {
        const int32_t ls[3] = {283, 566, 283}, ms[3] = {240, 375, 250};
        for (int32_t r = 0; r < 3; r++) {
            RateAdapter a = make(RATES[r], 100);
            expect_equals("up-sampling factor L", ls[r], a.up());
            expect_equals("down-sampling factor M", ms[r], a.down());
            expect_equals("io rate of the adapter", RATES[r], a.io_rate_hz());
            expect_equals("polyphase table size is 16 taps per phase", 16 * ls[r], a.table().size());
            // the 226.4 kS/s core rate: io x L / M
            expect_equals("io rate x L equals the core rate x M", static_cast<int64_t>(RATE_ADAPTER_CORE_RATE_HZ) * ms[r], static_cast<int64_t>(RATES[r]) * ls[r]);
            double sum = 0.0;
            for (int32_t i = 0; i < 16 * ls[r]; i++) {
                const double h = a.prototype_tap(i);
                sum += h;
                expect_true("prototype tap i equals its mirror tap (linear phase)", std::fabs(h - a.prototype_tap(16 * ls[r] - 1 - i)) <= 1e-12 * std::fabs(a.prototype_tap(8 * ls[r])));   // linear phase
            }
            expect_near("DC gain of the prototype", 1.0, sum / ls[r], 2e-3);   // unit DC gain of the prototype (the gain L is in the taps)
            // table = the prototype in polyphase order
            for (int32_t p = 0; p < ls[r]; p += 37)
                for (int32_t u = 0; u < 16; u++)
                    expect_true("table entry is the prototype tap in polyphase order", a.table()[p * 16 + u] == static_cast<float>(a.prototype_tap(p + ls[r] * (15 - u))));
            // group delay (16 L - 1) / 2 / (io L)
            expect_near("group delay in seconds", (16.0 * ls[r] - 1.0) / 2.0 / (RATES[r] * static_cast<double>(ls[r])), a.delay_seconds(), 1e-12);
        }
        // 192 kS/s: 4528 taps, delay 4527 / 2 / 54.336 MS/s = 41.7 us
        expect_near("group delay at 192 kS/s in microseconds", 41.66, make(192000, 10).delay_seconds() * 1e6, 0.01);
        expect_true("an unsupported io rate is an error", RateAdapter::create(144000, 10).is_error());
        expect_true("a maximum block of 0 is an error", RateAdapter::create(192000, 0).is_error());
    });
    it("the output equals the upfirdn definition in double precision", [] {
        // y[j] = sum_i h[j M - L i] x[i] (0 <= j M - L i < 16 L), in double: the definition of upfirdn, independent of the kernel
        for (int32_t r = 0; r < 3; r++) {
            RateAdapter a = make(RATES[r], 4096);
            const int32_t n = 3 * a.down() + 7;
            const Buffer<Cf> x = noise(n, 11 + static_cast<uint32_t>(r));
            Buffer<Cf> y = assert_ok("Buffer<Cf> of a.block_capacity(n) elements", Buffer<Cf>::create(a.block_capacity(n)));
            const int32_t got = run_blocks(a, x, 4096, y);
            expect_equals("number of outputs for n inputs", a.output_length(n), got);
            expect_equals("output counter after the run", got, a.output_count());
            expect_equals("input counter after the run", n, a.input_count());
            double rms = 0.0, worst = 0.0;
            for (int32_t j = 0; j < got; j++)
                rms += static_cast<double>(std::norm(y[j]));
            rms = std::sqrt(rms / got);
            for (int32_t j = 0; j < got; j++) {
                const int64_t t = static_cast<int64_t>(j) * a.down();
                double re = 0.0, im = 0.0;
                for (int32_t i = 0; i < n; i++) {
                    const int64_t k = t - static_cast<int64_t>(a.up()) * i;
                    if (k < 0 || k >= 16 * a.up())
                        continue;
                    re += a.prototype_tap(static_cast<int32_t>(k)) * static_cast<double>(x[i].real());
                    im += a.prototype_tap(static_cast<int32_t>(k)) * static_cast<double>(x[i].imag());
                }
                worst = std::fmax(worst, std::hypot(re - static_cast<double>(y[j].real()), im - static_cast<double>(y[j].imag())) / rms);
            }
            expect_true("output within 1e-5 of the RMS of the definition", worst < 1e-5);
        }
    });
    it("an impulse gives the prototype filter at the up-rate", [] {
        // an impulse at input 5 gives the prototype at the up-rate times j M - 5 L
        RateAdapter a = make(192000, 100);
        Buffer<Cf> x = assert_ok("Buffer<Cf> of 40 elements", Buffer<Cf>::create(40));
        x[5] = Cf(1.0f, -2.0f);
        Buffer<Cf> y = assert_ok("Buffer<Cf> of a.block_capacity(40) elements", Buffer<Cf>::create(a.block_capacity(40)));
        const int32_t got = run_blocks(a, x, 40, y);
        expect_equals("number of outputs for 40 inputs", 48, got);   // ceil(40 x 283 / 240)
        for (int32_t j = 0; j < got; j++) {
            const int64_t k = static_cast<int64_t>(j) * 240 - 5 * 283;
            const float h = (k >= 0 && k < 16 * 283) ? static_cast<float>(a.prototype_tap(static_cast<int32_t>(k))) : 0.0f;
            expect_near("real part of output j", h, y[j].real(), 1e-6);
            expect_near("imaginary part of output j", -2.0f * h, y[j].imag(), 2e-6);
        }
    });
    it("any split of the input, with or without reset, gives bit-identical output", [] {
        // any split of the input gives bit-identical outputs (1-sample blocks included), at every rate
        for (int32_t r = 0; r < 3; r++) {
            RateAdapter ref = make(RATES[r], 4096);
            const int32_t n = 2 * ref.down() + 301;
            const Buffer<Cf> x = noise(n, 5 + static_cast<uint32_t>(r));
            Buffer<Cf> whole = assert_ok("Buffer<Cf> of ref.block_capacity(n) elements", Buffer<Cf>::create(ref.block_capacity(n)));
            const int32_t total = run_blocks(ref, x, 4096, whole);
            expect_equals("number of outputs for n inputs", ref.output_length(n), total);
            const int32_t block_sizes[] = {1, 2, 3, 14, 15, 16, 17, 240, 283, 1000};
            for (int32_t block : block_sizes) {
                RateAdapter a = make(RATES[r], 1000);
                Buffer<Cf> out = assert_ok("Buffer<Cf> of total + 2 elements", Buffer<Cf>::create(total + 2));
                expect_equals("number of outputs with this block size", total, run_blocks(a, x, block, out));
                expect_true("output equals the unsplit output bit for bit", memcmp(out.data(), whole.data(), sizeof(Cf) * static_cast<size_t>(total)) == 0);
            }
            // random splits (including empty blocks) of one stream, then after reset() the same again
            RateAdapter a = make(RATES[r], 300);
            Buffer<Cf> out = assert_ok("Buffer<Cf> of total + 2 elements", Buffer<Cf>::create(total + 2));
            for (int32_t round = 0; round < 2; round++) {
                uint32_t s = uint32_t{99} + static_cast<uint32_t>(round);
                int32_t pos = 0, produced = 0;
                while (pos < n) {
                    s = s * uint32_t{1664525} + uint32_t{1013904223};
                    int32_t len = static_cast<int32_t>((s >> 8) % uint32_t{301});
                    if (len > n - pos)
                        len = n - pos;
                    auto got = a.advance(Span<const Cf>(x.data() + pos, len), out.span().slice(produced, out.size() - produced));
                    assert_true("advance of a random block succeeds", got.has_value());
                    produced += got.value();
                    pos += len;
                }
                expect_equals("number of outputs with random splits", total, produced);
                expect_true("output equals the unsplit output bit for bit", memcmp(out.data(), whole.data(), sizeof(Cf) * static_cast<size_t>(total)) == 0);
                a.reset();
                expect_equals("input counter after reset", 0, a.input_count());
                expect_equals("output counter after reset", 0, a.output_count());
            }
        }
    });
    it("an oversized block is an error and leaves the state unchanged", [] {
        RateAdapter a = make(192000, 50);
        const Buffer<Cf> x = noise(60, 1);
        Buffer<Cf> out = assert_ok("Buffer<Cf> of 200 elements", Buffer<Cf>::create(200));
        expect_true("a block above max_block is an error", a.advance(x.const_span(), out.span()).is_error());   // above max_block
        expect_equals("input counter after the refused block", 0, a.input_count());
        auto ok = a.advance(Span<const Cf>(x.data(), 50), out.span());
        assert_true("a block of 50 inputs with a large enough output succeeds", ok.has_value());
        expect_equals("number of outputs for 50 inputs", 59, ok.value());
        expect_true("the outputs fit the announced block capacity", ok.value() <= a.block_capacity(50));
    });
    it("a too small output span aborts (a programming error)", [] {
        RateAdapter a = make(192000, 50);
        const Buffer<Cf> x = noise(60, 1);
        Buffer<Cf> out = assert_ok("Buffer<Cf> of 200 elements", Buffer<Cf>::create(200));
        // 50 inputs give ceil(50 x 283 / 240) = 59 outputs: an output span of 58 aborts
        assert_aborts("an output span one smaller than needed", "RateAdapter::advance: output span too small (carve it with block_capacity)", [&] { (void)a.advance(Span<const Cf>(x.data(), 50), out.span().slice(0, 58)).is_error(); });
    });
    it("device and core positions convert through the ratio of the io rate; device -> core -> device is exact at 150 and 192 kS/s", [] {
        // task 0095 D.2: the rates are settings (the adapter's io rate), the test runs every design
        for (int32_t r = 0; r < 3; r++) {
            const RateAdapter a = make(RATES[r], 10);
            const int64_t up = a.up(), down = a.down();
            int64_t bad_trip = 0, bad_back = 0, bad_ceil = 0, bad_count = 0;
            for (int64_t i = -3000; i <= 200000; i += 7) {
                const CoreSample c = a.core_position(DeviceSample(i));
                if (a.device_position(c) != DeviceSample(i))
                    bad_trip++;
                // ceil(i L / M): c M >= i L > (c - 1) M
                if (!(c.index() * down >= i * up && (c.index() - 1) * down < i * up))
                    bad_ceil++;
                if (i >= 0 && c.index() != a.output_length(i))
                    bad_count++;   // the outputs that exist after i inputs (advance's timing)
                const CoreSample j(i);
                const CoreSample back = a.core_position(a.device_position(j));
                if (!(back <= j && (j - back).count() * down < up))
                    bad_back++;
            }
            const char* rate = RATES[r] == 192000 ? "192 kS/s" : RATES[r] == 150000 ? "150 kS/s" : "200 kS/s";
            expect_equals(std::string("device -> core -> device differs at ") + rate, 0, bad_trip);
            expect_equals(std::string("core_position is not ceil(i L / M) at ") + rate, 0, bad_ceil);
            expect_equals(std::string("core_position differs from output_length at ") + rate, 0, bad_count);
            expect_equals(std::string("core -> device -> core is not within L / M below at ") + rate, 0, bad_back);
            const int64_t big = int64_t{1} << 40;   // beyond 32 bits (update 82's armhf width bug)
            expect_equals(std::string("large position round trip at ") + rate, big + 3,
                          a.device_position(a.core_position(DeviceSample(big + 3))).index());
            const int64_t k = int64_t{1} << 32;
            expect_equals(std::string("core_position(2^32 M) = 2^32 L at ") + rate, k * up, a.core_position(DeviceSample(k * down)).index());
        }
    });
    it("the production and NEON kernels agree with the scalar kernel within 1e-5 of the output RMS", [] {
        // the NEON variant and the production kernel against the scalar kernel: 1e-5 of the output RMS
        for (int32_t r = 0; r < 3; r++) {
            RateAdapter a = make(RATES[r], 10);
            const int32_t count = 700;
            const int32_t step = a.down(), up = a.up();
            const int32_t n_in = static_cast<int32_t>((static_cast<int64_t>(count) * step) / up) + 16;
            const Buffer<Cf> x = noise(n_in, 21);
            const int32_t phase = 17 % up;
            Buffer<Cf> s = assert_ok("Buffer<Cf> of count elements", Buffer<Cf>::create(count)), p = assert_ok("Buffer<Cf> of count elements", Buffer<Cf>::create(count));
            rate_adapter_fir_scalar(a.table(), up, step, phase, x.const_span(), s.span());
            rate_adapter_fir(a.table(), up, step, phase, x.const_span(), p.span());
            double rms = 0.0, worst = 0.0;
            for (int32_t k = 0; k < count; k++)
                rms += static_cast<double>(std::norm(s[k]));
            rms = std::sqrt(rms / count);
            for (int32_t k = 0; k < count; k++)
                worst = std::fmax(worst, static_cast<double>(std::abs(s[k] - p[k])) / rms);
            expect_true("kernel output within 1e-5 of the RMS of the scalar kernel", worst <= 1e-5);
#ifdef MODEM_HAVE_NEON
            Buffer<Cf> v = assert_ok("Buffer<Cf> of count elements", Buffer<Cf>::create(count));
            rate_adapter_fir_neon(a.table(), up, step, phase, x.const_span(), v.span());
            worst = 0.0;
            for (int32_t k = 0; k < count; k++)
                worst = std::fmax(worst, static_cast<double>(std::abs(s[k] - v[k])) / rms);
            printf("rate adapter NEON kernel at %d Hz: worst error %.3g of the RMS\n", RATES[r], worst);
            expect_true("kernel output within 1e-5 of the RMS of the scalar kernel", worst <= 1e-5);
#endif
        }
    });
});

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// kind "rate_adapter" of cpp/tests/vectors/rate_adapter.json (tools/gen_cpp_rx_vectors.py build_rate_adapter, task 0075 item 2b). Test code only; called by vectors.test.cpp (suite Vectors).
#include <cmath>
#include <complex>
#include <cstdio>
#include <cstring>

#include "base/buffer.h"
#include "dsp/rate_adapter.h"
#include "dsp/rate_adapter_kernel.h"
#include "rate_adapter_vectors.h"
#include "test_framework.h"

using namespace test_framework;

namespace modem_test {

using modem::Buffer;
using modem::RateAdapter;
using modem::Span;
typedef std::complex<float> Cf;

namespace {

const double OUTPUT_BOUND = 1e-5;   // of the output RMS (float32 port)
const double TAP_BOUND = 1e-12;     // of the peak tap (double)

// tools/gen_cpp_rx_vectors.py xorshift_complex: xorshift32 (13, 17, 5), two draws per complex value, int32(state) / 2^31 rounded once to float32
Buffer<Cf> xorshift_input(uint32_t seed, int32_t n) {
    Buffer<Cf> x = assert_ok("Buffer for the xorshift input", Buffer<Cf>::create(n));
    uint32_t s = seed;
    auto draw = [&s]() {
        s ^= s << 13;
        s ^= s >> 17;
        s ^= s << 5;
        return static_cast<float>(static_cast<double>(static_cast<int32_t>(s)) / 2147483648.0);
    };
    for (int32_t i = 0; i < n; i++) {
        const float re = draw();
        const float im = draw();
        x[i] = Cf(re, im);
    }
    return x;
}

double worst_error(const JsonValue& c, const Buffer<Cf>& y, double rms) {
    const JsonValue index = c.get("out_index"), out = c.get("out");
    double worst = 0.0;
    for (int32_t k = 0; k < index.count(); k++) {
        const int32_t i = static_cast<int32_t>(index.at(k).as_int());
        assert_true("the stored output index lies inside the output", i >= 0 && i < y.size());
        const double re = out.at(2 * k).as_number(), im = out.at(2 * k + 1).as_number();
        const double e = std::hypot(re - static_cast<double>(y[i].real()), im - static_cast<double>(y[i].imag())) / rms;
        if (e > worst)
            worst = e;
    }
    return worst;
}

}  // namespace

void check_rate_adapter(const JsonValue& root, const char* path) {
    const JsonValue cases = root.get("cases");
    expect_true("the vector file has a list of cases", cases.is_valid());
    double worst_prod = 0.0, worst_scalar = 0.0, worst_neon = 0.0, worst_tap = 0.0;
    int32_t checked = 0;
    for (int32_t k = 0; k < cases.count(); k++) {
        const JsonValue c = cases.at(k);
        const int32_t io = static_cast<int32_t>(c.get("io_rate_hz").as_int());
        const int32_t n_in = static_cast<int32_t>(c.get("n_in").as_int());
        const int32_t n_out = static_cast<int32_t>(c.get("n_out").as_int());
        const double rms = c.get("out_rms").as_number();
        RateAdapter a = assert_ok("RateAdapter of the case", RateAdapter::create(io, 4096));
        expect_equals("up-sampling factor", c.get("l").as_int(), a.up());
        expect_equals("down-sampling factor", c.get("m").as_int(), a.down());
        expect_near("delay in seconds", c.get("delay_s").as_number(), a.delay_seconds(), 1e-15);
        expect_equals("output length for n_in input samples", n_out, a.output_length(n_in));
        // prototype taps in double against Python
        const JsonValue ti = c.get("tap_index"), tv = c.get("tap_value");
        const double peak = a.prototype_tap(8 * a.up());
        for (int32_t i = 0; i < ti.count(); i++) {
            const double err = std::fabs(a.prototype_tap(static_cast<int32_t>(ti.at(i).as_int())) - tv.at(i).as_number()) / peak;
            if (err > worst_tap)
                worst_tap = err;
        }
        // production kernel, whole input and 1-sample blocks
        const Buffer<Cf> x = xorshift_input(static_cast<uint32_t>(c.get("seed").as_int()), n_in);
        Buffer<Cf> y = assert_ok("Buffer for the output", Buffer<Cf>::create(n_out + 4));
        auto got = a.advance(x.const_span(), y.span());
        assert_true("advance of the whole input succeeds", got.has_value());
        expect_equals("number of output samples of the whole input", n_out, got.value());
        worst_prod = std::fmax(worst_prod, worst_error(c, y, rms));
        RateAdapter one = assert_ok("RateAdapter for 1-sample blocks", RateAdapter::create(io, 1));
        Buffer<Cf> y1 = assert_ok("Buffer for the output of the 1-sample blocks", Buffer<Cf>::create(n_out + 4));
        int32_t produced = 0;
        for (int32_t i = 0; i < n_in; i++) {
            auto g1 = one.advance(Span<const Cf>(x.data() + i, 1), y1.span().slice(produced, y1.size() - produced));
            assert_true("advance of one sample succeeds", g1.has_value());
            produced += g1.value();
        }
        expect_equals("number of output samples of the 1-sample blocks", n_out, produced);
        expect_true("1-sample blocks give the same output as the whole input, bit for bit", memcmp(y.data(), y1.data(), sizeof(Cf) * static_cast<size_t>(n_out)) == 0);
        // the scalar kernel (the specification) and the NEON kernel on the whole input in one call (15 zeros of history in front: output 0 needs inputs -15 .. 0)
        Buffer<Cf> padded = assert_ok("Buffer for the input with history", Buffer<Cf>::create(n_in + 15));
        padded.fill_zero();
        memcpy(static_cast<void*>(padded.data() + 15), static_cast<const void*>(x.data()), sizeof(Cf) * static_cast<size_t>(n_in));
        Buffer<Cf> ys = assert_ok("Buffer for the scalar kernel output", Buffer<Cf>::create(n_out));
        modem::rate_adapter_fir_scalar(a.table(), a.up(), a.down(), 0, padded.const_span(), ys.span().slice(0, n_out));
        worst_scalar = std::fmax(worst_scalar, worst_error(c, ys, rms));
#ifdef MODEM_HAVE_NEON
        Buffer<Cf> yn = assert_ok("Buffer for the NEON kernel output", Buffer<Cf>::create(n_out));
        modem::rate_adapter_fir_neon(a.table(), a.up(), a.down(), 0, padded.const_span(), yn.span().slice(0, n_out));
        worst_neon = std::fmax(worst_neon, worst_error(c, yn, rms));
#endif
        checked++;
    }
    expect_true("production kernel agrees with the Python output within the bound", worst_prod <= OUTPUT_BOUND);
    expect_true("scalar kernel agrees with the Python output within the bound", worst_scalar <= OUTPUT_BOUND);
    expect_true("NEON kernel agrees with the Python output within the bound", worst_neon <= OUTPUT_BOUND);
    expect_true("prototype taps agree with the Python taps within the bound", worst_tap <= TAP_BOUND);
    printf("  %s: %d rates, output vs Python (of the RMS, bound %.0e): production kernel (%s) %.3g, scalar %.3g, NEON %.3g (0 when not built); taps %.2g of the peak; 1-sample blocks bit-identical\n", path, checked,
           OUTPUT_BOUND, modem::rate_adapter_kernel_variant(), worst_prod, worst_scalar, worst_neon, worst_tap);
}

}  // namespace modem_test

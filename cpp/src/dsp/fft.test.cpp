// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "dsp/fft.h"

#include <cmath>
#include <complex>
#include <cstdio>
#include <utility>

#include "base/buffer.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;
const double PI = 3.14159265358979323846;

Buffer<Cf> cf_buffer(ptrdiff_t n) {
    auto b = Buffer<Cf>::create(n);
    if (b.is_error())
        fatal("test: out of memory");
    return b.release_value();
}

Fft make_fft(int32_t n) {
    auto f = Fft::create(n);
    if (f.is_error())
        fatal("test: Fft::create failed");
    return f.release_value();
}

// deterministic test signal in [-1, 1)
void fill(Span<Cf> x, uint32_t seed) {
    uint32_t s = seed;
    for (ptrdiff_t i = 0; i < x.size(); i++) {
        s = s * 1664525u + 1013904223u;
        const float re = static_cast<float>(static_cast<int32_t>(s)) / 2147483648.0f;
        s = s * 1664525u + 1013904223u;
        const float im = static_cast<float>(static_cast<int32_t>(s)) / 2147483648.0f;
        x[i] = Cf(re, im);
    }
}

double rms(Span<const Cf> x) {
    double s = 0.0;
    for (ptrdiff_t i = 0; i < x.size(); i++)
        s += static_cast<double>(std::norm(x[i]));
    return std::sqrt(s / static_cast<double>(x.size()));
}

}  // namespace

static TestSuite fft_suite("Fft", [](Tester& it) {
    it("sizes that are not a power of two in 2..FFT_MAX_SIZE are errors and every valid size is created", [] {
        expect_true("size 0 is an error", Fft::create(0).is_error());
        expect_true("size 1 is an error", Fft::create(1).is_error());
        expect_true("size 3 is not a power of two", Fft::create(3).is_error());
        expect_true("size 100 is not a power of two", Fft::create(100).is_error());
        expect_true("size 8192 is above FFT_MAX_SIZE", Fft::create(8192).is_error());
        expect_true("a negative size is an error", Fft::create(-4).is_error());
        for (int32_t n = 2; n <= FFT_MAX_SIZE; n <<= 1) {
            auto f = Fft::create(n);
            assert_true("a power-of-two size up to FFT_MAX_SIZE is created", f.has_value());
            expect_equals("size of the created transform", n, f.value().size());
        }
    });
    it("an impulse and a tone transform to the analytic spectra", [] {
        // forward of an impulse at m is exp(-2 pi j m k / N); forward of a tone at bin b is N at bin b (analytic, double)
        for (int32_t n = 2; n <= FFT_MAX_SIZE; n <<= 1) {
            Fft fft = make_fft(n);
            Buffer<Cf> x = cf_buffer(n), y = cf_buffer(n);
            const int32_t m = n > 2 ? 5 % n : 1;
            x[m] = Cf(1.0f, 0.0f);
            fft.forward(x.const_span(), y.span());
            double worst = 0.0;
            for (int32_t k = 0; k < n; k++) {
                const double angle = -2.0 * PI * static_cast<double>((static_cast<int64_t>(m) * k) % n) / n;
                worst = std::fmax(worst, std::hypot(static_cast<double>(y[k].real()) - std::cos(angle), static_cast<double>(y[k].imag()) - std::sin(angle)));
            }
            expect_true("impulse spectrum within 1e-5 of exp(-2 pi j m k / N)", worst < 1e-5);
            const int32_t b = n > 2 ? 3 : 1;
            for (int32_t i = 0; i < n; i++) {
                const double angle = 2.0 * PI * static_cast<double>((static_cast<int64_t>(b) * i) % n) / n;
                x[i] = Cf(static_cast<float>(std::cos(angle)), static_cast<float>(std::sin(angle)));
            }
            fft.forward(x.const_span(), y.span());
            for (int32_t k = 0; k < n; k++) {
                const double expect = k == b ? n : 0.0;
                expect_near("real part of tone spectrum bin k", expect, y[k].real(), 2e-5 * n);
                expect_near("imaginary part of tone spectrum bin k", 0.0, y[k].imag(), 2e-5 * n);
            }
        }
    });
    it("a forward and inverse transform give back the input and the energy follows Parseval", [] {
        for (int32_t n = 2; n <= FFT_MAX_SIZE; n <<= 1) {
            Fft fft = make_fft(n);
            Buffer<Cf> x = cf_buffer(n), y = cf_buffer(n), z = cf_buffer(n);
            fill(x.span(), 77u + static_cast<uint32_t>(n));
            fft.forward(x.const_span(), y.span());
            fft.inverse(y.const_span(), z.span());
            double err = 0.0;
            for (int32_t i = 0; i < n; i++)
                err = std::fmax(err, static_cast<double>(std::abs(z[i] - x[i])));
            expect_true("largest round-trip error is below 4e-5 of the input RMS", err < 1e-5 * rms(x.const_span()) * 4.0);
            // Parseval: sum |X|^2 = N sum |x|^2
            const double ex = rms(x.const_span()) * rms(x.const_span()) * n;
            const double ey = rms(y.const_span()) * rms(y.const_span()) * n;
            expect_near("spectrum energy over N times signal energy (Parseval)", 1.0, ey / (static_cast<double>(n) * ex), 1e-5);
        }
    });
    it("forward and inverse agree with a naive DFT in double precision", [] {
        // against a naive O(N^2) DFT in double (sizes up to 256), forward and inverse; prints the production kernel of the build
        printf("  fft production kernel: %s\n", fft_transform_variant());
        expect_true("the production kernel has a name", fft_transform_variant() != nullptr);
        for (int32_t n : {2, 8, 64, 128, 256}) {
            Fft fft = make_fft(n);
            Buffer<Cf> x = cf_buffer(n), y = cf_buffer(n), z = cf_buffer(n);
            fill(x.span(), 5u + static_cast<uint32_t>(n));
            fft.forward(x.const_span(), y.span());
            fft.inverse(x.const_span(), z.span());
            const double r = rms(y.const_span());
            for (int32_t k = 0; k < n; k++) {
                double fr = 0.0, fi = 0.0, ir = 0.0, ii = 0.0;
                for (int32_t i = 0; i < n; i++) {
                    const double angle = -2.0 * PI * static_cast<double>((static_cast<int64_t>(i) * k) % n) / n;
                    const double c = std::cos(angle), s = std::sin(angle);
                    const double xr = static_cast<double>(x[i].real()), xi = static_cast<double>(x[i].imag());
                    fr += xr * c - xi * s;
                    fi += xr * s + xi * c;
                    ir += xr * c + xi * s;     // conjugate twiddle
                    ii += -xr * s + xi * c;
                }
                expect_true("forward bin k within 1e-5 of the output RMS of the naive DFT", std::hypot(fr - static_cast<double>(y[k].real()), fi - static_cast<double>(y[k].imag())) <= 1e-5 * r);
                expect_true("inverse bin k within 1e-5 of the output RMS of the naive inverse DFT", std::hypot(ir / n - static_cast<double>(z[k].real()), ii / n - static_cast<double>(z[k].imag())) <= 1e-5 * rms(z.const_span()));
            }
        }
    });
    it("forward_zero_padded equals a transform of explicitly padded input and ignores the output buffer content", [] {
        Fft fft = make_fft(128);
        Buffer<Cf> x = cf_buffer(128), y = cf_buffer(128), p = cf_buffer(128);
        fill(x.span(), 9u);
        for (int32_t i = 64; i < 128; i++)
            x[i] = Cf(0.0f, 0.0f);
        fft.forward(x.const_span(), y.span());
        fft.forward_zero_padded(Span<const Cf>(x.data(), 64), p.span());
        for (int32_t i = 0; i < 128; i++)
            expect_true("zero-padded spectrum bin i equals the explicitly padded one", y[i] == p[i]);
        // garbage in the output buffer must not leak into the padding
        for (int32_t i = 0; i < 128; i++)
            p[i] = Cf(1e9f, -1e9f);
        fft.forward_zero_padded(Span<const Cf>(x.data(), 64), p.span());
        for (int32_t i = 0; i < 128; i++)
            expect_true("bin i is the same with garbage in the output buffer", y[i] == p[i]);
        // empty input: all zeros
        fft.forward_zero_padded(Span<const Cf>(x.data(), 0), p.span());
        for (int32_t i = 0; i < 128; i++)
            expect_true("an empty input gives a zero spectrum at bin i", p[i] == Cf(0.0f, 0.0f));
    });
    it("transforms keep no hidden state and a moved object still works", [] {
        // two transforms of one object do not influence each other (no hidden state), and a moved object works
        Fft a = make_fft(256);
        Buffer<Cf> x = cf_buffer(256), y1 = cf_buffer(256), y2 = cf_buffer(256), other = cf_buffer(256);
        fill(x.span(), 3u);
        fill(other.span(), 4u);
        a.forward(x.const_span(), y1.span());
        a.forward(other.const_span(), y2.span());
        Fft b = std::move(a);
        b.forward(x.const_span(), y2.span());
        for (int32_t i = 0; i < 256; i++)
            expect_true("the spectrum of x is the same before and after other transforms and a move", y1[i] == y2[i]);
    });
    it("the production kernel agrees with the scalar radix-2 reference for every size, direction and alignment", [] {
        // task 0074: the production kernel (PFFFT from 16 points) against the scalar radix-2 reference, every size Fft accepts, forward, inverse
        // (unscaled kernel, scaled Fft::inverse) and forward_zero_padded, with aligned, in-place and unaligned arrays. Error relative to the
        // RMS of the output; the bound of the task is 1e-5.
        printf("  fft production kernel: %s (PFFFT from %d points, scalar radix-2 below)\n", fft_transform_variant(), FFT_PFFFT_MIN_SIZE);
        double worst_all = 0.0;
        for (int32_t n = 2; n <= FFT_MAX_SIZE; n <<= 1) {
            Fft fft = make_fft(n);
            Buffer<Cf> x = cf_buffer(n + 1), y = cf_buffer(n + 1), ref = cf_buffer(n);
            double worst = 0.0;
            for (int32_t dir = 0; dir < 2; dir++) {
                for (int32_t variant = 0; variant < 3; variant++) {
                    // variant 0: aligned out of place; 1: in place; 2: both arrays offset by one element (8 bytes: unaligned for SSE)
                    const int32_t off = variant == 2 ? 1 : 0;
                    Span<Cf> xs(x.data() + off, n), ys(y.data() + off, n);
                    fill(xs, 1000u + static_cast<uint32_t>(n) + static_cast<uint32_t>(dir));
                    Buffer<Cf> keep = cf_buffer(n);
                    for (int32_t i = 0; i < n; i++)
                        keep[i] = xs[i];
                    fft_transform_scalar(fft.tables(), keep.const_span(), ref.span(), dir == 1);
                    if (dir == 1)
                        for (int32_t i = 0; i < n; i++)
                            ref[i] *= 1.0f / static_cast<float>(n);
                    Span<Cf> outs = variant == 1 ? xs : ys;
                    if (dir == 0)
                        fft.forward(Span<const Cf>(xs.data(), n), outs);
                    else
                        fft.inverse(Span<const Cf>(xs.data(), n), outs);
                    const double r = rms(ref.const_span());
                    for (int32_t i = 0; i < n; i++)
                        worst = std::fmax(worst, static_cast<double>(std::abs(outs[i] - ref[i])) / r);
                }
            }
            // zero padded: 3/4 of the size, and n/2 for the coarse search (64 into 128)
            for (int32_t len : {n / 2, (3 * n) / 4}) {
                fill(x.span(), 4000u + static_cast<uint32_t>(n));
                Buffer<Cf> padded = cf_buffer(n);
                for (int32_t i = 0; i < len; i++)
                    padded[i] = x[i];
                fft_transform_scalar(fft.tables(), padded.const_span(), ref.span(), false);
                fft.forward_zero_padded(Span<const Cf>(x.data(), len), Span<Cf>(y.data(), n));
                const double r = rms(ref.const_span());
                for (int32_t i = 0; i < n; i++)
                    worst = std::fmax(worst, static_cast<double>(std::abs(y[i] - ref[i])) / r);
            }
            printf("    n = %4d  largest error / output RMS = %.3g\n", n, worst);
            expect_true("largest error over the output RMS is below 1e-5", worst < 1e-5);
            worst_all = std::fmax(worst_all, worst);
        }
        printf("    largest over all sizes: %.3g\n", worst_all);
    });
});

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "dsp/fft_bank.h"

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

FftBank make_bank(int32_t n_max, uint32_t mask) {
    auto b = FftBank::create(n_max, mask);
    if (b.is_error())
        fatal("test: FftBank::create failed");
    return b.release_value();
}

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

// error of 16 bins (spread over the spectrum) against the direct double sum, relative to the RMS of the true spectrum (sqrt(N) x RMS of the input)
double bin_error(const Cf* x, const Cf* y, int32_t n) {
    double in_power = 0.0;
    for (int32_t i = 0; i < n; i++)
        in_power += static_cast<double>(std::norm(x[i]));
    const double rms = std::sqrt(in_power);   // sqrt(N) x input RMS
    double worst = 0.0;
    for (int32_t j = 0; j < 16; j++) {
        const int32_t k = static_cast<int32_t>((static_cast<int64_t>(j) * 7919 + 13) % n);
        double re = 0.0, im = 0.0;
        for (int32_t t = 0; t < n; t++) {
            const double angle = -2.0 * PI * static_cast<double>((static_cast<int64_t>(t) * k) % n) / static_cast<double>(n);
            const double c = std::cos(angle), s = std::sin(angle);
            re += x[t].real() * c - x[t].imag() * s;
            im += x[t].real() * s + x[t].imag() * c;
        }
        const double dr = re - static_cast<double>(y[k].real()), di = im - static_cast<double>(y[k].imag());
        worst = std::fmax(worst, std::sqrt(dr * dr + di * di) / rms);
    }
    return worst;
}

}  // namespace

static TestSuite fft_bank_suite("FftBank", [](Tester& it) {
    it("an oversized bank is an error and sizes, kernels and memory follow the mask and the maximum size", [] {
        expect_true("a bank for 262144 points is an error", FftBank::create(262144, FftBank::ALL_PFFFT).is_error());
        FftBank empty = make_bank(4096, FftBank::ALL_PFFFT);
        expect_true("a bank with a maximum below 8192 has no size 8192", !empty.has_size(8192));
        expect_equals("memory of an empty bank", 0, empty.memory_bytes());
        FftBank b = make_bank(40000, FftBank::ALL_PFFFT);   // 8192 .. 65536
        expect_true("bank up to 40000 has size 8192", b.has_size(8192));
        expect_true("bank up to 40000 has size 65536", b.has_size(65536));
        expect_true("bank up to 40000 has no size 131072", !b.has_size(131072));
        expect_true("bank has no size 4096", !b.has_size(4096));
        expect_true("bank has no size that is not a power of two", !b.has_size(12000));
        expect_true("size 32768 uses PFFFT with the all-PFFFT mask", b.uses_pffft(32768));
        FftBank s = make_bank(40000, 0);
        expect_true("scalar bank has size 65536", s.has_size(65536));
        expect_true("size 65536 does not use PFFFT with mask 0", !s.uses_pffft(65536));
        // memory: PFFFT setups 8 N each + one work array 8 N_max; scalar: tables 8 N each, no work array
        expect_equals("memory of the PFFFT bank: setups and one work array", 8 * (8192 + 16384 + 32768 + 65536) + 8 * 65536, b.memory_bytes());
        expect_equals("work array of the PFFFT bank", 8 * 65536, b.work_bytes());
        expect_equals("memory of the scalar bank: tables only", 8 * (8192 + 16384 + 32768 + 65536), s.memory_bytes());
        expect_equals("work array of the scalar bank", 0, s.work_bytes());
        expect_equals("memory_bytes_for equals the memory of a PFFFT bank", b.memory_bytes(), FftBank::memory_bytes_for(40000, FftBank::ALL_PFFFT));
        expect_equals("memory_bytes_for equals the memory of a scalar bank", s.memory_bytes(), FftBank::memory_bytes_for(40000, 0));
    });
    it("every size in all three kernel masks agrees with the direct sum", [] {
        // every size 8192 .. 131072 in the three kernel masks (PFFFT, scalar, alternating) against the direct sum; PFFFT against the scalar kernel bin for bin
        const uint32_t masks[3] = {FftBank::ALL_PFFFT, 0u, 0x2AAAAAAAu};
        double worst_all = 0.0;
        for (int32_t m = 0; m < 3; m++) {
            FftBank bank = make_bank(131072, masks[m]);
            for (int32_t n = 8192; n <= 131072; n <<= 1) {
                Buffer<Cf> x = cf_buffer(n), y = cf_buffer(n);
                fill(x.span(), 77u + static_cast<uint32_t>(n));
                for (int32_t i = 0; i < n; i++)
                    y[i] = x[i];
                bank.forward(n, y.slice(0, n));
                const double e = bin_error(x.data(), y.data(), n);
                if (e > worst_all)
                    worst_all = e;
                expect_true("error of 16 bins against the direct sum is below 1e-5", e < 1e-5);
                if (n == 131072)
                    printf("    mask %08x: largest error of the sizes %.3g (n = 131072: %.3g)\n", masks[m], worst_all, e);
            }
        }
    });
    it("PFFFT agrees with the scalar kernel over the whole spectrum", [] {
        // PFFFT against the scalar kernel, whole spectrum, relative to the RMS
        FftBank p = make_bank(131072, FftBank::ALL_PFFFT);
        FftBank s = make_bank(131072, 0);
        for (int32_t n = 8192; n <= 131072; n <<= 1) {
            Buffer<Cf> a = cf_buffer(n), b = cf_buffer(n);
            fill(a.span(), 5u + static_cast<uint32_t>(n));
            for (int32_t i = 0; i < n; i++)
                b[i] = a[i];
            p.forward(n, a.slice(0, n));
            s.forward(n, b.slice(0, n));
            double power = 0.0, worst = 0.0;
            for (int32_t i = 0; i < n; i++)
                power += static_cast<double>(std::norm(b[i]));
            const double rms = std::sqrt(power / n);
            for (int32_t i = 0; i < n; i++)
                worst = std::fmax(worst, static_cast<double>(std::abs(a[i] - b[i])) / rms);
            printf("    n = %6d  PFFFT against scalar: largest error / RMS = %.3g\n", n, worst);
            expect_true("PFFFT differs from scalar by less than 1e-5 of the RMS", worst < 1e-5);
        }
    });
    it("a moved bank gives the same spectrum as before", [] {
        FftBank a = make_bank(16384, FftBank::ALL_PFFFT);
        Buffer<Cf> x = cf_buffer(16384), y1 = cf_buffer(16384), y2 = cf_buffer(16384);
        fill(x.span(), 3u);
        for (int32_t i = 0; i < 16384; i++)
            y1[i] = x[i];
        a.forward(16384, y1.slice(0, 16384));
        FftBank b = std::move(a);
        for (int32_t i = 0; i < 16384; i++)
            y2[i] = x[i];
        b.forward(16384, y2.slice(0, 16384));
        for (int32_t i = 0; i < 16384; i++)
            expect_true("spectrum bin i is the same before and after the move", y1[i] == y2[i]);
    });
});

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// FIR benchmarks: channel-select 125 real taps on complex float (ADR 0023), 65-tap complex FIR (ADR 0022),
// at the 226.4 kS/s stream rate. Rate reported in samples/s; the stream needs 226 400.
#include <cmath>
#include "bench.h"
#include "kernels.h"

constexpr int NS = 16384;
static kern::cf xin[NS + 200], yout[NS];
static float h125[125];
static kern::cf h65[65];
static float xr[NS + 200], xi[NS + 200], yr[NS], yi[NS];

int main() {
    bench::Rng r;
    for (int i = 0; i < NS + 200; i++) {
        xin[i] = {r.uni(), r.uni()};
        xr[i] = xin[i].re;
        xi[i] = xin[i].im;
    }
    for (int k = 0; k < 125; k++) h125[k] = r.uni() * 0.1f;
    for (int k = 0; k < 65; k++) h65[k] = {r.uni() * 0.1f, r.uni() * 0.1f};

    {
        auto s = bench::measure([&] { kern::fir_real_scalar(xin, yout, NS, h125, 125); bench::sink(yout); }, 30, 2);
        bench::emit("fir", "real125_scalar", "125taps", s, NS, "samples");
    }
    {
        auto s = bench::measure([&] { kern::fir_real_blocked((const float*)xin, (float*)yout, NS, h125, 125); bench::sink(yout); }, 30, 2);
        bench::emit("fir", "real125_blocked", "125taps", s, NS, "samples");
        // agreement with the scalar version
        static kern::cf ref[NS];
        kern::fir_real_scalar(xin, ref, NS, h125, 125);
        kern::fir_real_blocked((const float*)xin, (float*)yout, NS, h125, 125);
        double e = 0;
        for (int i = 0; i < NS; i++) e = std::fmax(e, std::fabs(ref[i].re - yout[i].re));
        bench::emit_value("fir", "real125_blocked", "125taps", e < 1e-3 ? 1 : 0, "matches_scalar");
    }
#if defined(__ARM_NEON)
    {
        auto s = bench::measure([&] { kern::fir_real_neon((const float*)xin, (float*)yout, NS, h125, 125); bench::sink(yout); }, 30, 2);
        bench::emit("fir", "real125_neon", "125taps", s, NS, "samples");
        static kern::cf ref[NS];
        kern::fir_real_scalar(xin, ref, NS, h125, 125);
        kern::fir_real_neon((const float*)xin, (float*)yout, NS, h125, 125);
        double e = 0;
        for (int i = 0; i < NS; i++) e = std::fmax(e, std::fabs(ref[i].re - yout[i].re));
        bench::emit_value("fir", "real125_neon", "125taps", e < 1e-3 ? 1 : 0, "matches_scalar");
    }
#endif
    {
        auto s = bench::measure([&] { kern::fir_cplx_scalar(xin, yout, NS, h65, 65); bench::sink(yout); }, 30, 2);
        bench::emit("fir", "cplx65_scalar", "65taps", s, NS, "samples");
    }
    {
        auto s = bench::measure([&] { kern::fir_cplx_planar(xr, xi, yr, yi, NS, h65, 65); bench::sink(yr); }, 30, 2);
        bench::emit("fir", "cplx65_planar", "65taps", s, NS, "samples");
    }
    return 0;
}

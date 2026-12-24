// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0062 item 4b: Viterbi K=7 int16 and complex FIR written once with GCC vector extensions (vext_kernels.h),
// against the scalar reference, auto-vectorisation (-O3 vs -fno-tree-vectorize builds) and, on ARM, hand NEON.
// --check: correctness checks only, exit code 1 on any mismatch. VARIANT (macro) labels the build.
#include <cmath>
#include <cstring>
#include "bench.h"
#include "vext_kernels.h"

#ifndef VARIANT
#define VARIANT "default"
#endif

constexpr int NB = 4000;
static uint8_t bits[NB], dec_bits[NB], b2[NB], o1[NB], o2[NB];
static int8_t llr[2 * NB], l2[2 * NB];
static uint64_t dec[NB], d1[NB], d2[NB];

constexpr int NS = 16384;
static kern::cf xin[NS + 200], yref[NS], yout[NS];
static float xr[NS + 200], xi[NS + 200], yr[NS], yi[NS];

template <class F>
static int viterbi_mismatches(bench::Rng& r, const kern::ViterbiTables& T, F&& f, int blocks) {
    int16_t pm1[kern::VS], pm2[kern::VS];
    int mism = 0;
    for (int blk = 0; blk < blocks; blk++) {
        int n = 1 + int(r.next() % NB);
        for (int i = 0; i < n; i++) b2[i] = r.next() & 1;
        int amp = 1 + int(r.next() % 127);
        kern::viterbi_encode(b2, n, l2, amp);
        int noise = int(r.next() % 256);
        for (int i = 0; i < 2 * n; i++) {
            int v = l2[i] + (blk % 4 == 3 ? int(r.next() % 255) - 127 : (noise ? int(r.next() % (noise + 1)) - noise / 2 : 0));
            l2[i] = int8_t(v > 127 ? 127 : (v < -127 ? -127 : v));
        }
        int be1 = kern::viterbi_i16(T, l2, n, d1, o1, pm1);
        int be2 = f(l2, n, d2, o2, pm2);
        mism += !(be1 == be2 && !std::memcmp(o1, o2, n) && !std::memcmp(d1, d2, 8 * size_t(n)) && !std::memcmp(pm1, pm2, sizeof pm1));
    }
    return mism;
}

// max abs difference relative to the output RMS over random blocks
static double fir_rel_err(bench::Rng& r, int ntaps, int blocks) {
    static kern::cf h[128], xb[1024 + 200], ya[1024], yb[1024];
    double worst = 0;
    for (int b = 0; b < blocks; b++) {
        int n = 4 * (1 + int(r.next() % 256));
        for (int i = 0; i < n + ntaps + 3; i++) xb[i] = {r.uni() * 4, r.uni() * 4};
        for (int k = 0; k < ntaps; k++) h[k] = {r.uni(), r.uni()};
        kern::fir_cplx_scalar(xb, ya, n, h, ntaps);
        vx::fir_cplx_vext(xb, yb, n, h, ntaps);
        double e = 0, p = 0;
        for (int i = 0; i < n; i++) {
            e = std::fmax(e, std::fmax(std::fabs(ya[i].re - yb[i].re), std::fabs(ya[i].im - yb[i].im)));
            p += double(ya[i].re) * ya[i].re + double(ya[i].im) * ya[i].im;
        }
        worst = std::fmax(worst, e / std::sqrt(p / n));
    }
    return worst;
}

int main(int argc, char** argv) {
    bool check_only = false;
    for (int i = 1; i < argc; i++) check_only |= !std::strcmp(argv[i], "--check");
    static kern::ViterbiTables T;
    static vx::ViterbiVextTables VT(T);
    bench::Rng r;
    int fail = 0;

    int ms = viterbi_mismatches(r, T, [&](const int8_t* l, int n, uint64_t* d, uint8_t* o, int16_t* pm) {
        return vx::viterbi_i16_vext<true>(T, VT, l, n, d, o, pm); }, 1000);
    bench::emit_value("vext", "viterbi_vext_sat", "bitexact_mismatch_of_1000", ms, "blocks");
    int mw = viterbi_mismatches(r, T, [&](const int8_t* l, int n, uint64_t* d, uint8_t* o, int16_t* pm) {
        return vx::viterbi_i16_vext<false>(T, VT, l, n, d, o, pm); }, 1000);
    bench::emit_value("vext", "viterbi_vext_wrap", "bitexact_mismatch_of_1000", mw, "blocks");
    fail += ms + mw;
#ifdef HAVE_VITERBI_NEON
    static kern::ViterbiNeonTables NT(T);
    int mn = viterbi_mismatches(r, T, [&](const int8_t* l, int n, uint64_t* d, uint8_t* o, int16_t* pm) {
        return kern::viterbi_i16_neon(T, NT, l, n, d, o, pm); }, 1000);
    bench::emit_value("vext", "viterbi_neon", "bitexact_mismatch_of_1000", mn, "blocks");
    fail += mn;
#endif
    for (int nt : {15, 65}) {
        double e = fir_rel_err(r, nt, 3000);
        char p[32];
        std::snprintf(p, sizeof p, "cplx%dtaps", nt);
        bench::emit_value("vext", "fir_vext", p, e, "max_abs_diff_over_rms");
        if (!(e < 1e-5)) fail++;
    }
    if (check_only || fail) {
        std::printf("%s\n", fail ? "vext check: FAIL" : "vext check: OK");
        return fail ? 1 : 0;
    }

    // ---- rates ----
    for (int i = 0; i < NB; i++) bits[i] = (i < NB - 6) ? (r.next() & 1) : 0;
    kern::viterbi_encode(bits, NB, llr, 64);
    for (int i = 0; i < 2 * NB; i++)
        if ((r.next() & 31) == 0) llr[i] = int8_t(-llr[i] / 2);
    const char* P = "k7_64states_" VARIANT;
    {
        auto s = bench::measure([&] { kern::viterbi_i16(T, llr, NB, dec, dec_bits); bench::sink(dec_bits); }, 40, 5);
        bench::emit("vext", "viterbi_i16_scalar", P, s, NB, "steps");
    }
    {
        auto s = bench::measure([&] { vx::viterbi_i16_vext<true>(T, VT, llr, NB, dec, dec_bits); bench::sink(dec_bits); }, 40, 5);
        bench::emit("vext", "viterbi_i16_vext_sat", P, s, NB, "steps");
    }
    {
        auto s = bench::measure([&] { vx::viterbi_i16_vext<false>(T, VT, llr, NB, dec, dec_bits); bench::sink(dec_bits); }, 40, 5);
        bench::emit("vext", "viterbi_i16_vext_wrap", P, s, NB, "steps");
    }
#ifdef HAVE_VITERBI_NEON
    {
        auto s = bench::measure([&] { kern::viterbi_i16_neon(T, NT, llr, NB, dec, dec_bits); bench::sink(dec_bits); }, 40, 5);
        bench::emit("vext", "viterbi_i16_neon", P, s, NB, "steps");
    }
#endif
    for (int i = 0; i < NS + 200; i++) {
        xin[i] = {r.uni(), r.uni()};
        xr[i] = xin[i].re;
        xi[i] = xin[i].im;
    }
    for (int nt : {15, 65}) {
        kern::cf h[65];
        for (int k = 0; k < nt; k++) h[k] = {r.uni() * 0.1f, r.uni() * 0.1f};
        char p[64];
        std::snprintf(p, sizeof p, "cplx%dtaps_%s", nt, VARIANT);
        auto s = bench::measure([&] { kern::fir_cplx_scalar(xin, yref, NS, h, nt); bench::sink(yref); }, 30, 2);
        bench::emit("vext", "fir_cplx_scalar", p, s, NS, "samples");
        s = bench::measure([&] { kern::fir_cplx_planar(xr, xi, yr, yi, NS, h, nt); bench::sink(yr); }, 30, 2);
        bench::emit("vext", "fir_cplx_planar", p, s, NS, "samples");
        s = bench::measure([&] { vx::fir_cplx_vext(xin, yout, NS, h, nt); bench::sink(yout); }, 30, 2);
        bench::emit("vext", "fir_cplx_vext", p, s, NS, "samples");
    }
    return 0;
}

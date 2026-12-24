// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Proxy workloads built from the operation counts of task 0034 (search v2 "fast", noise column; results in
// analysis/results/rx_opcount_20261030_fast/table.md) and from the burst model of docs/cpp-port/performance-budget.md.
//   idle_second : CPU time to process ONE SECOND of noise input (226.4 kS/s) with the idle-search work set:
//                 channel filter 125 taps, blanker passes, decimating 81-tap FIR, window sums, 3996 FFTs of 1024
//                 points (4.09 M FFT points/s), matched filter 15.2 MMAC. Divided by 1 s = share of one core.
//   burst       : CPU time to decode a 7936 byte 64-QAM 5/6 burst at 28.3 ksym/s (14 716 symbols, 0.52 s):
//                 matched filter over 118 k samples, 50 equalizer trainings (64 x 15 normal equations + Cholesky),
//                 3 equalizer applications, 64-QAM soft demap, Viterbi with 64 000 trellis steps (int16).
//   tail        : what is left after the last symbol arrives if the receiver decodes codeword by codeword
//                 (streaming): one 500 byte codeword (4000 steps), 800 symbols demap and equalizer, one training.
// These are proxies of the work, not the receiver: they answer "how fast is this machine at this much work".
// The proxy functions live in pipeline_proxy.h (moved there in task 0061 item 2f, work unchanged; shared with bench_tx / bench_concurrent).
#include "pipeline_proxy.h"
#include <cstring>
#include <cstdio>

int main(int argc, char** argv) {
    bench::Rng r;
    proxy_init_base(r);
    fused_neon_init();
    if (argc > 1 && std::strcmp(argv[1], "--check") == 0) {  // task 0062 item 4c: accuracy of the NEON fused filter only
        double e = fused_neon_accuracy(r, 3000);
        bench::emit_value("pipeline", "fusedneon", "max_abs_diff_rel_rms_3000_blocks", e, "ratio");
#if defined(__ARM_NEON)
        const bool neon = true;
#else
        const bool neon = false;
#endif
        std::fprintf(stderr, "fused NEON check (%s): %.3g relative to RMS (limit 1e-5): %s\n", neon ? "NEON" : "scalar fallback", e, e < 1e-5 ? "OK" : "FAIL");
        return e < 1e-5 ? 0 : 1;
    }
    static kern::ViterbiTables T;

    // ---- components of the idle second (rate = per second of input work done once) ----
    auto sc = bench::measure(chfilter_pass, 9, 1);
    bench::emit("pipeline", "neon_or_blocked", "idle_chfilter_125tap", sc, FS, "samples");
    auto sb = bench::measure(blanker_pass, 9, 1);
    bench::emit("pipeline", "scalar", "idle_blanker", sb, FS, "samples");
    auto sd = bench::measure(decim_pass, 9, 1);
    bench::emit("pipeline", "scalar", "idle_decim81", sd, FS, "samples");
    auto se = bench::measure(edges_pass, 9, 1);
    bench::emit("pipeline", "scalar", "idle_edges", se, FS, "samples");
    auto sm = bench::measure(mf_pass, 9, 1);
    bench::emit("pipeline", "neon_or_blocked", "idle_mf81", sm, 94000, "samples");
    auto sf = bench::measure(fft_naive_pass, 5, 1);
    bench::emit("pipeline", "naive_radix2", "idle_fft1024_x3996", sf, NFFT_PER_S, "transforms");
    auto st = bench::measure([&] {
        chfilter_pass(); blanker_pass(); decim_pass(); edges_pass(); mf_pass(); fft_naive_pass();
    }, 7, 1);
    bench::emit("pipeline", "naive_radix2", "idle_second", st, FS, "samples_in");
#ifdef HAVE_PFFFT
    proxy_init_pffft();
    auto sp = bench::measure(fft_pffft_pass, 5, 1);
    bench::emit("pipeline", "pffft", "idle_fft1024_x3996", sp, NFFT_PER_S, "transforms");
    auto stp = bench::measure([&] {
        chfilter_pass(); blanker_pass(); decim_pass(); edges_pass(); mf_pass(); fft_pffft_pass();
    }, 7, 1);
    bench::emit("pipeline", "pffft", "idle_second", stp, FS, "samples_in");

    // ---- gated idle second, fused decimating filter (task 0061 item 2a); counts: see GateWork comment ----
    proxy_init_gate(r);
    {
        proxy_init_gated();
        std::fprintf(stderr, "pffft min complex size %d\n", pffft_min_fft_size(PFFFT_COMPLEX));
        const GateWork vars[3] = {
            {"pffft_fused_nogate", 0, 0, 4299737.6, 18413795.4},
            {"pffft_fused_gateB", 5804251.8, 945491.2, 165241.6, 6050783.7},
            {"pffft_fused_gateD", 5804251.8, 945491.2, 513964.8, 7494861.3}};
        for (const GateWork& w : vars) {
            const double mf_out = w.mf_macs / (129 * 2);
            const double gmf_out = w.gate_mf_macs / (129 * 2);
            const long n128 = long((w.fft_points - RANK_FFT_POINTS) / 128 + 0.5);
            const long n64 = long(w.gate_fft_points / 64 + 0.5);
            auto whole = [&] { idle_whole(w); };
            auto sw = bench::measure(whole, 7, 1);
            bench::emit("pipeline", w.name, "idle_second", sw, FS, "samples_in");
            if (w.gate_mf_macs > 0 && w.fft_points < 200000) {  // component lines for the gated variant B
                auto c1 = bench::measure(fused_pass, 9, 1);
                bench::emit("pipeline", w.name, "idle_fused_chfilter_125tap_4to1", c1, FS, "samples");
                auto c2 = bench::measure([&] { mf129(gmf_out); }, 9, 1);
                bench::emit("pipeline", w.name, "idle_gate_mf129", c2, gmf_out, "outputs");
                auto c3 = bench::measure([&] { pf64.run(n64); }, 9, 1);
                bench::emit("pipeline", w.name, "idle_gate_fft64", c3, double(n64), "transforms");
                auto c4 = bench::measure([&] { pf128.run(n128); }, 9, 1);
                bench::emit("pipeline", w.name, "idle_search_fft128", c4, double(n128), "transforms");
                auto c5 = bench::measure([&] { mf129(mf_out); }, 9, 1);
                bench::emit("pipeline", w.name, "idle_search_mf129", c5, mf_out, "outputs");
                auto c6 = bench::measure(rank_fft, 9, 1);
                bench::emit("pipeline", w.name, "idle_rank_fft2048", c6, 50, "transforms");
                auto c7 = bench::measure([&] { blanker_pass(); edges_pass(); }, 9, 1);
                bench::emit("pipeline", w.name, "idle_blanker_edges", c7, FS, "samples");
            }
        }
        // NEON fused filter (task 0062 item 4a): accuracy against the scalar one, then the gated variants with it
        bench::emit_value("pipeline", "fusedneon", "max_abs_diff_rel_rms_3000_blocks", fused_neon_accuracy(r, 3000), "ratio");
        {
            auto cn = bench::measure(fused_pass_neon, 9, 1);
            bench::emit("pipeline", "pffft_fusedneon_gateB", "idle_fused_chfilter_125tap_4to1", cn, FS, "samples");
            for (const GateWork* w : {&GATE_B_NEONFUSED, &GATE_D_NEONFUSED}) {
                auto sw = bench::measure([&] { idle_whole(*w, true); }, 7, 1);
                bench::emit("pipeline", w->name, "idle_second", sw, FS, "samples_in");
            }
        }
    }
#endif

    // ---- burst pieces ----
    auto smf = bench::measure([&] { fir_best(xin, ybuf, 118000, h81, 81); bench::sink(ybuf); }, 9, 1);
    bench::emit("pipeline", "neon_or_blocked", "burst_mf81", smf, 118000, "samples");
    auto str = bench::measure(train_once, 30, 100);
    bench::emit("pipeline", "scalar", "train_64x15", str, 1, "trainings");
    auto sea = bench::measure([&] { eq_apply(SYMS); }, 15, 3);
    bench::emit("pipeline", "scalar", "eq_apply_15tap", sea, SYMS, "symbols");
    auto sdm = bench::measure([&] { demap64(SYMS); }, 15, 3);
    bench::emit("pipeline", "scalar", "demap64", sdm, SYMS, "symbols");
    auto sv = bench::measure([&] { viterbi_n(T, BITS); }, 9, 1);
    bench::emit("pipeline", "i16_scalar", "viterbi_64000", sv, BITS, "steps");
    auto sburst = bench::measure([&] { burst_decode(T, false); }, 9, 1);
    bench::emit("pipeline", "proxy", "burst_7936B_64qam56", sburst, 7936, "bytes");
    auto stail = bench::measure([&] { tail_codeword(T, false); }, 30, 5);
    bench::emit("pipeline", "proxy", "tail_codeword_500B", stail, 500, "bytes");
#ifdef HAVE_VITERBI_NEON
    // the same burst and tail with the NEON Viterbi (task 0061 item 2b); everything else unchanged
    auto svn = bench::measure([&] { viterbi_n_neon(T, BITS); }, 9, 1);
    bench::emit("pipeline", "i16_neon", "viterbi_64000", svn, BITS, "steps");
    auto sburstn = bench::measure([&] { burst_decode(T, true); }, 9, 1);
    bench::emit("pipeline", "proxy_neonvit", "burst_7936B_64qam56", sburstn, 7936, "bytes");
    auto stailn = bench::measure([&] { tail_codeword(T, true); }, 30, 5);
    bench::emit("pipeline", "proxy_neonvit", "tail_codeword_500B", stailn, 500, "bytes");
#endif
    return 0;
}

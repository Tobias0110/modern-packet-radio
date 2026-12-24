// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The SX1255 TX LO correction in the BurstTransceiver layer (task 0097 E.4; docs/hardware/sx1255-tx-calibration.md section 1; tx_level.h): a constant offset added to every
// sample that goes out in worker mode (placed bursts, idle silence), the one fixed scale (every burst times (0.98 - max|c|) / 0.48, task 0098 G), the clipping
// counter, the default (no change, bit-identical), step mode (never adds the offset), the validation, and the ALSA words (the conversion to the 32-bit slot words).
#include "transceiver/burst_transceiver.h"

#include <chrono>
#include <cmath>
#include <complex>
#include <cstdio>
#include <cstring>
#include <limits>
#include <string>
#include <thread>
#include <unistd.h>
#include <vector>

#include "base/buffer.h"
#include "base/closed_types.h"
#include "fake_alsa_os.h"
#include "frame/header.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "transceiver/tx_level.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

constexpr int32_t RATE = 150000;
constexpr int64_t BURST_START = 40000;

AddressHash hash_of(const char* t) {
    return assert_ok(std::string("callsign_hash of ") + t, callsign_hash(Span<const uint8_t>(reinterpret_cast<const uint8_t*>(t), static_cast<ptrdiff_t>(strlen(t)))));
}

TxJob data_job(int64_t start) {
    TxJob job{};
    job.header = header_defaults();
    job.header.type = TYPE_DATA;
    job.header.dest = hash_of("OE3BBB");
    job.header.seq = 3;
    assert_ok("source", header_set_source(job.header, Span<const uint8_t>(reinterpret_cast<const uint8_t*>("OE3TEC"), 6)));
    job.has_payload = true;
    job.mode = 6;
    job.rate = 0;
    job.n_user = 120;
    for (int32_t i = 0; i < job.n_user; i++)
        job.user[i] = static_cast<uint8_t>((i * 37 + 16) & 0xFF);
    job.start = DeviceSample(start);
    job.id = 0;
    return job;
}

struct TempFile {
    std::string path;
    TempFile() {
        char name[] = "/tmp/txcal_test_XXXXXX";
        const int32_t fd = mkstemp(name);
        assert_true("mkstemp", fd >= 0);
        close(fd);
        path = name;
    }
    ~TempFile() { unlink(path.c_str()); }
    TempFile(const TempFile&) = delete;
    TempFile& operator=(const TempFile&) = delete;
    std::vector<Cf> read() const {
        std::vector<Cf> out;
        FILE* f = fopen(path.c_str(), "rb");
        assert_true("fopen", f != nullptr);
        Cf x;
        while (fread(&x, sizeof x, 1, f) == 1)
            out.push_back(x);
        fclose(f);
        return out;
    }
};

TransceiverConfig base_config() {
    TransceiverConfig config;
    config.rx.device_rate = RATE;
    config.rx.v3b = false;
    config.rx.dc_fit = false;
    return config;
}

template <typename F> bool wait_for(double timeout_s, F condition) {
    const auto t0 = std::chrono::steady_clock::now();
    while (std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count() < timeout_s) {
        if (condition())
            return true;
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    return condition();
}

struct Run {
    std::vector<Cf> file;
    TransceiverCounters counters;
    int32_t device_samples;
};

// One worker-mode run (FILE back end, real time, the TX stream into a file): one burst at BURST_START, stopped after it ended.
Run run_worker(float dc_i, float dc_q, float scale) {
    TempFile tx;
    TransceiverConfig config = base_config();
    config.mode = TransceiverMode::WORKER;
    config.io_backend = IoBackend::FILE;
    config.io_realtime = true;
    config.placement = placement_none();
    assert_true("tx path", set_io_path(config.io_tx_path, tx.path.c_str()));
    config.tx_dc_i = dc_i;
    config.tx_dc_q = dc_q;
    config.tx_scale = scale;
    BurstTransceiver t = assert_ok("create", BurstTransceiver::create(config));
    assert_no_error("start", t.start());
    expect_true("the stream runs", wait_for(20.0, [&] { return t.device_counter().index() > 2000; }));
    const SubmitResult r = assert_ok("submit", t.submit_burst(data_job(BURST_START)));
    expect_true("the TX thread built it", wait_for(20.0, [&] { return t.counters().tx.jobs_built == 1; }));
    expect_true("the burst has been played", wait_for(20.0, [&] { return t.tx_position().index() > BURST_START + r.device_samples + 3000; }));
    assert_no_error("stop", t.stop());
    Run run{tx.read(), t.counters(), r.device_samples};
    return run;
}

float peak_component(const std::vector<Cf>& x, int64_t from, int64_t to) {
    float peak = 0.0f;
    for (int64_t i = from; i < to; i++)
        peak = std::fmax(peak, std::fmax(std::fabs(x[static_cast<size_t>(i)].real()), std::fabs(x[static_cast<size_t>(i)].imag())));
    return peak;
}

}  // namespace

static TestSuite burst_transceiver_txcal_suite("BurstTransceiverTxCal", [](Tester& it) {
    it("the rules: one fixed scale = (0.98 - max|c|) / TX_WORST_PEAK_UNIT, 0 (off) without an offset; the ranges of the validation", [] {
        expect_equals("no offset: off", 0.0, tx_fixed_scale(0.0, 0.0));
        expect_near("offset only: the larger component decides", (0.98 - 0.4) / TX_WORST_PEAK_UNIT, tx_fixed_scale(0.3, -0.4), 1e-5);
        expect_near("the working point of task 0097 (dac 3 / mixer 4): (0.98 - 0.08177) / 0.48", (0.98 - 0.08177) / TX_WORST_PEAK_UNIT, tx_fixed_scale(0.08177, 0.07675), 1e-5);
        expect_true("the same constant for any burst: it does not depend on the burst", tx_fixed_scale(0.1, 0.1) == tx_fixed_scale(0.1, -0.1));
        expect_true("valid", tx_level_valid(0.9, -0.9) && tx_level_valid(0.0, 0.0));
        expect_true("0.91 refused", !tx_level_valid(0.91, 0.0) && !tx_level_valid(0.0, -0.91));
        expect_true("NaN refused", !tx_level_valid(std::numeric_limits<double>::quiet_NaN(), 0.0));
        TransceiverConfig c = base_config();
        c.tx_dc_i = 0.95f;
        expect_error("create: 0.95", ErrorCode::ARGUMENT_OUT_OF_RANGE, BurstTransceiver::create(c));
        c = base_config();
        c.tx_scale = -1.0f;
        expect_error("create: scale -1", ErrorCode::ARGUMENT_OUT_OF_RANGE, BurstTransceiver::create(c));
        c = base_config();
        c.tx_scale = 101.0f;
        expect_error("create: scale 101", ErrorCode::ARGUMENT_OUT_OF_RANGE, BurstTransceiver::create(c));
    });
    it("default (offset 0, no scale): the worker stream equals the step-mode stream sample for sample, nothing is counted, no component is measured", [] {
        const Run a = run_worker(0.0f, 0.0f, 0.0f);
        expect_equals("no scaling", 0, a.counters.tx.bursts_scaled);
        expect_equals("no clipping counted", 0, a.counters.io_tx_clipped);
        expect_equals("nothing measured without a correction", 0.0, static_cast<double>(a.counters.io_tx_max_component));
        BurstTransceiver s = assert_ok("step", BurstTransceiver::create(base_config()));
        const SubmitResult r = assert_ok("submit", s.submit_burst(data_job(BURST_START)));
        expect_equals("same burst length", static_cast<int64_t>(a.device_samples), static_cast<int64_t>(r.device_samples));
        Buffer<Cf> out = assert_ok("out", Buffer<Cf>::create(BURST_START + r.device_samples));
        s.step_pull_tx(out.span());
        assert_true("the file covers the burst", static_cast<int64_t>(a.file.size()) >= BURST_START + r.device_samples);
        bool same = true;
        for (ptrdiff_t i = 0; i < out.size(); i++)
            same = same && a.file[static_cast<size_t>(i)] == out[i];
        expect_true("bit-identical to the step-mode stream", same);
        expect_true("the burst is not trivially small", peak_component(a.file, BURST_START, BURST_START + r.device_samples) > 0.01f);
    });
    it("offset: idle samples equal c exactly, a placed burst is scale x (the default burst) + c, the peak per component including the offset is at most 0.98, nothing clipped", [] {
        const float ci = 0.30f, cq = -0.20f;
        const Run ref = run_worker(0.0f, 0.0f, 0.0f);
        const Run b = run_worker(ci, cq, 0.0f);   // scale derived from the offset
        const int64_t n = b.device_samples;
        expect_equals("one burst scaled", 1, b.counters.tx.bursts_scaled);
        expect_equals("nothing clipped", 0, b.counters.io_tx_clipped);
        const Cf c(ci, cq);
        int64_t idle_wrong = 0;
        for (int64_t i = 0; i < BURST_START; i++)
            idle_wrong += b.file[static_cast<size_t>(i)] != c ? 1 : 0;
        expect_equals("every idle sample before the burst is exactly c", 0, idle_wrong);
        int64_t idle_after_wrong = 0;
        for (int64_t i = BURST_START + n + 200; i < BURST_START + n + 3000; i++)
            idle_after_wrong += b.file[static_cast<size_t>(i)] != c ? 1 : 0;
        expect_equals("and after it", 0, idle_after_wrong);
        const double k = tx_fixed_scale(ci, cq);   // (0.98 - 0.30) x (1 - 1e-6) / 0.48
        const float ref_peak = peak_component(ref.file, BURST_START, BURST_START + n);
        double worst = 0.0;
        double signal_peak = 0.0;
        for (int64_t i = BURST_START; i < BURST_START + n; i++) {
            const Cf expected = Cf(static_cast<float>(k * ref.file[static_cast<size_t>(i)].real()), static_cast<float>(k * ref.file[static_cast<size_t>(i)].imag())) + c;
            worst = std::fmax(worst, static_cast<double>(std::abs(b.file[static_cast<size_t>(i)] - expected)));
            const Cf signal = b.file[static_cast<size_t>(i)] - c;
            signal_peak = std::fmax(signal_peak, std::fmax(std::fabs(signal.real()), std::fabs(signal.imag())));
        }
        expect_true("burst + c: the file equals scale x the default burst + c (float rounding)", worst < 2e-6);
        expect_near("the signal's peak per component is the reference burst's peak times the one scale", k * static_cast<double>(ref_peak), signal_peak, 2e-6);
        expect_true("and it is at most the room the offset leaves (0.68)", signal_peak <= 0.68 + 1e-6);
        const float peak = peak_component(b.file, 0, static_cast<int64_t>(b.file.size()));
        expect_true("max(|I|, |Q|) including the offset is at most 0.98 FS", peak <= 0.98f);
        expect_near("the layer measured the same maximum", static_cast<double>(peak), static_cast<double>(b.counters.io_tx_max_component), 1e-7);
    });
    it("one fixed scale (task 0098 G): the mean power of the built bursts is equal across the payload modes within 0.4 dB and header-only within 0.6 dB, no sample exceeds the room the offset leaves", [] {
        constexpr float CI = 0.08177f, CQ = 0.07675f;
        const double room = 0.98 - static_cast<double>(CI);   // the larger component of the offset
        double mean_db[11] = {};
        double lo = 1e9, hi = -1e9, peak_all = 0.0;
        const int32_t modes[] = {0, 2, 3, 4, 6, 7, 8, 9, 10};
        for (const int32_t mode : modes) {
            TransceiverConfig c = base_config();
            c.tx_dc_i = CI;
            c.tx_dc_q = CQ;
            BurstTransceiver t = assert_ok("step", BurstTransceiver::create(c));
            TxJob job = data_job(0);
            job.mode = static_cast<uint8_t>(mode);
            job.n_user = 400;
            for (int32_t i = 0; i < job.n_user; i++)
                job.user[i] = static_cast<uint8_t>((i * 131 + mode * 17 + 7) & 0xFF);
            const SubmitResult r = assert_ok("submit", t.submit_burst(job));
            Buffer<Cf> out = assert_ok("out", Buffer<Cf>::create(r.device_samples));
            t.step_pull_tx(out.span());
            double sum = 0.0, peak = 0.0;
            for (ptrdiff_t i = 0; i < out.size(); i++) {
                sum += static_cast<double>(std::norm(out[i]));
                peak = std::fmax(peak, std::fmax(std::fabs(static_cast<double>(out[i].real())), std::fabs(static_cast<double>(out[i].imag()))));
            }
            mean_db[mode] = 10.0 * std::log10(sum / static_cast<double>(out.size()));
            lo = std::fmin(lo, mean_db[mode]);
            hi = std::fmax(hi, mean_db[mode]);
            peak_all = std::fmax(peak_all, peak);
        }
        expect_true("mean power of the payload modes within 0.4 dB of each other", hi - lo < 0.4);
        expect_true("no sample above the room the offset leaves (peak + offset <= 0.98)", peak_all <= room);
        // header-only (ACK-like) burst
        TransceiverConfig c = base_config();
        c.tx_dc_i = CI;
        c.tx_dc_q = CQ;
        BurstTransceiver t = assert_ok("step", BurstTransceiver::create(c));
        TxJob job = data_job(0);
        job.has_payload = false;
        job.n_user = 0;
        const SubmitResult r = assert_ok("submit", t.submit_burst(job));
        Buffer<Cf> out = assert_ok("out", Buffer<Cf>::create(r.device_samples));
        t.step_pull_tx(out.span());
        double sum = 0.0;
        for (ptrdiff_t i = 0; i < out.size(); i++)
            sum += static_cast<double>(std::norm(out[i]));
        const double header_db = 10.0 * std::log10(sum / static_cast<double>(out.size()));
        expect_true("a header-only burst within 0.6 dB of the 64-QAM mean", std::fabs(header_db - mean_db[10]) < 0.6);
    });
    it("a configured scale overrides the derivation: no offset, the burst is the default burst times the scale, the stream is free of an offset", [] {
        const Run ref = run_worker(0.0f, 0.0f, 0.0f);
        const Run b = run_worker(0.0f, 0.0f, 1.5f);
        expect_equals("scaled", 1, b.counters.tx.bursts_scaled);
        double worst = 0.0;
        for (int64_t i = BURST_START; i < BURST_START + b.device_samples; i++)
            worst = std::fmax(worst, static_cast<double>(std::abs(b.file[static_cast<size_t>(i)] - 1.5f * ref.file[static_cast<size_t>(i)])));
        expect_true("1.5 x the default burst (float rounding)", worst < 2e-6);
        expect_equals("an idle sample is zero", 0.0, static_cast<double>(std::abs(b.file[100])));
        expect_equals("no offset: nothing measured", 0.0, static_cast<double>(b.counters.io_tx_max_component));
    });
    it("a stream that does exceed 0.98 with the offset is counted, never silent (the I/O side, samples placed without the TX path's scaling): per component, once per sample", [] {
        TempFile tx;
        SampleIoConfig config{IoBackend::FILE, 4096, 8192};
        config.device_rate = RATE;
        config.block = 64;
        assert_true("tx path", set_io_path(config.tx_path, tx.path.c_str()));
        config.tx_dc_i = 0.3f;
        config.tx_dc_q = -0.2f;
        SampleIo io = assert_ok("create", SampleIo::create(config));
        Buffer<Cf> burst = assert_ok("burst", Buffer<Cf>::create(10));
        for (ptrdiff_t i = 0; i < burst.size(); i++)
            burst[i] = Cf(0.0f, 0.0f);
        burst[2] = Cf(0.69f, 0.0f);    // I 0.99: clipped
        burst[3] = Cf(0.0f, -0.79f);   // Q -0.99: clipped
        burst[4] = Cf(0.67f, -0.77f);  // 0.97 and -0.97: not counted
        burst[5] = Cf(0.7f, -0.8f);    // both: ONE sample counted
        assert_true("placed", io.tx_ring().place(DeviceSample(0), burst.const_span()) == TxPlaceStatus::PLACED);
        const IoServiceStatus moved = assert_ok("service", io.service());
        expect_true("moved", moved == IoServiceStatus::MOVED);
        expect_equals("three samples above 0.98", 3, io.tx_clipped());
        expect_true("the largest component seen is 1.0 (0.7 + 0.3)", io.tx_max_component() > 0.999f);
        io.close_stream();
    });
    it("step mode never adds the offset (step_pull_tx stays the pure burst stream), but the burst is scaled by the one fixed scale of the configured offset", [] {
        TransceiverConfig c = base_config();
        c.tx_dc_i = 0.3f;
        c.tx_dc_q = -0.2f;
        BurstTransceiver s = assert_ok("step", BurstTransceiver::create(c));
        const SubmitResult r = assert_ok("submit", s.submit_burst(data_job(BURST_START)));
        Buffer<Cf> out = assert_ok("out", Buffer<Cf>::create(BURST_START + r.device_samples + 1000));
        s.step_pull_tx(out.span());
        expect_true("silence is exactly zero (no offset in step mode)", out[10] == Cf(0.0f, 0.0f) && out[BURST_START + r.device_samples + 500] == Cf(0.0f, 0.0f));
        float peak = 0.0f;
        for (ptrdiff_t i = 0; i < out.size(); i++)
            peak = std::fmax(peak, std::fmax(std::fabs(out[i].real()), std::fabs(out[i].imag())));
        expect_true("scaled by the one fixed scale: the peak is at most the room 0.68 and clearly scaled", peak <= 0.68f && peak > 0.3f);
        expect_equals("one burst scaled", 1, s.counters().tx.bursts_scaled);
    });
    it("ALSA words: every output word is the offset converted like any sample (round(c x 2^31), I and Q in their slots), the idle stream carries it, the Q slot is negative here", [] {
        fake_alsa::Fake f;
        f.install();
        TransceiverConfig c = base_config();
        c.mode = TransceiverMode::WORKER;
        c.io_backend = IoBackend::ALSA;
        c.io_alsa.os = f.os();
        const char* cap = "hw:cap";
        const char* play = "hw:play";
        memcpy(c.io_alsa.capture_device, cap, strlen(cap) + 1);
        memcpy(c.io_alsa.playback_device, play, strlen(play) + 1);
        c.io_alsa.alsa_rate = 192000;
        c.placement = placement_none();
        c.tx_dc_i = 0.25f;
        c.tx_dc_q = -0.125f;
        BurstTransceiver t = assert_ok("create", BurstTransceiver::create(c));
        assert_ok("start", t.start());
        expect_true("the stream runs", wait_for(20.0, [&] { return t.device_counter().index() > 20000; }));
        assert_ok("stop", t.stop());
        const int32_t word_i = static_cast<int32_t>(std::llround(static_cast<double>(0.25f) * 2147483648.0));
        const int32_t word_q = static_cast<int32_t>(std::llround(static_cast<double>(-0.125f) * 2147483648.0));
        expect_equals("0.25 FS is 2^29", 536870912, word_i);
        const size_t n = f.played.size();
        assert_true("words were played", n > 8000);
        int64_t wrong = 0;
        for (size_t k = n - 4000; k + 1 < n; k += 2)
            wrong += (f.played[k] != word_i || f.played[k + 1] != word_q) ? 1 : 0;
        expect_equals("the last 2000 frames of the idle stream are (c_I, c_Q) in slot order I, Q", 0, wrong);
        expect_equals("no clipping counted", 0, t.counters().io_tx_clipped);
        expect_near("max component 0.25", 0.25, static_cast<double>(t.counters().io_tx_max_component), 1e-7);
    });
});

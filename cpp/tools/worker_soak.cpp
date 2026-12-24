// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Worker-mode soak (task 0097 C.3): a BurstTransceiver in WORKER mode with the FILE back end reads a recorded device-rate stream (complex64 raw, looped) for a
// given time, in real time (default) or as fast as possible, while this program polls the events like the Python layer does, and prints the counters. Passes
// (exit 0) when the stream ran, every counter that has to stay zero stayed zero, no ERROR event was posted and the resident memory did not grow after the first
// minute (a leak would). The events and results still undelivered when stop() ran are printed (a few from the last 100 ms are normal).
//   worker_soak --file STREAM.cf32 [--seconds 600] [--device-rate 150000] [--fast] [--placement none|product] [--report-s 30] [--block N] [--tx-file OUT.cf32]
// A recorded HAT stream is an I2S frame file (docs/hardware/i2s-file-format.md); the file back end reads complex64: convert it first (no resampling):
//   stageb_convert IN.i2sf OUT.cf32 --no-adapter
// ALSA (task 0097 G.1; only in a build that found <alsa/asoundlib.h>: MODEM_HAVE_ALSA, cpp/build.py links this program against libasound then): the same soak on the real
// I2S stream, RX only (nothing is submitted, the TX side writes silence):
//   worker_soak --backend alsa --capture-device hw:CARD,0 --playback-device hw:CARD,0 --alsa-rate 192000 --device-rate 150000 [--period 128] [--order iq|qi]
//               [--phase-check none|marker] [--seconds 600] [--placement product] [--lock-memory]
// the device rate is the real rate of the chip, the alsa rate what ALSA is asked for (the dummy rate of the slave overlay). The stream faults (xruns, suspends, clock losses,
// restarts) are zero-counters here: one of them fails the soak. start() returns after the stream runs; a start error is printed and the exit code is 2.
// HAT front end (task 0097 E.1; worker mode, the TX thread drives the chip at the due samples; create() OPENS the devices): add --hat --spi-dev /dev/spidev0.0 --allow-tx
// [--gpiochip /dev/gpiochip0 --use-pa] [--driver-lead-ms 10] [--pa-lead-ms 5] [--tail-ms 5]. Refused without --allow-tx (the TX bits of the mode register); the PA lines
// are untouched without --use-pa (which needs --gpiochip). The soak submits nothing, so the driver stays off; the front end's counters are in the SOAK line (executed, failed:
// failed must stay zero). Conducted only, the owner does the cabling.
// The numbers that must stay zero: rx_errors, tx_errors, decode_errors, rx_overflows, events_critical_lost (every producer), worker_failed, rx_result_slots_full,
// worker_result_slots_full, io_tx_write_errors, tx.build_errors. One "SOAK {...}" JSON line at the end. Placement "none" inherits the process's class (a PC);
// "product" is the thread layout of threading-model.md (needs the rights; on the board).
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "base/buffer.h"
#include "rx_env.h"
#include "transceiver/burst_transceiver.h"
#include "transceiver/alsa_os.h"
#include "transceiver/monotonic_clock.h"
#include "transceiver/sample_io.h"
#include "transceiver/worker_threads.h"

using namespace modem;

namespace {

// Resident set size in kB from /proc/self/status (0 when unreadable).
int64_t rss_kb() {
    FILE* f = fopen("/proc/self/status", "r");
    if (f == nullptr)
        return 0;
    char line[256];
    int64_t kb = 0;
    while (fgets(line, sizeof line, f) != nullptr)
        if (strncmp(line, "VmRSS:", 6) == 0)
            kb = strtoll(line + 6, nullptr, 10);
    fclose(f);
    return kb;
}

// Task 0097 F.2: the memory of the whole process as the kernel counts it, in kB, one JSON line (VmSize = every mapping, VmData = private writable mappings and
// the heap, VmStk, VmLck = what is locked now). mlockall(MCL_CURRENT | MCL_FUTURE) locks every mapping, so the limit needed is about VmSize minus the
// file-backed read-only parts: VmData + VmStk + thread stacks + the libraries; the line gives the inputs.
void print_memory(const char* when) {
    FILE* f = fopen("/proc/self/status", "r");
    if (f == nullptr)
        return;
    char line[256];
    long long size = 0, lck = 0, hwm = 0, rss = 0, data = 0, stk = 0, exe = 0, lib = 0, threads = 0;
    while (fgets(line, sizeof line, f) != nullptr) {
        if (strncmp(line, "VmSize:", 7) == 0) size = strtoll(line + 7, nullptr, 10);
        else if (strncmp(line, "VmLck:", 6) == 0) lck = strtoll(line + 6, nullptr, 10);
        else if (strncmp(line, "VmHWM:", 6) == 0) hwm = strtoll(line + 6, nullptr, 10);
        else if (strncmp(line, "VmRSS:", 6) == 0) rss = strtoll(line + 6, nullptr, 10);
        else if (strncmp(line, "VmData:", 7) == 0) data = strtoll(line + 7, nullptr, 10);
        else if (strncmp(line, "VmStk:", 6) == 0) stk = strtoll(line + 6, nullptr, 10);
        else if (strncmp(line, "VmExe:", 6) == 0) exe = strtoll(line + 6, nullptr, 10);
        else if (strncmp(line, "VmLib:", 6) == 0) lib = strtoll(line + 6, nullptr, 10);
        else if (strncmp(line, "Threads:", 8) == 0) threads = strtoll(line + 8, nullptr, 10);
    }
    fclose(f);
    printf("MEMORY {\"when\": \"%s\", \"vm_size_kb\": %lld, \"vm_data_kb\": %lld, \"vm_stk_kb\": %lld, \"vm_exe_kb\": %lld, \"vm_lib_kb\": %lld, "
           "\"vm_rss_kb\": %lld, \"vm_hwm_kb\": %lld, \"vm_lck_kb\": %lld, \"threads\": %lld}\n", when, size, data, stk, exe, lib, rss, hwm, lck, threads);
}

struct Tally {
    int64_t bursts, decoded, header_only, failed, errors, other_events;
};

void poll_all(BurstTransceiver& t, Buffer<Event>& buffer, Tally& tally) {
    while (true) {
        const int32_t n = t.poll_events(buffer.span());
        for (int32_t i = 0; i < n; i++) {
            const Event& e = buffer[i];
            if (e.kind == EventKind::BURST_RECEIVED) {
                tally.bursts++;
                if (e.burst.status == DemodStatus::PAYLOAD_DECODED)
                    tally.decoded++;
                else if (e.burst.status == DemodStatus::HEADER_ONLY)
                    tally.header_only++;
                else
                    tally.failed++;
                t.release_result(e);   // the bytes of a real reader are copied out first; the soak only counts
            } else if (e.kind == EventKind::ERROR) {
                tally.errors++;
            } else {
                tally.other_events++;
            }
        }
        if (n < buffer.size())
            return;
    }
}

int64_t zero_counters_sum(const TransceiverCounters& c) {
    int64_t sum = c.rx_errors + c.tx_errors + c.decode_errors + c.rx_overflows + c.worker_failed + c.rx_result_slots_full + c.worker_result_slots_full +
                  c.io_tx_write_errors + c.io_tx_clipped + c.tx.build_errors + c.front_end.failed + c.front_end_error_events;
    for (int32_t p = 0; p < PRODUCER_COUNT; p++)
        sum += static_cast<int64_t>(c.events_critical_lost[p]);
    sum += c.io_stream.xruns_capture + c.io_stream.xruns_playback + c.io_stream.suspends + c.io_stream.clock_losses + c.io_stream.restarts;   // all zero for FILE
    return sum;
}

bool copy_name(char (&dest)[ALSA_NAME_MAX], const char* text) {
    const size_t n = strlen(text);
    if (n >= static_cast<size_t>(ALSA_NAME_MAX))
        return false;
    memcpy(dest, text, n + 1);
    return true;
}

}  // namespace

int main(int argc, char** argv) {
    const char* file = nullptr;
    const char* tx_file = nullptr;
    double seconds = 600.0, report_s = 30.0;
    int64_t device_rate = 150000, block = 0;
    bool fast = false;
    bool product = false;
    bool alsa = false, lock_memory = false, no_lock = false;
    const char* capture_device = nullptr;
    const char* playback_device = nullptr;
    int64_t alsa_rate = 0, period = 128;
    SlotOrder order = SlotOrder::I_FIRST;
    SlotPhaseCheck phase_check = SlotPhaseCheck::NOT_CHECKED;
    bool hat = false, allow_tx = false, use_pa = false;
    const char* spi_dev = nullptr;
    const char* gpiochip = nullptr;
    double driver_lead_ms = 10.0, pa_lead_ms = 5.0, tail_ms = 5.0;
    double tx_dc_i = 0.0, tx_dc_q = 0.0, tx_scale = 0.0;   // the TX LO correction (task 0097 E.4; tools/hat_txcal_lookup.py gives the numbers)
    for (int32_t i = 1; i < argc; i++) {   // argc / argv: the C interface of main
        const bool more = i + 1 < argc;
        if (strcmp(argv[i], "--file") == 0 && more)
            file = argv[++i];
        else if (strcmp(argv[i], "--tx-file") == 0 && more)
            tx_file = argv[++i];
        else if (strcmp(argv[i], "--seconds") == 0 && more)
            seconds = strtod(argv[++i], nullptr);
        else if (strcmp(argv[i], "--report-s") == 0 && more)
            report_s = strtod(argv[++i], nullptr);
        else if (strcmp(argv[i], "--device-rate") == 0 && more)
            device_rate = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(argv[i], "--block") == 0 && more)
            block = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(argv[i], "--fast") == 0)
            fast = true;
        else if (strcmp(argv[i], "--lock-memory") == 0)
            lock_memory = true;
        else if (strcmp(argv[i], "--no-lock") == 0)
            no_lock = true;   // the product placement without mlockall (the limit of the board is below what the process needs: task 0097 F.2)
        else if (strcmp(argv[i], "--hat") == 0)
            hat = true;
        else if (strcmp(argv[i], "--allow-tx") == 0)
            allow_tx = true;
        else if (strcmp(argv[i], "--use-pa") == 0)
            use_pa = true;
        else if (strcmp(argv[i], "--spi-dev") == 0 && more)
            spi_dev = argv[++i];
        else if (strcmp(argv[i], "--gpiochip") == 0 && more)
            gpiochip = argv[++i];
        else if (strcmp(argv[i], "--driver-lead-ms") == 0 && more)
            driver_lead_ms = strtod(argv[++i], nullptr);
        else if (strcmp(argv[i], "--pa-lead-ms") == 0 && more)
            pa_lead_ms = strtod(argv[++i], nullptr);
        else if (strcmp(argv[i], "--tail-ms") == 0 && more)
            tail_ms = strtod(argv[++i], nullptr);
        else if (strcmp(argv[i], "--tx-dc") == 0 && more) {
            if (sscanf(argv[++i], "%lf,%lf", &tx_dc_i, &tx_dc_q) != 2) {
                fprintf(stderr, "worker_soak: --tx-dc I,Q (full-scale units)\n");
                return 2;
            }
        } else if (strcmp(argv[i], "--tx-scale") == 0 && more)
            tx_scale = strtod(argv[++i], nullptr);
        else if (strcmp(argv[i], "--backend") == 0 && more) {
            const char* b = argv[++i];
            if (strcmp(b, "alsa") == 0)
                alsa = true;
            else if (strcmp(b, "file") != 0) {
                fprintf(stderr, "worker_soak: --backend file|alsa\n");
                return 2;
            }
        } else if (strcmp(argv[i], "--capture-device") == 0 && more)
            capture_device = argv[++i];
        else if (strcmp(argv[i], "--playback-device") == 0 && more)
            playback_device = argv[++i];
        else if (strcmp(argv[i], "--alsa-rate") == 0 && more)
            alsa_rate = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(argv[i], "--period") == 0 && more)
            period = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(argv[i], "--order") == 0 && more)
            order = strcmp(argv[++i], "qi") == 0 ? SlotOrder::Q_FIRST : SlotOrder::I_FIRST;
        else if (strcmp(argv[i], "--phase-check") == 0 && more)
            phase_check = strcmp(argv[++i], "marker") == 0 ? SlotPhaseCheck::MARKER_LOOPBACK : SlotPhaseCheck::NOT_CHECKED;
        else if (strcmp(argv[i], "--placement") == 0 && more) {
            const char* p = argv[++i];
            if (strcmp(p, "product") == 0)
                product = true;
            else if (strcmp(p, "none") != 0) {
                fprintf(stderr, "worker_soak: --placement none|product\n");
                return 2;
            }
        } else {
            fprintf(stderr, "usage: worker_soak (--file STREAM.cf32 | --backend alsa --capture-device D --playback-device D --alsa-rate R [--period N] [--order iq|qi] [--phase-check none|marker] [--lock-memory] [--no-lock]) [--hat --spi-dev P --allow-tx [--gpiochip P --use-pa] [--driver-lead-ms 10] [--pa-lead-ms 5] [--tail-ms 5]] [--seconds 600] [--device-rate 150000] [--fast] [--placement none|product] [--report-s 30] [--block N] [--tx-file F] [--tx-dc I,Q] [--tx-scale S]\n");
            return 2;
        }
    }
    if ((!alsa && file == nullptr) || seconds <= 0.0 || report_s <= 0.0) {
        fprintf(stderr, "worker_soak: --file is required (without --backend alsa); --seconds and --report-s must be positive\n");
        return 2;
    }
    if (alsa && (capture_device == nullptr || playback_device == nullptr || alsa_rate < 1)) {
        fprintf(stderr, "worker_soak: --backend alsa needs --capture-device, --playback-device and --alsa-rate\n");
        return 2;
    }
    if (hat) {
        if (!allow_tx || spi_dev == nullptr || (use_pa && gpiochip == nullptr) || driver_lead_ms < 0.0 || pa_lead_ms < 0.0 || tail_ms < 0.0) {
            fprintf(stderr, "worker_soak: --hat needs --spi-dev and --allow-tx (the TX bits of the mode register), --use-pa needs --gpiochip, the times must not be negative\n");
            return 2;
        }
    } else if (allow_tx || use_pa || spi_dev != nullptr || gpiochip != nullptr) {
        fprintf(stderr, "worker_soak: --allow-tx, --use-pa, --spi-dev and --gpiochip belong to --hat\n");
        return 2;
    }
    TransceiverConfig config;
    config.mode = TransceiverMode::WORKER;
    config.io_backend = alsa ? IoBackend::ALSA : IoBackend::FILE;
    config.io_realtime = !fast;
    config.io_loop = true;
    config.tx_dc_i = static_cast<float>(tx_dc_i);
    config.tx_dc_q = static_cast<float>(tx_dc_q);
    config.tx_scale = static_cast<float>(tx_scale);
    if (alsa) {
        config.io_alsa.alsa_rate = static_cast<int32_t>(alsa_rate);
        config.io_alsa.period_frames = static_cast<int32_t>(period);
        config.io_alsa.order = order;
        config.io_alsa.phase_check = phase_check;
        if (!copy_name(config.io_alsa.capture_device, capture_device) || !copy_name(config.io_alsa.playback_device, playback_device)) {
            fprintf(stderr, "worker_soak: a device name is longer than %d characters\n", ALSA_NAME_MAX - 1);
            return 2;
        }
        fast = false;   // a device is real time
#ifdef MODEM_HAVE_ALSA
        config.io_alsa.os = alsa_os_real();
#else
        fprintf(stderr, "worker_soak: this build has no ALSA (the build found no <alsa/asoundlib.h>)\n");
        return 2;
#endif
    }
    config.rx.device_rate = static_cast<int32_t>(device_rate);
    if (hat) {
        config.front_end_backend = FrontEndBackend::HAT;
        if (!set_io_path(config.hat.spi_path, spi_dev) || (gpiochip != nullptr && !set_io_path(config.hat.gpio_path, gpiochip))) {
            fprintf(stderr, "worker_soak: a path is longer than %d characters\n", IO_PATH_MAX - 1);
            return 2;
        }
        config.hat.allow_tx = true;
        config.hat.use_pa = use_pa;
        config.pa_fitted = use_pa;
        config.driver_lead = DeviceSampleCount(static_cast<int64_t>(driver_lead_ms * 1e-3 * static_cast<double>(device_rate) + 0.5));
        config.pa_lead = DeviceSampleCount(static_cast<int64_t>(pa_lead_ms * 1e-3 * static_cast<double>(device_rate) + 0.5));
        config.tail = DeviceSampleCount(static_cast<int64_t>(tail_ms * 1e-3 * static_cast<double>(device_rate) + 0.5));
    }
    if (block > 0)
        config.rx.block = static_cast<int32_t>(block);
    modem_tool::rx_config_from_environment(config.rx);
    config.placement = product ? placement_product() : placement_none();
    if (lock_memory)
        config.placement.lock_memory = true;
    if (no_lock)
        config.placement.lock_memory = false;
    if ((file != nullptr && !set_io_path(config.io_rx_path, file)) || (tx_file != nullptr && !set_io_path(config.io_tx_path, tx_file))) {
        fprintf(stderr, "worker_soak: a path is longer than %d characters\n", IO_PATH_MAX - 1);
        return 2;
    }
    auto created = BurstTransceiver::create(config);
    if (created.is_error()) {
        fprintf(stderr, "worker_soak: create: %s\n", created.error().message().chars());
        return 2;
    }
    BurstTransceiver t = created.release_value();
    auto events_buffer = Buffer<Event>::create(512);
    if (events_buffer.is_error()) {
        fprintf(stderr, "worker_soak: out of memory\n");
        return 2;
    }
    Buffer<Event> events = events_buffer.release_value();
    auto started = t.start();
    if (started.is_error()) {
        fprintf(stderr, "worker_soak: start: %s\n", started.error().message().chars());
        return 2;
    }
    printf("worker_soak: %s, %.0f s, device rate %d S/s, block %d, %s, placement %s, y_cap %lld, result slots %d\n", alsa ? "ALSA" : file, seconds, config.rx.device_rate, t.block(),
           fast ? "as fast as possible" : "real time", product ? "product" : "none", static_cast<long long>(t.config().y_cap), t.config().result_slots);
    Tally tally{};
    const int64_t t0 = monotonic_ns();
    const int64_t end_ns = t0 + static_cast<int64_t>(seconds * 1e9);
    int64_t next_report = t0 + static_cast<int64_t>(report_s * 1e9);
    int64_t rss_minute = 0, rss_max_after_minute = 0;
    while (monotonic_ns() < end_ns) {
        auto waited = t.wait_events(100);
        if (waited.is_error())
            break;
        poll_all(t, events, tally);
        const int64_t now = monotonic_ns();
        const int64_t rss = rss_kb();
        if (now - t0 >= 60000000000 && rss_minute == 0)
            rss_minute = rss;
        if (rss_minute != 0 && rss > rss_max_after_minute)
            rss_max_after_minute = rss;
        if (now >= next_report) {
            next_report += static_cast<int64_t>(report_s * 1e9);
            const TransceiverCounters c = t.counters();
            printf("  t=%.0f s counter=%lld blocks=%lld bursts=%lld (decoded %lld, header only %lld, other %lld) zero-counters=%lld rss=%lld kB\n", static_cast<double>(now - t0) / 1e9,
                   static_cast<long long>(t.device_counter().index()), static_cast<long long>(c.blocks), static_cast<long long>(tally.bursts), static_cast<long long>(tally.decoded),
                   static_cast<long long>(tally.header_only), static_cast<long long>(tally.failed), static_cast<long long>(zero_counters_sum(c)), static_cast<long long>(rss));
            fflush(stdout);
        }
    }
    poll_all(t, events, tally);
    const TransceiverCounters live = t.counters();
    const double elapsed = static_cast<double>(monotonic_ns() - t0) / 1e9;
    print_memory("running");
    auto stopped = t.stop();
    poll_all(t, events, tally);   // events after the stop are still readable
    const TransceiverCounters c = t.counters();
    const int64_t zero = zero_counters_sum(c);
    const int64_t stream_samples = t.device_counter().index();
    const double expected_samples = elapsed * static_cast<double>(config.rx.device_rate);
    const bool stream_ok = fast ? stream_samples > 0 : static_cast<double>(stream_samples) > 0.98 * expected_samples;
    const bool rss_ok = rss_minute == 0 || rss_max_after_minute <= rss_minute + rss_minute / 20 + 4096;   // 5 % and 4 MiB of slack after the first minute
    const bool ok = !stopped.is_error() && stream_ok && zero == 0 && rss_ok && tally.errors == 0;
    printf("SOAK {\"seconds\": %.1f, \"stream_samples\": %lld, \"expected_samples\": %.0f, \"blocks\": %lld, \"bursts\": %lld, \"decoded\": %lld, \"header_only\": %lld, "
           "\"other_status\": %lld, \"error_events\": %lld, \"zero_counters_sum\": %lld, \"rx_overflows\": %lld, \"worker_decoded\": %lld, \"decode_queue_dropped\": %lld, "
           "\"tx_passes\": %lld, \"io_periods\": %lld, \"rss_after_minute_kb\": %lld, \"rss_max_kb\": %lld, \"undelivered_events_at_stop\": %lld, "
           "\"undelivered_results_at_stop\": %lld, \"live_zero_sum\": %lld, \"xruns_capture\": %lld, \"xruns_playback\": %lld, \"suspends\": %lld, \"clock_losses\": %lld, "
           "\"gap_frames\": %lld, \"slot_phase\": \"%s\", \"front_end_executed\": %lld, \"front_end_failed\": %lld, \"pass\": %s}\n",
           elapsed, static_cast<long long>(stream_samples), expected_samples, static_cast<long long>(c.blocks), static_cast<long long>(tally.bursts), static_cast<long long>(tally.decoded),
           static_cast<long long>(tally.header_only), static_cast<long long>(tally.failed), static_cast<long long>(tally.errors), static_cast<long long>(zero),
           static_cast<long long>(c.rx_overflows), static_cast<long long>(c.worker_decoded), static_cast<long long>(c.rx_burst_dropped_busy), static_cast<long long>(c.tx_passes),
           static_cast<long long>(c.io_periods), static_cast<long long>(rss_minute), static_cast<long long>(rss_max_after_minute),
           static_cast<long long>(c.undelivered_events_at_stop), static_cast<long long>(c.undelivered_results_at_stop), static_cast<long long>(zero_counters_sum(live)),
           static_cast<long long>(c.io_stream.xruns_capture), static_cast<long long>(c.io_stream.xruns_playback), static_cast<long long>(c.io_stream.suspends),
           static_cast<long long>(c.io_stream.clock_losses), static_cast<long long>(c.io_stream.gap_frames), status_name(c.io_stream.phase), static_cast<long long>(c.front_end.executed),
           static_cast<long long>(c.front_end.failed), ok ? "true" : "false");
    return ok ? 0 : 1;
}

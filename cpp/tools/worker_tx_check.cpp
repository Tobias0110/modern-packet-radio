// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The first-transmission check of the BurstTransceiver layer in WORKER mode on the HAT (task 0097 E.3; the layer drives the SX1255's TX driver bit and, only with --use-pa,
// the HAT's PA control at the due samples of the TX thread). A tool, never part of the library; it needs the board (ALSA I2S stream, spidev, gpiochip) and a build with ALSA.
//
// Refuses to run without --allow-hardware AND --allow-tx (the TX bits of the chip's mode register are written). The PA lines are NOT touched unless --use-pa (GPIO22 / 23
// are then driven by the state machine of hat_pa.h; never in a first run). The owner does all cabling: conducted only (J2 through at least 20 dB, here the cable link J2 -> J1);
// 430.000 MHz is the chip's frequency of the cabled tests (set by the owner's tools, not by this one: this program does not configure the chip's registers).
//
// TX CHECK (default): starts the layer in worker mode (ALSA + the HAT front end, own-transmission marking OFF so that the layer hears itself through the cable, acknowledgements
// off), submits ONE data burst (default: mode 0, rate 0, 16 user bytes starting with 0x80 0x00 so that the ACK flag is set as in the test harness; ack_requested is false: no
// exchange) for the device sample N = counter + --start-ahead-ms, waits for the events, stops, and prints ONE line:
//     TXCHECK {...}
// with: tx.start / tx.end (device samples of the TX stream), the RX side's decode of the burst (BURST_RECEIVED: status, the refined start in core and in device samples (core *
// M / L of the RX rate adapter, the adapter delays not removed), delta_start = rx_start - N, the user bytes against what was sent), the front-end actions in order with their due
// samples and the actual times (the front end's timing ring: due_ns is the mapped time of the due sample, start_ns / end_ns the time the action ran, lateness, block time), the
// driver-on interval against the burst window, the counters (front end, xruns, events lost) and the ERROR / STREAM_FAULT events seen. Exit 0 when the burst was decoded with the
// bytes sent, no front-end action failed and no stream fault or lost event occurred.
//   worker_tx_check --allow-hardware --allow-tx --capture-device hw:CARD,0 --playback-device hw:CARD,0 --alsa-rate 192000 --device-rate 150000 [--period 128]
//       [--order iq|qi] [--phase-check none|marker] [--spi-dev /dev/spidev0.0] [--gpiochip /dev/gpiochip0] [--use-pa] [--driver-lead-ms 10] [--pa-lead-ms 5] [--tail-ms 5]
//       [--start-ahead-ms 500] [--mode 0] [--rate 0] [--n-user 16] [--wait-s 5] [--placement none|product] [--no-lock]
//
// RX FLOOR (--silence-seconds S --rx-floor): no layer, no TX samples and no front end: the I2S stream is read with AlsaStream directly (the playback side writes silence) for S
// seconds and the mean power of the RX stream is printed once per second, as dB re full scale (10 log10 of the mean of re^2 + im^2, full scale = amplitude 1.0 of the
// converted word) and without its DC (the mean removed), plus the DC: this is the reference "RX floor with the driver off" of task 0091 (the floor definition there: the mean power of
// the stream in a quiet window; the TX driver bit is whatever the chip has: --ensure-driver-off (needs --allow-tx) creates the HAT front end for the SPI check, which writes the
// bit off when it was left on, and prints it). One line per second: RXFLOOR {...}, and a last RXFLOOR_SUMMARY {...} line with the mean of the seconds.
//   worker_tx_check --allow-hardware --silence-seconds 10 --rx-floor --capture-device ... --playback-device ... --alsa-rate 192000 --device-rate 150000 [--ensure-driver-off --allow-tx --spi-dev ...]
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "base/buffer.h"
#include "frame/header.h"
#include "modem_constants.h"
#include "rx_env.h"
#include "transceiver/alsa_os.h"
#include "transceiver/alsa_stream.h"
#include "transceiver/burst_transceiver.h"
#include "transceiver/front_end.h"
#include "transceiver/monotonic_clock.h"
#include "transceiver/tx_level.h"
#include "transceiver/worker_threads.h"

using namespace modem;

namespace {

bool copy_name(char (&dest)[ALSA_NAME_MAX], const char* text) {
    const size_t n = strlen(text);
    if (n >= static_cast<size_t>(ALSA_NAME_MAX))
        return false;
    memcpy(dest, text, n + 1);
    return true;
}

struct Options {
    bool allow_hardware = false, allow_tx = false, use_pa = false, no_lock = false, product = false, rx_floor = false, ensure_driver_off = false;
    const char* capture_device = nullptr;
    const char* playback_device = nullptr;
    const char* spi_dev = "/dev/spidev0.0";
    const char* gpiochip = "/dev/gpiochip0";
    int64_t alsa_rate = 0, device_rate = 150000, period = 128;
    SlotOrder order = SlotOrder::I_FIRST;
    SlotPhaseCheck phase_check = SlotPhaseCheck::NOT_CHECKED;
    double driver_lead_ms = 10.0, pa_lead_ms = 5.0, tail_ms = 5.0, start_ahead_ms = 500.0, wait_s = 5.0, silence_seconds = 0.0;
    int64_t mode = 0, rate = 0, n_user = 16;
    double tap_seconds = 0.0;
    const char* tap_prefix = nullptr;
    double tx_dc_i = 0.0, tx_dc_q = 0.0, tx_scale = 0.0;   // the TX LO correction (task 0097 E.4; the numbers come from tools/hat_txcal_lookup.py)
};

// The real ALSA table where this build has one (cpp/build.py defines MODEM_HAVE_ALSA when it found <alsa/asoundlib.h>); false otherwise (the rest of the tool still compiles).
bool real_alsa_table(AlsaOs& os) {
#ifdef MODEM_HAVE_ALSA
    os = alsa_os_real();
    return true;
#else
    (void)os;
    return false;
#endif
}

int64_t events_lost_total(const TransceiverCounters& c) {
    int64_t sum = 0;
    for (int32_t p = 0; p < PRODUCER_COUNT; p++)
        sum += static_cast<int64_t>(c.events_critical_lost[p]);
    return sum;
}

int64_t ms_to_samples(double ms, int64_t device_rate) { return static_cast<int64_t>(ms * 1e-3 * static_cast<double>(device_rate) + 0.5); }

AddressHash hash_of(const char* text) {
    auto h = callsign_hash(Span<const uint8_t>(reinterpret_cast<const uint8_t*>(text), static_cast<ptrdiff_t>(strlen(text))));
    return h.is_error() ? AddressHash{} : h.value();
}

// ---- RX floor
int run_rx_floor(const Options& o) {
    if (o.ensure_driver_off) {
        if (!o.allow_tx) {
            fprintf(stderr, "worker_tx_check: --ensure-driver-off writes the TX bits of the mode register: it needs --allow-tx\n");
            return 2;
        }
        HatFrontEndConfig hat;
        set_io_path(hat.spi_path, o.spi_dev);
        set_io_path(hat.gpio_path, o.gpiochip);
        hat.device_rate = static_cast<int32_t>(o.device_rate);
        hat.allow_tx = true;
        hat.use_pa = false;   // the PA lines are never touched by the floor mode
        SeqlockCell<CounterTimeMap> map{CounterTimeMap{}};
        auto fe = FrontEnd::create_hat(hat, front_end_os_real(), NonNull<const SeqlockCell<CounterTimeMap>>(map), 4);
        if (fe.is_error()) {
            fprintf(stderr, "worker_tx_check: front end: %s\n", fe.error().message().chars());
            return 2;
        }
        printf("RXFLOOR_DRIVER {\"driver_on\": %s}\n", fe.value().driver_on() ? "true" : "false");   // create_hat wrote a leftover bit off, so this is always off
    }
    AlsaStreamConfig ac;
    if (!real_alsa_table(ac.os)) {
        fprintf(stderr, "worker_tx_check: this build has no ALSA (the build found no <alsa/asoundlib.h>)\n");
        return 2;
    }
    ac.alsa_rate = static_cast<int32_t>(o.alsa_rate);
    ac.period_frames = static_cast<int32_t>(o.period);
    ac.order = o.order;
    ac.phase_check = o.phase_check;
    if (!copy_name(ac.capture_device, o.capture_device) || !copy_name(ac.playback_device, o.playback_device)) {
        fprintf(stderr, "worker_tx_check: a device name is longer than %d characters\n", ALSA_NAME_MAX - 1);
        return 2;
    }
    auto created = AlsaStream::create(ac, static_cast<int32_t>(o.device_rate));
    if (created.is_error()) {
        fprintf(stderr, "worker_tx_check: stream: %s\n", created.error().message().chars());
        return 2;
    }
    AlsaStream stream = created.release_value();
    auto started = stream.start();
    if (started.is_error()) {
        fprintf(stderr, "worker_tx_check: stream start: %s\n", started.error().message().chars());
        return 2;
    }
    auto rx_buffer = Buffer<std::complex<float>>::create(static_cast<int32_t>(o.period));
    auto tx_buffer = Buffer<std::complex<float>>::create(static_cast<int32_t>(o.period));
    if (rx_buffer.is_error() || tx_buffer.is_error()) {
        fprintf(stderr, "worker_tx_check: out of memory\n");
        return 2;
    }
    Buffer<std::complex<float>> rx = rx_buffer.release_value();
    Buffer<std::complex<float>> silence = tx_buffer.release_value();
    for (int32_t i = 0; i < silence.size(); i++)
        silence[i] = std::complex<float>(0.0f, 0.0f);
    const int64_t per_second = o.device_rate;
    double sum_power = 0.0, sum_re = 0.0, sum_im = 0.0;
    int64_t n = 0, second = 0, faults = 0;
    double mean_db_sum = 0.0, mean_ac_db_sum = 0.0;
    const int64_t end_ns = monotonic_ns() + static_cast<int64_t>(o.silence_seconds * 1e9);
    while (second < static_cast<int64_t>(o.silence_seconds) && monotonic_ns() < end_ns + 2000000000) {
        auto r = stream.read_period(rx.span());
        if (r.is_error() || r.value().status == PeriodStatus::FAULT) {
            faults++;
            fprintf(stderr, "worker_tx_check: the stream faulted (%s): the floor run ends\n", r.is_error() ? r.error().message().chars() : "xrun / suspend / clock");
            break;
        }
        if (r.value().status == PeriodStatus::NO_DATA)
            continue;
        auto w = stream.write_period(silence.const_span());   // duplex: the playback side must keep running (silence)
        if (w.is_error() || w.value().status == PeriodStatus::FAULT) {
            faults++;
            break;
        }
        for (int32_t i = 0; i < rx.size(); i++) {
            const double re = rx[i].real(), im = rx[i].imag();
            sum_power += re * re + im * im;
            sum_re += re;
            sum_im += im;
        }
        n += rx.size();
        if (n >= per_second) {
            const double power = sum_power / static_cast<double>(n);
            const double dc_re = sum_re / static_cast<double>(n), dc_im = sum_im / static_cast<double>(n);
            const double ac_power = power - (dc_re * dc_re + dc_im * dc_im);
            const double db = power > 0 ? 10.0 * std::log10(power) : -300.0;
            const double ac_db = ac_power > 0 ? 10.0 * std::log10(ac_power) : -300.0;
            printf("RXFLOOR {\"second\": %lld, \"samples\": %lld, \"power_dbfs\": %.2f, \"power_ac_dbfs\": %.2f, \"dc_re\": %.6f, \"dc_im\": %.6f}\n",
                   static_cast<long long>(second), static_cast<long long>(n), db, ac_db, dc_re, dc_im);
            fflush(stdout);
            mean_db_sum += db;
            mean_ac_db_sum += ac_db;
            second++;
            sum_power = sum_re = sum_im = 0.0;
            n = 0;
        }
    }
    stream.stop();
    printf("RXFLOOR_SUMMARY {\"seconds\": %lld, \"mean_power_dbfs\": %.2f, \"mean_power_ac_dbfs\": %.2f, \"faults\": %lld, \"driver_off_checked\": %s}\n", static_cast<long long>(second),
           second > 0 ? mean_db_sum / static_cast<double>(second) : 0.0, second > 0 ? mean_ac_db_sum / static_cast<double>(second) : 0.0, static_cast<long long>(faults),
           o.ensure_driver_off ? "true" : "false");
    return second > 0 && faults == 0 ? 0 : 1;
}

}  // namespace

int main(int argc, char** argv) {
    Options o;
    for (int32_t i = 1; i < argc; i++) {   // argc / argv: the C interface of main
        const bool more = i + 1 < argc;
        const char* a = argv[i];
        if (strcmp(a, "--allow-hardware") == 0) o.allow_hardware = true;
        else if (strcmp(a, "--allow-tx") == 0) o.allow_tx = true;
        else if (strcmp(a, "--use-pa") == 0) o.use_pa = true;
        else if (strcmp(a, "--no-lock") == 0) o.no_lock = true;
        else if (strcmp(a, "--rx-floor") == 0) o.rx_floor = true;
        else if (strcmp(a, "--ensure-driver-off") == 0) o.ensure_driver_off = true;
        else if (strcmp(a, "--capture-device") == 0 && more) o.capture_device = argv[++i];
        else if (strcmp(a, "--playback-device") == 0 && more) o.playback_device = argv[++i];
        else if (strcmp(a, "--spi-dev") == 0 && more) o.spi_dev = argv[++i];
        else if (strcmp(a, "--gpiochip") == 0 && more) o.gpiochip = argv[++i];
        else if (strcmp(a, "--alsa-rate") == 0 && more) o.alsa_rate = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(a, "--device-rate") == 0 && more) o.device_rate = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(a, "--period") == 0 && more) o.period = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(a, "--order") == 0 && more) o.order = strcmp(argv[++i], "qi") == 0 ? SlotOrder::Q_FIRST : SlotOrder::I_FIRST;
        else if (strcmp(a, "--phase-check") == 0 && more) o.phase_check = strcmp(argv[++i], "marker") == 0 ? SlotPhaseCheck::MARKER_LOOPBACK : SlotPhaseCheck::NOT_CHECKED;
        else if (strcmp(a, "--driver-lead-ms") == 0 && more) o.driver_lead_ms = strtod(argv[++i], nullptr);
        else if (strcmp(a, "--pa-lead-ms") == 0 && more) o.pa_lead_ms = strtod(argv[++i], nullptr);
        else if (strcmp(a, "--tail-ms") == 0 && more) o.tail_ms = strtod(argv[++i], nullptr);
        else if (strcmp(a, "--start-ahead-ms") == 0 && more) o.start_ahead_ms = strtod(argv[++i], nullptr);
        else if (strcmp(a, "--wait-s") == 0 && more) o.wait_s = strtod(argv[++i], nullptr);
        else if (strcmp(a, "--silence-seconds") == 0 && more) o.silence_seconds = strtod(argv[++i], nullptr);
        else if (strcmp(a, "--tx-dc") == 0 && more) {
            if (sscanf(argv[++i], "%lf,%lf", &o.tx_dc_i, &o.tx_dc_q) != 2) {
                fprintf(stderr, "worker_tx_check: --tx-dc I,Q (full-scale units)\n");
                return 2;
            }
        }
        else if (strcmp(a, "--tx-scale") == 0 && more) o.tx_scale = strtod(argv[++i], nullptr);
        else if (strcmp(a, "--tap-seconds") == 0 && more) o.tap_seconds = strtod(argv[++i], nullptr);
        else if (strcmp(a, "--tap-prefix") == 0 && more) o.tap_prefix = argv[++i];
        else if (strcmp(a, "--mode") == 0 && more) o.mode = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(a, "--rate") == 0 && more) o.rate = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(a, "--n-user") == 0 && more) o.n_user = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(a, "--placement") == 0 && more) {
            const char* p = argv[++i];
            if (strcmp(p, "product") == 0) o.product = true;
            else if (strcmp(p, "none") != 0) {
                fprintf(stderr, "worker_tx_check: --placement none|product\n");
                return 2;
            }
        } else {
            fprintf(stderr, "usage: worker_tx_check --allow-hardware [--allow-tx] --capture-device D --playback-device D --alsa-rate R [--device-rate 150000] [--period 128] "
                            "[--order iq|qi] [--phase-check none|marker] [--spi-dev P] [--gpiochip P] [--use-pa] [--driver-lead-ms 10] [--pa-lead-ms 5] [--tail-ms 5] "
                            "[--start-ahead-ms 500] [--mode 0] [--rate 0] [--n-user 16] [--wait-s 5] [--placement none|product] [--no-lock] [--tx-dc I,Q] [--tx-scale S] [--tap-seconds S --tap-prefix P] "
                            "| --silence-seconds S --rx-floor [--ensure-driver-off --allow-tx]\n");
            return 2;
        }
    }
    if (!o.allow_hardware) {
        fprintf(stderr, "worker_tx_check: refused: the tool opens the I2S stream and the chip's devices; pass --allow-hardware\n");
        return 2;
    }
    if (o.capture_device == nullptr || o.playback_device == nullptr || o.alsa_rate < 1 || o.device_rate < 1 || o.period < 1) {
        fprintf(stderr, "worker_tx_check: --capture-device, --playback-device and --alsa-rate are required (device rate and period positive)\n");
        return 2;
    }
    if (o.rx_floor) {
        if (o.silence_seconds < 1.0) {
            fprintf(stderr, "worker_tx_check: --rx-floor needs --silence-seconds S (at least 1)\n");
            return 2;
        }
        return run_rx_floor(o);
    }
    if (!o.allow_tx) {
        fprintf(stderr, "worker_tx_check: refused: the layer writes the TX bits of the chip's mode register; pass --allow-tx (the PA lines stay untouched without --use-pa)\n");
        return 2;
    }
    if (o.n_user < 2 || o.n_user > MAX_USER_BYTES || o.mode < 0 || o.mode >= N_MODES || o.rate < 0 || o.rate > 2 || o.start_ahead_ms < 100.0 || o.wait_s <= 0.0) {
        fprintf(stderr, "worker_tx_check: --n-user 2 .. %d, --mode 0 .. %d, --rate 0 .. 2, --start-ahead-ms at least 100, --wait-s positive\n", static_cast<int>(MAX_USER_BYTES), N_MODES - 1);
        return 2;
    }
    TransceiverConfig config;
    config.mode = TransceiverMode::WORKER;
    config.io_backend = IoBackend::ALSA;
    if (!real_alsa_table(config.io_alsa.os)) {
        fprintf(stderr, "worker_tx_check: this build has no ALSA (the build found no <alsa/asoundlib.h>)\n");
        return 2;
    }
    config.io_alsa.alsa_rate = static_cast<int32_t>(o.alsa_rate);
    config.io_alsa.period_frames = static_cast<int32_t>(o.period);
    config.io_alsa.order = o.order;
    config.io_alsa.phase_check = o.phase_check;
    if (!copy_name(config.io_alsa.capture_device, o.capture_device) || !copy_name(config.io_alsa.playback_device, o.playback_device)) {
        fprintf(stderr, "worker_tx_check: a device name is longer than %d characters\n", ALSA_NAME_MAX - 1);
        return 2;
    }
    config.rx.device_rate = static_cast<int32_t>(o.device_rate);
    modem_tool::rx_config_from_environment(config.rx);
    config.placement = o.product ? placement_product() : placement_none();
    if (o.no_lock)
        config.placement.lock_memory = false;
    config.front_end_backend = FrontEndBackend::HAT;
    if (!set_io_path(config.hat.spi_path, o.spi_dev) || !set_io_path(config.hat.gpio_path, o.gpiochip)) {
        fprintf(stderr, "worker_tx_check: a path is longer than %d characters\n", IO_PATH_MAX - 1);
        return 2;
    }
    config.hat.allow_tx = true;
    config.hat.use_pa = o.use_pa;
    config.pa_fitted = o.use_pa;
    config.driver_lead = DeviceSampleCount(ms_to_samples(o.driver_lead_ms, o.device_rate));
    config.pa_lead = DeviceSampleCount(ms_to_samples(o.pa_lead_ms, o.device_rate));
    config.tail = DeviceSampleCount(ms_to_samples(o.tail_ms, o.device_rate));
    config.mark_own_tx = false;   // the layer hears itself through the cable
    config.tx_dc_i = static_cast<float>(o.tx_dc_i);
    config.tx_dc_q = static_cast<float>(o.tx_dc_q);
    config.tx_scale = static_cast<float>(o.tx_scale);
    if (o.tap_seconds > 0.0) {   // the debugging tap: RX / TX samples and the TX device words of the first seconds (8 + 8 + 8 bytes per device sample), written after the run
        if (o.tap_prefix == nullptr || o.tap_seconds > 60.0) {
            fprintf(stderr, "worker_tx_check: --tap-seconds S (at most 60) needs --tap-prefix P\n");
            return 2;
        }
        config.io_rx_tap_samples = static_cast<int32_t>(o.tap_seconds * static_cast<double>(o.device_rate));
        config.io_tx_tap_samples = config.io_rx_tap_samples;
    }
    auto created = BurstTransceiver::create(config);
    if (created.is_error()) {
        fprintf(stderr, "worker_tx_check: create: %s\n", created.error().message().chars());
        return 2;
    }
    BurstTransceiver t = created.release_value();
    auto events_buffer = Buffer<Event>::create(256);
    if (events_buffer.is_error()) {
        fprintf(stderr, "worker_tx_check: out of memory\n");
        return 2;
    }
    Buffer<Event> events = events_buffer.release_value();
    auto started = t.start();
    if (started.is_error()) {
        fprintf(stderr, "worker_tx_check: start: %s\n", started.error().message().chars());
        return 2;
    }
    // the burst
    TxJob job{};
    job.header = header_defaults();
    job.header.type = TYPE_DATA;
    job.header.dest = hash_of("OE3BBB");
    job.header.seq = 1;
    if (header_set_source(job.header, Span<const uint8_t>(reinterpret_cast<const uint8_t*>("OE3TEC"), 6)).is_error()) {
        fprintf(stderr, "worker_tx_check: source call\n");
        return 2;
    }
    job.has_payload = true;
    job.mode = static_cast<uint8_t>(o.mode);
    job.rate = static_cast<uint8_t>(o.rate);
    job.n_user = static_cast<int32_t>(o.n_user);
    for (int32_t i = 0; i < job.n_user; i++)
        job.user[i] = static_cast<uint8_t>((i * 37 + 5) & 0xFF);
    job.user[0] = 0x80;   // the ACK flag set as in the test harness (ack_requested false: no exchange, no ACK is awaited)
    job.user[1] = 0x00;
    const int64_t n_start = t.device_counter().index() + static_cast<int64_t>(o.start_ahead_ms * 1e-3 * static_cast<double>(o.device_rate));
    job.start = DeviceSample(n_start);
    auto submitted = t.submit_burst(job);
    if (submitted.is_error() || submitted.value().status != SubmitStatus::QUEUED) {
        fprintf(stderr, "worker_tx_check: submit: %s\n", submitted.is_error() ? submitted.error().message().chars() : status_name(submitted.value().status));
        (void)t.stop();
        return 2;
    }
    const int64_t n_len = submitted.value().device_samples;
    const int64_t n_end = n_start + n_len;
    const int64_t expected_actions = o.use_pa ? 4 : 2;
    // wait: the burst decoded by our own receiver and the front end's actions done, or the time-out (the burst's end + the wait)
    struct Seen {
        bool rx;
        Event event;
        int64_t user_len;
        uint8_t user[MAX_USER_BYTES];
        int32_t errors, faults, others;
        ErrorCode first_error;
        int64_t first_error_value;
    } seen{};
    const int64_t deadline = monotonic_ns() + static_cast<int64_t>((o.start_ahead_ms * 1e-3 + o.wait_s) * 1e9) + (n_len * 1000000000) / o.device_rate;
    while (monotonic_ns() < deadline) {
        auto waited = t.wait_events(50);
        if (waited.is_error())
            break;
        const int32_t n = t.poll_events(events.span());
        for (int32_t i = 0; i < n; i++) {
            const Event& e = events[i];
            if (e.kind == EventKind::BURST_RECEIVED) {
                if (!seen.rx && e.burst.header_ok) {
                    seen.rx = true;
                    seen.event = e;
                    if (e.burst.slot >= 0) {
                        const Span<const uint8_t> u = t.result_user(e);
                        seen.user_len = u.size();
                        for (int32_t k = 0; k < u.size() && k < MAX_USER_BYTES; k++)
                            seen.user[k] = u[k];
                    }
                }
                if (e.burst.slot >= 0)
                    t.release_result(e);
            } else if (e.kind == EventKind::ERROR) {
                if (seen.errors++ == 0) {
                    seen.first_error = e.error.code;
                    seen.first_error_value = e.error.value;
                }
            } else if (e.kind == EventKind::STREAM_FAULT) {
                seen.faults++;
            } else {
                seen.others++;
            }
        }
        if (seen.rx && t.counters().front_end.executed >= expected_actions && t.device_counter().index() > n_end + config.tail.count() + 2 * o.device_rate / 10)
            break;
    }
    const int64_t counter_at_end = t.device_counter().index();
    (void)t.stop();   // the threads are joined: the front end's rings are read now
    if (o.tap_seconds > 0.0) {
        auto tapped = t.write_taps(o.tap_prefix);
        if (tapped.is_error())
            fprintf(stderr, "worker_tx_check: tap: %s\n", tapped.error().message().chars());
        else
            printf("TAPS {\"prefix\": \"%s\", \"rx_cf32\": \"%s_rx.cf32\", \"tx_cf32\": \"%s_tx.cf32\", \"txwords_s32\": \"%s_txwords.s32\", \"samples\": %d, \"device_rate\": %lld}\n", o.tap_prefix,
                   o.tap_prefix, o.tap_prefix, o.tap_prefix, config.io_rx_tap_samples, static_cast<long long>(o.device_rate));
    }
    const TransceiverCounters c = t.counters();
    const FrontEnd& fe = t.tx_path().front_end();
    // the report
    const int32_t up = t.adapter_up(), down = t.adapter_down();   // core samples per device sample = up / down
    int64_t user_match = 0;
    if (seen.rx && seen.user_len == o.n_user) {
        user_match = 1;
        for (int32_t k = 0; k < job.n_user; k++)
            if (seen.user[k] != job.user[k])
                user_match = 0;
    }
    printf("TXCHECK {\"tx\": {\"start\": %lld, \"end\": %lld, \"samples\": %lld, \"mode\": %lld, \"rate\": %lld, \"n_user\": %lld, \"counter_at_end\": %lld}, ", static_cast<long long>(n_start),
           static_cast<long long>(n_end), static_cast<long long>(n_len), static_cast<long long>(o.mode), static_cast<long long>(o.rate), static_cast<long long>(o.n_user),
           static_cast<long long>(counter_at_end));
    if (seen.rx) {
        const BurstReceivedEvent& b = seen.event.burst;
        const int64_t rx_dev = b.start.index() * down / up;
        printf("\"rx\": {\"seen\": true, \"status\": \"%s\", \"start_core\": %lld, \"start_device\": %lld, \"delta_start_device\": %lld, \"done\": %lld, \"n_user\": %lld, \"user_match\": %s, "
               "\"cw_ok\": %u, \"sinr_pay_db\": %.2f, \"sinr_hdr_db\": %.2f, \"cfo_hz\": %.1f, \"sfo_ppm\": %.1f}, ",
               status_name(b.status), static_cast<long long>(b.start.index()), static_cast<long long>(rx_dev), static_cast<long long>(rx_dev - n_start),
               static_cast<long long>(b.done.index()), static_cast<long long>(seen.user_len), user_match != 0 ? "true" : "false", static_cast<unsigned>(b.cw_ok), b.sinr_pay_db, b.sinr_hdr_db,
               b.cfo_hz, b.sfo_ppm);
    } else {
        printf("\"rx\": {\"seen\": false}, ");
    }
    printf("\"front_end\": {\"actions\": [");
    int64_t on_start_ns = 0, off_start_ns = 0, on_due = 0, off_due = 0;
    for (int32_t i = 0; i < fe.timing_count(); i++) {
        const FrontEndTiming x = fe.timing(i);
        if (x.action == FrontEndAction::TX_DRIVER_ON && on_start_ns == 0) {
            on_start_ns = x.start_ns;
            on_due = x.due.index();
        }
        if (x.action == FrontEndAction::TX_DRIVER_OFF && off_start_ns == 0 && on_start_ns != 0) {
            off_start_ns = x.start_ns;
            off_due = x.due.index();
        }
        printf("%s{\"action\": \"%s\", \"due\": %lld, \"due_rel_tx_start\": %lld, \"due_ns\": %lld, \"start_ns\": %lld, \"end_ns\": %lld, \"lateness_us\": %.1f, \"block_us\": %.1f, \"failed\": %s}",
               i > 0 ? ", " : "", status_name(x.action), static_cast<long long>(x.due.index()), static_cast<long long>(x.due.index() - n_start), static_cast<long long>(x.due_ns),
               static_cast<long long>(x.start_ns), static_cast<long long>(x.end_ns), static_cast<double>(x.start_ns - x.due_ns) / 1e3, static_cast<double>(x.end_ns - x.start_ns) / 1e3,
               x.failed ? "true" : "false");
    }
    const double window_ms = static_cast<double>(n_len + config.driver_lead.count() + config.tail.count()) * 1e3 / static_cast<double>(o.device_rate);
    printf("], \"driver_on_samples_before_tx\": %lld, \"driver_off_samples_after_tx_end\": %lld, \"driver_on_interval_ms\": %.3f, \"burst_window_ms\": %.3f}, ",
           static_cast<long long>(on_start_ns != 0 ? n_start - on_due : 0), static_cast<long long>(off_start_ns != 0 ? off_due - n_end : 0),
           off_start_ns != 0 ? static_cast<double>(off_start_ns - on_start_ns) / 1e6 : 0.0, window_ms);
    printf("\"counters\": {\"executed\": %lld, \"failed\": %lld, \"refused\": %lld, \"late_actions\": %lld, \"max_lateness_us\": %.1f, \"max_spi_block_us\": %.1f, \"unmapped\": %lld, "
           "\"flushed_on_dropped\": %lld, \"front_end_error_events\": %lld, \"xruns_capture\": %lld, \"xruns_playback\": %lld, \"suspends\": %lld, \"clock_losses\": %lld, \"gap_frames\": %lld, "
           "\"tx_lead\": %lld, \"tx_dc\": [%.6f, %.6f], \"tx_scale\": %.6f, \"tx_max_component\": %.6f, \"tx_clipped\": %lld, \"tx_bursts_scaled\": %lld, "
           "\"events_lost\": %lld, \"error_events\": %d, \"first_error\": \"%s\", \"stream_fault_events\": %d, \"slot_phase\": \"%s\", \"jobs_built\": %lld, \"jobs_refused\": %lld}}\n",
           static_cast<long long>(c.front_end.executed), static_cast<long long>(c.front_end.failed), static_cast<long long>(c.front_end.refused),
           static_cast<long long>(c.front_end.late_actions), static_cast<double>(c.front_end.max_lateness_ns) / 1e3, static_cast<double>(c.front_end.max_spi_block_ns) / 1e3,
           static_cast<long long>(c.front_end.unmapped), static_cast<long long>(c.front_end.flushed_on_dropped), static_cast<long long>(c.front_end_error_events),
           static_cast<long long>(c.io_stream.xruns_capture), static_cast<long long>(c.io_stream.xruns_playback), static_cast<long long>(c.io_stream.suspends),
           static_cast<long long>(c.io_stream.clock_losses), static_cast<long long>(c.io_stream.gap_frames),
           static_cast<long long>(c.io_tx_lead), o.tx_dc_i, o.tx_dc_q, o.tx_scale > 0.0 ? o.tx_scale : tx_fixed_scale(o.tx_dc_i, o.tx_dc_q), static_cast<double>(c.io_tx_max_component),
           static_cast<long long>(c.io_tx_clipped), static_cast<long long>(c.tx.bursts_scaled), static_cast<long long>(events_lost_total(c)),
           seen.errors, seen.errors > 0 ? error_code_name(seen.first_error) : "none", seen.faults, status_name(c.io_stream.phase), static_cast<long long>(c.tx.jobs_built),
           static_cast<long long>(c.tx.jobs_refused));
    const int64_t lost = events_lost_total(c);
    const bool decoded = seen.rx && seen.event.burst.status == DemodStatus::PAYLOAD_DECODED && user_match != 0;
    const bool ok = decoded && c.front_end.failed == 0 && seen.errors == 0 && seen.faults == 0 && lost == 0 && c.front_end.executed >= expected_actions;
    printf("TXCHECK_RESULT {\"pass\": %s, \"decoded_with_user_bytes_sent\": %s}\n", ok ? "true" : "false", decoded ? "true" : "false");
    return ok ? 0 : 1;
}

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The 1 h duplex run of the BurstTransceiver layer in WORKER mode on the HAT (task 0098 C; criterion: docs/cpp-port/playback-buffer-criterion-0098.md). A tool, never part of the
// library; it needs the board (ALSA I2S stream, spidev, gpiochip) and a build with ALSA (a build without <alsa/asoundlib.h> compiles it and refuses to run).
//
// The SELF-ANSWER LOAD: the layer holds a primary local call (OE3TEC) and an auxiliary one (OE3TEC-1), own-transmission marking is OFF (the layer hears itself through the cable
// J2 -> 40 dB -> J1). Every cycle ONE exchange job is submitted: a data burst from the primary call to the auxiliary call (mode --mode, --n-user bytes whose first byte has the ACK
// flag set, split into codewords of at most 496 bytes, ACK requested, --retry-max repeats), the layer decodes its own burst, decides the ACK, sends it, receives it back, and the
// exchange ends (EXCHANGE_DONE). The next cycle starts when the previous one is done (its free_at + --gap-ms). This is the realistic product load: the RX chain runs
// continuously, the decode worker decodes every burst, the TX thread builds, the front end switches the driver / the PA per burst and per ACK.
// The ACK timing model is that of the product profile pi4_hat150 (tnc/hwprofile.py: ta, ack_s, decode model c0 / c1 / c2, k 1, margin 12.5 ms), converted at the device rate.
//
//   worker_duplex_run --allow-hardware --allow-tx --capture-device hw:CARD,0 --playback-device hw:CARD,0 --alsa-rate 192000 --device-rate 150000 --alsa-buffer FRAMES
//       [--period 128] [--order iq|qi] [--phase-check none|marker] [--spi-dev /dev/spidev0.0] [--gpiochip /dev/gpiochip0] [--use-pa] [--driver-lead-ms 3] [--pa-lead-ms 5]
//       [--tail-ms 5] [--seconds 3600] [--report-s 60] [--mode 10] [--rate 0] [--n-user 2048] [--retry-max 3] [--gap-ms 50] [--start-margin-ms 30] [--placement product|none]
//       [--no-lock] [--tx-dc I,Q] [--tx-scale S]
//
// One line every --report-s seconds (RUN {...}) and at the end one line DUPLEX {...} with the totals. Exit 0 only when no front-end action failed, no critical event was lost and the
// run lasted the requested time; xruns do NOT fail the run (the criterion counts them): they are printed with their stream time.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include <dirent.h>
#include <unistd.h>

#include "base/buffer.h"
#include "exchange/settings.h"
#include "frame/callsign.h"
#include "frame/header.h"
#include "modem_constants.h"
#include "rx_env.h"
#include "transceiver/alsa_os.h"
#include "transceiver/alsa_stream.h"
#include "transceiver/burst_transceiver.h"
#include "transceiver/monotonic_clock.h"
#include "transceiver/tx_level.h"
#include "transceiver/worker_threads.h"

using namespace modem;

namespace {

static constexpr int32_t CW_USER_MAX = 496;   // user bytes of one codeword at most (frame v1: 500 - CRC-32)
static constexpr ptrdiff_t LATENESS_CAPACITY = 1000000;
static constexpr ptrdiff_t XRUN_CAPACITY = 4096;
static constexpr int32_t THREADS_MAX = 32;
static constexpr int32_t STATUS_COUNT = 8;   // ExchangeStatus values

bool copy_name(char (&dest)[ALSA_NAME_MAX], const char* text) {
    const size_t n = strlen(text);
    if (n >= static_cast<size_t>(ALSA_NAME_MAX))
        return false;
    memcpy(dest, text, n + 1);
    return true;
}

struct Options {
    bool allow_hardware = false, allow_tx = false, use_pa = false, no_lock = false, product = true;
    const char* capture_device = nullptr;
    const char* playback_device = nullptr;
    const char* spi_dev = "/dev/spidev0.0";
    const char* gpiochip = "/dev/gpiochip0";
    int64_t alsa_rate = 0, device_rate = 150000, period = 128, alsa_buffer = 0;
    SlotOrder order = SlotOrder::I_FIRST;
    SlotPhaseCheck phase_check = SlotPhaseCheck::NOT_CHECKED;
    double driver_lead_ms = 3.0, pa_lead_ms = 5.0, tail_ms = 5.0, seconds = 3600.0, report_s = 60.0, gap_ms = 50.0, start_margin_ms = 30.0;
    int64_t mode = 10, rate = 0, n_user = 2048, retry_max = 3;
    double tx_dc_i = 0.0, tx_dc_q = 0.0, tx_scale = 0.0;   // the TX LO correction (task 0097 E.4)
};

// The real ALSA table where this build has one (cpp/build.py defines MODEM_HAVE_ALSA when it found <alsa/asoundlib.h>).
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

void set_field(Callsign& field, const char* base) {
    const size_t n = strlen(base);
    for (int32_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        field.bytes[i] = static_cast<size_t>(i) < n ? static_cast<uint8_t>(base[i]) : static_cast<uint8_t>(' ');
}

// One number from a system file (the temperature in milli-degrees, the clock in kHz); -1 when unreadable.
int64_t read_number(const char* path) {
    FILE* f = fopen(path, "r");
    if (f == nullptr)
        return -1;
    long long v = -1;
    if (fscanf(f, "%lld", &v) != 1)
        v = -1;
    fclose(f);
    return static_cast<int64_t>(v);
}

// ---- per-thread CPU load from /proc/self/task/*/stat (utime + stime in clock ticks)
struct ThreadCpu {
    int64_t tid;
    char name[24];
    int64_t ticks_last;
    double load_percent;   // of one core, over the last interval
};

struct CpuTable {
    ThreadCpu thread[THREADS_MAX];
    int32_t count;
};

int64_t task_ticks(int64_t tid, char (&name)[24]) {
    char path[64];
    snprintf(path, sizeof path, "/proc/self/task/%lld/stat", static_cast<long long>(tid));
    FILE* f = fopen(path, "r");
    if (f == nullptr)
        return -1;
    char line[512];
    const bool got = fgets(line, sizeof line, f) != nullptr;
    fclose(f);
    if (!got)
        return -1;
    const char* open = strchr(line, '(');
    const char* close = strrchr(line, ')');
    if (open == nullptr || close == nullptr || close < open)
        return -1;
    size_t n = static_cast<size_t>(close - open - 1);
    if (n > sizeof(name) - 1)
        n = sizeof(name) - 1;
    memcpy(name, open + 1, n);
    name[n] = '\0';
    unsigned long long ut = 0, st = 0;
    if (sscanf(close + 1, " %*c %*d %*d %*d %*d %*d %*u %*u %*u %*u %*u %llu %llu", &ut, &st) != 2)
        return -1;
    return static_cast<int64_t>(ut + st);
}

// Update the table: the load of every thread over `interval_s` (new threads start at their first ticks).
void update_cpu(CpuTable& table, double interval_s) {
    DIR* d = opendir("/proc/self/task");
    if (d == nullptr)
        return;
    const double tick = static_cast<double>(sysconf(_SC_CLK_TCK));
    for (int32_t i = 0; i < table.count; i++)
        table.thread[i].load_percent = 0.0;
    for (const dirent* e = readdir(d); e != nullptr; e = readdir(d)) {
        if (e->d_name[0] < '0' || e->d_name[0] > '9')
            continue;
        const int64_t tid = strtoll(e->d_name, nullptr, 10);
        char name[24] = {};
        const int64_t ticks = task_ticks(tid, name);
        if (ticks < 0)
            continue;
        int32_t k = -1;
        for (int32_t i = 0; i < table.count; i++)
            if (table.thread[i].tid == tid)
                k = i;
        if (k < 0) {
            if (table.count >= THREADS_MAX)
                continue;
            k = table.count++;
            table.thread[k].tid = tid;
            table.thread[k].ticks_last = 0;
        }
        memcpy(table.thread[k].name, name, sizeof name);
        table.thread[k].load_percent = interval_s > 0.0 ? 100.0 * static_cast<double>(ticks - table.thread[k].ticks_last) / tick / interval_s : 0.0;
        table.thread[k].ticks_last = ticks;
    }
    closedir(d);
}

void print_cpu(const CpuTable& table) {
    printf("\"cpu_percent\": {");
    bool first = true;
    for (int32_t i = 0; i < table.count; i++) {
        if (table.thread[i].load_percent <= 0.0)
            continue;
        printf("%s\"%s/%lld\": %.1f", first ? "" : ", ", table.thread[i].name, static_cast<long long>(table.thread[i].tid), table.thread[i].load_percent);
        first = false;
    }
    printf("}");
}

// ---- what the events say
struct XrunRecord {
    double stream_s;
    int64_t lost_frames;
    StreamFault fault;
};

struct Totals {
    int64_t cycles_submitted, submit_failures;
    int64_t status[STATUS_COUNT];
    int64_t cancelled_by_cause_not_none;
    int64_t transmissions, retries, late_acks;
    int64_t bursts, decoded, header_only, burst_other;
    int64_t acks_sent_events, acks_moved_late_events, acks_late_events;
    int64_t error_events, stream_fault_events, xrun_events_stored, events_lost_events;
    int64_t on_air_samples;   // data bursts (device samples x transmissions) + ACKs
    ErrorCode first_error;
    int64_t first_error_value;
    int64_t lateness_count;
};

struct Pending {
    bool waiting;
    int64_t id;
    int64_t submitted_ns;
    int64_t burst_samples;
};

void handle_events(BurstTransceiver& t, Buffer<Event>& events, Totals& tot, Pending& pending, int64_t& free_at, Buffer<int64_t>& lateness, Buffer<XrunRecord>& xruns,
                   int64_t device_rate) {
    while (true) {
        const int32_t n = t.poll_events(events.span());
        for (int32_t i = 0; i < n; i++) {
            const Event& e = events[i];
            switch (e.kind) {
                case EventKind::BURST_RECEIVED:
                    tot.bursts++;
                    if (e.burst.status == DemodStatus::PAYLOAD_DECODED)
                        tot.decoded++;
                    else if (e.burst.status == DemodStatus::HEADER_ONLY)
                        tot.header_only++;
                    else
                        tot.burst_other++;
                    if (e.burst.slot >= 0)
                        t.release_result(e);
                    break;
                case EventKind::ACK_SENT:
                    tot.acks_sent_events++;
                    if (e.ack.late)
                        tot.acks_late_events++;
                    if (e.ack.moved_late)
                        tot.acks_moved_late_events++;
                    tot.on_air_samples += e.ack.ack_end.index() - e.ack.ack_start.index();
                    if (tot.lateness_count < lateness.size())
                        lateness[tot.lateness_count++] = e.ack.ack_start.index() - e.ack.decided.index();   // the TX output latency on air: start - the counter at which the TX path handled the request
                    break;
                case EventKind::EXCHANGE_DONE: {
                    const int32_t s = static_cast<int32_t>(e.exchange.status);
                    if (s >= 0 && s < STATUS_COUNT)
                        tot.status[s]++;
                    if (e.exchange.cancel != ExchangeCancel::NONE) {
                        tot.cancelled_by_cause_not_none++;
                        if (tot.cancelled_by_cause_not_none <= 30)
                            printf("EXCHANGE_CANCELLED cause=%d status=%d sample=%lld\n", static_cast<int>(e.exchange.cancel), static_cast<int>(e.exchange.status), static_cast<long long>(e.sample.index()));
                    }
                    tot.transmissions += e.exchange.transmissions;
                    if (e.exchange.transmissions > 0)
                        tot.retries += e.exchange.transmissions - 1;
                    tot.late_acks += e.exchange.late_acks;
                    tot.on_air_samples += static_cast<int64_t>(e.exchange.transmissions) * pending.burst_samples;
                    if (e.exchange.free_at.index() > free_at)
                        free_at = e.exchange.free_at.index();
                    if (pending.waiting && e.exchange.job_id == pending.id)
                        pending.waiting = false;
                    break;
                }
                case EventKind::ERROR:
                    if (tot.error_events < 30)
                        printf("ERROR_EVENT code=%s origin=%d value=%lld sample=%lld at_counter=%lld\n", error_code_name(e.error.code), static_cast<int>(e.error.origin), static_cast<long long>(e.error.value),
                               static_cast<long long>(e.sample.index()), static_cast<long long>(t.device_counter().index()));
                    if (tot.error_events++ == 0) {
                        tot.first_error = e.error.code;
                        tot.first_error_value = e.error.value;
                    }
                    break;
                case EventKind::STREAM_FAULT:
                    tot.stream_fault_events++;
                    if (tot.xrun_events_stored < xruns.size()) {
                        XrunRecord& x = xruns[tot.xrun_events_stored++];
                        x.stream_s = static_cast<double>(e.sample.index()) / static_cast<double>(device_rate);
                        x.lost_frames = e.stream.lost_frames;
                        x.fault = e.stream.fault;
                    }
                    break;
                case EventKind::EVENTS_LOST:
                    tot.events_lost_events++;
                    break;
                case EventKind::SETTINGS_APPLIED:
                case EventKind::STATUS:
                    break;
            }
        }
        if (n < events.size())
            return;
    }
}

// The product profile pi4_hat150 as the layer's Settings (tnc/hwprofile.py PI4_HAT150; the numbers in seconds, converted at the device rate).
Settings product_settings(int64_t rate) {
    const double r = static_cast<double>(rate);
    Settings s{};
    s.acks_enabled = true;
    s.answer_header_only = true;
    s.n_local_calls = 2;
    set_field(s.local_calls[0].base, "OE3TEC");
    s.local_calls[0].address_hash = hash_of("OE3TEC");
    s.local_calls[0].ssid_code = SsidCode(0);
    set_field(s.local_calls[1].base, "OE3TEC");
    s.local_calls[1].address_hash = hash_of("OE3TEC-1");
    s.local_calls[1].ssid_code = SsidCode(1);
    s.min_ack_delay = DeviceSampleCount(0);
    s.turnaround = DeviceSampleCount(static_cast<int64_t>(0.014201766784452292 * r + 0.5));
    s.ack_duration = DeviceSampleCount(static_cast<int64_t>(0.03901060070671378 * r + 0.5));
    s.decode.c0 = static_cast<float>(0.014631333333333333 * r);
    s.decode.c1_per_bit = static_cast<float>(1.3388e-07 * r);
    s.decode.c2_per_symbol[0] = static_cast<float>(3.9473e-06 * r);
    s.decode.c2_per_symbol[1] = static_cast<float>(4.3605e-06 * r);
    s.decode.c2_per_symbol[2] = static_cast<float>(5.5444e-06 * r);
    s.decode.streaming = false;
    s.decode.k = 1.0f;
    s.decode.margin = DeviceSampleCount(static_cast<int64_t>(0.0125 * r + 0.5));
    s.decode.tx_output_latency = DeviceSampleCount(static_cast<int64_t>(0.005 * r + 0.5));   // pi4_hat150 (task 0098 C.3); the 1 h runs of task 0098 ran with 0 here (a stricter late bound)
    s.answer_expiry = DeviceSampleCount(static_cast<int64_t>(10.0 * r));   // the protocol bound is about 2.7 s at the longest burst; the load's bursts are far shorter
    return s;
}

double percentile_ms(Buffer<int64_t>& v, int64_t n, double p, int64_t device_rate) {
    if (n <= 0)
        return 0.0;
    int64_t k = static_cast<int64_t>(p * static_cast<double>(n - 1) + 0.5);
    if (k < 0)
        k = 0;
    if (k > n - 1)
        k = n - 1;
    return static_cast<double>(v[k]) * 1e3 / static_cast<double>(device_rate);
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
        else if (strcmp(a, "--capture-device") == 0 && more) o.capture_device = argv[++i];
        else if (strcmp(a, "--playback-device") == 0 && more) o.playback_device = argv[++i];
        else if (strcmp(a, "--spi-dev") == 0 && more) o.spi_dev = argv[++i];
        else if (strcmp(a, "--gpiochip") == 0 && more) o.gpiochip = argv[++i];
        else if (strcmp(a, "--alsa-rate") == 0 && more) o.alsa_rate = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(a, "--device-rate") == 0 && more) o.device_rate = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(a, "--period") == 0 && more) o.period = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(a, "--alsa-buffer") == 0 && more) o.alsa_buffer = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(a, "--order") == 0 && more) o.order = strcmp(argv[++i], "qi") == 0 ? SlotOrder::Q_FIRST : SlotOrder::I_FIRST;
        else if (strcmp(a, "--phase-check") == 0 && more) o.phase_check = strcmp(argv[++i], "marker") == 0 ? SlotPhaseCheck::MARKER_LOOPBACK : SlotPhaseCheck::NOT_CHECKED;
        else if (strcmp(a, "--driver-lead-ms") == 0 && more) o.driver_lead_ms = strtod(argv[++i], nullptr);
        else if (strcmp(a, "--pa-lead-ms") == 0 && more) o.pa_lead_ms = strtod(argv[++i], nullptr);
        else if (strcmp(a, "--tail-ms") == 0 && more) o.tail_ms = strtod(argv[++i], nullptr);
        else if (strcmp(a, "--seconds") == 0 && more) o.seconds = strtod(argv[++i], nullptr);
        else if (strcmp(a, "--report-s") == 0 && more) o.report_s = strtod(argv[++i], nullptr);
        else if (strcmp(a, "--gap-ms") == 0 && more) o.gap_ms = strtod(argv[++i], nullptr);
        else if (strcmp(a, "--start-margin-ms") == 0 && more) o.start_margin_ms = strtod(argv[++i], nullptr);
        else if (strcmp(a, "--mode") == 0 && more) o.mode = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(a, "--rate") == 0 && more) o.rate = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(a, "--n-user") == 0 && more) o.n_user = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(a, "--retry-max") == 0 && more) o.retry_max = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(a, "--tx-dc") == 0 && more) {
            if (sscanf(argv[++i], "%lf,%lf", &o.tx_dc_i, &o.tx_dc_q) != 2) {
                fprintf(stderr, "worker_duplex_run: --tx-dc I,Q (full-scale units)\n");
                return 2;
            }
        } else if (strcmp(a, "--tx-scale") == 0 && more) o.tx_scale = strtod(argv[++i], nullptr);
        else if (strcmp(a, "--placement") == 0 && more) {
            const char* p = argv[++i];
            if (strcmp(p, "none") == 0) o.product = false;
            else if (strcmp(p, "product") != 0) {
                fprintf(stderr, "worker_duplex_run: --placement none|product\n");
                return 2;
            }
        } else {
            fprintf(stderr, "usage: worker_duplex_run --allow-hardware --allow-tx --capture-device D --playback-device D --alsa-rate R --alsa-buffer FRAMES [--device-rate 150000] [--period 128] "
                            "[--order iq|qi] [--phase-check none|marker] [--spi-dev P] [--gpiochip P] [--use-pa] [--driver-lead-ms 3] [--pa-lead-ms 5] [--tail-ms 5] [--seconds 3600] "
                            "[--report-s 60] [--mode 10] [--rate 0] [--n-user 2048] [--retry-max 3] [--gap-ms 50] [--start-margin-ms 30] [--placement product|none] [--no-lock] "
                            "[--tx-dc I,Q] [--tx-scale S]\n");
            return 2;
        }
    }
    if (!o.allow_hardware || !o.allow_tx) {
        fprintf(stderr, "worker_duplex_run: refused: the tool opens the I2S stream and the chip's devices and the layer writes the TX bits of the chip's mode register; pass --allow-hardware "
                        "and --allow-tx (the PA lines stay untouched without --use-pa)\n");
        return 2;
    }
    if (o.capture_device == nullptr || o.playback_device == nullptr || o.alsa_rate < 1 || o.device_rate < 1 || o.period < 1 || o.alsa_buffer < 0 ||
        (o.alsa_buffer != 0 && o.alsa_buffer % o.period != 0)) {
        fprintf(stderr, "worker_duplex_run: --capture-device, --playback-device and --alsa-rate are required; --alsa-buffer must be a multiple of --period (0 = the default 20 ms)\n");
        return 2;
    }
    if (o.n_user < 2 || o.n_user > MAX_USER_BYTES || o.mode < 0 || o.mode >= N_MODES || o.rate < 0 || o.rate > 2 || o.retry_max < 0 || o.seconds <= 0.0 || o.report_s <= 0.0 ||
        o.gap_ms < 0.0 || o.start_margin_ms < 0.0 || o.driver_lead_ms < 0.0 || o.pa_lead_ms < 0.0 || o.tail_ms < 0.0) {
        fprintf(stderr, "worker_duplex_run: --n-user 2 .. %d, --mode 0 .. %d, --rate 0 .. 2, the times and --retry-max not negative, --seconds and --report-s positive\n",
                static_cast<int>(MAX_USER_BYTES), N_MODES - 1);
        return 2;
    }
    TransceiverConfig config;
    config.mode = TransceiverMode::WORKER;
    config.io_backend = IoBackend::ALSA;
    if (!real_alsa_table(config.io_alsa.os)) {
        fprintf(stderr, "worker_duplex_run: this build has no ALSA (the build found no <alsa/asoundlib.h>)\n");
        return 2;
    }
    config.io_alsa.alsa_rate = static_cast<int32_t>(o.alsa_rate);
    config.io_alsa.period_frames = static_cast<int32_t>(o.period);
    config.io_alsa.buffer_frames = static_cast<int32_t>(o.alsa_buffer);
    config.io_alsa.order = o.order;
    config.io_alsa.phase_check = o.phase_check;
    if (!copy_name(config.io_alsa.capture_device, o.capture_device) || !copy_name(config.io_alsa.playback_device, o.playback_device)) {
        fprintf(stderr, "worker_duplex_run: a device name is longer than %d characters\n", ALSA_NAME_MAX - 1);
        return 2;
    }
    config.rx.device_rate = static_cast<int32_t>(o.device_rate);
    modem_tool::rx_config_from_environment(config.rx);
    config.placement = o.product ? placement_product() : placement_none();
    if (o.no_lock)
        config.placement.lock_memory = false;
    config.front_end_backend = FrontEndBackend::HAT;
    if (!set_io_path(config.hat.spi_path, o.spi_dev) || !set_io_path(config.hat.gpio_path, o.gpiochip)) {
        fprintf(stderr, "worker_duplex_run: a path is longer than %d characters\n", IO_PATH_MAX - 1);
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
    auto created = BurstTransceiver::create(config);
    if (created.is_error()) {
        fprintf(stderr, "worker_duplex_run: create: %s\n", created.error().message().chars());
        return 2;
    }
    BurstTransceiver t = created.release_value();
    // every buffer is made before start() (mlockall of the product placement locks what exists and what comes)
    auto events_buffer = Buffer<Event>::create(512);
    auto lateness_buffer = Buffer<int64_t>::create(LATENESS_CAPACITY);
    auto xrun_buffer = Buffer<XrunRecord>::create(XRUN_CAPACITY);
    if (events_buffer.is_error() || lateness_buffer.is_error() || xrun_buffer.is_error()) {
        fprintf(stderr, "worker_duplex_run: out of memory\n");
        return 2;
    }
    Buffer<Event> events = events_buffer.release_value();
    Buffer<int64_t> lateness = lateness_buffer.release_value();
    Buffer<XrunRecord> xruns = xrun_buffer.release_value();
    auto applied = t.set_settings(product_settings(o.device_rate));
    if (applied.is_error()) {
        fprintf(stderr, "worker_duplex_run: settings: %s\n", applied.error().message().chars());
        return 2;
    }
    // the load: one job, rebuilt per cycle (seq, user bytes); the codewords split evenly, at most 496 bytes each
    const int32_t n_cw = static_cast<int32_t>((o.n_user + CW_USER_MAX - 1) / CW_USER_MAX);
    TxJob job{};
    job.header = header_defaults();
    job.header.type = TYPE_DATA;
    job.header.dest = hash_of("OE3TEC-1");
    if (header_set_source(job.header, Span<const uint8_t>(reinterpret_cast<const uint8_t*>("OE3TEC"), 6)).is_error()) {
        fprintf(stderr, "worker_duplex_run: source call\n");
        return 2;
    }
    job.has_payload = true;
    job.mode = static_cast<uint8_t>(o.mode);
    job.rate = static_cast<uint8_t>(o.rate);
    job.n_user = static_cast<int32_t>(o.n_user);
    job.exchange = true;
    job.ex.sender = hash_of("OE3TEC");
    job.ex.ack_requested = true;
    job.ex.retry_max = static_cast<int32_t>(o.retry_max);
    job.ex.n_codewords = n_cw;
    for (int32_t c = 0; c < n_cw; c++)
        job.ex.codeword_bytes[c] = job.n_user / n_cw + (c < job.n_user % n_cw ? 1 : 0);
    // the front end's SPI / ALSA devices are open now (create); start the stream
    auto started = t.start();
    if (started.is_error()) {
        fprintf(stderr, "worker_duplex_run: start: %s\n", started.error().message().chars());
        return 2;
    }
    const TransceiverCounters at_start = t.counters();
    const int64_t tx_lead = at_start.io_tx_lead;   // the TX read position is counter + this
    printf("worker_duplex_run: ALSA capture %s playback %s alsa-rate %lld device-rate %lld period %lld buffer %lld frames (%.2f ms at the device rate; TX lead %lld device samples = %.2f ms), "
           "leads: driver %.1f ms PA %.1f ms tail %.1f ms, PA state machine %s, own-transmission marking off, TX LO correction (%.6f, %.6f) scale %.4f (0 = none), placement %s%s, "
           "y_cap %lld, result slots %d\n",
           o.capture_device, o.playback_device, static_cast<long long>(o.alsa_rate), static_cast<long long>(o.device_rate), static_cast<long long>(o.period),
           static_cast<long long>(o.alsa_buffer), static_cast<double>(o.alsa_buffer) * 1e3 / static_cast<double>(o.alsa_rate), static_cast<long long>(tx_lead),
           static_cast<double>(tx_lead) * 1e3 / static_cast<double>(o.device_rate), o.driver_lead_ms, o.pa_lead_ms, o.tail_ms, o.use_pa ? "ON" : "off", o.tx_dc_i, o.tx_dc_q,
           o.tx_scale, o.product ? "product (RX core 3 FIFO 70, TX core 2 FIFO 70, I/O core 2 FIFO 80, decode core 2 normal)" : "none (not product configuration)",
           o.product && !o.no_lock ? ", mlockall" : "", static_cast<long long>(t.config().y_cap), t.config().result_slots);
    printf("load: self-answer through the cable, calls OE3TEC (primary) / OE3TEC-1 (aux), one exchange per cycle: data burst mode %lld rate %lld %lld user bytes in %d codewords, ACK requested, "
           "retry max %lld, gap %.0f ms after the exchange's free_at, start margin %.0f ms; ACK model of pi4_hat150; run %.0f s, report every %.0f s\n",
           static_cast<long long>(o.mode), static_cast<long long>(o.rate), static_cast<long long>(o.n_user), n_cw, static_cast<long long>(o.retry_max), o.gap_ms, o.start_margin_ms,
           o.seconds, o.report_s);
    fflush(stdout);
    Totals tot{};
    Pending pending{};
    CpuTable cpu{};
    int64_t free_at = 0;
    uint16_t seq = 0;
    const int64_t gap_samples = ms_to_samples(o.gap_ms, o.device_rate);
    const int64_t margin_samples = ms_to_samples(o.start_margin_ms, o.device_rate) + tx_lead + std::max(config.driver_lead.count(), config.pa_lead.count());
    const int64_t t0 = monotonic_ns();
    const int64_t end_ns = t0 + static_cast<int64_t>(o.seconds * 1e9);
    const int64_t stuck_ns = 60000000000LL;
    int64_t next_report = t0 + static_cast<int64_t>(o.report_s * 1e9);
    int64_t last_report_ns = t0;
    bool aborted = false;
    update_cpu(cpu, 0.0);
    while (true) {
        const int64_t now = monotonic_ns();
        const bool running = now < end_ns;
        if (!running && !pending.waiting)
            break;
        if (!running && now > end_ns + 10000000000LL)
            break;   // an exchange still open ten seconds after the end: it is counted as not done
        if (running && !pending.waiting) {
            seq = static_cast<uint16_t>(seq % 65535 + 1);
            job.header.seq = seq;
            for (int32_t i = 0; i < job.n_user; i++)
                job.user[i] = static_cast<uint8_t>((i * 37 + seq * 11 + 5) & 0xFF);
            job.user[0] = 0x80;   // the ACK flag of codeword 0, as in the test harness
            job.user[1] = 0x00;
            const int64_t start = std::max(t.device_counter().index() + margin_samples, free_at + gap_samples);
            job.start = DeviceSample(start);
            auto submitted = t.submit_burst(job);
            if (submitted.is_error() || submitted.value().status != SubmitStatus::QUEUED) {
                tot.submit_failures++;
                if (tot.submit_failures == 1)
                    fprintf(stderr, "worker_duplex_run: submit: %s\n", submitted.is_error() ? submitted.error().message().chars() : status_name(submitted.value().status));
                if (tot.submit_failures > 1000) {
                    aborted = true;
                    break;
                }
                (void)t.wait_events(100);
            } else {
                tot.cycles_submitted++;
                pending.waiting = true;
                pending.id = submitted.value().id;
                pending.submitted_ns = now;
                pending.burst_samples = submitted.value().device_samples;
            }
        }
        auto waited = t.wait_events(20);
        if (waited.is_error()) {
            fprintf(stderr, "worker_duplex_run: wait_events: %s\n", waited.error().message().chars());
            aborted = true;
            break;
        }
        handle_events(t, events, tot, pending, free_at, lateness, xruns, o.device_rate);
        if (pending.waiting && monotonic_ns() - pending.submitted_ns > stuck_ns) {
            fprintf(stderr, "worker_duplex_run: an exchange did not end within 60 s: the run is aborted\n");
            aborted = true;
            break;
        }
        const int64_t after = monotonic_ns();
        if (after >= next_report) {
            next_report += static_cast<int64_t>(o.report_s * 1e9);
            update_cpu(cpu, static_cast<double>(after - last_report_ns) / 1e9);
            last_report_ns = after;
            const TransceiverCounters c = t.counters();
            const int64_t ok = tot.status[static_cast<int32_t>(ExchangeStatus::ACKED)], sent = tot.status[static_cast<int32_t>(ExchangeStatus::SENT)];
            const int64_t timed_out = tot.status[static_cast<int32_t>(ExchangeStatus::GAVE_UP_MISSING)] + tot.status[static_cast<int32_t>(ExchangeStatus::GAVE_UP_NO_ACK)] +
                                      tot.status[static_cast<int32_t>(ExchangeStatus::GAVE_UP_ACK_LATE)] + tot.status[static_cast<int32_t>(ExchangeStatus::UNREACHABLE_NO_ACK)] +
                                      tot.status[static_cast<int32_t>(ExchangeStatus::UNREACHABLE_ACK_LATE)];
            int64_t done = 0;
            for (int32_t s = 0; s < STATUS_COUNT; s++)
                done += tot.status[s];
            printf("RUN {\"elapsed_s\": %.0f, \"cycles\": %lld, \"exchanges_ok\": %lld, \"exchanges_timed_out\": %lld, \"exchanges_other\": %lld, \"retries\": %lld, \"bursts\": %lld, "
                   "\"decoded\": %lld, \"acks_sent\": %lld, \"acks_moved_late\": %lld, \"acks_late\": %lld, \"fe_executed\": %lld, \"fe_failed\": %lld, \"fe_late_actions\": %lld, "
                   "\"fe_max_lateness_us\": %.1f, \"xruns_capture\": %lld, \"xruns_playback\": %lld, \"suspends\": %lld, \"clock_losses\": %lld, \"restarts\": %lld, "
                   "\"stream_fault_events\": %lld, \"error_events\": %lld, \"events_lost\": %lld, \"rx_overflows\": %lld, ",
                   static_cast<double>(after - t0) / 1e9, static_cast<long long>(tot.cycles_submitted), static_cast<long long>(ok + sent), static_cast<long long>(timed_out),
                   static_cast<long long>(done - ok - sent - timed_out), static_cast<long long>(tot.retries), static_cast<long long>(tot.bursts), static_cast<long long>(tot.decoded),
                   static_cast<long long>(c.tx.acks_sent), static_cast<long long>(c.tx.acks_moved_late), static_cast<long long>(c.tx.acks_late),
                   static_cast<long long>(c.front_end.executed), static_cast<long long>(c.front_end.failed), static_cast<long long>(c.front_end.late_actions),
                   static_cast<double>(c.front_end.max_lateness_ns) / 1e3, static_cast<long long>(c.io_stream.xruns_capture), static_cast<long long>(c.io_stream.xruns_playback),
                   static_cast<long long>(c.io_stream.suspends), static_cast<long long>(c.io_stream.clock_losses), static_cast<long long>(c.io_stream.restarts),
                   static_cast<long long>(tot.stream_fault_events), static_cast<long long>(tot.error_events), static_cast<long long>(events_lost_total(c)),
                   static_cast<long long>(c.rx_overflows));
            print_cpu(cpu);
            printf(", \"temp_c\": %.1f, \"clock_mhz\": %.0f}\n", static_cast<double>(read_number("/sys/class/thermal/thermal_zone0/temp")) / 1e3,
                   static_cast<double>(read_number("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq")) / 1e3);
            fflush(stdout);
        }
    }
    const int64_t end_run = monotonic_ns();
    const double elapsed = static_cast<double>(end_run - t0) / 1e9;
    const int64_t counter_at_end = t.device_counter().index();
    (void)t.stop();
    handle_events(t, events, tot, pending, free_at, lateness, xruns, o.device_rate);   // events after the stop are still readable
    const TransceiverCounters c = t.counters();
    const int64_t lost = events_lost_total(c);
    std::sort(lateness.data(), lateness.data() + tot.lateness_count);
    int64_t done = 0;
    for (int32_t s = 0; s < STATUS_COUNT; s++)
        done += tot.status[s];
    const int64_t ok = tot.status[static_cast<int32_t>(ExchangeStatus::ACKED)] + tot.status[static_cast<int32_t>(ExchangeStatus::SENT)];
    const int64_t timed_out = tot.status[static_cast<int32_t>(ExchangeStatus::GAVE_UP_MISSING)] + tot.status[static_cast<int32_t>(ExchangeStatus::GAVE_UP_NO_ACK)] +
                              tot.status[static_cast<int32_t>(ExchangeStatus::GAVE_UP_ACK_LATE)] + tot.status[static_cast<int32_t>(ExchangeStatus::UNREACHABLE_NO_ACK)] +
                              tot.status[static_cast<int32_t>(ExchangeStatus::UNREACHABLE_ACK_LATE)];
    const double hours = elapsed / 3600.0;
    const double xruns_total = static_cast<double>(c.io_stream.xruns_capture + c.io_stream.xruns_playback + tot.stream_fault_events);
    printf("DUPLEX {\"seconds\": %.1f, \"requested_s\": %.1f, \"stream_s\": %.1f, \"alsa_buffer_frames\": %lld, \"alsa_buffer_ms\": %.2f, \"tx_lead_samples\": %lld, "
           "\"cycles\": %lld, \"submit_failures\": %lld, \"exchanges_done\": %lld, \"exchanges_ok\": %lld, \"exchanges_timed_out\": %lld, \"exchanges_other\": %lld, "
           "\"exchanges_cancelled_with_cause\": %lld, \"retries\": %lld, \"late_acks_in_exchanges\": %lld, \"bursts_decoded_events\": %lld, \"bursts_payload\": %lld, \"bursts_header_only\": %lld, "
           "\"bursts_other\": %lld, \"acks_sent\": %lld, \"acks_moved_late\": %lld, \"acks_late\": %lld, \"acks_dropped_busy\": %lld, \"acks_dropped_capacity\": %lld, "
           "\"exchanges_with_moved_late_ack\": %lld, \"ack_start_after_decision_ms\": {\"n\": %lld, \"min\": %.3f, \"median\": %.3f, \"p99\": %.3f, \"max\": %.3f}, "
           "\"bursts_per_hour\": %.0f, \"tx_on_air_s\": %.1f, \"tx_duty\": %.4f, \"front_end\": {\"executed\": %lld, \"failed\": %lld, \"late_actions\": %lld, \"max_lateness_us\": %.1f, "
           "\"max_spi_block_us\": %.1f}, \"xruns_capture\": %lld, \"xruns_playback\": %lld, \"suspends\": %lld, \"clock_losses\": %lld, \"restarts\": %lld, \"stream_fault_events\": %lld, "
           "\"xruns_per_hour\": %.2f, \"error_events\": %lld, \"first_error\": \"%s\", \"events_lost\": %lld, \"events_lost_records\": %lld, \"rx_overflows\": %lld, \"tx_frames_lost\": %lld, "
           "\"gap_frames\": %lld, \"aborted\": %s, \"xrun_events\": [",
           elapsed, o.seconds, static_cast<double>(counter_at_end) / static_cast<double>(o.device_rate), static_cast<long long>(o.alsa_buffer),
           static_cast<double>(o.alsa_buffer) * 1e3 / static_cast<double>(o.alsa_rate), static_cast<long long>(tx_lead), static_cast<long long>(tot.cycles_submitted),
           static_cast<long long>(tot.submit_failures), static_cast<long long>(done), static_cast<long long>(ok), static_cast<long long>(timed_out),
           static_cast<long long>(done - ok - timed_out), static_cast<long long>(tot.cancelled_by_cause_not_none), static_cast<long long>(tot.retries),
           static_cast<long long>(tot.late_acks), static_cast<long long>(tot.bursts), static_cast<long long>(tot.decoded), static_cast<long long>(tot.header_only),
           static_cast<long long>(tot.burst_other), static_cast<long long>(c.tx.acks_sent), static_cast<long long>(c.tx.acks_moved_late), static_cast<long long>(c.tx.acks_late),
           static_cast<long long>(c.tx.acks_dropped_busy), static_cast<long long>(c.tx.acks_dropped_capacity), static_cast<long long>(tot.acks_moved_late_events),
           static_cast<long long>(tot.lateness_count), percentile_ms(lateness, tot.lateness_count, 0.0, o.device_rate), percentile_ms(lateness, tot.lateness_count, 0.5, o.device_rate),
           percentile_ms(lateness, tot.lateness_count, 0.99, o.device_rate), percentile_ms(lateness, tot.lateness_count, 1.0, o.device_rate),
           hours > 0.0 ? static_cast<double>(tot.bursts) / hours : 0.0, static_cast<double>(tot.on_air_samples) / static_cast<double>(o.device_rate),
           elapsed > 0.0 ? static_cast<double>(tot.on_air_samples) / static_cast<double>(o.device_rate) / elapsed : 0.0, static_cast<long long>(c.front_end.executed),
           static_cast<long long>(c.front_end.failed), static_cast<long long>(c.front_end.late_actions), static_cast<double>(c.front_end.max_lateness_ns) / 1e3,
           static_cast<double>(c.front_end.max_spi_block_ns) / 1e3, static_cast<long long>(c.io_stream.xruns_capture), static_cast<long long>(c.io_stream.xruns_playback),
           static_cast<long long>(c.io_stream.suspends), static_cast<long long>(c.io_stream.clock_losses), static_cast<long long>(c.io_stream.restarts),
           static_cast<long long>(tot.stream_fault_events), hours > 0.0 ? xruns_total / hours : 0.0, static_cast<long long>(tot.error_events),
           tot.error_events > 0 ? error_code_name(tot.first_error) : "none", static_cast<long long>(lost), static_cast<long long>(tot.events_lost_events),
           static_cast<long long>(c.rx_overflows), static_cast<long long>(c.io_stream.tx_frames_lost), static_cast<long long>(c.io_stream.gap_frames), aborted ? "true" : "false");
    for (int64_t i = 0; i < tot.xrun_events_stored; i++)
        printf("%s{\"stream_s\": %.3f, \"fault\": \"%s\", \"lost_frames\": %lld}", i > 0 ? ", " : "", xruns[i].stream_s, status_name(xruns[i].fault),
               static_cast<long long>(xruns[i].lost_frames));
    printf("]}\n");
    // the pass rule of the tool: the hardware did what it was told for the whole time (xruns are counted by the criterion, not here)
    const bool lasted = !aborted && elapsed >= o.seconds;
    const bool pass = lasted && c.front_end.failed == 0 && lost == 0 && tot.events_lost_events == 0;
    printf("DUPLEX_RESULT {\"pass\": %s, \"lasted\": %s, \"front_end_failed\": %lld, \"events_lost\": %lld, \"xruns_total\": %.0f}\n", pass ? "true" : "false", lasted ? "true" : "false",
           static_cast<long long>(c.front_end.failed), static_cast<long long>(lost), xruns_total);
    return pass ? 0 : 1;
}

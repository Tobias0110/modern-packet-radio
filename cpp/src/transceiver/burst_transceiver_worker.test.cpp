// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// BurstTransceiver in WORKER mode (task 0097 C): the placement values are checked; mode and back end must fit; the life cycle (start, double start, calls after stop,
// stop twice, a step-mode object refuses start / stop, a worker-mode object refuses step_*); an operating system that refuses a placement is an Error and leaves
// the object stopped with nothing running; a stop with a burst on the air cuts it (counted, silence in the TX file, the front end in its safe state); and the
// EQUIVALENCE of the two modes: the same input file through step mode and through worker mode (FILE back end as fast as possible) gives the same burst results
// and the same ACK decisions. Positions are identical here because both modes cut the stream into the same blocks from sample 0; the ACK samples that were
// PLACED may differ: in worker mode the I/O thread may already have played the position of an ACK when the decision arrives (the as-fast-as-possible stream runs
// ahead of the consumers), which is counted (acks_moved_late) and does not change the decision. The live counters and the polls run from the test thread
// while the four threads work (TSan checks it).
#include "transceiver/burst_transceiver.h"

#include <chrono>
#include <complex>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>
#include <unistd.h>
#include <vector>

#include "base/buffer.h"
#include "base/closed_types.h"
#include "frame/header.h"
#include "modem_constants.h"
#include "rx_stage_stream.h"
#include "test_framework.h"
#include "transceiver/worker_threads.h"
#include "tx/burst.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

constexpr int32_t RATE = 150000;

AddressHash hash_of(const char* t) {
    return assert_ok(std::string("callsign_hash of ") + t, callsign_hash(Span<const uint8_t>(reinterpret_cast<const uint8_t*>(t), static_cast<ptrdiff_t>(strlen(t)))));
}

void set_field(Callsign& field, const char* base) {
    const size_t n = strlen(base);
    for (size_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        field.bytes[i] = i < n ? static_cast<uint8_t>(base[i]) : static_cast<uint8_t>(' ');
}

Settings station(bool acks) {
    Settings s{};
    s.acks_enabled = acks;
    s.answer_header_only = true;
    s.n_local_calls = 1;
    set_field(s.local_calls[0].base, "OE3BBB");
    s.local_calls[0].address_hash = hash_of("OE3BBB");
    s.turnaround = DeviceSampleCount(2727);
    s.ack_duration = DeviceSampleCount(7490);
    s.decode.margin = DeviceSampleCount(1920);
    s.answer_expiry = DeviceSampleCount(400000);
    return s;
}

TxJob data_job(int64_t start, uint16_t seq, int32_t n_user, bool ack_flag, const char* dest) {
    TxJob job{};
    job.header = header_defaults();
    job.header.type = TYPE_DATA;
    job.header.dest = hash_of(dest);
    job.header.seq = seq;
    assert_ok("source", header_set_source(job.header, Span<const uint8_t>(reinterpret_cast<const uint8_t*>("OE3TEC"), 6)));
    job.has_payload = true;
    job.mode = 6;
    job.rate = 0;
    job.n_user = n_user;
    for (int32_t i = 0; i < n_user; i++)
        job.user[i] = static_cast<uint8_t>((i * 37 + seq * 11 + 5) & 0xFF);
    if (ack_flag) {
        job.user[0] = 0x80;
        job.user[1] = 0x00;
    }
    job.start = DeviceSample(start);
    job.id = 0;
    return job;
}

struct TempFile {
    std::string path;
    TempFile() {
        char name[] = "/tmp/worker_test_XXXXXX";
        const int32_t fd = mkstemp(name);
        assert_true("mkstemp", fd >= 0);
        close(fd);
        path = name;
    }
    ~TempFile() { unlink(path.c_str()); }
    TempFile(const TempFile&) = delete;
    TempFile& operator=(const TempFile&) = delete;
    void write(const Buffer<Cf>& samples) const {
        FILE* f = fopen(path.c_str(), "wb");
        assert_true("fopen", f != nullptr);
        if (samples.size() > 0)
            fwrite(samples.data(), sizeof(Cf), static_cast<size_t>(samples.size()), f);
        fclose(f);
    }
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

TransceiverConfig step_config() {
    TransceiverConfig config;
    config.rx.device_rate = RATE;
    config.rx.v3b = false;
    config.rx.dc_fit = false;
    return config;
}

// A worker-mode configuration on the PC: placement "none" (inherit), the FILE back end.
TransceiverConfig worker_config(const TempFile* rx, const TempFile* tx, bool realtime) {
    TransceiverConfig config = step_config();
    config.mode = TransceiverMode::WORKER;
    config.io_backend = IoBackend::FILE;
    config.io_realtime = realtime;
    config.placement = placement_none();
    if (rx != nullptr)
        assert_true("rx path", set_io_path(config.io_rx_path, rx->path.c_str()));
    if (tx != nullptr)
        assert_true("tx path", set_io_path(config.io_tx_path, tx->path.c_str()));
    return config;
}

BurstTransceiver make(const TransceiverConfig& config) { return assert_ok("BurstTransceiver", BurstTransceiver::create(config)); }

struct Polled {
    std::vector<Event> events;
    std::vector<std::vector<uint8_t>> users;
};

void poll_into(BurstTransceiver& t, Polled& out) {
    Buffer<Event> buf = assert_ok("event buffer", Buffer<Event>::create(512));
    while (true) {
        const int32_t n = t.poll_events(buf.span());
        for (int32_t i = 0; i < n; i++) {
            std::vector<uint8_t> user;
            if (buf[i].kind == EventKind::BURST_RECEIVED && buf[i].burst.slot >= 0) {
                const Span<const uint8_t> v = t.result_user(buf[i]);
                user.assign(v.data(), v.data() + v.size());
                t.release_result(buf[i]);
            }
            out.events.push_back(buf[i]);
            out.users.push_back(user);
        }
        if (n < 512)
            return;
    }
}

// Polls `condition` every 5 ms until it holds or `timeout_s` passes.
template <typename F> bool wait_for(double timeout_s, F condition) {
    const auto t0 = std::chrono::steady_clock::now();
    while (std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count() < timeout_s) {
        if (condition())
            return true;
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    return condition();
}

// The input of the equivalence test: weak noise, a data burst for OE3BBB with the ACK flag (three codewords), a data burst for somebody else, and a long tail.
struct Input {
    Buffer<Cf> samples;
    int64_t n;
};

Input make_input() {
    BurstTransceiver a = make(step_config());
    const TxJob job1 = data_job(0, 77, 1200, true, "OE3BBB");
    const TxJob job2 = data_job(100000, 78, 300, true, "OE3CCC");
    const SubmitResult r1 = assert_ok("A submit 1", a.submit_burst(job1));
    const SubmitResult r2 = assert_ok("A submit 2", a.submit_burst(job2));
    Buffer<Cf> tx = assert_ok("tx", Buffer<Cf>::create(100000 + r2.device_samples));
    a.step_pull_tx(tx.span());
    const int64_t lead = 120000, gap = 30000, tail = 300000;
    const int64_t n = lead + 100000 + r2.device_samples + gap + tail;
    Input in{assert_ok("stream", Buffer<Cf>::create(n)), n};
    uint32_t seed = 11;
    rx_stage_test::fill_noise(in.samples.data(), n, 0.01f, seed);
    for (int64_t i = 0; i < r1.device_samples; i++)
        in.samples[lead + i] += tx[i];
    for (int64_t i = 0; i < r2.device_samples; i++)
        in.samples[lead + 100000 + i] += tx[100000 + i];
    return in;
}

struct Outcome {
    Polled polled;
    TransceiverCounters counters;
};

}  // namespace

static TestSuite burst_transceiver_worker_suite("BurstTransceiverWorker", [](Tester& it) {
    it("placement values are checked: a core outside -1 .. 1023, a FIFO priority outside 1 .. 99, a priority with INHERIT or OTHER; none and product are valid", [] {
        expect_no_error("none", check_placement(placement_none()));
        expect_no_error("product", check_placement(placement_product()));
        const WorkerPlacement p = placement_product();
        expect_equals("RX alone on core 3", 3, p.rx.core);
        expect_true("RX FIFO 70", p.rx.cls == ThreadClass::FIFO && p.rx.priority == 70);
        expect_true("I/O FIFO 80 and TX FIFO 70 on core 2", p.io.core == 2 && p.io.priority == 80 && p.tx.core == 2 && p.tx.priority == 70);
        expect_true("the decode worker is SCHED_OTHER on core 2", p.decode.cls == ThreadClass::OTHER && p.decode.core == 2);
        expect_true("memory locked in the product", p.lock_memory);
        WorkerPlacement bad = placement_none();
        bad.rx.core = -2;
        expect_error("core -2", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_placement(bad));
        bad = placement_none();
        bad.tx.core = 1024;
        expect_error("core 1024", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_placement(bad));
        bad = placement_none();
        bad.io.cls = ThreadClass::FIFO;
        bad.io.priority = 0;
        expect_error("FIFO 0", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_placement(bad));
        bad.io.priority = 100;
        expect_error("FIFO 100", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_placement(bad));
        bad = placement_none();
        bad.decode.cls = ThreadClass::OTHER;
        bad.decode.priority = 5;
        expect_error("OTHER with a priority", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_placement(bad));
        TransceiverConfig config = worker_config(nullptr, nullptr, true);
        config.placement.rx.core = -5;
        expect_error("create checks the placement", ErrorCode::ARGUMENT_OUT_OF_RANGE, BurstTransceiver::create(config));
        expect_equals("names", std::string("FIFO"), std::string(status_name(ThreadClass::FIFO)));
    });
    it("mode and sample back end must fit: step needs NONE, worker needs FILE; a step-mode object refuses start() and stop(); a worker-mode object refuses step_push_rx", [] {
        TransceiverConfig bad = worker_config(nullptr, nullptr, true);
        bad.io_backend = IoBackend::NONE;
        expect_error("worker with NONE", ErrorCode::NOT_SUPPORTED, BurstTransceiver::create(bad));
        bad = step_config();
        bad.io_backend = IoBackend::FILE;
        expect_error("step with FILE", ErrorCode::NOT_SUPPORTED, BurstTransceiver::create(bad));
        BurstTransceiver s = make(step_config());
        expect_error("start on a step object", ErrorCode::CALL_ORDER, s.start());
        expect_error("stop on a step object", ErrorCode::CALL_ORDER, s.stop());
        expect_true("it is still created and works", s.state() == TransceiverState::CREATED);
        BurstTransceiver w = make(worker_config(nullptr, nullptr, true));
        Buffer<Cf> x = assert_ok("x", Buffer<Cf>::create(1024));
        expect_error("step_push_rx on a worker object", ErrorCode::CALL_ORDER, w.step_push_rx(x.const_span()));
#ifdef MODULE_DEBUG   // MODULE_ASSERT (call order) exists in debug builds only: the optimised and cross builds have no check here
        assert_aborts("step_pull_tx on a worker object", "step_pull_tx on a worker-mode object", [&] { w.step_pull_tx(x.span()); });
#endif
        expect_equals("names", std::string("RUNNING"), std::string(status_name(TransceiverState::RUNNING)));
        expect_equals("mode name", std::string("WORKER"), std::string(status_name(TransceiverMode::WORKER)));
    });
    it("life cycle: set_settings before start; start runs four threads; a second start is CALL_ORDER; the stream runs; stop; calls after stop are refused; stop twice is fine; events stay readable", [] {
        BurstTransceiver t = make(worker_config(nullptr, nullptr, true));
        expect_true("created", t.state() == TransceiverState::CREATED);
        expect_true("drained is false before the start", !t.drained());
        assert_ok("set_settings before start", t.set_settings(station(true)));
        assert_no_error("start", t.start());
        expect_true("running", t.state() == TransceiverState::RUNNING);
        expect_error("second start", ErrorCode::CALL_ORDER, t.start());
        expect_true("still running after the refused start", t.state() == TransceiverState::RUNNING);
        expect_true("the stream runs: the counter passes 30000 samples", wait_for(20.0, [&] { return t.device_counter().index() > 30000; }));
        expect_true("the RX thread processes blocks", wait_for(20.0, [&] { return t.counters().blocks > 10; }));
        assert_ok("set_settings while running", t.set_settings(station(false)));
        const TransceiverCounters live = t.counters();
        expect_true("io periods counted", live.io_periods > 20);
        expect_equals("no RX errors", 0, live.rx_errors);
        expect_equals("no TX errors", 0, live.tx_errors);
        expect_true("the TX thread passes", wait_for(20.0, [&] { return t.counters().tx_passes > 0; }));
        assert_no_error("stop", t.stop());
        expect_true("stopped", t.state() == TransceiverState::STOPPED);
        const TransceiverCounters after = t.counters();
        expect_true("the counter stopped with the stream", after.io_periods >= live.io_periods);
        const int64_t counter = t.device_counter().index();
        std::this_thread::sleep_for(std::chrono::milliseconds(60));
        expect_equals("the stream stays stopped", counter, t.device_counter().index());
        expect_equals("no undelivered results", 0, after.undelivered_results_at_stop);
        expect_true("the two SETTINGS_APPLIED events were not polled: counted", after.undelivered_events_at_stop >= 2);
        expect_error("set_settings after stop", ErrorCode::CALL_ORDER, t.set_settings(station(true)));
        expect_error("submit_burst after stop", ErrorCode::CALL_ORDER, t.submit_burst(data_job(counter + 1000, 1, 10, false, "OE3BBB")));
        expect_error("start after stop", ErrorCode::CALL_ORDER, t.start());
        assert_no_error("stop again", t.stop());
        Polled p;
        poll_into(t, p);
        int32_t settings = 0;
        for (const Event& e : p.events)
            settings += e.kind == EventKind::SETTINGS_APPLIED ? 1 : 0;
        expect_equals("the events can still be polled after stop", 2, settings);
        expect_error("wait_events with a negative time-out", ErrorCode::ARGUMENT_OUT_OF_RANGE, t.wait_events(-1));
    });
    it("a stop without a start leaves the object stopped; a running object that is destroyed is stopped by its destructor (no hang, no leak)", [] {
        BurstTransceiver t = make(worker_config(nullptr, nullptr, true));
        assert_no_error("stop of a created object", t.stop());
        expect_true("stopped", t.state() == TransceiverState::STOPPED);
        expect_error("it cannot start", ErrorCode::CALL_ORDER, t.start());
        {
            BurstTransceiver r = make(worker_config(nullptr, nullptr, true));
            assert_no_error("start", r.start());
            expect_true("the stream runs", wait_for(20.0, [&] { return r.device_counter().index() > 5000; }));
        }   // the destructor stops four threads
    });
    it("an operating system that refuses a placement is an Error from start(), the object is stopped and nothing runs: a core the machine does not have", [] {
        TransceiverConfig config = worker_config(nullptr, nullptr, true);
        config.placement.rx.core = 1023;   // the decode worker has been started when the RX thread is refused: the unwinding stops it
        BurstTransceiver t = make(config);
        const ErrorOr<void> started = t.start();
        const bool machine_has_it = !started.is_error();
        if (!machine_has_it) {
            expect_equals("SYSTEM_CALL_FAILED", static_cast<int32_t>(ErrorCode::SYSTEM_CALL_FAILED), static_cast<int32_t>(started.error().code()));
            expect_true("the message names the thread", std::string(started.error().message().chars()).find("rx") != std::string::npos);
            expect_true("stopped", t.state() == TransceiverState::STOPPED);
            expect_error("no second try", ErrorCode::CALL_ORDER, t.start());
            expect_equals("the stream never started", 0, t.device_counter().index());
        } else {
            assert_no_error("stop", t.stop());   // a machine with 1024 cores
        }
    });
    it("an operating system that refuses a class: SCHED_FIFO without the right to it is an Error from start(), not a silent fallback", [] {
        TransceiverConfig config = worker_config(nullptr, nullptr, true);
        config.placement.io = ThreadPlacement{ThreadClass::FIFO, -1, 80};
        BurstTransceiver t = make(config);
        const ErrorOr<void> started = t.start();
        if (started.is_error()) {
            expect_equals("SYSTEM_CALL_FAILED", static_cast<int32_t>(ErrorCode::SYSTEM_CALL_FAILED), static_cast<int32_t>(started.error().code()));
            expect_true("the message names the placement", std::string(started.error().message().chars()).find("FIFO") != std::string::npos);
            expect_true("stopped", t.state() == TransceiverState::STOPPED);
            expect_equals("no sample moved", 0, t.device_counter().index());
        } else {
            printf("      (this process may use SCHED_FIFO: the refusal was not exercised)\n");
            assert_no_error("stop", t.stop());
        }
    });
    it("shutdown with a burst in flight: the burst is cut (counted, silence after the cut in the TX file), the front end goes to its safe state, the stream stops", [] {
        TempFile tx;
        BurstTransceiver t = make(worker_config(nullptr, &tx, true));
        assert_no_error("start", t.start());
        expect_true("the stream runs", wait_for(20.0, [&] { return t.device_counter().index() > 3000; }));
        const int64_t start = t.device_counter().index() + 20000;
        const SubmitResult r = assert_ok("submit", t.submit_burst(data_job(start, 3, 600, false, "OE3BBB")));
        expect_true("QUEUED in worker mode (the TX thread places it)", r.status == SubmitStatus::QUEUED);
        expect_true("the TX thread built it", wait_for(20.0, [&] { return t.counters().tx.jobs_built == 1; }));
        expect_true("the burst is on the air (the TX position is inside it)", wait_for(20.0, [&] { return t.tx_position().index() > start + 3000; }));
        assert_no_error("stop", t.stop());
        const TransceiverCounters c = t.counters();
        expect_true("the rest of the burst was cut and counted", c.tx_samples_cancelled_at_stop > 0 && c.tx_samples_cancelled_at_stop < r.device_samples);
        expect_equals("the TX path counted no refusal", 0, c.tx.jobs_refused);
        const FrontEnd& fe = t.tx_path().front_end();
        assert_true("the front end log has the burst's switching and the shutdown", fe.logged() >= 2);
        expect_true("TX_DRIVER_ON first", fe.record(0).action == FrontEndAction::TX_DRIVER_ON && fe.record(0).due.index() == start);
        expect_true("the last action is TX_DRIVER_OFF", fe.record(fe.logged() - 1).action == FrontEndAction::TX_DRIVER_OFF);
        expect_true("due at the stop, before the end of the burst plus tail", fe.record(fe.logged() - 1).due.index() < start + r.device_samples);
        const std::vector<Cf> file = tx.read();
        expect_equals("every period of the stream is in the file", c.io_periods * t.block(), static_cast<int64_t>(file.size()));
        int64_t last_nonzero = -1;
        for (size_t i = 0; i < file.size(); i++)
            if (file[i] != Cf(0.0f, 0.0f))
                last_nonzero = static_cast<int64_t>(i);
        expect_true("the burst started on the air", last_nonzero > start + 1000);
        expect_true("the burst did not end on the air: silence from the cut on", last_nonzero < start + r.device_samples - 100);
        expect_true("an RX stream that goes on after the stop does not exist", t.counters().io_periods == c.io_periods);
    });
    it("EQUIVALENCE: the same file through step mode and through worker mode (as fast as possible): the same burst results and the same ACK decisions; live counters and polls from the test thread", [] {
        const Input in = make_input();
        TempFile file;
        file.write(in.samples);
        // step mode
        Outcome step;
        {
            BurstTransceiver b = make(step_config());
            assert_ok("settings", b.set_settings(station(true)));
            assert_no_error("push", b.step_push_rx(in.samples.const_span()));
            poll_into(b, step.polled);
            step.counters = b.counters();
        }
        // worker mode
        Outcome worker;
        {
            BurstTransceiver b = make(worker_config(&file, nullptr, false));
            assert_ok("settings", b.set_settings(station(true)));
            assert_no_error("start", b.start());
            const bool done = wait_for(300.0, [&] {
                (void)b.counters();           // from this thread while the four threads run
                poll_into(b, worker.polled);
                return b.drained();
            });
            assert_true("the whole file was processed (drained)", done);
            assert_no_error("stop", b.stop());
            poll_into(b, worker.polled);
            worker.counters = b.counters();
        }
        // the counters
        const TransceiverCounters& cs = step.counters;
        const TransceiverCounters& cw = worker.counters;
        expect_equals("blocks", cs.blocks, cw.blocks);
        expect_equals("the counter", in.n / 1024 * 1024, cw.io_periods * 1024);
        for (int32_t i = 0; i < ACK_STATUS_COUNT; i++)
            expect_equals(std::string("ACK decisions of ") + status_name(static_cast<AckStatus>(i)), cs.tx.decisions[i], cw.tx.decisions[i]);
        expect_equals("ANSWER_FLAG once", 1, cw.tx.decisions[static_cast<int32_t>(AckStatus::ANSWER_FLAG)]);
        // An ACK that the TX thread places behind the I/O thread's read position is moved late (task 0098 B; step mode never moves: its counter is the reference). Its own-TX
        // mark then covers another part of the stream and the RX stage can see one noise edge more or less per moved ACK (found under TSan, where the TX thread lags). With no
        // ACK moved (release and ASan runs) the edge count must be equal.
        if (cw.tx.acks_moved_late == 0)
            expect_equals("rx_edges", cs.rx_edges, cw.rx_edges);
        else
            expect_true("rx_edges differ by at most one per moved ACK", std::llabs(cs.rx_edges - cw.rx_edges) <= cw.tx.acks_moved_late);
        expect_equals("rx_candidates", cs.rx_candidates, cw.rx_candidates);
        expect_equals("rx_probes", cs.rx_probes, cw.rx_probes);
        expect_equals("rx_header_failed", cs.rx_header_failed, cw.rx_header_failed);
        expect_equals("decoded by the worker", cs.worker_decoded, cw.worker_decoded);
        expect_equals("worker failed", cs.worker_failed, cw.worker_failed);
        expect_equals("no RX errors", 0, cw.rx_errors);
        expect_equals("no TX errors", 0, cw.tx_errors);
        expect_equals("no decode errors", 0, cw.decode_errors);
        expect_equals("the file's tail was handled: nothing left in the RX ring", 0, cw.rx_ring_available);
        for (int32_t p = 0; p < PRODUCER_COUNT; p++)
            expect_equals(std::string("critical events lost by ") + producer_name(static_cast<Producer>(p)), 0, static_cast<int64_t>(cw.events_critical_lost[p]));
        // the ACK samples that were placed: acks decided = placed + dropped
        expect_equals("acks sent in step mode (placed behind the TX position: always possible)", 1, cs.tx.acks_sent);
        expect_equals("ACKs decided are placed (some of them moved late, counted) or counted dropped (busy) in worker mode", cs.tx.acks_sent, cw.tx.acks_sent + cw.tx.acks_dropped_busy);
        // the burst results, in order, with the user bytes
        std::vector<size_t> bs, bw;
        for (size_t i = 0; i < step.polled.events.size(); i++)
            if (step.polled.events[i].kind == EventKind::BURST_RECEIVED)
                bs.push_back(i);
        for (size_t i = 0; i < worker.polled.events.size(); i++)
            if (worker.polled.events[i].kind == EventKind::BURST_RECEIVED)
                bw.push_back(i);
        assert_equals("the same number of burst events", static_cast<int64_t>(bs.size()), static_cast<int64_t>(bw.size()));
        assert_true("both bursts were seen", bs.size() >= 2);
        for (size_t k = 0; k < bs.size(); k++) {
            const Event& a = step.polled.events[bs[k]];
            const Event& b = worker.polled.events[bw[k]];
            const std::string at = " (burst event " + std::to_string(k) + ")";
            expect_true("status" + at, a.burst.status == b.burst.status);
            expect_equals("seq" + at, a.burst.header.seq, b.burst.header.seq);
            expect_equals("dest" + at, a.burst.header.dest.value(), b.burst.header.dest.value());
            expect_equals("codeword CRC bits" + at, a.burst.cw_ok, b.burst.cw_ok);
            expect_equals("done (block aligned: the same blocks in both modes)" + at, a.burst.done.index(), b.burst.done.index());
            expect_equals("start" + at, a.burst.start.index(), b.burst.start.index());
            expect_true("the same user bytes" + at, step.polled.users[bs[k]] == worker.polled.users[bw[k]]);
        }
        const Event& first = step.polled.events[bs[0]];
        expect_true("the first burst is the one for OE3BBB, decoded", first.burst.status == DemodStatus::PAYLOAD_DECODED && first.burst.header.seq == 77);
        // an ACK that was placed in worker mode is the one of step mode, judged by the start the timing rules planned (worker mode may move it late behind the read position, task 0098 B)
        for (size_t i = 0; i < worker.polled.events.size(); i++) {
            const Event& w = worker.polled.events[i];
            if (w.kind != EventKind::ACK_SENT)
                continue;
            bool found = false;
            for (const Event& s : step.polled.events)
                found = found || (s.kind == EventKind::ACK_SENT && s.ack.planned_start.index() == w.ack.planned_start.index() && s.ack.bitmap == w.ack.bitmap && s.ack.seq == w.ack.seq
                                  && (w.ack.moved_late || s.ack.ack_start.index() == w.ack.ack_start.index()));   // unmoved: the exact start as before; moved: the planned start
            expect_true("a placed ACK of worker mode equals the ACK of step mode", found);
        }
    });
    it("real time: after one second of stream the counter is within a block of the wall clock", [] {
        BurstTransceiver t = make(worker_config(nullptr, nullptr, true));
        const auto t0 = std::chrono::steady_clock::now();
        assert_no_error("start", t.start());
        std::this_thread::sleep_for(std::chrono::milliseconds(1000));
        const int64_t counter = t.device_counter().index();
        const double elapsed = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
        assert_no_error("stop", t.stop());
        const double expected = elapsed * RATE;
        expect_true("not ahead of a device by more than one block", static_cast<double>(counter) <= expected + 1024.0);
        expect_true("and not behind by more than 25 % (a loaded machine, sanitizers)", static_cast<double>(counter) >= expected * 0.75 - 1024.0);
    });
});

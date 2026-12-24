// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// RxStage (task 0096 A.1; burst-transceiver-design.md part 1 and 11): the streaming RX chain, moved (not copied) from cpp/tools/rx_chain.h, where
// tasks 0086-0092 built it for a1_bench and modem_server.
//
//   per block of device samples: RateAdapter -> DcRemover (task 0092 A, rx/dc_remover.h: the estimate subtracted; the stage's gate below) -> Blanker (its
//   output y is the stream that goes on) -> FusedFilter (z) -> every scan period (a window of S + 2 W z samples plus LOOK_Z samples of look-ahead)
//   PowerEdges -> per owned edge (busy rule: an edge inside a burst already being decoded is skipped) ranking -> gate -> BurstSearch::search_ranked ->
//   merge -> candidate. A candidate is decoded as soon as its header is in the stream (Demodulator::demodulate on the stream so far: a header-only burst is
//   final, a burst with a payload comes back truncated with the header = the PROBE, which gives the burst end); the full call follows when the payload
//   segment the full decode reads is in the stream (burst_read_end: burst end + 1e-4 clock allowance + RX_PAD).
//
// Two modes (RxConfig::worker_decode):
//   false  one thread decodes: the stage's Demodulator decodes every burst on the stream so far (the mode of a1_bench --worker-core -1 / --fast and of the
//          two-modem loop's modem_server).
//   true   the product path (threading-model.md 2c): the stage's small instance (4096 payload samples) only reads the header and the burst end (the probe);
//          the burst is then copied into a slot of the DecodeQueue and a DecodeWorker decodes it. A burst so short that the probe instance decodes the payload
//          whole, and a header-only burst, are final here.
//
// Coupling (style guide 7.2): no host, no callback. Every final result of the stage is written into the queues passed to create(): a BURST_RECEIVED event
// into the EventQueue (Producer::RX_STAGE; the user bytes of a decoded payload stay in a result slot of the stage until the reader of the event releases
// it), and, for a burst with a valid header of type DATA, an AckRequest into the AckRequestQueue; a burst for the worker goes into the DecodeQueue. A full
// queue is counted, never waited for. The stage is not a thread: process_block() is called by the RX thread (or by the test / step mode).
//
// The positions inside the stage's own buffers (y, z, candidates, the stream indices of a Pending) are plain int64_t stream indices of the chain's
// sample stream; the interfaces (the process_block counter, the event and AckRequest positions) are closed types (DeviceSample, CoreSample).
// The CPU clock of the timing categories is an injected clock (set_clock, style guide 5.7); without one the categories stay 0.
// Own transmissions and received ACKs (task 0097 D.2, D.3; exchange_links.h; the three links are set by set_exchange_links(), a stage without them posts nothing):
//   * OWN TRANSMISSION (OwnTxMarkQueue, taken at the top of process_block, before any sample of the block is processed): the interval [from, to) of the mark (device
//     samples: the front-end window of the burst, lead and tail included) is converted to core samples. "Blank" means, for this chain: NO EDGE in the interval is made a
//     candidate (an owned edge from OWN_EDGE_GUARD = REFINE_WINDOW_BEFORE core samples before the interval's start to its end is skipped and counted, stats edges_own), and
//     the DC estimate leaves the interval out (dc_exclude with DC_GUARD on both sides). The samples themselves are NOT changed: the stream y keeps what the receiver heard,
//     so the filters and the blanker see no step (the harness of sim/iqloop/chip.py blind() replaces the signal by noise, which has the same effect on the decisions: no
//     burst of ours is heard). A foreign burst whose START lies outside the interval and that overlaps it is decoded as usual (it is most likely damaged: HEADER_FAILED
//     or bad codewords, reported as any other result); a foreign burst that starts inside the interval is not heard (no edge: half duplex). An ACK of ours cannot be
//     mistaken for a received one: it lies in a mark. A mark that lies behind samples already processed is counted late (own_marks_late: a bug report, not recovered).
//   * RECEIVED ACK (ReceivedAckQueue): every burst with a good header CRC and type ACK that is final in this stage (a header-only burst always is) is posted with its end.
//   * FRONTIER (SeqlockCell<DeviceSample>, published at the end of every process_block, never decreasing): the device sample up to which every burst that could still
//     become a received ACK is delivered: min(4 (scan_a + W): no edge before it is still unknown, the earliest sample of every candidate whose header is not read yet, the
//     refine look-behind REFINE_WINDOW_BEFORE included). A candidate whose header is known (a payload burst waiting for its end) is no ACK and does not hold it back.
//     The frontier lags the stream by the search's look-ahead (RX_LOOK_Z z samples = 72 ms), one scan period and the edge window: that is the detection lag of the
//     receiver and the cost of a time-out in the sender's exchange (review package 0097).
// DC removal (task 0092 A (a)): the DcRemover subtracts its estimate from the adapter output (before the blanker, so that a blanked sample stays 0 = "equal to
// the estimate") and sums the blanker output. Its gate is what the chain knows: every owned edge excludes [edge - DC_GUARD, edge + DC_EDGE_HOLD), every
// candidate [cells - REFINE_WINDOW_BEFORE - DC_GUARD, n0 + HDR_SAMPLES + RX_PAD), every burst whose header was read [start - DC_GUARD, start + burst + DC_GUARD)
// (a failed header: start + DC_EDGE_HOLD); the frontier of commit() is 4 (scan_a + W) - DC_GUARD (no edge before it is still unknown) and never passes a pending
// candidate's earliest sample.
#ifndef MODEM_TRANSCEIVER_RX_STAGE_H
#define MODEM_TRANSCEIVER_RX_STAGE_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/closed_types.h"
#include "base/func_pointer.h"
#include "base/pointers.h"
#include "base/span.h"
#include "dsp/rate_adapter.h"
#include "forward.h"
#include "modem_constants.h"
#include "rx/blanker.h"
#include "rx/dc_remover.h"
#include "rx/demodulator.h"
#include "rx/fused_filter.h"
#include "rx/idle_search.h"
#include "rx/search.h"
#include "rx/v3b.h"
#include "transceiver/ack_request.h"
#include "transceiver/event.h"
#include "transceiver/result_slots.h"

namespace modem {

// The two knobs of the chain's timing, defaults in ONE place (owner, 2026-12-09, scan_wait_0081 option C and knobs_0089): device samples per call of
// process_block() and the search scan period.
static constexpr int32_t RX_BLOCK_DEFAULT = 1024;       // device samples per RX block (5.3 ms at 192 kS/s; 4096 until 2026-12-13, owner decision of update 80 / task 0092 B)
static constexpr double RX_SCAN_MS_DEFAULT = 10.0;      // search scan period in ms (100 ms until 2026-12-08)
static constexpr int32_t RX_RESULT_SLOTS_DEFAULT = 8;   // result slots of the stage (user bytes of the bursts it decodes itself)

static constexpr int32_t RX_LOOK_Z = 4096;                  // look-ahead of the search behind the scan window (ranking needs 2048 z samples after the edge)
static constexpr int32_t RX_HDR_SAMPLES = 260 * BASE_SPS;   // preamble + header block
static constexpr int32_t RX_MAX_PENDING = 8;
static constexpr int64_t RX_KEEP_Z = 65536;                 // compact(): z samples (1.16 s at 56.6 kS/s) kept before the scan window

// The clock of the timing categories: nanoseconds from any fixed origin (the same shape as base/stage_timing.h's StageClock, which exists only in the timing build).
using RxClock = FuncPointer<uint64_t()>;

struct RxConfig {
    int32_t device_rate = 150000;                // the HAT's rate as built (38.4 MHz TCXO, 32-bit slots); 192000 / 200000 also accepted (RateAdapter::create decides)
    int32_t block = RX_BLOCK_DEFAULT;            // device samples per call of process_block()
    double scan_ms = RX_SCAN_MS_DEFAULT;         // search scan period
    IdleGateKind gate = IdleGateKind::B;
    int64_t y_cap = int64_t{1} << 23;            // core-rate stream samples held (compact() drops old samples when `compact` is set)
    bool compact = true;                         // false: never drop samples (a1_bench keeps the whole stream; a test of compact())
    bool worker_decode = false;                  // see the header
    bool v3b = RX_EQ_V3B_DEFAULT;                // the V3b equaliser of the stage's Demodulator (and, in the layer, of the worker's)
    bool dc_remove = RX_DC_REMOVE_DEFAULT;       // the DcRemover stage of the chain (task 0092 A (a))
    bool dc_fit = RX_DC_FIT_DEFAULT;             // the DC regressor of the stage's Demodulator (task 0092 A (b))
    int32_t result_slots = RX_RESULT_SLOTS_DEFAULT;
    // task 0097 D.3: the DC estimate leaves the interval of an own transmission out (design part 7, R6). With false a mark only skips edges. Either way the digits of a later burst differ from a run
    // without marks (SINR 0.004 dB, CFO 0.0004 Hz in the test: the skipped noise edges and excluded chunks no longer enter the DC estimate); decisions and positions do not. On the board the own signal leaks into the receiver and true is right.
    bool own_tx_dc_exclude = true;
};

// The stream buffer (y_cap) derived from the configuration (task 0097 B). Core-rate samples the stage must hold at one time:
//   4 x RX_KEEP_Z      the y samples compact() keeps behind the scan window
//   longest burst      the longest burst the receiver decodes: 3 s of air (ADR 0026) in core samples + the read allowance of burst_read_end (RX_PAD, clock) = BURST_BUF_SAMPLES - 3 s
//   scan lead          one scan period + the search's look-ahead (4 x RX_LOOK_Z) + two blocks at the core rate
//   lag cap            RX_LAG_CAP_S (0.5 s: the decided cap of the receive lag)
// The sum is multiplied by RX_Y_CAP_MARGIN, then the compaction hysteresis RX_COMPACT_SLACK (compact() starts that far below the limit) and four blocks (the
// stage's own check) are added. No power of two is needed: the buffer is a plain array.
static constexpr double RX_LAG_CAP_S = 0.5;
static constexpr double RX_Y_CAP_MARGIN = 1.25;
static constexpr int64_t RX_COMPACT_SLACK = int64_t{1} << 20;
static constexpr int64_t RX_CORE_RATE = 226400;
int64_t rx_y_cap_for(const RxConfig& config, int64_t longest_burst_core);

// timing categories of RxStats (a1_bench prints them by these names)
static constexpr int32_t C_ADAPTER = 0, C_BLANKER = 1, C_FILTER = 2, C_EDGES = 3, C_RANKGATE = 4, C_SEARCH = 5, C_PROBE = 6, C_DEMOD_DATA = 7, C_DEMOD_ACK = 8,
                         C_DEMOD_FAIL = 9, C_COPY = 10, C_COUNT = 11;
static constexpr const char* CAT_NAMES[C_COUNT] = {"adapter", "blanker", "fused_filter", "power_edges", "rank_gate", "search", "probe", "demod_data", "demod_ack", "demod_failed", "burst_copy"};

// An open struct of counters: the stage writes it, a bench reads (and merges) it.
struct RxStats {
    double cpu[C_COUNT];                  // CPU seconds in the measured part (blocks available after the lead; see set_measuring)
    int64_t calls[C_COUNT];
    double max_call[C_COUNT];             // longest single call, CPU s
    int64_t edges, edges_skipped_busy, edges_unranked, gated, searched, candidates, probes, truncated_retries, no_header_retries, dropped_pending, header_failed, other_status;
    int64_t ok_data, ok_ack, bad_decode, duplicates_in_result;   // the last four: a1_bench's bookkeeping (the stage does not know the expected data)
    double lat_sum[2], lat_max[2];        // decode latency by kind: end of the burst in the stream -> decode done (a1_bench)
    int64_t lat_n[2];
    int64_t blanker_events;
    int64_t burst_dropped_busy, burst_too_big, probe_decoded, queue_max_waiting;
    double dec_wall_sum, dec_wall_max, wait_sum, wait_max;   // worker: decode wall time and queue wait (push -> start of the decode), seconds (a1_bench)
    int64_t dec_wall_n;
    int64_t ack_requests_posted, ack_requests_dropped;   // AckRequests of this stage: pushed, and refused by a full queue
    int64_t result_slots_full;                           // results whose user bytes were dropped because no result slot was free
    // task 0097 D.2, D.3
    int64_t edges_own;                                   // owned edges skipped because they lie in an own transmission
    int64_t own_marks, own_marks_late, own_marks_overflow;   // marks taken; marks that lay behind processed samples; marks dropped because 8 were pending
    int64_t received_acks_posted, received_acks_dropped; // ACK bursts pushed to the TX path; refused by a full queue
};

class RxStage {
public:
    // The queues: `decode_queue` is the producer side of the burst hand-over and required (not null) when config.worker_decode; `events` and `ack_requests` are
    // the stage's rings (Producer::RX_STAGE; one AckRequestQueue per deciding thread). All three outlive the stage.
    // Errors: the rate adapter's, a block outside 64 .. 65536, scan_ms outside 1 .. 1000, a null decode queue in worker mode (CALL_ORDER), out of memory.
    static ErrorOr<RxStage> create(const RxConfig& config, Nullable<DecodeQueue> decode_queue, NonNull<EventQueue> events, NonNull<AckRequestQueue> ack_requests);

    RxStage(RxStage&& other);   // set-up only
    RxStage(const RxStage&) = delete;
    RxStage& operator=(const RxStage&) = delete;
    RxStage& operator=(RxStage&&) = delete;

    // One block of device samples (exactly config.block); `counter_after` is the device counter after this block (the `done` of the events and the `ready`
    // of the AckRequests). Everything the block finishes is in the queues when this returns. Errors: a step of the chain failed, or the stream buffer is full
    // (ABOVE_CAPACITY: compaction off, or a candidate pins old samples).
    ErrorOr<void> process_block(Span<const std::complex<float>> device_block, DeviceSample counter_after);

    // The links of the sender's exchange and the own-transmission marking (exchange_links.h). Set-up only, before the first process_block().
    void set_exchange_links(NonNull<ReceivedAckQueue> acks, NonNull<OwnTxMarkQueue> marks, NonNull<SeqlockCell<DeviceSample>> frontier);

    // Installs the clocks (nullptr: that clock is off). `cpu` times the categories (a1_bench: thread CPU time), `wall` stamps a burst's hand-over to the worker
    // (DecodeJob::pushed_stamp). The layer installs none.
    void set_clock(RxClock cpu, RxClock wall);
    // The categories count only while set; the longest call is tracked always (a1_bench's lead).
    void set_measuring(bool on) { m_measuring = on; }

    // Open reads, for the benches and the tests.
    RxStats& stats() { return m_st; }
    const RxStats& stats() const { return m_st; }
    const RateAdapter& adapter() const { return m_adapter; }
    const DcRemover& dc() const { return m_dc; }
    bool dc_on() const { return m_dc_on; }
    const IdleCounters& idle_counters() const { return m_idle.counters(); }
    void reset_idle_counters() { m_idle.reset_counters(); }
    ResultSlots& result_slots() { return m_slots; }   // the consumer of the events reads and releases the slots named by events of Producer::RX_STAGE
    int32_t n_pending() const { return m_n_pend; }
    int64_t y_count() const { return m_y_count; }     // core-rate samples in the stream so far (absolute)
    int64_t z_count() const { return m_z_count; }
    int64_t scan_a() const { return m_scan_a; }
    int64_t y_base() const { return m_y_base; }
    const RxConfig& config() const { return m_cfg; }

private:
    struct Pending {
        SearchCandidate cand;
        int32_t stage;       // 0 = header not probed, 1 = header known, waiting for the burst end
        int64_t need;        // stream samples needed for the next call
        int64_t last_n0;
        int64_t probe_start; // worker mode: refined burst start found by the probe
    };

    RxStage(const RxConfig& config, NonNull<EventQueue> events, NonNull<AckRequestQueue> ack_requests, Nullable<DecodeQueue> decode_queue, RateAdapter&& adapter, DcRemover&& dc, Blanker&& blanker,
            FusedFilter&& filter, IdleSearch&& idle, Demodulator&& demod, Buffer<std::complex<float>>&& y, Buffer<std::complex<float>>&& z, Buffer<std::complex<float>>&& ad_out,
            Buffer<BlankEvent>&& ev, Buffer<int64_t>&& edges, ResultSlots&& slots, int32_t scan_z, int32_t win_w);

    uint64_t clock_cpu() const { return m_cpu_clock == nullptr ? 0 : m_cpu_clock(); }
    void add_cpu(int32_t category, uint64_t t0, uint64_t t1);
    void dc_exclude(int64_t lo, int64_t hi);
    void dc_note_burst(const BurstResult& r);
    void dc_commit();
    void drop_pending(int32_t i);
    void add_candidate(const SearchCandidate& c);
    ErrorOr<void> scan_service();
    void decode_service();
    void compact();
    void push_burst(const Pending& p);
    // Final results: the event (and its result slot) and the ACK candidate.
    void result(const Demodulator& dm, const BurstResult& r);        // HEADER_ONLY / PAYLOAD_DECODED: user bytes available
    void unfinished(const BurstResult& r);                           // header failed or a payload status without bytes
    void post_burst_event(const BurstResult& r, Nullable<const Demodulator> dm);
    void post_ack_request(const BurstResult& r, Nullable<const Demodulator> dm);
    void post_status(StatusCode code, int64_t value);
    void take_marks();
    bool in_own_span(int64_t edge) const;
    void publish_frontier();
    void post_received_ack(const BurstResult& r);

    RxConfig m_cfg;
    NonNull<EventQueue> m_events;
    NonNull<AckRequestQueue> m_ack_requests;
    Nullable<DecodeQueue> m_decode_queue;
    RateAdapter m_adapter;
    DcRemover m_dc;
    Blanker m_blanker;
    FusedFilter m_filter;
    IdleSearch m_idle;
    Demodulator m_demod;   // worker mode: the small probe instance; else the full decoder
    Buffer<std::complex<float>> m_y, m_z, m_ad_out;
    Buffer<BlankEvent> m_ev;
    Buffer<int64_t> m_edges;
    ResultSlots m_slots;
    Pending m_pend[RX_MAX_PENDING];
    int32_t m_n_pend;
    int64_t m_y_count, m_z_count, m_scan_a, m_yf_count, m_busy_end, m_last_done_n0;
    int32_t m_scan_z, m_win_w;
    bool m_measuring;
    RxStats m_st;
    int64_t m_y_base, m_z_base;   // absolute index of y[0] / z[0] (0 unless compact() ran)
    int64_t m_ad_count;           // adapter outputs so far (= the absolute index of the next blanker input)
    bool m_dc_on;
    DeviceSample m_counter;       // the device counter after the block being processed
    RxClock m_cpu_clock;
    RxClock m_wall_clock;
    // own transmissions and the exchange links (task 0097 D.2, D.3)
    struct OwnSpan {
        int64_t lo;   // core samples: first edge position that counts (the interval's start minus the guard)
        int64_t hi;   // the interval's end
    };
    static constexpr int32_t MAX_OWN_SPANS = 8;
    OwnSpan m_own[MAX_OWN_SPANS] = {};
    int32_t m_n_own = 0;
    DeviceSample m_prev_counter;      // the device counter after the previous block
    DeviceSample m_frontier_pub;      // the last frontier published
    Nullable<ReceivedAckQueue> m_received_acks;
    Nullable<OwnTxMarkQueue> m_marks;
    Nullable<SeqlockCell<DeviceSample>> m_frontier;
};

}  // namespace modem

#endif

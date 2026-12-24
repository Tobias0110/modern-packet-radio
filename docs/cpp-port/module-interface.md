# Streaming decomposition and module interface draft (task 0053 item 6, 2026-11-04)

> **Note added by task 0093 (design note `design-note-receiver-ack-20261212.md`, section 10).** The form of this interface (the C-like functions, the status type, the call order) is redesigned together with the `BurstTransceiver` layer; its content follows porting guide 7 (the cut at the exchange). Marked here, nothing deleted: **section 3.0 rule 4 (`push()` / `process(budget)` on the RX thread) and Q4 are superseded** by the decode worker (`threading-model.md` 2c) and the `BurstTransceiver` layer; **`decode_ready` is informational only** (the receiver's ACK is decided inside the `BurstTransceiver`, design note 4.7); the ACK event and the operating-state setters of the design note are added as draft in section 3.0; **time stamps (`t0_s`, `t_start_s`, `t_end_s`) become 64-bit device sample indices**; **`mdm_rx_note_own_tx` is internal from step 2** (the TX thread marks own transmissions); **`mdm_status` is the pre-version-3 form** (the layer uses `ErrorOr`, style guide 3).

Status: **draft for the colleague, no production code.** Purpose: fix the shape of the C++ module before the board spike and the port, so that the first (batch) port is a special case of the streaming one. Numbers marked "measured" come from `analysis/block_independence_0053.py` (results: `analysis/results/block_independence_0053/`, test `tests/test_block_independence_0053.py`); everything else is read from the code and the documents named in each row.

**Prior-art check (CLAUDE.md rule).** *Existing:* the needs list `docs/tnc-design.md` sections 5, 6, 6a and 17 (latency, requirements, the TNC's use of the modem, hardware profile), the stage descriptions `docs/cpp-handoff.md` (blanker, search v2, channel filter, "Transmit chain, receive front end, header and payload stages"), the readiness audit `docs/cpp-port/spec-readiness-20261104.md`, the colleague's rules `cpp-style-guide.md` (sections 2, 4, 5, 7) and `porting-guide.md`, the Python executable specification (`analysis/rx_v1*.py`, `analysis/impulse_blanker.py`, `analysis/channel_filter.py`, `sounder/frame_v1.py`) and the constants header of item 5 (`cpp/generated/modem_constants.h`). *New:* the stage-object view with state and latency, the block-independence experiment, the interface draft, the open questions.

## 1. Rules carried over from the colleague (style guide, porting guide)

* No dynamic memory in processing: every buffer is allocated in `create()` from the configuration; no exceptions, no RTTI; errors are typed values (`ErrorOr`, here shown as `mdm_status`); `float` first, `double` where needed (carrier phase re-anchored in `double` per block, absolute sample counters `int64_t`); no global mutable state.
* Constants only from `cpp/generated/modem_constants.h` (generated from Python, drift test `tests/test_cpp_constants.py`). Filter taps, sequences and the interleaver permutation are computed by the C++ code at `create()` and tested against Python.
* **Instances, not a singleton** (task 0053 item 6): one receiver and one transmitter object per radio. This differs from style guide section 7 ("from Python's point of view the module is a singleton"); see open question Q3.
* Equivalence classes of the readiness audit: integers and bits bit-exact, floating-point stage outputs within the tolerances of the stage vectors, system level on the PER points and the fixed excerpt set.

## 2. The receiver as stage objects

### 2.1 Chain (all at the 226.4 kS/s device rate; ADR 0019)

```
 samples in  ->  [S0 front end] -> [S1 blanker] -> [S2 channel filter] -> [S3 edge detector + decimator]
                       |                |                                        |
                  channel power    erase mask                            [S4 hypothesis ranking, coarse + fine search]
                  overload count   (to S7)                                       | candidates
                                                                          [S5 fine timing + header stage] -> [S6 header decode]
                                                                                                                  |
                                    events out  <-  [S8 burst bookkeeping]  <-  [S7 payload stage + codeword decode]
```

Every stage is an object with `create()`, `reset()`, `push(block)` and an output queue; a stage never calls the next one recursively: the instance's `push()` drives the chain (no recursion, no callbacks inside processing). Positions are absolute `int64_t` sample indices from the start of the stream; **nothing may depend on where the host cut its blocks** (section 2.3 shows which Python stages this holds for).

### 2.2 Per stage: state, history, latency

| Stage | Python reference | State the stage keeps | History / look-ahead (measured or from the code) | Latency added | Block-independence |
|---|---|---|---|---|---|
| S0 front end | `analysis/sync.to_baseband` (tools only, not in the module today) | channel shift: rotator phase (`double`, absolute index); DC removal: mean of the current 0.1 s block (Python: block grid anchored at the stream start) | 0.1 s block for the DC mean | 0 (running) or 0.1 s (Python block mean) | **not block-independent as written** (block grid and block mean); a running mean is a deviation, Q2 **Decided 2026-11-15: S0 is the host layer (Q2); the module starts after it.** |
| S1 impulse blanker | `analysis/impulse_blanker.detect / apply` | 65-tap side-band FIR delay line (64 samples); 9-sample block-power FIFO; 125-block running median (5 ms) and 7-block pre / post medians; floor histogram (10th percentile); limiter counter per 0.1 s window; erase-mask ring | measured: context 4096 samples each side reproduces the whole-input event list; analytic need: median 1125 + FIR 64 + pre / post 68 samples | 32 samples FIR + 0.5 median window (about 2.8 ms) + the guard | **identical with context and an absolute 9-sample grid**; with the grid not anchored to the stream (unaligned) the masks differ (up to 22 samples in the experiment); the floor percentile is a window statistic, the handoff already allows an approximation (histogram) |
| S2 channel filter | `analysis/channel_filter.apply` (125 real taps, centred) | 124 samples of input history | exact | 62 samples (0.27 ms) | **exact** (error / rms 6.5e-14, also with 1- and 7-sample blocks) |
| S3 edge detector + decimator | `rx_v1_search.decimate`, `window_edges` | 80 samples decimator history, absolute phase mod 4; 2 x 452 decimated power samples (8 ms windows) and their running sums; peak-pick state (find_peaks with distance W) | edge needs W after the sample | 8 ms | identical if the buffer start stays on the 4-sample grid (measured) |
| S4 hypothesis ranking, coarse, fine | `rx_v1_search.search_edge / detect` | decimated ring (history + 2048 decimated samples after the edge); nothing else (stateless per edge) | **measured: look-ahead of 8192 samples (36 ms, = RANK_AFTER 2048 decimated) after the edge reproduces the whole result exactly (n0, edge, stage integers; CFO 1e-3 Hz, rho 1e-9) on all 9 inputs; 4096 is enough only for the shortest ones**; history 16384 samples was used in the experiment (minimum not searched; analytic need about 4096 + 8 ms) | 36 ms after the edge (runs in parallel to preamble + header, which take 36.7 ms, so the header is not delayed) | **identical** with a retained buffer; naive per-block calls lose or shift every burst that crosses a block boundary |
| S5 fine timing + header stage | `rx_v1_sync.refine`, `rx_v1.header_stage` | none between bursts; per candidate a window of preamble + header + PAD = 8320 + 2 x 700 samples | needs the 9720-sample window complete | header ends 36.7 ms after the burst start; decode at once | per-candidate batch, independent of the cut if the window is retained (S4 candidates carry absolute positions) |
| S6 header decode | `fec.decode_blocks` (22 B, QPSK 1/2) | none | none | one short Viterbi (182 symbols), well below 1 ms in C++ (spike to confirm) | independent |
| S7 payload stage + codeword decode | `rx_v1.payload_stage`, `_cw_jobs`, `fec.decode_blocks` | per burst: matched-filter output of the payload segment, training equalizer, pilot gain track, sample-clock estimate, noise estimate, erase flags, one Viterbi state per codeword | **Python is whole-burst**: the sample-clock grid (+-90 ppm, 15 ppm steps) uses training and all pilots, the equalizer is retrained on all pilots, the half window of the gain tracker is chosen by leave-one-out error over the burst, tracking is a local regression of +-10 ms around each pilot | batch: the whole burst (up to 9.7 s at 7.075 ksym/s QPSK 1/2, 7936 B) plus decode; streaming: see 2.4 | **identical only with the whole burst** (measured: look-ahead needed in the experiment is the burst length plus PAD: 12000 samples for the ACK vectors, 16384 for the 300 B 16-QAM vector, 40000 for the 250 B bursts at 28.3 ksym/s); codeword-by-codeword delivery is a **deviation** and needs a Python model first (porting guide section 3) |
| S8 bookkeeping | `rx_v1.receive` tail, `_finish`, `analysis/overload.py` | burst table (start, header, results); busy-until index (no second burst starts inside a burst); ADC clip counter; channel power block averages | none | none | independent |

### 2.3 Block-size experiment: result of running the Python reference

`analysis/block_independence_0053.py --seeds 4`: each stage is run on the synthetic vectors of `sim/vectors/` once as a whole and block-wise with random block sizes (log-uniform 256 .. 16384 samples, 4 random partitions per input; the filter also with 1- and 7-sample blocks). Two variants per stage: **naive** (every block alone through the unchanged function) and **streaming** (the same function on a retained buffer with history and a look-ahead after which a region is final; the experiment re-runs the whole-array function on the buffer, so it tests the context and look-ahead need, not the incremental algorithm: the incremental C++ stage is tested against the stage vectors).

| Stage | Inputs | Naive (no state, no context) | Streaming (retained buffer, look-ahead) |
|---|---|---|---|
| channel filter | 20000-sample vector | **differs** (error 33 x the RMS: zero-padded edges of every block) | **identical**, 6.5e-14 relative; history 124, delay 62 samples |
| blanker | 100000-sample vector, 6 events | **differs** (mask differences up to 57 samples) | **identical** with 4096 samples of context and the buffer start on the 9-sample grid; **differs by up to 22 samples of mask when the grid is not anchored to the stream** |
| search v2 | 9 inputs: 8 with one or two bursts (5 search vectors, 3 stage bursts, the blanker vector at baseband), 1 noise only | **differs** on every input with a burst (noise-only input: identical); the decimation phase and the edge windows depend on the block start | **identical** on all inputs with a look-ahead of 8192 samples (36 ms); 4096 reproduces only one of the 9 inputs |
| full receiver | same inputs | **differs** on every input with a burst (a burst cut by a block boundary is lost or truncated) | **identical** (burst start within 0.01 sample, header OK, sequence, payload OK, payload SINR within 1e-6 dB) when the look-ahead covers the burst: 12000 samples for ACK bursts, 16384 for the 300 B 16-QAM burst, 40000 for the 100000-sample 250 B vector |

Reading: **no Python stage is block-independent as a plain function** (as expected, they are whole-array functions with windows); **all of them can be made block-independent by a retained buffer with absolute counters**, with three conditions the C++ port must honour: (1) the 4-sample decimation grid and the 9-sample blanker block grid are anchored to the absolute index, not to the block start; (2) the blanker's 0.1 s limiter windows and the DC-removal blocks are anchored to the stream; (3) the payload stage needs the whole burst in Python. Not tested here and open: the incremental implementations (running sums, FIFO medians) and the S7 deviation of section 2.4; the stage vectors cover the first, a new Python model the second.

### 2.4 Where codeword-by-codeword delivery happens (the radio ACK, 15-60 ms after the end of a burst)

Requirement (`docs/tnc-design.md` sections 5, 6a item 3): the receiver sends its header-only ACK 14 ms after the end of the burst, the sender calls it lost at 58 ms, so the **last codeword must be decoded within about 14 ms of the end of the burst** and the TNC must see per-codeword results (`pack.unpack` works on `list[bytes | None]`).

* **Batch (first port).** S7 runs when the burst is complete: look-ahead = burst length, one `CODEWORD` event per codeword and `BURST_DONE` after the decode. Latency end of burst to the last event = payload stage + all Viterbi passes: the target of `performance-budget.md` is about 150 ms for 7936 B at 64-QAM 5/6 (not measured on the board). **That misses the 14 ms ACK window for bursts of more than one codeword**; for header-only and one-codeword bursts the decode after the end can be within the window only if one codeword decodes in about 10 ms (spike item). The batch port is therefore valid for field tests without the closed radio-ACK loop (the owner's decision of 2026-11-04 parks it until a real-time receiver exists), not for the final modem.
* **Streaming (target).** S7 becomes incremental: after the header, the payload symbols are equalised and tracked as they arrive; a codeword is handed to its Viterbi pass as soon as its last symbol and the tracker's look-ahead (up to 10 ms, the +-10 ms regression window; at the end of the burst the closing pilot makes the regression one-sided) are in; one `CODEWORD` event per codeword **while the burst is still on the air**; only the last codeword is decoded after the end (<= 496 B, about 4000 bits, at most one Viterbi pass). Needs three changes to the Python reference, each of which needs a **Python model validated against the reference** before it enters the port (porting guide section 3, as for the quantised Viterbi): (a) sample-clock offset from the training and the first K pilots (or a causal update) instead of the whole burst, (b) equalizer taps from training and the pilots seen so far (or fixed after the first N pilots), (c) the leave-one-out choice of the tracker window made on the pilots seen so far. Cost to the PER is to be measured in the model (the 5-point clock grid and the 2-point refinement of the B study are already specified for the same reason: the clock grid is the largest cost). Memory benefit: no full-burst buffer (a 3 s burst, the ADR 0026 default, is 680 k samples = 5.4 MB as cf32; the 9.7 s worst case 17.6 MB), only a ring of tracker window + one codeword.
* **Where it is decided.** The module hands out codeword results; the **ACK decision and the ACK slot timing are link-layer** (`tnc/radio_ack.py`, using the hardware profile), the module only has to make `mdm_tx_build_ack()` cheap enough to be called from the event handler (building 8832 samples: spike item) so that the TNC can start the ACK at `t_end + min_ack_delay`. See Q9.

## 3. Module boundary (C-like draft)

Plain C types and functions with opaque handles (the CPython binding of style guide section 7 and a C++ `ErrorOr` wrapper sit on top). Names are drafts. All sizes are fixed at `create()`; `push` and `pull` never allocate.

```c
/* ---- common ------------------------------------------------------------------------------ */
typedef enum { MDM_OK = 0, MDM_ERR_ARG, MDM_ERR_NOMEM /* create only */, MDM_ERR_STATE,
               MDM_ERR_TOO_LONG /* burst or buffer limit */, MDM_ERR_QUEUE_FULL } mdm_status;

/* The hardware profile: the ten numbers of tnc/hwprofile.py HwProfile in this order (seconds, 0..1),
   defaults = HW_PROTOCOL_* of cpp/generated/modem_constants.h; the module contains no timing literal. */
typedef struct {
    double exchange_overhead_s, ta_s, ack_s, ack_margin_s, min_ack_delay_s,
           tx_latency_s, rx_latency_s, blind_s, prep_s, probe_slack_s;
} mdm_hw_profile;

/* ---- receiver ---------------------------------------------------------------------------- */
typedef struct mdm_rx mdm_rx;                    /* one instance per radio; no globals */

typedef struct {
    uint32_t       struct_size;                  /* ABI check */
    double         sample_rate_hz;               /* must be FS (226400); anything else -> MDM_ERR_ARG */
    /* channel_offset_hz REMOVED (Q2 decided 2026-11-15, answers page section 3): the host layer shifts the channel to 0 Hz and removes DC;
       the module takes 226.4 kS/s complex baseband and does blanker, channel filter and the rest. Superseded proposal: module shifts. */
    uint8_t        blanker;                      /* 0 off, 1 blank, 2 blank + erase */
    uint8_t        inchannel;                    /* 0 off, 1 always, 2 retry (rx_v1.receive(inchannel=...)) */
    uint8_t        sfo_grid;                     /* 0 full (the only specified grid, task 0057); others Python only; RX_SFO_GRID_DEFAULT */
    uint8_t        payload_mode;                 /* 0 batch (whole burst) = FIRST PORT (decided 2026-11-15, answers page section 1); 1 streaming (section 2.4; later, a replacement of one stage) */
    uint32_t       max_burst_user_bytes;         /* <= MAX_USER_BYTES (7936); sizes the buffers */
    double         max_burst_air_s;              /* user setting, default 3 s (ADR 0026); sizes the burst buffer in batch mode */
    uint32_t       max_candidates;               /* simultaneous bursts being decoded (1 to start) */
    uint32_t       event_queue_len;              /* events; the codeword arena is sized from max_burst_user_bytes */
    double         channel_power_period_s;       /* 0 = no CHANNEL_POWER events (query function only) */
    mdm_hw_profile hw;
} mdm_rx_config;

mdm_status mdm_rx_create(const mdm_rx_config* cfg, mdm_rx** out);   /* the only allocation site */
void       mdm_rx_destroy(mdm_rx* rx);
void       mdm_rx_reset(mdm_rx* rx);                                /* drop all stage state and events */

/* Push n complex samples (interleaved float32 I/Q, full scale = 1.0; Q4). first_index is the absolute index of
   sample 0 of this block; a jump (dropped samples) is reported by the host with discontinuity = 1 and
   resets the stages, and an event BURST_ABORTED is queued for bursts in progress. t0_s is the host time of
   sample first_index, used only to time-stamp events (monotonic, any epoch). */
mdm_status mdm_rx_push(mdm_rx* rx, const float* iq, size_t n, int64_t first_index, double t0_s, int discontinuity);

/* Pull the next event; returns 1 and fills *ev, 0 when none. The pointers inside *ev stay valid until the
   next call of mdm_rx_pull or mdm_rx_push. Events are in order of occurrence. */
int mdm_rx_pull(mdm_rx* rx, mdm_event* ev);

/* Latest channel power for listen-before-talk, without an event (ADR 0020). */
mdm_status mdm_rx_channel_power(const mdm_rx* rx, double* dbfs_mean_last_block, double* dbfs_max_period, int* burst_in_progress);
/* Own transmission (decided 2026-11-15, answers page section 2, row 3): the host tells the receiver that its own TX
   occupied [t_start, t_end] (host time, same epoch as t0_s of mdm_rx_push; tag = 0 for a normal burst).
   - normal tag: the interval is MASKED from the burst search and EXCLUDED from the idle-gate statistics (own TX is neither a burst nor
     noise); the blanker keeps running so that its history stays continuous, its output inside the interval is not used.
   - calibration tag (slot-phase detectors): the interval is handed to the slot-phase detectors instead of being masked.
   Called before or while the interval is pushed; cheap, no allocation. */
mdm_status mdm_rx_note_own_tx(mdm_rx* rx, double t_start_s, double t_end_s, uint32_t tag);
mdm_status mdm_rx_stats(const mdm_rx* rx, mdm_rx_stats_t* out);     /* counters: samples, edges, candidates, events dropped, overruns */
```

Events (one tagged struct, the union members are plain data):

| Event | When | Fields |
|---|---|---|
| `MDM_EV_BURST_FOUND` | candidate accepted by S4 (about 36 ms after the edge) | burst id, `start_index` (first preamble peak, `int64`), `cfo_hz`, `rho`, `edge_index` |
| `MDM_EV_HEADER` | S6 done | burst id, `hdr_ok`, the 22-byte header fields (type, version, source[9], dest hash, seq, mode, rate, length, ack bitmap, SINR code, flags), `sinr_hdr_db`, `cfo_hz`, `start_index`, `end_index_expected` (from the length; the burst time stamp the TNC needs for the ACK timer) |
| `MDM_EV_CODEWORD` | one per codeword as soon as decoded (batch: all after the burst end; streaming: while on the air) | burst id, index, count, `user` pointer and length (CRC-32 removed), `crc_ok`, `index_of_last_symbol`, `t_s` |
| `MDM_EV_BURST_DONE` | burst complete | burst id, `hdr_ok`, `pay_ok`, `cw_ok` bitmap, `mode`, `rate`, `seq`, `source`, `dest`, `sinr_hdr_db`, `sinr_pay_db` (equalizer SINR, the value of the ACK report convention), `sinr_pay_train_db`, `sinr_pay_pilot_db`, `power_dbfs` (burst mean power), `cfo_hz`, `sfo_ppm`, `start_index`, **`end_index`** (last symbol of the burst) and **`end_t_s`** (time stamp = `t0_s` of its block + offset, minus `hw.rx_latency_s` only if the host asks; default raw), `overloaded` flag and `clip_fraction` (> 1 % = overloaded, `analysis/overload.py`), `erased_symbols`, `ic_retry` flag, `status` (ok / header / truncated) |
| `MDM_EV_BURST_ABORTED` | gap or reset during a burst | burst id, reason |
| `MDM_EV_CHANNEL_POWER` | every `channel_power_period_s` | dBFS mean over the period in the channel band (after S2), max over the 10 ms blocks, `burst_in_progress`; the input of the LBT decision in the link layer |
| `MDM_EV_OVERLOAD` | ADC clip event (1 ms blocks with > 1 % clipped samples, merged below 50 ms) | start and end index (feeds the gain control later) |
| `MDM_EV_DROPPED` | event queue was full: the **oldest not yet consumed events of the lowest kind** are dropped (Q10, decided 2026-11-15, answers page section 3; **replaced for the `BurstTransceiver` layer by reply 2026-12-17 answer 5: rings per producing thread, bulk dropped and counted when full; `threading-model.md` section 5**) | count (never silent: `push` also returns `MDM_ERR_QUEUE_FULL`) |

```c
/* ---- transmitter ------------------------------------------------------------------------- */
typedef struct mdm_tx mdm_tx;
typedef struct {
    uint32_t struct_size;
    double   sample_rate_hz;            /* FS */
    uint8_t  plain_rrc;                 /* 0: Kaiser beta KAISER_BETA (default), 1: plain RRC option */
    uint8_t  ramp_symbols;              /* SHAPING_RAMP_SYMBOLS */
    uint32_t max_burst_user_bytes;      /* sizes the scratch; the output buffer is the caller's */
    double   output_rms_dbfs;           /* scale of the output; module's 0 = the module's natural scale (Q6) */
    mdm_hw_profile hw;                  /* tx_latency_s is reported back, nothing is delayed here */
} mdm_tx_config;

mdm_status mdm_tx_create(const mdm_tx_config* cfg, mdm_tx** out);
void       mdm_tx_destroy(mdm_tx* tx);

typedef struct {
    uint8_t  type;                      /* TYPE_DATA / TYPE_ACK */
    char     source[8];                 /* callsign, space padded (every on-air frame carries it, ADR 0008) */
    uint16_t dest_hash;
    uint16_t seq;
    int8_t   mode;                      /* ladder 0..10, -1 = header only */
    uint8_t  rate;                      /* 0, 1, 2 = 28.3, 14.15, 7.075 ksym/s */
    uint16_t ack_bitmap;                /* ACK frames */
    uint8_t  sinr_code;                 /* report byte, 255 = none (sinr_code()) */
    uint8_t  flags;
    const uint8_t* user; uint32_t user_len;   /* the burst's user bytes; the module splits them equally into
                                                  codewords of at most 496 B and appends the CRC-32 (frame_payload) */
} mdm_tx_request;

/* Exact number of output samples (burst length incl. ramps, = tnc/airtime.burst_s x FS), so that the
   caller can allocate and compute the air time. */
mdm_status mdm_tx_burst_length(const mdm_tx* tx, const mdm_tx_request* rq, size_t* n_samples);
/* Build the baseband burst into out_iq (interleaved float32, capacity in samples); no allocation. */
mdm_status mdm_tx_build(mdm_tx* tx, const mdm_tx_request* rq, float* out_iq, size_t capacity, size_t* n_written);
/* The header-only ACK: the same call with type = ACK; cheap and allocation-free so it can be called from the CODEWORD event. */
```

Not in the module (link layer, `tnc/`): the aggregator, `TxExchange` / `RxAssembly`, the rate controller, the ACK decision and its timer, LBT back-off and the hardware time stamping of the TX start; the module reports what they need (`end_t_s`, `channel power`, `tx_latency_s` as given). The hardware-profile fields and who reads them:

| Field | Read by | Meaning for the module |
|---|---|---|
| `rx_latency_s` | module (optional) | subtracted from event time stamps when the host asks for corrected times |
| `tx_latency_s` | link layer | not used inside `mdm_tx_build` (it only builds samples); passed through for the scheduler |
| `exchange_overhead_s`, `ta_s`, `ack_s`, `ack_margin_s`, `min_ack_delay_s`, `blind_s`, `prep_s`, `probe_slack_s` | link layer | carried in the struct so that one profile object configures both; the DSP module does not read them (Q8) |

### 3.0 DRAFT: batch first, streaming-ready (answers page section 1; owner decision 2026-11-15; not yet reviewed by Matthias)

Status: **draft** of the planning chat for Matthias, who owns the code layout; the names are drafts. Decision of the owner: the first port ships `payload_mode` = 0 (batch, the validated path); streaming (1) later, as the replacement of **one stage**, with almost no change in the other modules. Rules:
1. **Decode per codeword, a function without hidden state:** soft values in, bytes and CRC result out. Batch calls it in a loop after the burst, streaming when a codeword is complete. Viterbi, deinterleaver, CRC and the NEON kernels are identical in both modes.
2. **Equalizer, phase and clock tracking, clock grid as `state + advance(n symbols)`:** batch calls `advance` once with all symbols of the burst, streaming in checkpoints. A unit test from the first day: the same output for any split of the input (within the stated tolerance).
3. **Parameter source (one small interface):** batch = estimates from the whole burst at its end; streaming = the growing checkpoint schedule and the optional carried clock offset (`streaming-rx-0054.md`). The stages do not know which one they have.
4. **[SUPERSEDED by task 0093: the decode worker and the `BurstTransceiver` layer, see the note at the top.] `push()` is bounded and cheap; the work is done by `process(budget)`.** Cheap stages in `push()`, the heavy decode in `process()`. Batch: the whole-burst decode is one slice (83.3 ms NEON for 7936 B, BS A3); streaming: many slices of a few ms. RX thread loop identical: push, then process until idle. The budget per call is measured after the first module (replaces Q4).
5. **Events are the same in both modes:** header event, codeword events, burst-end event. Batch delivers all codeword events at once after the decode, streaming one by one.
6. **The memory arena (16 codewords x 496 B per burst in flight) is fixed at `create()` in both modes.**

```c
/* DRAFT, not part of the stable boundary above */
/* Run at most budget_s of decode work (host monotonic time) or until idle; returns the work still pending
   (0 = idle). Never allocates. Events appear through mdm_rx_pull as before. */
mdm_status mdm_rx_process(mdm_rx* rx, double budget_s, int* pending);
/* Payload stage interface (internal, the swap point): both implementations take the symbols of one burst via advance()
   and report codewords through the same sink; the parameter source is a constructor argument. */
```

**Consequence for the ACK (goodput rule):** batch mode makes the ACK ready late (the whole burst decodes after its end; the ACK is due about 14 ms after the end of the burst). Rule chosen by the owner (2026-11-15, answers page section 4): the receiver sends the ACK **as soon as it is ready**; `min_ack_delay_s` stays only as a floor; the **sender's time-out follows from a decode-time model of the peer**. Numbers (task 0069, accepted 2026-11-17, implemented in `tnc/` by task 0071): policy A, k 1.0, m 10 ms, floor TA/2 = 7.1 ms, decode model per peer from the `h3_batch_neon` / `h3_batch_scalar` / `h3_streaming` presets (`tnc/hwprofile.py`).

**Draft additions of task 0093 (design note `design-note-receiver-ack-20261212.md` 4.7 and 5; names and form are the layer's design):** an **ACK event** per ACK sent (burst id, sequence, destination hash, bitmap, SINR code, device sample index of the data burst's end and of the ACK's start); the **operating-state setters** of the ACK (ACKs enabled, local address hashes, the primary, minimum ACK delay, header-only answered, the profile's TA), which publish a new settings snapshot that applies from the next burst; counters: ACKs sent, not wanted, not addressed to us, header-only not answered, late, dropped, request queue full.

**Event `decode_ready` (task 0071; DRAFT; informational only since task 0093):** the receive module emits one event per received burst when its last codeword is decided and the ACK content is known:
```c
/* DRAFT: event kind MDM_EV_DECODE_READY, pulled through mdm_rx_pull like the other events */
typedef struct { uint32_t burst_id; uint64_t t_device; /* sample counter of the I2S RX stream at the moment the decision was made */ } mdm_ev_decode_ready;
```
The link layer sends the ACK when this event arrives, but **not before the floor** (TA/2 after the end of the received burst, and `min_ack_delay_s` if set). Both sides log t_device minus the end of the burst for every exchange: this is the measurement of the decode-time spread (`analysis/results/ack_ready_0069/report.md` section 8). Streaming emits the same event after the tail codeword.

### 3.1 Memory (fixed at `create()`, estimate)

| Buffer | Size | Basis |
|---|---|---|
| input history for S1 / S2 / S3 | about 8 k samples | context 4096 + filter 124 + decimator 80 + median windows (section 2.2) |
| search ring | at least 8192 + history 16384 samples (the experiment's values) = 24576 x 8 B = 0.2 MB | section 2.3 |
| burst buffer (batch) | `max_burst_air_s` x FS x 8 B: 5.4 MB at 3 s; 17.6 MB at 9.7 s (7936 B, QPSK 1/2, 7.075 ksym/s) | streaming mode needs only the tracker ring |
| codeword arena + event ring | 16 x 496 B user bytes + the Viterbi scratch + `event_queue_len` x event size | small |
| TX scratch | symbols of the largest burst (about 70 k symbols at the base rate x 8 B) | the output buffer is the caller's (up to 2.2 M samples) |

### 3.2 TX start = first block (task 0073, draft)
Requirement (owner 2026-11-17: batch build accepted for now, streaming later, built with streaming in mind): **the first sample of a data burst goes out after the bits / symbols stage plus the shaping of one block, not after the shaping of the whole burst.** The measured cost of the batch build (31 ms at 64-QAM 5/6 to 128 ms at QPSK 1/2 for 7936 B, 28.3 ksym/s) is -3.7 / -0.9 kbit/s against `prep_s` 10 ms; the first-block start gives back 62-90 % of it (`analysis/results/tx_start_0073/report.md`).
Interface (implemented in task 0073 item 3b, `cpp/src/tx/burst.h`, `burst_stages.h`):
```
ErrorOr<BurstRenderState> BurstBuilder::start_burst(header, has_payload, mode, rate, user, render, BurstInfo& info);   // integer chain + symbols, all at once
ErrorOr<int32_t> render_block(BurstRenderState&, Span<std::complex<float>> out);   // next min(out.size(), remaining) samples, 0 when finished
int32_t render_remaining(const BurstRenderState&);
// batch: BurstBuilder::build_burst = start_burst + loop render_block + apply_rms_scaling; blocks joined == batch, bit for bit (tests)
```
* The caller (the TX path, not the modem core) pulls block after block into the rate adapter / I2S writer; the block size is its choice (1024 samples = 4.5 ms of air at 226.4 kS/s, shaping 0.2 ms on the board). Shaping runs at 0.05-0.06 of real time, so the writer never starves after the first block; a pull budget and a low-water mark belong to the TX thread design (`threading-model.md`), not to this module.
* One burst in flight per builder; the state views the builder's buffers. Nothing in the module reads a clock or allocates after `create()`.
* Not available block by block: the RMS scaling option (needs the whole burst); a streaming TX uses the natural scale or a gain given by the caller (open for C4).
* Open: the bits / symbols part is 8.6-11.7 ms for 7936 B (not 1-2 ms): a per-codeword production of symbols (start after about one codeword of 496 B) would bring the residual loss from about 1.1 to about 0.1 kbit/s at 64-QAM 5/6, 7936 B; it needs a per-codeword `payload_segment_symbols` (pilot positions and amplitude are per segment). Not designed.
* For C4 (`docs/hardware/two-board-link-test-plan.md`): measure the time from the host call to the first sample at the I2S pin with a block start, per mode.

## 4. Open questions for the colleague

* **Q1. Streaming payload stage.** Is a causal / limited-look-ahead payload tracker (section 2.4 a-c) acceptable, with a Python model validated against the reference first, or does the colleague prefer to keep the batch stage and meet the 14 ms ACK window by a faster decode of the last codeword only? Which of the whole-burst estimates (sample clock, equalizer retrain, window choice) may be frozen after how many pilots?
* **Q2. Front end.** **Decided 2026-11-15 (answers page section 3; decision sheet Q2 and 11): the host layer does the channel shift, the DC removal and the resampling (rate adapter at the I/O boundary); the module takes 226.4 kS/s complex baseband near 0 Hz** and does blanker, channel filter and the rest. `channel_offset_hz` is removed from `mdm_rx_config`. *Superseded proposal (history):* the module takes raw device-rate samples plus `channel_offset_hz` and does blanker, shift, DC removal and filter itself. The open point of the Python DC removal (0.1 s block mean anchored at the stream start, a running mean is a deviation) moves to the host layer.
* **Q3. Instances vs the singleton of style guide section 7.** The binding keeps a table of instances (receiver and transmitter per radio, possibly two radios) instead of one instance slot; is that acceptable?
* **Q4. Threading and deadlines.** **[SUPERSEDED by task 0093: the decode worker (`threading-model.md` 2c) and the `BurstTransceiver` layer; the text below is the record.]** Does `push()` process synchronously (the host thread blocks for the decode, simplest), or are worker threads created at `create()` (`MODEM_JOBS`-like, 2 of 4 cores at most, `performance-budget.md`) with `push()` returning at once? What is the maximum time `push()` may take for one block of 10 ms? The binding releases the GIL either way.
  **Update 2026-11-15 (answers page section 1 rule 4 and section 2 row 2):** the question "maximum time of `push()`" is replaced by a **budget per `process()` call**, measured after the first module (BS A3 gives only means); `push()` is bounded and cheap. An instance owns no thread and takes no lock (proposed wording for porting guide 7.3 is Matthias's).
* **Q5. Event payload ownership.** Pointers valid until the next `pull` / `push` (zero copy, shown above) or copy into a caller buffer? Fixed codeword arena of 16 x 496 B per burst in flight is proposed.
* **Q6. Sample format and scale.** Float32 interleaved at 226.4 kS/s with full scale 1.0 is assumed (overload count and dBFS need the full scale). The RTL-SDR gives 8-bit, the Lime and the final hardware 12 to 16 bit: converts the host or the module (`int16` / `uint8` entry points)? The TX output scale: natural scale (equal mean power per segment) or `rms_dbfs`?
* **Q7. Time and gaps.** Absolute `int64` sample index plus the host time of each block (`t0_s`), a `discontinuity` flag on dropped samples: sufficient for the ACK timer and the end-of-burst stamp? Who corrects for the device latency (`rx_latency_s`)?
* **Q8. Hardware profile.** Is the whole `HwProfile` struct a `create()` parameter of both objects although the DSP module reads at most `rx_latency_s`, or does the profile live only in the link layer? (`docs/tnc-design.md` section 17 says the module contains no timing literal.)
* **Q9. Who owns the ACK.** The TNC (`radio_ack.py`) decides and times the ACK from the codeword events (this draft), or the module sends it autonomously (the owner's original wording "the modem sends the header-only ACK", tnc-design 6 item 8)? The first needs the TNC loop to react within about 14 ms of the last codeword event; hard real time on the host.
* **Q10. Event rate and overflow.** **Decided 2026-11-15 (answers page section 3):** the queue is bounded; when the host does not pull, the **oldest not yet consumed events of the lowest kind are dropped and counted** (`threading-model.md` section 5: bursts decoded for nobody are worth less than the next ACK decision). *Superseded (history):* "drop the newest" (this text and decision sheet Q10). Queue length: still a `create()` parameter (`event_queue_len`). *Changed 2026-12-17 (reply answer 5): for the layer, rings per producing thread with a critical and a bulk class, bulk dropped and counted; Python sees one poll and one wait call (style guide 7.3).*
* **Q11. Several simultaneous candidates.** `max_candidates` = 1 reproduces the Python (`busy` rule: no burst starts inside a burst); are overlapping bursts in scope (the readiness audit lists the double-burst case as a gap)?
* **Q12. Where the codeword split and the CRC-32 live on TX.** The draft passes the burst's user bytes and the module splits and adds the CRC (`frame_payload`); alternative: the TNC passes prepared codewords. The Python split is the equal split of `codeword_sizes`; the TNC's offset field per codeword is opaque to the module except bit 15 of codeword 0 (receiver ACK rule, tnc-design 6a item 4), which stays in the link layer.

* **Q13 (update 47). Clock-offset table for the causal receiver. Decided 2026-11-15 (answers page section 2 row 15 and section 3): NOT in the first port (batch has no carried clock offset); for streaming: a fixed table of 16 entries inside the instance (one per link: hash of the source callsign, 8 estimates or the running mean and a count, last-use time; oldest entry replaced; no dynamic memory), expiry 300 s since last use (30 s for mobile stations); reset by `create()`.** Streaming only; the default stays `grow` (decision sheet 8). Background (unchanged): the streaming payload stage uses the growing checkpoint schedule (256 / 512 / 1024 / 2048 pilots) plus the sample-clock offset carried from earlier bursts of the same link (`streaming-rx-0054.md` sections 8a, 8b; carried is not yet the default: the 0.25 dB criterion fails in one Rayleigh 13.4 Hz cell, +0.56 dB). *Superseded proposal (history):* about 32 entries; the open size / expiry question.

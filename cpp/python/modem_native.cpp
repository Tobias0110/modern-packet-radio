// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The Python binding of the BurstTransceiver layer (task 0096 B; style guide 7.3): the module `modem_native` with the type `BurstTransceiver`, which wraps ONE C++
// object. Raw CPython C API, no binding library. Inputs arrive through the buffer protocol, outputs are copied into new Python objects; everything that comes
// from Python is checked HERE before the C++ is called (a violation is a ValueError; an Error of the C++ is a RuntimeError with its text and code), so that
// Python can never reach an abort of the module. One instance refuses a second concurrent call (busy flag); the GIL is released around the long calls.
// Time stamps are plain 64-bit device sample positions (Python int). Events: ONE poll call and ONE wait call (the rings, classes and merging stay inside).
//
// BurstTransceiver(mode="step" | "worker", device_rate=150000, block=1024, scan_ms=10.0, v3b=<library default>, dc_remove=<default>, dc_fit=<default>, y_cap=0 (derived),
//                  compact=True, decode_waiting=2, answer_table_capacity=16, ack_queue_depth=8, tx_job_depth=4, event_critical_capacity=256,
//                  event_bulk_capacity=256, rx_ring_seconds=0.5, front_end_log=64,
//                  worker mode (task 0097 C): placement="none" | "product" | {"io": P, "tx": P, "decode": P, "rx": P} with P = (core, "inherit" | "other" | "fifo", priority)
//                  or None (= inherit; a missing key is inherit), lock_memory=False (mlockall at start; overrides the placement's), backend="file" | "alsa" (worker; "none" for step),
//                  rx_file="" (complex64 raw at the device rate; "" = silence), tx_file="" ("" = discarded), io_realtime=False (pace at the device rate), io_loop=False,
//                  idle_sleep_us=200, tx_dc_i=0.0, tx_dc_q=0.0 (task 0097 E.4: the SX1255 TX LO correction, FS per component, |c| <= 0.9, added to every TX sample that goes out;
//                  worker mode only), tx_scale=0.0 (any mode: the one constant every burst is multiplied by, task 0098 G; 0 = derived from the offset: (0.98 - max|c|) / 0.48, none without an offset), ALSA (task 0097 G.1; only where the build found <alsa/asoundlib.h>, else backend="alsa" is a RuntimeError at construction):
//                  capture_device, playback_device (ALSA names), alsa_rate (the rate asked of ALSA: the dummy rate of the slave overlay), alsa_period=128, alsa_buffer=0 (20 ms),
//                  slot_order="iq" | "qi", phase_check="none" | "marker", alsa_warm_up=False, start_timeout_ms=10000,
//                  HAT front end (task 0097 E.1; worker mode only; create() OPENS the devices): hat=False, spi_dev="" (e.g. "/dev/spidev0.0"), gpiochip="" (e.g. "/dev/gpiochip0", needed
//                  with use_pa), allow_tx=False (the TX bits of the chip's mode register: a hat without allow_tx is a ValueError), use_pa=False (GPIO22 / 23 PA control; the PA lines
//                  stay untouched without it; pa_fitted follows use_pa and a pa_fitted that differs is a ValueError); leads and tail as below,
//                  step 2 (task 0097 D): mark_own_tx=True, own_tx_dc_exclude=True, own_mark_depth=8, received_ack_depth=8, pa_fitted=False, driver_lead=0, pa_lead=0, tail=0 (device samples))
//   worker mode: start() (four threads; an operating system refusal is RuntimeError), stop() (idempotent), state() -> "CREATED" | "RUNNING" | "STOPPED", drained() -> bool
//     (file stream ended and everything processed), wait_events(timeout_s) with the GIL released. A step-mode object refuses start() / stop(), a worker-mode object refuses
//     step_push_rx / step_pull_tx / step_skip_tx / step_set_decode_latency, front_end_log() while running (RuntimeError, checked here); after stop() set_* and submit_burst
//     are refused (RuntimeError), polling and counters() still work.
//   operating state (each returns the generation of the new Settings):
//     set_local_calls(primary, aux=())   a call is (address_hash, base: bytes up to 8 ASCII, ssid_code)
//     set_acks_enabled(bool)  set_min_ack_delay(samples)  set_answer_header_only(bool)
//     set_hardware_profile(ta, ack_duration, answer_expiry, c0=0.0, c1=0.0, c2=(0.0, 0.0, 0.0), streaming=False, k=0.0, margin=0, tx_output_latency=0)   (all times in device samples)
//   calls: submit_burst(type, source, dest, seq, ack, sinr, src_ssid, has_payload, mode, rate, user, start) -> (status, id, core_samples, device_samples)
//          submit_exchange(...submit_burst's fields..., sender, ack_requested, retry_max, codeword_bytes, probe_slack, after_id, max_lateness) -> the same; transmission_log(first=0)
//          step_push_rx(samples: complex64 buffer)   step_pull_tx(count) -> bytes (complex64)   step_skip_tx(position)   step_set_decode_latency(samples)
//          device_counter()   tx_position()   poll_events(max=256) -> list of tuples   wait_events(timeout_s) -> bool   counters() -> dict   front_end_log() -> list
//   attributes: block, up, down (the RX adapter's L / M), device_rate, mode
// Event tuples (first fields: kind, producer index, sample):
//   ("burst", p, done, status, header_ok, type, mode, rate, sinr, src_ssid, n_codewords, dest, seq, ack, length, source, cw_bits, start, end, sinr_pay_db,
//    sinr_hdr_db, sinr_pilot_db, cfo_hz, sfo_ppm, n_erased, user)       start / end: the RX chain's core-rate stream positions (end -1: unknown); status: DemodStatus index
//   ("ack", p, ack_start, decision, ack_dest, seq, bitmap, sinr_code, burst_end, ack_end, late, planned_start, moved_late, ready, decided)                     decision: AckStatus index
//   ("exchange", p, sample, job_id, status, cancel, transmissions, confirmed_mask, sinr_code, late_acks, first_start, last_end, free_at)   status: ExchangeStatus index, cancel: ExchangeCancel index
//   ("settings", p, valid_from, generation)   ("error", p, sample, code, origin, value)   ("status", p, sample, code, value)
//   ("lost", p, first, lost_producer, count, last)
//   ("stream_fault", p, sample, fault, phase, lost_frames, restarts)   fault: StreamFault index (0 capture xrun, 1 playback xrun, 2 suspended, 3 clock loss), phase: SlotPhase index
#define PY_SSIZE_T_CLEAN   // the "#" formats take Py_ssize_t (required before Python 3.13)
#include <Python.h>

#include <cmath>
#include <complex>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <new>
#include <utility>

#include "base/closed_types.h"
#include "base/error_or.h"
#include "base/string.h"
#include "exchange/ack_decision.h"
#include "exchange/settings.h"
#include "frame/header.h"
#include "modem_constants.h"
#include "rx/demodulator.h"
#include "transceiver/alsa_os.h"
#include "transceiver/burst_transceiver.h"
#include "transceiver/sample_io.h"
#include "transceiver/worker_threads.h"

using namespace modem;

namespace {

typedef std::complex<float> Cf;

constexpr int64_t MAX_PULL = int64_t{1} << 26;
constexpr int32_t DEMOD_STATUS_COUNT = 12;
constexpr int32_t TOP_MODE = 10;

struct TransceiverObject {
    PyObject_HEAD
    BurstTransceiver* impl;
    bool busy;
};

// ---------------------------------------------------------------- helpers

PyObject* error_to_python(const Error& error) {
    const String text = error.message();
    PyErr_Format(PyExc_RuntimeError, "%s (%s)", text.chars(), error_code_name(error.code()));
    return nullptr;
}

PyObject* value_error(const char* text) {
    PyErr_SetString(PyExc_ValueError, text);
    return nullptr;
}

// A guard for the busy flag: a second concurrent call raises RuntimeError.
struct BusyGuard {
    TransceiverObject* self;
    bool taken;
    explicit BusyGuard(TransceiverObject* s) : self(s), taken(false) {
        if (self->busy) {
            PyErr_SetString(PyExc_RuntimeError, "BurstTransceiver: a second concurrent call");
            return;
        }
        self->busy = true;
        taken = true;
    }
    ~BusyGuard() {
        if (taken)
            self->busy = false;
    }
};

BurstTransceiver* impl_of(TransceiverObject* self) {
    if (self->impl == nullptr)
        PyErr_SetString(PyExc_RuntimeError, "BurstTransceiver: not initialised");
    return self->impl;
}

bool get_int(PyObject* o, int64_t lo, int64_t hi, const char* name, int64_t& out) {
    if (!PyLong_Check(o) || PyBool_Check(o)) {
        PyErr_Format(PyExc_ValueError, "%s must be an int", name);
        return false;
    }
    int overflow = 0;
    const long long v = PyLong_AsLongLongAndOverflow(o, &overflow);
    if (overflow != 0 || v < lo || v > hi) {
        PyErr_Format(PyExc_ValueError, "%s must be in %lld .. %lld", name, static_cast<long long>(lo), static_cast<long long>(hi));
        return false;
    }
    out = v;
    return true;
}

bool get_bool(PyObject* o, const char* name, bool& out) {
    if (!PyBool_Check(o)) {
        PyErr_Format(PyExc_ValueError, "%s must be a bool", name);
        return false;
    }
    out = o == Py_True;
    return true;
}

bool get_float(PyObject* o, double lo, double hi, const char* name, double& out) {
    const double v = PyFloat_AsDouble(o);
    if (v == -1.0 && PyErr_Occurred()) {
        PyErr_Format(PyExc_ValueError, "%s must be a number", name);
        return false;
    }
    if (!std::isfinite(v) || v < lo || v > hi) {
        char text[160];
        snprintf(text, sizeof text, "%s must be finite and in %g .. %g", name, lo, hi);   // PyErr_Format has no %g
        PyErr_SetString(PyExc_ValueError, text);
        return false;
    }
    out = v;
    return true;
}

// the call text as the source field: upper case, space padded, ASCII only (Header.pack)
bool make_callsign(PyObject* o, const char* name, Callsign& out) {
    if (!PyBytes_Check(o) || PyBytes_GET_SIZE(o) > CALLSIGN_FIELD_LEN) {
        PyErr_Format(PyExc_ValueError, "%s must be bytes of at most %d characters", name, static_cast<int>(CALLSIGN_FIELD_LEN));
        return false;
    }
    const char* p = PyBytes_AS_STRING(o);
    const Py_ssize_t n = PyBytes_GET_SIZE(o);
    for (int32_t i = 0; i < CALLSIGN_FIELD_LEN; i++) {
        uint8_t c = i < n ? static_cast<uint8_t>(p[i]) : static_cast<uint8_t>(' ');
        if (c > 0x7F) {
            PyErr_Format(PyExc_ValueError, "%s must be ASCII", name);
            return false;
        }
        if (c >= 'a' && c <= 'z')
            c = static_cast<uint8_t>(c - 'a' + 'A');
        out.bytes[i] = c;
    }
    return true;
}

bool make_local_call(PyObject* o, LocalCall& out) {
    if (!PyTuple_Check(o) || PyTuple_GET_SIZE(o) != 3) {
        PyErr_SetString(PyExc_ValueError, "a local call is (address_hash, base, ssid_code)");
        return false;
    }
    int64_t hash = 0, ssid = 0;
    if (!get_int(PyTuple_GET_ITEM(o, 0), 0, 0xFFFE, "address_hash", hash) || !make_callsign(PyTuple_GET_ITEM(o, 1), "base", out.base) ||
        !get_int(PyTuple_GET_ITEM(o, 2), 0, MAX_SSID_CODE, "ssid_code", ssid))
        return false;
    out.address_hash = AddressHash(static_cast<uint16_t>(hash));
    out.ssid_code = SsidCode(static_cast<uint8_t>(ssid));
    return true;
}

// ---------------------------------------------------------------- object

PyObject* Transceiver_new(PyTypeObject* type, PyObject*, PyObject*) {
    auto* self = reinterpret_cast<TransceiverObject*>(type->tp_alloc(type, 0));
    if (self != nullptr) {
        self->impl = nullptr;
        self->busy = false;
    }
    return reinterpret_cast<PyObject*>(self);
}

bool worker_only(TransceiverObject* self, BurstTransceiver* t, const char* what) {
    (void)self;
    if (t->config().mode != TransceiverMode::WORKER) {
        PyErr_Format(PyExc_RuntimeError, "BurstTransceiver: %s needs a worker-mode object", what);
        return false;
    }
    return true;
}

bool step_only(BurstTransceiver* t, const char* what) {
    if (t->config().mode != TransceiverMode::STEP) {
        PyErr_Format(PyExc_RuntimeError, "BurstTransceiver: %s needs a step-mode object", what);
        return false;
    }
    return true;
}

bool get_text(PyObject* o, const char* name, const char*& out) {
    if (!PyUnicode_Check(o)) {
        PyErr_Format(PyExc_ValueError, "%s must be a str", name);
        return false;
    }
    out = PyUnicode_AsUTF8(o);
    return out != nullptr;
}

bool parse_thread_placement(PyObject* o, const char* name, ThreadPlacement& out) {
    out = ThreadPlacement();
    if (o == Py_None)
        return true;
    if (!PyTuple_Check(o) || PyTuple_GET_SIZE(o) != 3) {
        PyErr_Format(PyExc_ValueError, "placement[%s] must be None or (core, class, priority)", name);
        return false;
    }
    int64_t core = 0, priority = 0;
    const char* cls = nullptr;
    if (!get_int(PyTuple_GET_ITEM(o, 0), -1, 1023, "placement core", core) || !get_text(PyTuple_GET_ITEM(o, 1), "placement class", cls) ||
        !get_int(PyTuple_GET_ITEM(o, 2), 0, 99, "placement priority", priority))
        return false;
    if (strcmp(cls, "inherit") == 0)
        out.cls = ThreadClass::INHERIT;
    else if (strcmp(cls, "other") == 0)
        out.cls = ThreadClass::OTHER;
    else if (strcmp(cls, "fifo") == 0)
        out.cls = ThreadClass::FIFO;
    else {
        PyErr_SetString(PyExc_ValueError, "placement class must be \"inherit\", \"other\" or \"fifo\"");
        return false;
    }
    out.core = static_cast<int32_t>(core);
    out.priority = static_cast<int32_t>(priority);
    return true;
}

bool parse_placement(PyObject* o, WorkerPlacement& out) {
    if (PyUnicode_Check(o)) {
        const char* text = PyUnicode_AsUTF8(o);
        if (text != nullptr && strcmp(text, "none") == 0) {
            out = placement_none();
            return true;
        }
        if (text != nullptr && strcmp(text, "product") == 0) {
            out = placement_product();
            return true;
        }
        PyErr_SetString(PyExc_ValueError, "placement must be \"none\", \"product\" or a dict of the four threads");
        return false;
    }
    if (!PyDict_Check(o)) {
        PyErr_SetString(PyExc_ValueError, "placement must be \"none\", \"product\" or a dict of the four threads");
        return false;
    }
    out = placement_none();
    PyObject *key, *value;
    Py_ssize_t pos = 0;
    while (PyDict_Next(o, &pos, &key, &value)) {
        const char* k = PyUnicode_Check(key) ? PyUnicode_AsUTF8(key) : nullptr;
        if (k == nullptr) {
            PyErr_SetString(PyExc_ValueError, "placement keys are strings");
            return false;
        }
        ThreadPlacement* target = strcmp(k, "io") == 0 ? &out.io : strcmp(k, "tx") == 0 ? &out.tx : strcmp(k, "decode") == 0 ? &out.decode : strcmp(k, "rx") == 0 ? &out.rx : nullptr;
        if (target == nullptr) {
            PyErr_Format(PyExc_ValueError, "placement: unknown thread %s (io, tx, decode, rx)", k);
            return false;
        }
        if (!parse_thread_placement(value, k, *target))
            return false;
    }
    return true;
}

void Transceiver_dealloc(PyObject* o) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    delete self->impl;
    Py_TYPE(o)->tp_free(o);
}

int Transceiver_init(PyObject* o, PyObject* args, PyObject* kwargs) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    if (self->impl != nullptr) {
        PyErr_SetString(PyExc_RuntimeError, "BurstTransceiver: already initialised");
        return -1;
    }
    if (PyTuple_GET_SIZE(args) != 0) {
        PyErr_SetString(PyExc_TypeError, "BurstTransceiver takes keyword arguments only");
        return -1;
    }
    TransceiverConfig cfg;
    cfg.hat.use_pa = false;   // HatFrontEndConfig's default is the product's PA control; a Python caller asks for it
    bool backend_given = false, placement_given = false, lock_given = false, lock_value = false, worker_args = false;
    bool hat = false, hat_args = false, pa_fitted_given = false;
    WorkerPlacement placement = placement_none();
    if (kwargs != nullptr) {
        PyObject *key, *value;
        Py_ssize_t pos = 0;
        while (PyDict_Next(kwargs, &pos, &key, &value)) {
            const char* k = PyUnicode_AsUTF8(key);
            if (k == nullptr)
                return -1;
            int64_t v = 0;
            double d = 0.0;
            bool b = false;
            bool ok = true;
            if (strcmp(k, "mode") == 0) {
                const char* m = PyUnicode_Check(value) ? PyUnicode_AsUTF8(value) : nullptr;
                if (m == nullptr || (strcmp(m, "step") != 0 && strcmp(m, "worker") != 0)) {
                    PyErr_SetString(PyExc_ValueError, "mode must be \"step\" or \"worker\"");
                    return -1;
                }
                cfg.mode = strcmp(m, "worker") == 0 ? TransceiverMode::WORKER : TransceiverMode::STEP;
            } else if (strcmp(k, "device_rate") == 0) {
                ok = get_int(value, 0, 1000000, k, v);
                if (ok && v != 150000 && v != 192000 && v != 200000) {
                    PyErr_SetString(PyExc_ValueError, "device_rate must be 150000, 192000 or 200000");
                    return -1;
                }
                cfg.rx.device_rate = static_cast<int32_t>(v);
            } else if (strcmp(k, "block") == 0) {
                ok = get_int(value, 64, 16384, k, v);
                cfg.rx.block = static_cast<int32_t>(v);
            } else if (strcmp(k, "scan_ms") == 0) {
                ok = get_float(value, 1.0, 100.0, k, d);
                cfg.rx.scan_ms = d;
            } else if (strcmp(k, "v3b") == 0) {
                ok = get_bool(value, k, b);
                cfg.rx.v3b = b;
            } else if (strcmp(k, "dc_remove") == 0) {
                ok = get_bool(value, k, b);
                cfg.rx.dc_remove = b;
            } else if (strcmp(k, "dc_fit") == 0) {
                ok = get_bool(value, k, b);
                cfg.rx.dc_fit = b;
            } else if (strcmp(k, "y_cap") == 0) {
                ok = get_int(value, 0, int64_t{1} << 26, k, v);   // 0 = derived from the configuration (task 0097 B)
                if (ok && v != 0 && v < (int64_t{1} << 18)) {
                    PyErr_SetString(PyExc_ValueError, "y_cap: 0 (derived) or at least 262144");
                    ok = false;
                }
                cfg.y_cap = v;
            } else if (strcmp(k, "compact") == 0) {
                ok = get_bool(value, k, b);
                cfg.rx.compact = b;
            } else if (strcmp(k, "decode_waiting") == 0) {
                ok = get_int(value, 1, BURST_QUEUE_MAX_WAITING, k, v);
                cfg.decode_waiting = static_cast<int32_t>(v);
            } else if (strcmp(k, "answer_table_capacity") == 0) {
                ok = get_int(value, 4, ANSWER_TABLE_MAX_CAPACITY, k, v);
                cfg.answer_table_capacity = static_cast<int32_t>(v);
            } else if (strcmp(k, "ack_queue_depth") == 0) {
                ok = get_int(value, 1, 1024, k, v);
                cfg.ack_queue_depth = static_cast<int32_t>(v);
            } else if (strcmp(k, "tx_job_depth") == 0) {
                ok = get_int(value, 1, 64, k, v);
                cfg.tx_job_depth = static_cast<int32_t>(v);
            } else if (strcmp(k, "event_critical_capacity") == 0) {
                ok = get_int(value, 4, 65536, k, v);
                cfg.event_critical_capacity = static_cast<int32_t>(v);
            } else if (strcmp(k, "event_bulk_capacity") == 0) {
                ok = get_int(value, 4, 65536, k, v);
                cfg.event_bulk_capacity = static_cast<int32_t>(v);
            } else if (strcmp(k, "rx_ring_seconds") == 0) {
                ok = get_float(value, 0.5, 30.0, k, d);
                cfg.rx_ring_seconds = d;
            } else if (strcmp(k, "front_end_log") == 0) {
                ok = get_int(value, 1, 4096, k, v);
                cfg.front_end_log = static_cast<int32_t>(v);
            } else if (strcmp(k, "mark_own_tx") == 0) {
                ok = get_bool(value, k, b);
                cfg.mark_own_tx = b;
            } else if (strcmp(k, "own_tx_dc_exclude") == 0) {
                ok = get_bool(value, k, b);
                cfg.rx.own_tx_dc_exclude = b;
            } else if (strcmp(k, "pa_fitted") == 0) {
                ok = get_bool(value, k, b);
                cfg.pa_fitted = b;
                pa_fitted_given = true;
            } else if (strcmp(k, "hat") == 0) {
                ok = get_bool(value, k, hat);
            } else if (strcmp(k, "allow_tx") == 0) {
                ok = get_bool(value, k, b);
                cfg.hat.allow_tx = b;
                hat_args = true;
            } else if (strcmp(k, "use_pa") == 0) {
                ok = get_bool(value, k, b);
                cfg.hat.use_pa = b;
                hat_args = true;
            } else if (strcmp(k, "spi_dev") == 0 || strcmp(k, "gpiochip") == 0) {
                const char* text = nullptr;
                ok = get_text(value, k, text);
                if (ok && !set_io_path(k[0] == 's' ? cfg.hat.spi_path : cfg.hat.gpio_path, text)) {
                    PyErr_Format(PyExc_ValueError, "%s is longer than %d characters", k, IO_PATH_MAX - 1);
                    ok = false;
                }
                hat_args = true;
            } else if (strcmp(k, "own_mark_depth") == 0) {
                ok = get_int(value, 1, 1024, k, v);
                cfg.own_mark_depth = static_cast<int32_t>(v);
            } else if (strcmp(k, "received_ack_depth") == 0) {
                ok = get_int(value, 1, 1024, k, v);
                cfg.received_ack_depth = static_cast<int32_t>(v);
            } else if (strcmp(k, "driver_lead") == 0 || strcmp(k, "pa_lead") == 0 || strcmp(k, "tail") == 0) {
                ok = get_int(value, 0, int64_t{1} << 30, k, v);   // device samples
                if (ok) {
                    if (k[0] == 'd')
                        cfg.driver_lead = DeviceSampleCount(v);
                    else if (k[0] == 'p')
                        cfg.pa_lead = DeviceSampleCount(v);
                    else
                        cfg.tail = DeviceSampleCount(v);
                }
            } else if (strcmp(k, "placement") == 0) {
                ok = parse_placement(value, placement);
                placement_given = true;
                worker_args = true;
            } else if (strcmp(k, "lock_memory") == 0) {
                ok = get_bool(value, k, lock_value);
                lock_given = true;
                worker_args = true;
            } else if (strcmp(k, "backend") == 0) {
                const char* text = nullptr;
                ok = get_text(value, k, text);
                if (ok && strcmp(text, "file") == 0)
                    cfg.io_backend = IoBackend::FILE;
                else if (ok && strcmp(text, "alsa") == 0)
                    cfg.io_backend = IoBackend::ALSA;
                else if (ok && strcmp(text, "none") == 0)
                    cfg.io_backend = IoBackend::NONE;
                else if (ok) {
                    PyErr_SetString(PyExc_ValueError, "backend must be \"file\", \"alsa\" or \"none\"");
                    ok = false;
                }
                backend_given = true;
            } else if (strcmp(k, "capture_device") == 0 || strcmp(k, "playback_device") == 0) {
                const char* text = nullptr;
                ok = get_text(value, k, text);
                if (ok && strlen(text) >= static_cast<size_t>(ALSA_NAME_MAX)) {
                    PyErr_Format(PyExc_ValueError, "%s is longer than %d characters", k, ALSA_NAME_MAX - 1);
                    ok = false;
                } else if (ok) {
                    char* dest = k[0] == 'c' ? cfg.io_alsa.capture_device : cfg.io_alsa.playback_device;
                    memcpy(dest, text, strlen(text) + 1);
                }
                worker_args = true;
            } else if (strcmp(k, "alsa_rate") == 0 || strcmp(k, "alsa_period") == 0 || strcmp(k, "alsa_buffer") == 0 || strcmp(k, "start_timeout_ms") == 0) {
                ok = get_int(value, k[5] == 'b' ? 0 : 1, 10000000, k, v);
                if (ok) {
                    if (k[0] == 's')
                        cfg.io_start_timeout_ms = static_cast<int32_t>(v);
                    else if (k[5] == 'r')
                        cfg.io_alsa.alsa_rate = static_cast<int32_t>(v);
                    else if (k[5] == 'p')
                        cfg.io_alsa.period_frames = static_cast<int32_t>(v);
                    else
                        cfg.io_alsa.buffer_frames = static_cast<int32_t>(v);
                }
                worker_args = true;
            } else if (strcmp(k, "slot_order") == 0 || strcmp(k, "phase_check") == 0) {
                const char* text = nullptr;
                ok = get_text(value, k, text);
                if (ok && k[0] == 's' && (strcmp(text, "iq") == 0 || strcmp(text, "qi") == 0))
                    cfg.io_alsa.order = text[0] == 'i' ? SlotOrder::I_FIRST : SlotOrder::Q_FIRST;
                else if (ok && k[0] == 'p' && (strcmp(text, "none") == 0 || strcmp(text, "marker") == 0))
                    cfg.io_alsa.phase_check = text[0] == 'n' ? SlotPhaseCheck::NOT_CHECKED : SlotPhaseCheck::MARKER_LOOPBACK;
                else if (ok) {
                    PyErr_Format(PyExc_ValueError, k[0] == 's' ? "slot_order must be \"iq\" or \"qi\"" : "phase_check must be \"none\" or \"marker\"");
                    ok = false;
                }
                worker_args = true;
            } else if (strcmp(k, "alsa_warm_up") == 0) {
                ok = get_bool(value, k, b);
                cfg.io_alsa.warm_up = b;
                worker_args = true;
            } else if (strcmp(k, "rx_file") == 0 || strcmp(k, "tx_file") == 0) {
                const char* text = nullptr;
                ok = get_text(value, k, text);
                if (ok && !set_io_path(k[0] == 'r' ? cfg.io_rx_path : cfg.io_tx_path, text)) {
                    PyErr_Format(PyExc_ValueError, "%s is longer than %d characters", k, IO_PATH_MAX - 1);
                    ok = false;
                }
                worker_args = true;
            } else if (strcmp(k, "io_realtime") == 0) {
                ok = get_bool(value, k, b);
                cfg.io_realtime = b;
                worker_args = true;
            } else if (strcmp(k, "io_loop") == 0) {
                ok = get_bool(value, k, b);
                cfg.io_loop = b;
                worker_args = true;
            } else if (strcmp(k, "tx_dc_i") == 0 || strcmp(k, "tx_dc_q") == 0) {
                ok = get_float(value, -0.9, 0.9, k, d);   // the calibration document: a correction outside 0.9 FS is not written
                (k[6] == 'i' ? cfg.tx_dc_i : cfg.tx_dc_q) = static_cast<float>(d);
                worker_args = true;
            } else if (strcmp(k, "tx_scale") == 0) {
                ok = get_float(value, 0.0, 100.0, k, d);
                cfg.tx_scale = static_cast<float>(d);
            } else if (strcmp(k, "io_tx_lead") == 0) {
                ok = get_int(value, 0, 1000000, k, v);   // FILE back end: the modelled playback latency in device samples (task 0098 B tests; ALSA derives its own)
                cfg.io_tx_lead = static_cast<int32_t>(v);
                worker_args = true;
            } else if (strcmp(k, "idle_sleep_us") == 0) {
                ok = get_int(value, 1, 100000, k, v);
                cfg.idle_sleep_us = static_cast<int32_t>(v);
                worker_args = true;
            } else {
                PyErr_Format(PyExc_TypeError, "BurstTransceiver: unknown argument %s", k);
                return -1;
            }
            if (!ok)
                return -1;
        }
    }
    if (hat) {
        if (cfg.mode != TransceiverMode::WORKER) {
            PyErr_SetString(PyExc_ValueError, "hat=True belongs to worker mode");
            return -1;
        }
        if (!cfg.hat.allow_tx) {
            PyErr_SetString(PyExc_ValueError, "hat=True writes the TX bits of the chip's mode register: allow_tx=True is required");
            return -1;
        }
        if (cfg.hat.spi_path[0] == 0 || (cfg.hat.use_pa && cfg.hat.gpio_path[0] == 0)) {
            PyErr_SetString(PyExc_ValueError, "hat=True needs spi_dev (and gpiochip with use_pa)");
            return -1;
        }
        if (pa_fitted_given && cfg.pa_fitted != cfg.hat.use_pa) {
            PyErr_SetString(PyExc_ValueError, "pa_fitted must equal use_pa when hat=True (or be left out)");
            return -1;
        }
        cfg.pa_fitted = cfg.hat.use_pa;
        cfg.front_end_backend = FrontEndBackend::HAT;   // the real operating-system table (front_end_os all null)
    } else if (hat_args) {
        PyErr_SetString(PyExc_ValueError, "allow_tx, use_pa, spi_dev and gpiochip belong to hat=True");
        return -1;
    }
    if (cfg.mode == TransceiverMode::STEP && (worker_args || (backend_given && cfg.io_backend != IoBackend::NONE))) {
        PyErr_SetString(PyExc_ValueError, "placement, lock_memory, rx_file, tx_file, io_realtime, io_loop, idle_sleep_us, backend=\"file\" / \"alsa\", capture_device, playback_device, alsa_*, slot_order, phase_check and start_timeout_ms belong to worker mode");
        return -1;
    }
    if (cfg.mode == TransceiverMode::WORKER) {
        if (!backend_given)
            cfg.io_backend = IoBackend::FILE;   // the only back end of this version for a worker (an empty rx_file is silence)
        if (cfg.io_backend != IoBackend::FILE && cfg.io_backend != IoBackend::ALSA) {
            PyErr_SetString(PyExc_ValueError, "worker mode needs backend=\"file\" or \"alsa\"");
            return -1;
        }
        if (cfg.io_backend == IoBackend::ALSA) {
            if (cfg.io_alsa.capture_device[0] == 0 || cfg.io_alsa.playback_device[0] == 0 || cfg.io_alsa.alsa_rate < 1) {
                PyErr_SetString(PyExc_ValueError, "backend=\"alsa\" needs capture_device, playback_device and alsa_rate");
                return -1;
            }
#ifdef MODEM_HAVE_ALSA
            cfg.io_alsa.os = alsa_os_real();   // the product's table; the build that has no ALSA headers has no table and refuses the back end here
#else
            PyErr_SetString(PyExc_RuntimeError, "backend=\"alsa\": this build of modem_native has no ALSA (the build found no <alsa/asoundlib.h>)");
            return -1;
#endif
        }
        (void)placement_given;
        if (lock_given)
            placement.lock_memory = lock_value;
        cfg.placement = placement;
        auto checked = check_placement(cfg.placement);
        if (checked.is_error()) {
            const String text = checked.error().message();
            PyErr_SetString(PyExc_ValueError, text.chars());
            return -1;
        }
    }
    auto created = BurstTransceiver::create(cfg);
    if (created.is_error()) {
        error_to_python(created.error());
        return -1;
    }
    self->impl = new (std::nothrow) BurstTransceiver(created.release_value());
    if (self->impl == nullptr) {
        PyErr_NoMemory();
        return -1;
    }
    return 0;
}

// ---------------------------------------------------------------- operating state

PyObject* publish(TransceiverObject* self, BurstTransceiver* t, const Settings& s) {
    auto generation = t->set_settings(s);
    if (generation.is_error()) {
        if (generation.error().code() == ErrorCode::CALL_ORDER)   // after stop(): the call order, not the value
            return error_to_python(generation.error());
        return value_error(generation.error().message().chars());   // check_settings: a value Python must not send
    }
    (void)self;
    return PyLong_FromUnsignedLongLong(generation.value());
}

PyObject* Transceiver_set_local_calls(PyObject* o, PyObject* args) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    PyObject* primary = nullptr;
    PyObject* aux = nullptr;
    if (!PyArg_ParseTuple(args, "O|O", &primary, &aux))
        return nullptr;
    BurstTransceiver* t = impl_of(self);
    if (t == nullptr)
        return nullptr;
    Settings s = t->settings();
    if (!make_local_call(primary, s.local_calls[0]))
        return nullptr;
    int32_t n = 1;
    if (aux != nullptr) {
        PyObject* seq = PySequence_Fast(aux, "aux must be a sequence of calls");
        if (seq == nullptr)
            return nullptr;
        if (PySequence_Fast_GET_SIZE(seq) > MAX_LOCAL_CALLS - 1) {
            Py_DECREF(seq);
            return value_error("at most 10 aux calls");
        }
        for (Py_ssize_t i = 0; i < PySequence_Fast_GET_SIZE(seq); i++) {
            if (!make_local_call(PySequence_Fast_GET_ITEM(seq, i), s.local_calls[n])) {
                Py_DECREF(seq);
                return nullptr;
            }
            n++;
        }
        Py_DECREF(seq);
    }
    for (int32_t i = 0; i < n; i++)
        for (int32_t j = i + 1; j < n; j++)
            if (s.local_calls[i].address_hash == s.local_calls[j].address_hash)
                return value_error("duplicate local call (same address hash)");
    s.n_local_calls = n;
    return publish(self, t, s);
}

PyObject* Transceiver_set_acks_enabled(PyObject* o, PyObject* arg) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    BurstTransceiver* t = impl_of(self);
    bool on = false;
    if (t == nullptr || !get_bool(arg, "acks_enabled", on))
        return nullptr;
    Settings s = t->settings();
    s.acks_enabled = on;
    return publish(self, t, s);
}

PyObject* Transceiver_set_answer_header_only(PyObject* o, PyObject* arg) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    BurstTransceiver* t = impl_of(self);
    bool on = false;
    if (t == nullptr || !get_bool(arg, "answer_header_only", on))
        return nullptr;
    Settings s = t->settings();
    s.answer_header_only = on;
    return publish(self, t, s);
}

PyObject* Transceiver_set_min_ack_delay(PyObject* o, PyObject* arg) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    BurstTransceiver* t = impl_of(self);
    int64_t v = 0;
    if (t == nullptr || !get_int(arg, 0, int64_t{1} << 40, "min_ack_delay", v))
        return nullptr;
    Settings s = t->settings();
    s.min_ack_delay = DeviceSampleCount(v);
    return publish(self, t, s);
}

PyObject* Transceiver_set_hardware_profile(PyObject* o, PyObject* args, PyObject* kwargs) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    static const char* names[] = {"ta", "ack_duration", "answer_expiry", "c0", "c1", "c2", "streaming", "k", "margin", "tx_output_latency", nullptr};
    PyObject *ta = nullptr, *ack = nullptr, *expiry = nullptr, *c0 = nullptr, *c1 = nullptr, *c2 = nullptr, *streaming = nullptr, *k = nullptr, *margin = nullptr, *tx_latency = nullptr;
    if (!PyArg_ParseTupleAndKeywords(args, kwargs, "OOO|OOOOOOO", const_cast<char**>(names), &ta, &ack, &expiry, &c0, &c1, &c2, &streaming, &k, &margin, &tx_latency))
        return nullptr;
    BurstTransceiver* t = impl_of(self);
    if (t == nullptr)
        return nullptr;
    Settings s = t->settings();
    int64_t v_ta = 0, v_ack = 0, v_exp = 0, v_margin = 0;
    double d = 0.0;
    if (!get_int(ta, 0, int64_t{1} << 40, "ta", v_ta) || !get_int(ack, 0, int64_t{1} << 40, "ack_duration", v_ack) || !get_int(expiry, 1, int64_t{1} << 40, "answer_expiry", v_exp))
        return nullptr;
    s.turnaround = DeviceSampleCount(v_ta);
    s.ack_duration = DeviceSampleCount(v_ack);
    s.answer_expiry = DeviceSampleCount(v_exp);
    DecodeModel m{};
    if (c0 != nullptr) {
        if (!get_float(c0, 0.0, 1e12, "c0", d))
            return nullptr;
        m.c0 = static_cast<float>(d);
    }
    if (c1 != nullptr) {
        if (!get_float(c1, 0.0, 1e12, "c1", d))
            return nullptr;
        m.c1_per_bit = static_cast<float>(d);
    }
    if (c2 != nullptr) {
        if (!PyTuple_Check(c2) || PyTuple_GET_SIZE(c2) != static_cast<Py_ssize_t>(PAYLOAD_RATES_COUNT))
            return value_error("c2 must be a tuple of 3 numbers");
        for (Py_ssize_t i = 0; i < static_cast<Py_ssize_t>(PAYLOAD_RATES_COUNT); i++) {
            if (!get_float(PyTuple_GET_ITEM(c2, i), 0.0, 1e12, "c2", d))
                return nullptr;
            m.c2_per_symbol[i] = static_cast<float>(d);
        }
    }
    if (streaming != nullptr && !get_bool(streaming, "streaming", m.streaming))
        return nullptr;
    if (k != nullptr) {
        if (!get_float(k, 0.0, 1e6, "k", d))
            return nullptr;
        m.k = static_cast<float>(d);
    }
    if (margin != nullptr) {
        if (!get_int(margin, 0, int64_t{1} << 40, "margin", v_margin))
            return nullptr;
        m.margin = DeviceSampleCount(v_margin);
    }
    if (tx_latency != nullptr) {
        int64_t v_lat = 0;
        if (!get_int(tx_latency, 0, int64_t{1} << 40, "tx_output_latency", v_lat))
            return nullptr;
        m.tx_output_latency = DeviceSampleCount(v_lat);
    }
    s.decode = m;
    return publish(self, t, s);
}

// ---------------------------------------------------------------- calls

PyObject* Transceiver_submit_burst(PyObject* o, PyObject* args) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    PyObject *source = nullptr, *has_payload = nullptr, *user = nullptr;
    long long type, dest, seq, ack, sinr, ssid, mode, rate, start;
    if (!PyArg_ParseTuple(args, "LOLLLLLOLLOL", &type, &source, &dest, &seq, &ack, &sinr, &ssid, &has_payload, &mode, &rate, &user, &start))
        return nullptr;
    BurstTransceiver* t = impl_of(self);
    if (t == nullptr)
        return nullptr;
    bool payload = false;
    if (!get_bool(has_payload, "has_payload", payload))
        return nullptr;
    if (type < 0 || type > 1 || dest < 0 || dest > 0xFFFF || seq < 0 || seq > 0xFFFF || ack < 0 || ack > 0xFFFF || sinr < 0 || sinr > 255 || ssid < 0 || ssid > MAX_SSID_CODE ||
        start < 0)
        return value_error("a header field or the start is out of range");
    if (payload && (mode < 0 || mode > TOP_MODE || rate < 0 || rate >= static_cast<long long>(PAYLOAD_RATES_COUNT)))
        return value_error("mode must be 0 .. 10 and rate 0 .. 2");
    if (!PyBytes_Check(user))
        return value_error("user must be bytes");
    const Py_ssize_t n_user = PyBytes_GET_SIZE(user);
    if (payload ? (n_user < 1 || n_user > MAX_USER_BYTES) : n_user != 0)
        return value_error("user must hold 1 .. MAX_USER_BYTES bytes with a payload and none without");
    if (!PyBytes_Check(source) || PyBytes_GET_SIZE(source) > CALLSIGN_FIELD_LEN)
        return value_error("source must be bytes of at most 8 characters");
    BusyGuard guard(self);
    if (!guard.taken)
        return nullptr;
    TxJob* job = new (std::nothrow) TxJob();
    if (job == nullptr)
        return PyErr_NoMemory();
    memset(static_cast<void*>(job), 0, sizeof *job);
    job->header = header_defaults();
    job->header.type = static_cast<uint8_t>(type);
    job->header.dest = AddressHash(static_cast<uint16_t>(dest));
    job->header.seq = static_cast<uint16_t>(seq);
    job->header.ack = static_cast<uint16_t>(ack);
    job->header.sinr = static_cast<uint8_t>(sinr);
    job->header.src_ssid = SsidCode(static_cast<uint8_t>(ssid));
    int32_t n_src = static_cast<int32_t>(PyBytes_GET_SIZE(source));
    const uint8_t* src = reinterpret_cast<const uint8_t*>(PyBytes_AS_STRING(source));
    auto set = header_set_source(job->header, Span<const uint8_t>(src, n_src));
    if (set.is_error()) {
        delete job;
        return value_error("source must be ASCII");
    }
    job->has_payload = payload;
    job->mode = payload ? static_cast<uint8_t>(mode) : 0;
    job->rate = payload ? static_cast<uint8_t>(rate) : 0;
    job->n_user = payload ? static_cast<int32_t>(n_user) : 0;
    if (payload)
        memcpy(job->user, PyBytes_AS_STRING(user), static_cast<size_t>(n_user));
    job->start = DeviceSample(start);
    auto result = t->submit_burst(*job);
    delete job;
    if (result.is_error())
        return error_to_python(result.error());
    const SubmitResult r = result.value();
    return Py_BuildValue("(sLii)", status_name(r.status), static_cast<long long>(r.id), static_cast<int>(r.core_samples), static_cast<int>(r.device_samples));
}

// submit_exchange(type, source, dest, seq, ack, sinr, src_ssid, has_payload, mode, rate, user, start, sender, ack_requested, retry_max, codeword_bytes, probe_slack, after_id,
//                 max_lateness) -> (status, id, core_samples, device_samples): the first transmission of an exchange (task 0097 D.5). The fields of submit_burst are the job's own
// (seq, dest = the peer, mode, rate, no payload = probe); `sender` is the address hash of the full call the burst is sent under, codeword_bytes the user bytes of every
// codeword (their sum is len(user); empty for a probe), probe_slack and max_lateness in device samples, after_id 0 = no predecessor.
PyObject* Transceiver_submit_exchange(PyObject* o, PyObject* args) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    PyObject *source = nullptr, *has_payload = nullptr, *user = nullptr, *ack_requested = nullptr, *codeword_bytes = nullptr;
    long long type, dest, seq, ack, sinr, ssid, mode, rate, start, sender, retry_max, probe_slack, after_id, max_lateness;
    if (!PyArg_ParseTuple(args, "LOLLLLLOLLOLLOLOLLL", &type, &source, &dest, &seq, &ack, &sinr, &ssid, &has_payload, &mode, &rate, &user, &start, &sender, &ack_requested, &retry_max,
                          &codeword_bytes, &probe_slack, &after_id, &max_lateness))
        return nullptr;
    BurstTransceiver* t = impl_of(self);
    if (t == nullptr)
        return nullptr;
    bool payload = false, ack_wanted = false;
    if (!get_bool(has_payload, "has_payload", payload) || !get_bool(ack_requested, "ack_requested", ack_wanted))
        return nullptr;
    if (type < 0 || type > 1 || dest < 0 || dest > 0xFFFF || seq < 0 || seq > 0xFFFF || ack < 0 || ack > 0xFFFF || sinr < 0 || sinr > 255 || ssid < 0 || ssid > MAX_SSID_CODE ||
        start < 0)
        return value_error("a header field or the start is out of range");
    if (sender < 0 || sender > 0xFFFE || retry_max < 0 || retry_max > 1000 || probe_slack < 0 || probe_slack > (int64_t{1} << 40) || after_id < 0 || max_lateness < 0 ||
        max_lateness > (int64_t{1} << 40))
        return value_error("sender, retry_max, probe_slack, after_id or max_lateness is out of range");
    if (payload && (mode < 0 || mode > TOP_MODE || rate < 0 || rate >= static_cast<long long>(PAYLOAD_RATES_COUNT)))
        return value_error("mode must be 0 .. 10 and rate 0 .. 2");
    if (!PyBytes_Check(user))
        return value_error("user must be bytes");
    const Py_ssize_t n_user = PyBytes_GET_SIZE(user);
    if (payload ? (n_user < 1 || n_user > MAX_USER_BYTES) : n_user != 0)
        return value_error("user must hold 1 .. MAX_USER_BYTES bytes with a payload and none without");
    if (!PyBytes_Check(source) || PyBytes_GET_SIZE(source) > CALLSIGN_FIELD_LEN)
        return value_error("source must be bytes of at most 8 characters");
    PyObject* sizes = PySequence_Fast(codeword_bytes, "codeword_bytes must be a sequence of integers");
    if (sizes == nullptr)
        return nullptr;
    const Py_ssize_t n_cw = PySequence_Fast_GET_SIZE(sizes);
    int32_t cw_bytes[MAX_CODEWORDS] = {};
    int64_t total = 0;
    if (n_cw > MAX_CODEWORDS) {
        Py_DECREF(sizes);
        return value_error("codeword_bytes: at most MAX_CODEWORDS entries");
    }
    for (Py_ssize_t i = 0; i < n_cw; i++) {
        int64_t v = 0;
        if (!get_int(PySequence_Fast_GET_ITEM(sizes, i), 1, MAX_USER_BYTES, "codeword_bytes", v)) {
            Py_DECREF(sizes);
            return nullptr;
        }
        cw_bytes[i] = static_cast<int32_t>(v);
        total += v;
    }
    Py_DECREF(sizes);
    if (total != (payload ? n_user : 0) || (payload && n_cw < 1))
        return value_error("the codeword sizes must add up to the user bytes (none for a probe)");
    BusyGuard guard(self);
    if (!guard.taken)
        return nullptr;
    TxJob* job = new (std::nothrow) TxJob();
    if (job == nullptr)
        return PyErr_NoMemory();
    memset(static_cast<void*>(job), 0, sizeof *job);
    job->header = header_defaults();
    job->header.type = static_cast<uint8_t>(type);
    job->header.dest = AddressHash(static_cast<uint16_t>(dest));
    job->header.seq = static_cast<uint16_t>(seq);
    job->header.ack = static_cast<uint16_t>(ack);
    job->header.sinr = static_cast<uint8_t>(sinr);
    job->header.src_ssid = SsidCode(static_cast<uint8_t>(ssid));
    const uint8_t* src = reinterpret_cast<const uint8_t*>(PyBytes_AS_STRING(source));
    auto set = header_set_source(job->header, Span<const uint8_t>(src, static_cast<int32_t>(PyBytes_GET_SIZE(source))));
    if (set.is_error()) {
        delete job;
        return value_error("source must be ASCII");
    }
    job->has_payload = payload;
    job->mode = payload ? static_cast<uint8_t>(mode) : 0;
    job->rate = payload ? static_cast<uint8_t>(rate) : 0;
    job->n_user = payload ? static_cast<int32_t>(n_user) : 0;
    if (payload)
        memcpy(job->user, PyBytes_AS_STRING(user), static_cast<size_t>(n_user));
    job->start = DeviceSample(start);
    job->exchange = true;
    job->ex.sender = AddressHash(static_cast<uint16_t>(sender));
    job->ex.ack_requested = ack_wanted;
    job->ex.retry_max = static_cast<int32_t>(retry_max);
    job->ex.n_codewords = static_cast<int32_t>(n_cw);
    for (Py_ssize_t i = 0; i < n_cw; i++)
        job->ex.codeword_bytes[i] = cw_bytes[i];
    job->ex.probe_slack = DeviceSampleCount(probe_slack);
    job->after_id = after_id;
    job->max_lateness = DeviceSampleCount(max_lateness);
    auto checked = t->tx_path().check_job(*job);   // the checks of the exchange (check_exchange_job and the fields the job owns)
    if (checked.is_error()) {
        delete job;
        return value_error(checked.error().message().chars());
    }
    auto result = t->submit_burst(*job);
    delete job;
    if (result.is_error())
        return error_to_python(result.error());
    const SubmitResult r = result.value();
    return Py_BuildValue("(sLii)", status_name(r.status), static_cast<long long>(r.id), static_cast<int>(r.core_samples), static_cast<int>(r.device_samples));
}

// transmission_log(first=0) -> [(start, end, job_id, codeword_mask, n_user)] of the exchange transmissions placed since number `first` (task 0097 D.5); the layer keeps the
// last 64 (ValueError for an older number). Step mode only reads it between calls; in worker mode read it after stop().
PyObject* Transceiver_transmission_log(PyObject* o, PyObject* args) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    long long first = 0;
    if (!PyArg_ParseTuple(args, "|L", &first))
        return nullptr;
    BurstTransceiver* t = impl_of(self);
    if (t == nullptr)
        return nullptr;
    if (t->state() == TransceiverState::RUNNING)
        return PyErr_Format(PyExc_RuntimeError, "BurstTransceiver: transmission_log() while the threads run (read it after stop())");
    const TxPath& path = t->tx_path();
    const int64_t n = path.transmissions_logged();
    if (first < 0 || first > n || first < n - TRANSMISSION_LOG_CAPACITY)
        return value_error("transmission_log: first is not in the last 64 transmissions");
    PyObject* list = PyList_New(static_cast<Py_ssize_t>(n - first));
    for (int64_t i = first; list != nullptr && i < n; i++) {
        const TransmissionRecord r = path.transmission(i);
        PyList_SET_ITEM(list, static_cast<Py_ssize_t>(i - first),
                        Py_BuildValue("(LLLii)", static_cast<long long>(r.start.index()), static_cast<long long>(r.end.index()), static_cast<long long>(r.job_id),
                                      static_cast<int>(r.codeword_mask), static_cast<int>(r.n_user)));
    }
    return list;
}

PyObject* Transceiver_step_push_rx(PyObject* o, PyObject* arg) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    BurstTransceiver* t = impl_of(self);
    if (t == nullptr || !step_only(t, "step_push_rx"))
        return nullptr;
    Py_buffer view;
    if (PyObject_GetBuffer(arg, &view, PyBUF_C_CONTIGUOUS | PyBUF_FORMAT) != 0)
        return nullptr;
    if (view.itemsize != 8 || view.ndim != 1 || view.format == nullptr || strcmp(view.format, "Zf") != 0) {
        PyBuffer_Release(&view);
        return value_error("samples must be a one-dimensional C-contiguous complex64 buffer");
    }
    BusyGuard guard(self);
    if (!guard.taken) {
        PyBuffer_Release(&view);
        return nullptr;
    }
    const Span<const Cf> samples(static_cast<const Cf*>(view.buf), static_cast<ptrdiff_t>(view.shape[0]));
    PyThreadState* saved = PyEval_SaveThread();
    auto result = t->step_push_rx(samples);
    PyEval_RestoreThread(saved);
    PyBuffer_Release(&view);
    if (result.is_error())
        return error_to_python(result.error());
    Py_RETURN_NONE;
}

PyObject* Transceiver_step_pull_tx(PyObject* o, PyObject* arg) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    BurstTransceiver* t = impl_of(self);
    int64_t count = 0;
    if (t == nullptr || !step_only(t, "step_pull_tx") || !get_int(arg, 0, MAX_PULL, "count", count))
        return nullptr;
    PyObject* out = PyBytes_FromStringAndSize(nullptr, static_cast<Py_ssize_t>(count * 8));
    if (out == nullptr)
        return nullptr;
    BusyGuard guard(self);
    if (!guard.taken) {
        Py_DECREF(out);
        return nullptr;
    }
    t->step_pull_tx(Span<Cf>(reinterpret_cast<Cf*>(PyBytes_AS_STRING(out)), static_cast<ptrdiff_t>(count)));
    return out;
}

PyObject* Transceiver_step_skip_tx(PyObject* o, PyObject* arg) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    BurstTransceiver* t = impl_of(self);
    int64_t pos = 0;
    if (t == nullptr || !step_only(t, "step_skip_tx") || !get_int(arg, 0, int64_t{1} << 60, "position", pos))
        return nullptr;
    t->step_skip_tx(DeviceSample(pos));
    Py_RETURN_NONE;
}

PyObject* Transceiver_step_set_decode_latency(PyObject* o, PyObject* arg) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    BurstTransceiver* t = impl_of(self);
    int64_t v = 0;
    if (t == nullptr || !step_only(t, "step_set_decode_latency") || !get_int(arg, 0, int64_t{1} << 40, "latency", v))
        return nullptr;
    t->step_set_decode_latency(DeviceSampleCount(v));
    Py_RETURN_NONE;
}

PyObject* Transceiver_device_counter(PyObject* o, PyObject*) {
    BurstTransceiver* t = impl_of(reinterpret_cast<TransceiverObject*>(o));
    return t == nullptr ? nullptr : PyLong_FromLongLong(t->device_counter().index());
}

PyObject* Transceiver_tx_position(PyObject* o, PyObject*) {
    BurstTransceiver* t = impl_of(reinterpret_cast<TransceiverObject*>(o));
    return t == nullptr ? nullptr : PyLong_FromLongLong(t->tx_position().index());
}

PyObject* Transceiver_next_tx_event(PyObject* o, PyObject*) {
    BurstTransceiver* t = impl_of(reinterpret_cast<TransceiverObject*>(o));
    if (t == nullptr)
        return nullptr;
    DeviceSample at;
    return PyLong_FromLongLong(t->next_tx_event(at) ? at.index() : int64_t{-1});
}

PyObject* event_tuple(BurstTransceiver& t, const Event& e) {
    const int p = static_cast<int>(e.producer);
    switch (e.kind) {
        case EventKind::BURST_RECEIVED: {
            const BurstReceivedEvent& b = e.burst;
            const Span<const uint8_t> user = t.result_user(e);
            PyObject* bytes = PyBytes_FromStringAndSize(reinterpret_cast<const char*>(user.data()), user.size());
            if (bytes == nullptr)
                return nullptr;
            PyObject* tuple = Py_BuildValue("(siLiOiiiiiiiiiiy#iLLdddddiN)", "burst", p, static_cast<long long>(b.done.index()), static_cast<int>(b.status), b.header_ok ? Py_True : Py_False,
                                            static_cast<int>(b.header.type), static_cast<int>(b.header.mode), static_cast<int>(b.header.rate), static_cast<int>(b.header.sinr),
                                            static_cast<int>(b.header.src_ssid.value()), static_cast<int>(b.n_codewords), static_cast<int>(b.header.dest.value()),
                                            static_cast<int>(b.header.seq), static_cast<int>(b.header.ack), static_cast<int>(b.header.length),
                                            reinterpret_cast<const char*>(b.header.source.bytes), static_cast<Py_ssize_t>(CALLSIGN_FIELD_LEN), static_cast<int>(b.cw_ok),
                                            static_cast<long long>(b.start.index()), static_cast<long long>(b.end.index()), b.sinr_pay_db, b.sinr_hdr_db, b.sinr_pilot_db, b.cfo_hz,
                                            b.sfo_ppm, static_cast<int>(b.n_erased), bytes);
            return tuple;
        }
        case EventKind::ACK_SENT: {
            const AckSentEvent& a = e.ack;
            return Py_BuildValue("(siLiiiiiLLOLOLL)", "ack", p, static_cast<long long>(a.ack_start.index()), static_cast<int>(a.decision), static_cast<int>(a.ack_dest.value()),
                                 static_cast<int>(a.seq), static_cast<int>(a.bitmap), static_cast<int>(a.sinr_code), static_cast<long long>(a.burst_end.index()),
                                 static_cast<long long>(a.ack_end.index()), a.late ? Py_True : Py_False,
                                 static_cast<long long>(a.planned_start.index()), a.moved_late ? Py_True : Py_False, static_cast<long long>(a.ready.index()), static_cast<long long>(a.decided.index()));
        }
        case EventKind::EXCHANGE_DONE: {
            const ExchangeDoneEvent& x = e.exchange;
            return Py_BuildValue("(siLLiiiiiiLLL)", "exchange", p, static_cast<long long>(e.sample.index()), static_cast<long long>(x.job_id), static_cast<int>(x.status),
                                 static_cast<int>(x.cancel), static_cast<int>(x.transmissions), static_cast<int>(x.confirmed_mask), static_cast<int>(x.sinr_code),
                                 static_cast<int>(x.late_acks), static_cast<long long>(x.first_start.index()), static_cast<long long>(x.last_end.index()),
                                 static_cast<long long>(x.free_at.index()));
        }
        case EventKind::SETTINGS_APPLIED:
            return Py_BuildValue("(siLK)", "settings", p, static_cast<long long>(e.settings.valid_from.index()), static_cast<unsigned long long>(e.settings.generation));
        case EventKind::ERROR:
            return Py_BuildValue("(siLiiL)", "error", p, static_cast<long long>(e.sample.index()), static_cast<int>(e.error.code), static_cast<int>(e.error.origin),
                                 static_cast<long long>(e.error.value));
        case EventKind::STATUS:
            return Py_BuildValue("(siLiL)", "status", p, static_cast<long long>(e.sample.index()), static_cast<int>(e.status.code), static_cast<long long>(e.status.value));
        case EventKind::STREAM_FAULT:
            return Py_BuildValue("(siLiiLL)", "stream_fault", p, static_cast<long long>(e.sample.index()), static_cast<int>(e.stream.fault), static_cast<int>(e.stream.phase),
                                 static_cast<long long>(e.stream.lost_frames), static_cast<long long>(e.stream.restarts));
        case EventKind::EVENTS_LOST:
            return Py_BuildValue("(siLiKL)", "lost", p, static_cast<long long>(e.lost.first.index()), static_cast<int>(e.lost.lost), static_cast<unsigned long long>(e.lost.count),
                                 static_cast<long long>(e.lost.last.index()));
    }
    return value_error("unknown event kind");
}

PyObject* Transceiver_poll_events(PyObject* o, PyObject* args) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    long long max = 256;
    if (!PyArg_ParseTuple(args, "|L", &max))
        return nullptr;
    BurstTransceiver* t = impl_of(self);
    if (t == nullptr)
        return nullptr;
    if (max < 1 || max > 65536)
        return value_error("max must be 1 .. 65536");
    BusyGuard guard(self);
    if (!guard.taken)
        return nullptr;
    Event* events = new (std::nothrow) Event[static_cast<size_t>(max)];
    if (events == nullptr)
        return PyErr_NoMemory();
    const int32_t n = t->poll_events(Span<Event>(events, static_cast<ptrdiff_t>(max)));
    PyObject* list = PyList_New(n);
    for (int32_t i = 0; list != nullptr && i < n; i++) {
        PyObject* item = event_tuple(*t, events[i]);
        t->release_result(events[i]);   // the bytes are copied (or the event failed): the slot goes back
        if (item == nullptr) {
            Py_DECREF(list);
            list = nullptr;
            break;
        }
        PyList_SET_ITEM(list, i, item);
    }
    delete[] events;
    return list;
}

PyObject* Transceiver_wait_events(PyObject* o, PyObject* arg) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    BurstTransceiver* t = impl_of(self);
    double seconds = 0.0;
    if (t == nullptr || !get_float(arg, 0.0, 3600.0, "timeout_s", seconds))
        return nullptr;
    PyThreadState* saved = PyEval_SaveThread();
    auto result = t->wait_events(static_cast<int32_t>(seconds * 1000.0));
    PyEval_RestoreThread(saved);
    if (result.is_error())
        return error_to_python(result.error());
    return PyBool_FromLong(result.value() ? 1 : 0);
}

PyObject* Transceiver_counters(PyObject* o, PyObject*) {
    BurstTransceiver* t = impl_of(reinterpret_cast<TransceiverObject*>(o));
    if (t == nullptr)
        return nullptr;
    const TransceiverCounters c = t->counters();
    PyObject* d = PyDict_New();
    if (d == nullptr)
        return nullptr;
    PyObject* decisions = PyDict_New();
    for (int32_t i = 0; decisions != nullptr && i < ACK_STATUS_COUNT; i++) {
        PyObject* v = PyLong_FromLongLong(c.tx.decisions[i]);
        PyDict_SetItemString(decisions, status_name(static_cast<AckStatus>(i)), v);
        Py_XDECREF(v);
    }
    PyDict_SetItemString(d, "ack_decisions", decisions);
    Py_XDECREF(decisions);
    const struct {
        const char* name;
        long long value;
    } scalars[] = {{"acks_sent", c.tx.acks_sent}, {"acks_late", c.tx.acks_late}, {"acks_dropped_busy", c.tx.acks_dropped_busy},
                   {"acks_moved_late", c.tx.acks_moved_late}, {"acks_dropped_capacity", c.tx.acks_dropped_capacity}, {"jobs_built", c.tx.jobs_built}, {"jobs_refused", c.tx.jobs_refused},
                   {"build_errors", c.tx.build_errors}, {"jobs_submitted", c.jobs_submitted}, {"jobs_queue_full", c.jobs_queue_full}, {"rx_overflows", c.rx_overflows},
                   {"blocks", c.blocks}, {"rx_edges", c.rx_edges}, {"rx_candidates", c.rx_candidates}, {"rx_header_failed", c.rx_header_failed}, {"rx_probes", c.rx_probes},
                   {"rx_burst_dropped_busy", c.rx_burst_dropped_busy}, {"rx_ack_requests_posted", c.rx_ack_requests_posted},
                   {"rx_ack_requests_dropped", c.rx_ack_requests_dropped}, {"rx_result_slots_full", c.rx_result_slots_full}, {"worker_decoded", c.worker_decoded},
                   {"worker_failed", c.worker_failed}, {"worker_ack_requests_posted", c.worker_ack_requests_posted},
                   {"worker_ack_requests_dropped", c.worker_ack_requests_dropped}, {"worker_result_slots_full", c.worker_result_slots_full},
                   {"settings_generation", static_cast<long long>(c.settings_generation)}, {"rx_errors", c.rx_errors}, {"tx_passes", c.tx_passes},
                   {"tx_errors", c.tx_errors}, {"decode_errors", c.decode_errors}, {"io_periods", c.io_periods}, {"io_tx_write_errors", c.io_tx_write_errors}, {"io_tx_lead", c.io_tx_lead}, {"io_tx_clipped", c.io_tx_clipped}, {"tx_bursts_scaled", c.tx.bursts_scaled},
                   {"io_ended", c.io_ended}, {"io_xruns_capture", c.io_stream.xruns_capture}, {"io_xruns_playback", c.io_stream.xruns_playback},
                   {"io_suspends", c.io_stream.suspends}, {"io_clock_losses", c.io_stream.clock_losses}, {"io_restarts", c.io_stream.restarts}, {"io_gap_frames", c.io_stream.gap_frames},
                   {"io_tx_frames_lost", c.io_stream.tx_frames_lost}, {"io_short_reads", c.io_stream.short_reads}, {"io_slot_phase", static_cast<long long>(c.io_stream.phase)},
                   {"rx_ring_available", c.rx_ring_available}, {"jobs_cancelled_at_stop", c.jobs_cancelled_at_stop},
                   {"tx_samples_cancelled_at_stop", c.tx_samples_cancelled_at_stop}, {"rx_samples_left_at_stop", c.rx_samples_left_at_stop},
                   {"undelivered_events_at_stop", c.undelivered_events_at_stop}, {"undelivered_results_at_stop", c.undelivered_results_at_stop},
                   {"front_end_executed", c.front_end.executed}, {"front_end_failed", c.front_end.failed}, {"front_end_refused", c.front_end.refused},
                   {"front_end_late_actions", c.front_end.late_actions}, {"front_end_max_lateness_ns", c.front_end.max_lateness_ns},
                   {"front_end_max_spi_block_ns", c.front_end.max_spi_block_ns}, {"front_end_unmapped", c.front_end.unmapped},
                   {"front_end_flushed_on_dropped", c.front_end.flushed_on_dropped}, {"front_end_error_events", c.front_end_error_events},
                   {"front_end_driver_on", c.driver_on ? 1 : 0}};
    for (const auto& s : scalars) {
        PyObject* v = PyLong_FromLongLong(s.value);
        PyDict_SetItemString(d, s.name, v);
        Py_XDECREF(v);
    }
    {
        PyObject* v = PyFloat_FromDouble(static_cast<double>(c.io_tx_max_component));
        PyDict_SetItemString(d, "io_tx_max_component", v);
        Py_XDECREF(v);
    }
    for (int32_t p = 0; p < PRODUCER_COUNT; p++) {
        const char* name = producer_name(static_cast<Producer>(p));
        char key[64];
        const unsigned long long values[3] = {c.events_posted[p], c.events_bulk_dropped[p], c.events_critical_lost[p]};
        const char* suffix[3] = {"posted", "bulk_dropped", "critical_lost"};
        for (int32_t i = 0; i < 3; i++) {
            snprintf(key, sizeof key, "events_%s_%s", suffix[i], name);
            PyObject* v = PyLong_FromUnsignedLongLong(values[i]);
            PyDict_SetItemString(d, key, v);
            Py_XDECREF(v);
        }
    }
    return d;
}

PyObject* Transceiver_front_end_log(PyObject* o, PyObject*) {
    BurstTransceiver* t = impl_of(reinterpret_cast<TransceiverObject*>(o));
    if (t == nullptr)
        return nullptr;
    if (t->state() == TransceiverState::RUNNING)   // the log is written by the TX thread: read it before start() or after stop()
        return PyErr_Format(PyExc_RuntimeError, "BurstTransceiver: front_end_log() while the threads run (read it after stop())");
    const FrontEnd& fe = t->tx_path().front_end();
    PyObject* list = PyList_New(fe.logged());
    for (int32_t i = 0; list != nullptr && i < fe.logged(); i++) {
        const FrontEndRecord r = fe.record(i);
        PyList_SET_ITEM(list, i, Py_BuildValue("(sL)", status_name(r.action), static_cast<long long>(r.due.index())));
    }
    return list;
}

PyObject* Transceiver_get_block(PyObject* o, void*) {
    BurstTransceiver* t = impl_of(reinterpret_cast<TransceiverObject*>(o));
    return t == nullptr ? nullptr : PyLong_FromLong(t->block());
}
PyObject* Transceiver_get_up(PyObject* o, void*) {
    BurstTransceiver* t = impl_of(reinterpret_cast<TransceiverObject*>(o));
    return t == nullptr ? nullptr : PyLong_FromLong(t->adapter_up());
}
PyObject* Transceiver_get_down(PyObject* o, void*) {
    BurstTransceiver* t = impl_of(reinterpret_cast<TransceiverObject*>(o));
    return t == nullptr ? nullptr : PyLong_FromLong(t->adapter_down());
}
PyObject* Transceiver_get_device_rate(PyObject* o, void*) {
    BurstTransceiver* t = impl_of(reinterpret_cast<TransceiverObject*>(o));
    return t == nullptr ? nullptr : PyLong_FromLong(t->config().rx.device_rate);
}

PyObject* Transceiver_start(PyObject* o, PyObject*) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    BurstTransceiver* t = impl_of(self);
    if (t == nullptr || !worker_only(self, t, "start()"))
        return nullptr;
    BusyGuard guard(self);
    if (!guard.taken)
        return nullptr;
    PyThreadState* saved = PyEval_SaveThread();   // creating the threads (and locking memory) may take a moment; no thread of the layer calls Python
    auto result = t->start();
    PyEval_RestoreThread(saved);
    if (result.is_error())
        return error_to_python(result.error());
    Py_RETURN_NONE;
}

PyObject* Transceiver_stop(PyObject* o, PyObject*) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    BurstTransceiver* t = impl_of(self);
    if (t == nullptr || !worker_only(self, t, "stop()"))
        return nullptr;
    BusyGuard guard(self);
    if (!guard.taken)
        return nullptr;
    PyThreadState* saved = PyEval_SaveThread();   // joins the threads: the decode worker finishes the bursts that wait
    auto result = t->stop();
    PyEval_RestoreThread(saved);
    if (result.is_error())
        return error_to_python(result.error());
    Py_RETURN_NONE;
}

PyObject* Transceiver_state(PyObject* o, PyObject*) {
    BurstTransceiver* t = impl_of(reinterpret_cast<TransceiverObject*>(o));
    return t == nullptr ? nullptr : PyUnicode_FromString(status_name(t->state()));
}

PyObject* Transceiver_drained(PyObject* o, PyObject*) {
    auto* self = reinterpret_cast<TransceiverObject*>(o);
    BurstTransceiver* t = impl_of(self);
    if (t == nullptr || !worker_only(self, t, "drained()"))
        return nullptr;
    return PyBool_FromLong(t->drained() ? 1 : 0);
}

PyObject* Transceiver_get_mode(PyObject* o, void*) {
    BurstTransceiver* t = impl_of(reinterpret_cast<TransceiverObject*>(o));
    return t == nullptr ? nullptr : PyUnicode_FromString(t->config().mode == TransceiverMode::WORKER ? "worker" : "step");
}

PyMethodDef methods[] = {
    {"start", Transceiver_start, METH_NOARGS, "start(): worker mode: create the four threads (RuntimeError when the operating system refuses the placement or the memory lock)"},
    {"stop", Transceiver_stop, METH_NOARGS, "stop(): worker mode: the shutdown order of design part 2 (idempotent)"},
    {"state", Transceiver_state, METH_NOARGS, "state() -> \"CREATED\" | \"RUNNING\" | \"STOPPED\""},
    {"drained", Transceiver_drained, METH_NOARGS, "drained() -> bool: worker mode: the file stream ended and everything was processed"},
    {"set_local_calls", Transceiver_set_local_calls, METH_VARARGS, "set_local_calls(primary, aux=()): calls are (address_hash, base bytes, ssid_code); returns the generation"},
    {"set_acks_enabled", Transceiver_set_acks_enabled, METH_O, "set_acks_enabled(bool) -> generation"},
    {"set_min_ack_delay", Transceiver_set_min_ack_delay, METH_O, "set_min_ack_delay(device samples) -> generation"},
    {"set_answer_header_only", Transceiver_set_answer_header_only, METH_O, "set_answer_header_only(bool) -> generation"},
    {"set_hardware_profile", reinterpret_cast<PyCFunction>(reinterpret_cast<void (*)()>(Transceiver_set_hardware_profile)), METH_VARARGS | METH_KEYWORDS,
     "set_hardware_profile(ta, ack_duration, answer_expiry, c0, c1, c2, streaming, k, margin) -> generation; times in device samples"},
    {"submit_burst", Transceiver_submit_burst, METH_VARARGS, "submit_burst(type, source, dest, seq, ack, sinr, src_ssid, has_payload, mode, rate, user, start) -> (status, id, core, device)"},
    {"submit_exchange", Transceiver_submit_exchange, METH_VARARGS,
     "submit_exchange(type, source, dest, seq, ack, sinr, src_ssid, has_payload, mode, rate, user, start, sender, ack_requested, retry_max, codeword_bytes, probe_slack, after_id, max_lateness) -> (status, id, core, device)"},
    {"transmission_log", Transceiver_transmission_log, METH_VARARGS, "transmission_log(first=0) -> [(start, end, job_id, codeword_mask, n_user)] of the exchange transmissions since number first"},
    {"step_push_rx", Transceiver_step_push_rx, METH_O, "step_push_rx(complex64 samples)"},
    {"step_pull_tx", Transceiver_step_pull_tx, METH_O, "step_pull_tx(count) -> bytes of complex64"},
    {"step_skip_tx", Transceiver_step_skip_tx, METH_O, "step_skip_tx(position)"},
    {"step_set_decode_latency", Transceiver_step_set_decode_latency, METH_O, "step_set_decode_latency(device samples)"},
    {"next_tx_event", Transceiver_next_tx_event, METH_NOARGS, "next_tx_event() -> the next device sample at which the TX path has something to do (an exchange's ACK slot end, a queued job's start), -1 = none"},
    {"device_counter", Transceiver_device_counter, METH_NOARGS, "device_counter() -> int"},
    {"tx_position", Transceiver_tx_position, METH_NOARGS, "tx_position() -> int"},
    {"poll_events", Transceiver_poll_events, METH_VARARGS, "poll_events(max=256) -> list of event tuples (see the module comment)"},
    {"wait_events", Transceiver_wait_events, METH_O, "wait_events(timeout_s) -> bool (GIL released)"},
    {"counters", Transceiver_counters, METH_NOARGS, "counters() -> dict"},
    {"front_end_log", Transceiver_front_end_log, METH_NOARGS, "front_end_log() -> [(action, due sample)]"},
    {nullptr, nullptr, 0, nullptr}};

PyGetSetDef getset[] = {{"block", Transceiver_get_block, nullptr, "device samples per RX block", nullptr},
                        {"up", Transceiver_get_up, nullptr, "RX adapter L", nullptr},
                        {"down", Transceiver_get_down, nullptr, "RX adapter M", nullptr},
                        {"device_rate", Transceiver_get_device_rate, nullptr, "device rate", nullptr},
                        {"mode", Transceiver_get_mode, nullptr, "\"step\" or \"worker\"", nullptr},
                        {nullptr, nullptr, nullptr, nullptr, nullptr}};

PyTypeObject TransceiverType = {PyVarObject_HEAD_INIT(nullptr, 0)};

PyModuleDef module_def = {PyModuleDef_HEAD_INIT, "modem_native", "BurstTransceiver layer binding (task 0096)", -1, nullptr, nullptr, nullptr, nullptr, nullptr};

}  // namespace

PyMODINIT_FUNC PyInit_modem_native(void) {
    TransceiverType.tp_name = "modem_native.BurstTransceiver";
    TransceiverType.tp_basicsize = sizeof(TransceiverObject);
    TransceiverType.tp_dealloc = Transceiver_dealloc;
    TransceiverType.tp_flags = Py_TPFLAGS_DEFAULT;
    TransceiverType.tp_doc = "One BurstTransceiver (step or worker mode).";
    TransceiverType.tp_methods = methods;
    TransceiverType.tp_getset = getset;
    TransceiverType.tp_init = Transceiver_init;
    TransceiverType.tp_new = Transceiver_new;
    if (PyType_Ready(&TransceiverType) < 0)
        return nullptr;
    PyObject* m = PyModule_Create(&module_def);
    if (m == nullptr)
        return nullptr;
    Py_INCREF(&TransceiverType);
    if (PyModule_AddObject(m, "BurstTransceiver", reinterpret_cast<PyObject*>(&TransceiverType)) < 0) {
        Py_DECREF(&TransceiverType);
        Py_DECREF(m);
        return nullptr;
    }
    PyObject* demod = PyTuple_New(DEMOD_STATUS_COUNT);
    for (int32_t i = 0; demod != nullptr && i < DEMOD_STATUS_COUNT; i++)
        PyTuple_SET_ITEM(demod, i, PyUnicode_FromString(status_name(static_cast<DemodStatus>(i))));
    PyModule_AddObject(m, "DEMOD_STATUS_NAMES", demod);
    PyObject* ack = PyTuple_New(ACK_STATUS_COUNT);
    for (int32_t i = 0; ack != nullptr && i < ACK_STATUS_COUNT; i++)
        PyTuple_SET_ITEM(ack, i, PyUnicode_FromString(status_name(static_cast<AckStatus>(i))));
    PyModule_AddObject(m, "ACK_STATUS_NAMES", ack);
    return m;
}

// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Trivial CPython extension for the board check (task 0054 item 5a). Plain CPython C API, no pybind11.
// Throwaway spike code. Contents:
//   spikeext.sum_mod32(n)       sum of 0..n-1 mod 2^32, loop runs with the GIL released
//   spikeext.Counter(start=0)   type wrapping a C++ instance with a counter: .add(k) -> new value, .value, .sum_mod32(n)
//                               (n loop with the GIL released; the result is added to the counter)
//   spikeext.ABI                string with the compiler's target and the Python version it was built against
#include <Python.h>
#include <cstdint>
#include <new>

namespace {

// The loop: no Python API inside (GIL released). Wrap-around of uint32_t is the "mod 2^32".
uint32_t sum_loop(uint64_t n) {
    uint32_t s = 0;
    for (uint64_t i = 0; i < n; i++) {
        s += static_cast<uint32_t>(i);
#if defined(__GNUC__)
        __asm__ volatile("" : "+r"(s));  // keep the loop a loop (no closed form): the GIL check needs it to take time
#endif
    }
    return s;
}

uint32_t sum_nogil(uint64_t n) {
    uint32_t r;
    Py_BEGIN_ALLOW_THREADS
    r = sum_loop(n);
    Py_END_ALLOW_THREADS
    return r;
}

struct CounterImpl {
    uint32_t value;
};

struct CounterObject {
    PyObject_HEAD
    CounterImpl* impl;
};

PyObject* mod_sum_mod32(PyObject*, PyObject* arg) {
    unsigned long long n = PyLong_AsUnsignedLongLong(arg);
    if (n == static_cast<unsigned long long>(-1) && PyErr_Occurred()) return nullptr;
    return PyLong_FromUnsignedLong(sum_nogil(n));
}

PyObject* Counter_new(PyTypeObject* type, PyObject*, PyObject*) {
    auto* self = reinterpret_cast<CounterObject*>(type->tp_alloc(type, 0));
    if (self) self->impl = nullptr;
    return reinterpret_cast<PyObject*>(self);
}

int Counter_init(PyObject* o, PyObject* args, PyObject*) {
    auto* self = reinterpret_cast<CounterObject*>(o);
    unsigned long start = 0;
    if (!PyArg_ParseTuple(args, "|k", &start)) return -1;
    delete self->impl;
    self->impl = new (std::nothrow) CounterImpl{static_cast<uint32_t>(start)};
    if (!self->impl) { PyErr_NoMemory(); return -1; }
    return 0;
}

void Counter_dealloc(PyObject* o) {
    auto* self = reinterpret_cast<CounterObject*>(o);
    delete self->impl;
    Py_TYPE(o)->tp_free(o);
}

CounterImpl* impl_of(PyObject* o) {
    auto* self = reinterpret_cast<CounterObject*>(o);
    if (!self->impl) PyErr_SetString(PyExc_RuntimeError, "Counter not initialised");
    return self->impl;
}

PyObject* Counter_add(PyObject* o, PyObject* arg) {
    CounterImpl* c = impl_of(o);
    if (!c) return nullptr;
    unsigned long k = PyLong_AsUnsignedLongMask(arg);
    if (k == static_cast<unsigned long>(-1) && PyErr_Occurred()) return nullptr;
    c->value += static_cast<uint32_t>(k);
    return PyLong_FromUnsignedLong(c->value);
}

PyObject* Counter_sum(PyObject* o, PyObject* arg) {
    CounterImpl* c = impl_of(o);
    if (!c) return nullptr;
    unsigned long long n = PyLong_AsUnsignedLongLong(arg);
    if (n == static_cast<unsigned long long>(-1) && PyErr_Occurred()) return nullptr;
    uint32_t r = sum_nogil(n);
    c->value += r;
    return PyLong_FromUnsignedLong(c->value);
}

PyObject* Counter_get_value(PyObject* o, void*) {
    CounterImpl* c = impl_of(o);
    return c ? PyLong_FromUnsignedLong(c->value) : nullptr;
}

PyMethodDef counter_methods[] = {
    {"add", Counter_add, METH_O, "add(k): counter += k mod 2^32, returns the new value"},
    {"sum_mod32", Counter_sum, METH_O, "sum_mod32(n): counter += sum(0..n-1) mod 2^32 (GIL released), returns the new value"},
    {nullptr, nullptr, 0, nullptr}};

PyGetSetDef counter_getset[] = {
    {"value", Counter_get_value, nullptr, "current counter value", nullptr}, {nullptr, nullptr, nullptr, nullptr, nullptr}};

PyTypeObject CounterType = {PyVarObject_HEAD_INIT(nullptr, 0)};

PyMethodDef module_methods[] = {
    {"sum_mod32", mod_sum_mod32, METH_O, "sum_mod32(n): sum of 0..n-1 mod 2^32, GIL released during the loop"},
    {nullptr, nullptr, 0, nullptr}};

PyModuleDef module_def = {PyModuleDef_HEAD_INIT, "spikeext", "cpp-spike CPython extension check", -1, module_methods,
                          nullptr, nullptr, nullptr, nullptr};

}  // namespace

PyMODINIT_FUNC PyInit_spikeext(void) {
    CounterType.tp_name = "spikeext.Counter";
    CounterType.tp_basicsize = sizeof(CounterObject);
    CounterType.tp_flags = Py_TPFLAGS_DEFAULT;
    CounterType.tp_doc = "Counter(start=0): wraps a C++ instance holding a uint32 counter";
    CounterType.tp_new = Counter_new;
    CounterType.tp_init = Counter_init;
    CounterType.tp_dealloc = Counter_dealloc;
    CounterType.tp_methods = counter_methods;
    CounterType.tp_getset = counter_getset;
    if (PyType_Ready(&CounterType) < 0) return nullptr;
    PyObject* m = PyModule_Create(&module_def);
    if (!m) return nullptr;
    Py_INCREF(&CounterType);
    if (PyModule_AddObject(m, "Counter", reinterpret_cast<PyObject*>(&CounterType)) < 0) {
        Py_DECREF(&CounterType);
        Py_DECREF(m);
        return nullptr;
    }
#ifdef __arm__
    const char* arch = "arm";
#else
    const char* arch = "host";
#endif
    PyObject* abi = PyUnicode_FromFormat("%s python %s", arch, PY_VERSION);
    if (!abi || PyModule_AddObject(m, "ABI", abi) < 0) { Py_XDECREF(abi); Py_DECREF(m); return nullptr; }
    return m;
}

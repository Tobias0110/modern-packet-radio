// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Reads of the case files of the port checks (demod / idle / rx / tx_port_check). The file formats give every field a byte count; read_bytes<N>
// checks at compile time that the object has exactly that size, read_span<B> that every element has B bytes. fread is the C interface at the call
// (cpp-style-guide.md 2.7, task 0087 A.5: these replace read_exact(FILE*, void*, size_t)).
#ifndef MODEM_TOOLS_FILE_READ_H
#define MODEM_TOOLS_FILE_READ_H

#include <cstddef>
#include <cstdio>

#include "base/span.h"

namespace port_check {

// One object (a scalar or a fixed array) of N bytes.
template <size_t N, typename T> bool read_bytes(FILE* f, T& object) {
    static_assert(sizeof(T) == N, "read_bytes: the object does not have the byte count of the file format");
    return fread(&object, 1, N, f) == N;
}

// Every element of `out`; each element has ElementBytes bytes in the file. An empty span reads nothing and succeeds.
template <size_t ElementBytes, typename T> bool read_span(FILE* f, modem::Span<T> out) {
    static_assert(sizeof(T) == ElementBytes, "read_span: the element does not have the byte count of the file format");
    const size_t n = ElementBytes * static_cast<size_t>(out.size());
    return n == 0 || fread(out.data(), 1, n, f) == n;
}

}  // namespace port_check

#endif

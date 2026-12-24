// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "base/check.h"

#include <cstdio>
#include <cstdlib>

namespace modem {

void fatal(const char* message) {
    fprintf(stderr, "fatal: %s\n", message);
    fflush(stderr);
    abort();
}

void fatal_at(const char* file, int line, const char* message) {
    fprintf(stderr, "%s:%d: assertion failed: %s\n", file, line, message);
    fflush(stderr);
    abort();
}

}  // namespace modem

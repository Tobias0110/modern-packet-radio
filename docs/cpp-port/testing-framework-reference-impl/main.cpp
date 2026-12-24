// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "../test_framework.h"

// The tests tagged "debug" need the module's debug checks (MODULE_DEBUG); the other builds skip them, so every build
// registers and counts the same tests.
int main(int argc, char** argv) {
#ifdef MODULE_DEBUG
    return test_framework::run_tests(argc, argv);
#else
    return test_framework::run_tests(argc, argv, {"debug"});
#endif
}

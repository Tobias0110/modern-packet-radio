// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Checks of programming errors (cpp-style-guide.md 5.5): MODULE_ASSERT in debug builds, fatal() in all builds.
#ifndef MODEM_BASE_CHECK_H
#define MODEM_BASE_CHECK_H

namespace modem {

// Prints the message to stderr and aborts. Used by the containers when a value or an error that is not there is accessed.
[[noreturn]] void fatal(const char* message);

// As fatal(), with the source position (used by MODULE_ASSERT).
[[noreturn]] void fatal_at(const char* file, int line, const char* message);

}  // namespace modem

#ifdef MODULE_DEBUG
#define MODULE_ASSERT(condition, message) \
    do { \
        if (!(condition)) \
            ::modem::fatal_at(__FILE__, __LINE__, message); \
    } while (0)
#else
#define MODULE_ASSERT(condition, message) \
    do { \
        (void)sizeof(condition); \
    } while (0)
#endif

#endif

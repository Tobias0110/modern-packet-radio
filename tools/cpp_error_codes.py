# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""The one list of the C++ module's error codes (cpp-style-guide.md 4.1, porting-guide.md 3; task 0081 item B4).

tools/gen_cpp_constants.py turns it into cpp/generated/error_codes.h (`enum class ErrorCode : uint16_t`), error_codes.cpp (the name table)
and error_codes.json; tests/test_cpp_constants.py and the C++ test base/error_or.test.cpp are the drift tests. A code exists for each distinct
failure a caller may want to tell apart, not for each message (the message says which value). Values are fixed once given: a new code gets a
new value in its group, a removed code's value is not reused. Expected outcomes (in particular everything from the air) are not errors but
status codes in the results (style guide 4.4): they have no entry here.

Each entry: (NAME, value, description). The value's high byte is the group.
"""

GROUPS = (
    (0x00, "general", "failures any subsystem can report"),
    (0x01, "frame", "frame and protocol fields (frame/)"),
    (0x02, "rx", "receive chain (rx/)"),
    (0xF0, "test", "test utilities only (cpp/tests/: vector and JSON readers); duplicates of general codes, never used by library code "
                   "(style guide 4.1; tests/test_cpp_constants.py scans cpp/src)"),
)

CODES = (
    # general
    ("OUT_OF_MEMORY", 0x0001, "an allocation at create() failed"),
    ("SIZE_OUT_OF_RANGE", 0x0002, "a size or capacity argument is negative, zero or too large (create() and its parameters)"),
    ("ARGUMENT_OUT_OF_RANGE", 0x0003, "a parameter is outside its domain (mode, rate index, samples per symbol, bits per symbol, spacing, order, window)"),
    ("ABOVE_CAPACITY", 0x0004, "an input is larger than the capacity the instance was created for"),
    ("OUTPUT_TOO_SMALL", 0x0005, "the caller's output span is too small or has the wrong size"),
    ("SIZE_MISMATCH", 0x0006, "input spans have inconsistent sizes or not the size the operation needs"),
    ("NOT_FINITE", 0x0007, "an input value is NaN or infinite"),
    ("CALL_ORDER", 0x0008, "a method was called in the wrong state (begin() missing, finish() twice, advance() after finish())"),
    ("NOT_SUPPORTED", 0x0009, "a configuration the port does not provide (no filter design for the rate, an option not ported, a size PFFFT refuses)"),
    ("INVALID_BIT", 0x000A, "an entry of a bit array is neither 0 nor 1"),
    ("SYSTEM_CALL_FAILED", 0x000B, "the operating system refused a call at create() or in a wait (eventfd, poll): the message carries errno"),
    # frame
    ("PAYLOAD_TOO_LONG", 0x0101, "the payload has more user bytes than the frame or the builder allows"),
    ("TEXT_NOT_ASCII", 0x0102, "a callsign byte is not printable ASCII"),
    ("FIELD_TOO_WIDE", 0x0103, "a value does not fit its header field"),
    ("RESERVED_FIELD_SET", 0x0104, "a reserved or unused field carries a value (data frames carry ack = 0)"),
    # rx
    ("DEGENERATE", 0x0201, "the numerical problem is degenerate (zero centre-tap gain, normal matrix not positive definite, no candidate or grid point evaluable)"),
    ("TOO_MANY_RESULTS", 0x0202, "more edges or candidates than the output capacity"),
    # test (task 0083 item D): the low byte repeats the general code it duplicates
    ("TEST_ARGUMENT_OUT_OF_RANGE", 0xF003, "a test utility got an input it cannot use: a file that cannot be opened or read, malformed JSON, a raw sample "
                                           "file of the wrong length, a bad hex string"),
    ("TEST_NOT_SUPPORTED", 0xF009, "a test utility meets input of a kind it does not provide: a JSON \\u escape above 0x7F (the vector files are ASCII; "
                                   "reading it as '?' would hide the difference)"),
)

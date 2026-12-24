// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// ReceivedAckQueue (task 0097 D.2): full / empty / order / wrap-around and a two-thread run (the TSan build runs it: modem_tests --suite ReceivedAckQueue).
#include "transceiver/received_ack_queue.h"

#include <thread>

#include "base/closed_types.h"
#include "base/error_or.h"
#include "frame/header.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

ReceivedAck ack_of(int64_t n) {
    ReceivedAck a{};
    a.header = header_defaults();
    a.header.type = TYPE_ACK;
    a.header.seq = static_cast<uint16_t>(n & 0xFFFF);
    a.header.ack = static_cast<uint16_t>((n * 3) & 0xFFFF);
    a.end = DeviceSample(n * 13);
    return a;
}

bool is_ack_of(const ReceivedAck& a, int64_t n) {
    return a.header.type == TYPE_ACK && a.header.seq == static_cast<uint16_t>(n & 0xFFFF) && a.header.ack == static_cast<uint16_t>((n * 3) & 0xFFFF) && a.end.index() == n * 13;
}

}  // namespace

static TestSuite received_ack_queue_suite("ReceivedAckQueue", [](Tester& it) {
    it("a capacity below 1 is refused", [] { expect_true("capacity 0", ReceivedAckQueue::create(0).is_error()); });
    it("a full queue refuses the push and keeps what it has; pop returns FIFO and false when empty; wrap-around keeps the order", [] {
        ReceivedAckQueue q = assert_ok("queue", ReceivedAckQueue::create(2));
        ReceivedAck out{};
        expect_true("pop of an empty queue", !q.pop(out));
        expect_true("push 1", q.push(ack_of(1)));
        expect_true("push 2", q.push(ack_of(2)));
        expect_true("the third push is refused", !q.push(ack_of(3)));
        expect_equals("size", 2, q.size());
        expect_true("pop 1", q.pop(out) && is_ack_of(out, 1));
        for (int64_t n = 3; n < 40; n++) {
            expect_true("push", q.push(ack_of(n)));
            expect_true("pop", q.pop(out) && is_ack_of(out, n - 1));
        }
    });
    it("two threads: 20000 ACKs arrive once, in order, with their content", [] {
        constexpr int64_t ITEMS = 20000;
        ReceivedAckQueue q = assert_ok("queue", ReceivedAckQueue::create(8));
        std::thread producer([&] {
            for (int64_t n = 0; n < ITEMS; n++)
                while (!q.push(ack_of(n)))
                    std::this_thread::yield();
        });
        int64_t wrong = 0;
        for (int64_t n = 0; n < ITEMS; n++) {
            ReceivedAck out{};
            while (!q.pop(out))
                std::this_thread::yield();
            if (!is_ack_of(out, n))
                wrong++;
        }
        producer.join();
        expect_equals("ACKs with wrong content or order", 0, wrong);
    });
});

Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# Native client guide: how to write a fast program for the modem

For the author of another program (a file transfer tool, a mail or chat client, a sensor gateway) who has never seen this repository and wants **speed**. You need Python 3 for the examples; the protocol itself is plain TCP and works from any language (section 12).

**Protocol versions (task 0073, owner 2026-11-17).** The protocol of this guide is **native protocol version 1**, the first released one (wire byte 1). Two earlier protocols existed during development: **version 1-dev** (task 0048 layout: HELLO_REPLY with the limits and `queue_limit`, `broadcast` flag, keys 1-9) and **version 2-dev** (task 0071: 1-dev plus key 10). Both are retired, never released and not supported; a HELLO with the 2-dev byte gets `ERROR` 3 "development protocol, retired". The last state of the repository that still had them is commit 28cb892. An unqualified "version 1" in the documents means the released one.

Status: the native interface exists as a simulation (emulated radio, nothing transmitted); a real radio behind it is not built yet. Every `python` example in this file is run by `tests/test_native_guide_examples.py` against the emulator, so they work as shown. Exact byte layout: `docs/native-protocol.md`. Design and reasons: `docs/native-interface.md`, ADR 0027. Numbers behind the tables: `docs/tnc-design.md` section 3.

## 1. What the native interface is, and when to use it

The modem has three ways in. All three can run at the same time on one modem; each accepts one program at a time.

| | KISS (port 8001) | ARDOP profile (port 8515) | **Native (port 8002)** |
|---|---|---|---|
| What you send | AX.25 frames | a byte stream in a connected session | **messages** (1 to about 2400 or 7900 bytes each) |
| Use it for | existing packet programs (APRS, BPQ, Linux AX.25) | existing ARDOP programs (Pat, Winlink) | **new programs written for this modem** |
| Per-item overhead | AX.25 header, 16 bytes or more | 4 bytes per data item | **0 bytes** (also with SSIDs, since task 0093) |
| You get back | nothing per frame | session events | **a result per message** (delivered, failed ...), retries, SNR, mode |
| Retries and acknowledgement | in your AX.25 program (window 7: about 30 kbit/s) | in the modem | **in the modem, per message** |
| Speed at 64-QAM 5/6 | about 30 kbit/s with a window-7 client | about 104 kbit/s (one big stream) | **about 104 kbit/s, 111 if the radio turns around as modelled** |

Rule of thumb: if the program already speaks KISS or ARDOP and you cannot change it, use that. If you write the program, use native: it is the only interface that lets you see what the radio did with each message, and the only one with no header cost.

## 2. Five-minute start

Start the modem with the emulated radio:

```sh
python3 -m tnc.server --backend radio --native-port 8002
```

`--backend radio` is the emulated radio: one station (callsign `OE3AAA`) with a simulated partner `OE3BBB`, 22 dB SNR with 5 Hz fading, automatic mode, running on the wall clock. Everything you send to `OE3BBB` is carried over the emulated channel and acknowledged. `--native-port` is off by default; the server binds to 127.0.0.1.

Run the examples from the repository root (so that `tnc` can be imported), or copy `tnc/native_client.py`, `tnc/native_wire.py` and `tnc/callsign.py` next to your program. The client is standard library only; only `fill_plan` (section 5) also needs numpy.

```python
import os
from tnc.native_client import NativeClient

PORT = int(os.environ.get("MODEM_PORT", 8002))

c = NativeClient.connect("127.0.0.1", PORT, "myapp")        # sends HELLO, waits for HELLO_REPLY and the LIMITS that follow it
print("station", c.info.callsign, "- longest message", c.limits.max_frame, "bytes")

# Messages for us arrive here, from the reader thread (or use c.recv() / c.messages(), section 3).
c.on_message = lambda m: print("received", m.data, "from", m.source, "SNR", m.snr_db)

r = c.send("OE3BBB", b"hello from myapp", timeout=60)       # reliable; blocks until the result is known
print(r.name, "| retries", r.retries, "| mode", r.mode, "| air time", r.air_s, "s | SNR", r.snr_db, "dB")
assert r.name == "delivered"
c.close()
```

`send()` waits for the result. That is fine for a first test and wrong for speed: see section 5.

The emulator has only one station on its port. To see both ends (one program sends, another receives), run two emulated stations on two ports. The script below does that; it is also the way to set the channel (SNR, fading) for tests, see section 11. Start it, leave it running, and point the senders at port 8002 and the receivers at 8003:

```python emulator
import os
import threading
from tnc import radiolink
from tnc.native import NativeServer

PORT = int(os.environ.get("MODEM_PORT", 8002))                # station A = PORT, station B = PORT + 1
SNR_DB = float(os.environ.get("MODEM_SNR", 30))               # SNR in 34 kHz, as in all our documents
FADING_HZ = float(os.environ.get("MODEM_FADING_HZ", 0))       # 0 = no fading, 5 = the STRESS scenario

a, b = radiolink.radio_pair(snr_db=SNR_DB, fd_hz=FADING_HZ, calls=("OE3AAA", "OE3BBB"))
NativeServer(a, port=PORT).start()
NativeServer(b, port=PORT + 1).start()
print("ready: OE3AAA on", PORT, "- OE3BBB on", PORT + 1, flush=True)
threading.Event().wait()
```

A receiver is a loop over `c.messages()`. Connect it to the other station (port 8003 with the script above):

```python receive
import os
from tnc.native_client import NativeClient

PORT = int(os.environ.get("MODEM_PORT", 8002))                # the receiving station's native port

c = NativeClient.connect("127.0.0.1", PORT, "myreceiver")
for m in c.messages():                                        # ends when the connection closes
    if m.foreign:                                             # addressed to another station: see section 8
        continue
    print("from", m.source, len(m.data), "bytes:", m.data[:40], "| SNR", m.snr_db, "dB, mode", m.mode)
```

## 3. The message model

A message is a block of bytes (1 to `max_frame`) for one destination callsign. The modem sends it in a burst and tells you what happened. You never see frames, ACKs or bursts.

```python
import os
from tnc.native_client import NativeClient

PORT = int(os.environ.get("MODEM_PORT", 8002))
c = NativeClient.connect("127.0.0.1", PORT, "myapp")

# reliable (default): ACK requested, repeated by the modem if lost
a = c.send_nowait("OE3BBB", b"important", reliable=True, max_retries=3)
# not reliable: one transmission, no ACK; the result is 'sent'
b = c.send_nowait("OE3BBB", b"telemetry 17.3 C", reliable=False)
# gives up if it is still queued after 20 s (result 'expired')
d = c.send_nowait("OE3BBB", b"stale after 20 s", deadline_ms=20_000)
# urgent: its destination queue is served before others
u = c.send_nowait("OE3BBB", b"ping from the chat window", priority=1)
# goes alone in its own burst, never aggregated with other messages
n = c.send_nowait("OE3BBB", b"alone", no_aggregate=True)
# can be taken back while it is still queued (the result is then 'cancelled')
x = c.send_nowait("OE3BBB", b"never mind")
c.cancel(x)

for mid in (a, b, d, u, n, x):
    r = c.wait_result(mid, timeout=60)
    print(mid, r.name, "reason", r.reason, "retries", r.retries)
c.close()
```

**Results** (`TxResult.name`):

| result | meaning |
|---|---|
| `delivered` | the receiver acknowledged every codeword of the message (also when other messages of the same burst were lost) |
| `sent` | an unreliable message or a broadcast was transmitted; nobody was asked |
| `failed` | `max_retries` used up (`reason` 0), or the station did not answer a probe (`reason` 6, "unreachable": it is not on the air or not heard now) |
| `expired` | `deadline_ms` passed while the message was still queued |
| `cancelled` | you cancelled it while it was queued |
| `refused` | not queued. `reason` 1 too long (above `max_frame` now), 3 bad destination callsign, 4 empty, 5 duplicate `msg_id`, 7 `source` is not one of your local calls |

**Retries.** `max_retries` counts retransmissions of the message (the client library sends 3). The radio layer first repeats the lost codewords of a burst by itself, up to 3 times; a message that still failed goes back to the front of its queue for another burst until the budget is spent. `TxResult.retries` is the number of transmissions minus one.

**Order and duplicates.** Messages to one destination are sent in the order you queued them. A message that had to be repeated can arrive after later messages of its first burst, and can arrive twice if only the ACK was lost. **Delivery is at least once, ordered by first transmission.** If your protocol needs strict order or no duplicates, put a sequence number in your own message header (section 5 shows one).

**Cancel** works only while the message is still in the modem's queue. Once it is in a burst, `cancel` is ignored and the normal result follows.

**Deadline.** A deadline is the time the message may wait in the queue plus its retries. The modem drops it at the deadline (also when a retry would start after it). Use it for data that is worthless late (positions, chat typing state). Leave it 0 for files.

**Priority.** `priority=1` is served before priority 0 to the same station. It does not interrupt a burst that is already on the air (at most 3 s, usually 0.5 s at 64-QAM).

**no_aggregate.** Normally the modem puts queued messages for the same station into one burst. Use `no_aggregate=True` only when a message must not wait for company or be lost together with its neighbours. It costs goodput with small messages (section 5).

**Broadcast.** Destination `""` sends to everyone: base mode, no ACK, result `sent`. Do not use it for data you care about.

## 4. Receiving

`c.recv(timeout)` returns one message or `None`; `c.messages()` iterates until the connection closes; or set `c.on_message = fn` (called from the reader thread; the queue is then not used). A received message (`RxMessage`) has `source` (callsign, with `-SSID` if the sender used one), `data`, `dest` (which of your calls was addressed, empty = the station), `broadcast`, `foreign`, `snr_db`, `mode`, `rate`, `seq` (burst number) and `t` (link clock, seconds).

Only whole, correct messages are delivered. Nothing partial, nothing corrupt (every codeword has a CRC).

## 5. Sizing and keeping the modem busy

This section is why you read the guide. The modem sends one **burst** at a time (up to 7936 user bytes or 3 s on the air) and waits for an acknowledgement after it. Every burst costs a fixed time (preamble, header, turn-around, ACK) of about 0.05 to 0.09 s. At 64-QAM 5/6 the payload of a full burst takes only 0.5 s, so the fixed time is a large share. **Goodput depends on how many bytes ride in each burst.**

End-to-end goodput on a clean channel at 28.3 ksym/s, in kbit/s, by user bytes in one burst. Two columns, as everywhere in this project: **conservative** = burst time + 90 ms per exchange, **protocol** = burst time + 53.25 ms (what the protocol model promises if the radio hardware turns around that fast). No measurement on a real radio exists yet; treat the conservative column as the planning number. Source: `analysis/results/two_column_0052/results.json`.

| user bytes in the burst | 64-QAM 5/6: burst | conservative | protocol | 16-QAM 3/4: burst | conservative | protocol |
|---|---|---|---|---|---|---|
| 256 | 52 ms | 14.4 | 19.5 | 62 ms | 13.4 | 17.7 |
| 512 | 68 ms | 26.0 | 33.9 | 89 ms | 22.9 | 28.9 |
| 1024 | 99 ms | 43.4 | 53.8 | 141 ms | 35.5 | 42.3 |
| 2048 | 161 ms | 65.2 | 76.4 | 245 ms | 49.0 | 55.0 |
| 4096 | 286 ms | 87.2 | 96.6 | 452 ms | 60.4 | 64.8 |
| 7936 (full) | 520 ms | **104.1** | **110.8** | 842 ms | **68.1** | **70.9** |

QPSK 1/2 at 28.3 ksym/s reaches 25.0 / 25.3 kbit/s at 7936 B. The table is by bytes per burst, not by message size: ten 100-byte messages queued together are one 1000-byte burst. What matters is that the **burst is full**. A burst with 256 bytes in it runs at about a seventh of the speed of a full one.

**Why one big message per burst is the best case.** Each message costs 2 bytes of item header, each burst 2 bytes per codeword for offsets, and each message produces one TX_RESULT to handle. Fewer, larger messages mean fewer results and less per-message work for your program. A message is also the unit of delivery: it is delivered when all its codewords are acknowledged. The price of a big message is that a lost codeword delays the whole message (the modem repeats only the missing codewords, so the radio cost is small, but your result comes later) and that it cannot be bigger than `max_frame` (section 6).

**The burst-filling rule.** The modem takes queued messages in order until the next one would not fit the burst limit (7936 bytes or 3 s on the air). A message size that does not divide the burst evenly leaves the burst short. In automatic mode no message may exceed 2414 bytes (section 6), so three such messages give a burst of 7278 bytes, 92 % full, about 2 kbit/s lost at 64-QAM 5/6. Pick the size so that n messages fill the burst exactly:

```
U    = user bytes of a full burst (7936 at 28.3 ksym/s; less if the 3 s air-time limit comes first)
item = message length + your header + 2                        the "item" is what goes into the burst
fits : n items need   n * item + 2 * codewords   <= U         (2 offset bytes per codeword of 496 bytes)
n    = the smallest count for which   item <= max_frame
```

You do not have to compute this: **`c.fill_plan(peer, overhead=0)`** returns `(message_length, n_per_burst, burst_user_bytes)`. It asks the modem for `max_frame`, the burst limits and the mode of the next burst to that station, and applies the rule (code and derivation: `tnc/fillplan.py`). Worked examples at 64-QAM 5/6, 28.3 ksym/s, automatic mode (`max_frame` 2414, burst 7936 B):

* No header of your own: **4 messages of 1974 bytes**. Burst: 4 x (2 + 1974) + 32 offset bytes = 7936 bytes, 100 % full. (Three messages of 2414 would leave 8 % empty.)
* A 4-byte sequence number in front of every message (`overhead=4`): **4 messages of 1970 bytes of payload** (1974 with your header). Still exactly 7936. Another case: the burst cap set to 4000 bytes (`set_burst_bytes(4000)`) with the same header: `plan(2414, 4000, 3.0, 10, 0, overhead=4)` is **2 messages of 1985 bytes**, burst 4000 bytes.

```python
from tnc import fillplan

for cap, overhead in ((7936, 0), (7936, 4), (4000, 4)):
    length, n, burst = fillplan.plan(2414, cap, 3.0, 10, 0, overhead)   # max_frame, burst bytes, burst seconds, mode 10, rate 0
    print(f"burst cap {cap} B, own header {overhead} B: {n} messages of {length} B payload = burst of {burst} B")
    assert burst <= cap
assert fillplan.plan(2414, 7936, 3.0, 10, 0, 0) == (1974, 4, 7936)
assert fillplan.plan(2414, 7936, 3.0, 10, 0, 4) == (1970, 4, 7936)
assert fillplan.plan(2414, 4000, 3.0, 10, 0, 4) == (1985, 2, 4000)
```

In a fixed 28.3 ksym/s mode `max_frame` is 7902, so one message of 7902 bytes fills the burst (`fill_plan` returns `(7902, 1, 7936)`). In the slowest mode (QPSK 1/2 at 7.08 ksym/s) the 3 s limit holds only 2414 bytes, and `fill_plan` returns `(2414, 1, 2426)` for it. That is also its answer for a station the modem has not heard yet. A sender that streams to a new station and expects the link to climb passes `unknown=(10, 0)` (plan for 64-QAM 5/6 at 28.3 ksym/s), as the example below does; ask again when the first results show the real mode.

**Keep the queue full.** The modem builds a burst from what is queued when the channel is free. If the queue is empty at that moment, a short burst goes out, and the burst limits cannot help. Rules:

1. **Never wait for a result before sending the next message.** `c.send()` (blocking) is for tests and for one-off messages. For a stream use `send_nowait` and collect results later.
2. **Keep at least two bursts queued** (about 16 kB at 64-QAM). A window of three bursts, as in the example below, is plenty. `c.buffer` is the number of bytes still in the modem's queue (the last `BUFFER` frame); you may use it instead of counting yourself.
3. **Back-pressure is automatic.** When the queue is above 4 x `max_burst_bytes` (4 bursts; the factor is `wire.QUEUE_FACTOR`, `c.limits.max_burst_bytes` is the burst size), the server stops reading your socket until it drains; `send_nowait` then blocks. You will not get an error. But do not rely on it as flow control, because your results and queries wait behind it too.
4. **Ask `fill_plan` again** after a mode change, a change of the burst limits, or when a `TxResult` reports another `mode`/`rate` than you planned for. A plan stays valid until then.

A complete streaming sender with a window, a sequence number, `fill_plan`, and a repeat of failed chunks:

```python
import os
import struct
import time
from tnc.native_client import NativeClient

PORT = int(os.environ.get("MODEM_PORT", 8002))
PEER = "OE3BBB"
data = bytes(range(256)) * 160                                   # 40 kB to send

c = NativeClient.connect("127.0.0.1", PORT, "streamer")
HEADER = 4                                                       # our own header: 4-byte sequence number
length, per_burst, burst = c.fill_plan(PEER, overhead=HEADER, unknown=(10, 0))   # payload bytes per message; see below for `unknown`
chunks = [data[i:i + length] for i in range(0, len(data), length)]
window = 3 * burst                                               # bytes we allow in the modem's queue
in_flight, queued, done, t0 = {}, 0, 0, time.time()              # msg_id -> (seq, size), bytes queued, chunks delivered

todo = list(range(len(chunks)))
while todo or in_flight:
    while todo and queued + length + HEADER <= window:           # fill the window first ...
        seq = todo.pop(0)
        mid = c.send_nowait(PEER, struct.pack(">I", seq) + chunks[seq])
        in_flight[mid] = (seq, len(chunks[seq]) + HEADER)
        queued += len(chunks[seq]) + HEADER
    mid = min(in_flight)                                         # ... then wait for the OLDEST result only
    r = c.wait_result(mid, timeout=120)
    seq, size = in_flight.pop(mid)
    queued -= size
    if r.name == "delivered":
        done += 1
    else:
        todo.insert(0, seq)                                      # failed or refused: send this chunk again
        assert r.name != "refused", r.reason
print(f"{done} messages of {length} B (+{HEADER} B header), {per_burst} per burst, {len(data) * 8 / (time.time() - t0) / 1000:.0f} kbit/s wall clock")
assert done == len(chunks)
c.close()
```

(The speed printed here is the speed of the emulator on your computer, not of a radio.)

## 6. Limits

* **`max_frame`**: the longest message the modem accepts *now*. **2414 bytes in automatic mode, 7902 bytes in a fixed 28.3 ksym/s mode** (burst 7936 bytes minus 2 bytes prefix minus 2 bytes per codeword for 16 codewords). A longer message is **refused, never split** (`refused`, reason 1). Split your data yourself.
* **Why 2414 in automatic mode:** the rate controller may pick the slowest mode (QPSK 1/2 at 7.08 ksym/s) at any time, and in that mode the 3 s burst limit allows only 2414 bytes. A message must fit one burst in every mode, so the limit is the one of the slowest. It costs nothing when you follow section 5: four messages of 1974 bytes fill the 7936 bytes burst, so goodput in automatic mode is within 0.5 kbit/s of a fixed 64-QAM mode (108.7 against 109.2 kbit/s as emulated, `apps/filexfer/README.md`).
* Smaller burst limits (`set_burst_bytes`, `set_burst_airtime`) lower `max_frame` and goodput. At 64-QAM 5/6 a 2048 byte cap gives 65 kbit/s against 104 (conservative column).
* **`c.max_message_length()`** asks the modem for the limit again (QUERY_LIMITS). The limit follows the mode and the burst limits, so call it **after every mode or limit change** (also one made from the KISS side: subscribe to the `SETTING_CHANGED` event, below) and before each large transfer.
* Callsigns: 3-7 characters A-Z / 0-9, optional `-SSID`. Anything else is refused as a bad destination.
* The server accepts one native client; a second one gets `ERROR` busy and is closed.

```python
import os
from tnc import native_wire as W
from tnc.native_client import NativeClient

PORT = int(os.environ.get("MODEM_PORT", 8002))
c = NativeClient.connect("127.0.0.1", PORT, "limits")
c.subscribe(1 << W.EV_SETTING_CHANGED)                    # tell me when a KISS client changes the mode or the limits

print("limit now:", c.max_message_length())               # 2414 in automatic mode
r = c.send("OE3BBB", bytes(3000))                         # too long for automatic mode
print(r.name, "reason", r.reason)                         # refused, reason 1
assert (r.name, r.reason) == ("refused", W.R_TOO_LONG)

assert c.set_mode(10, 0)                                  # fix 64-QAM 5/6 at 28.3 ksym/s
print("limit in the fixed mode:", c.max_message_length()) # 7902
assert c.max_message_length() == 7902
assert c.set_mode(None, None)                             # back to automatic
assert c.max_message_length() == 2414
c.close()
```

## 7. SSIDs and local calls

The station has a primary callsign (`c.info.callsign`, `c.info.local_calls[0]`) and up to 10 more local calls (`c.set_local_calls([...])`, primary first, e.g. `OE3TEC`, `OE3TEC-1`, `OE3CLB`). The sender's base callsign is what goes on the air as the source (ADR 0008: the callsign is always in clear); its SSID travels in the burst header next to it. **Every SSID is a station of its own** (task 0093, owner 2026-12-15): `OE3XYZ-1` and `OE3XYZ-5` may be two modems at two sites.

* **Destination with SSID**: `c.send("OE3XYZ-1", data)`. The radio partner is the full call: rates, queue and ACK are per full call, so `OE3XYZ-1`, `OE3XYZ-5` and `OE3XYZ` are three partners (messages to them never share a burst). Only the station that has `OE3XYZ-1` among its local calls takes the burst and answers it; for every other station it is a foreign burst (shown only with the receive filter off). `m.dest` tells which of your local calls a message was sent to.
* **Source with SSID**: `c.send(dest, data, source="OE3TEC-B")`; `source` must be one of your local calls, else the result is `refused`, reason 7. One burst carries messages of one local call to one destination call only.
* **Cost**: an SSID costs no bytes on the air (the header carries it); `fill_plan` has no SSID argument (owner, 2026-12-16: no backward compatibility).
* SSIDs are 0-15 or one letter A-Z, `-0` means none. Aliases (a digipeater call like `WIDE1-1`) are entered as extra local calls.

```python
import os
from tnc.native_client import NativeClient

PORT = int(os.environ.get("MODEM_PORT", 8002))
c = NativeClient.connect("127.0.0.1", PORT, "ssid-demo")
old_calls = c.get_local_calls()
assert c.set_local_calls(["OE3AAA", "OE3AAA-1", "OE3CLB"])                  # primary first; the primary's base is the on-air source
r = c.send("OE3BBB", b"from a local call with SSID", source="OE3AAA-1")   # the header carries the SSID: 0 bytes more
print(r.name, "| local calls:", c.get_local_calls())
print("fill plan with SSIDs:", c.fill_plan("OE3BBB-1"))
r = c.send("OE3BBB", b"x", source="OE3XXX")                                 # not our call
print(r.name, "reason", r.reason)                                           # refused, reason 7
assert (r.name, r.reason) == ("refused", 7)
c.set_local_calls(old_calls)
c.close()
```

## 8. First contact, the station profile, receive filter

**First contact.** The first message to a station the modem has not heard has no rate estimate. The modem does not guess a high mode and lose a long burst. By default it sends a **ping** first: a header-only burst (no payload, about 0.09 s with the ACK) whose ACK carries the SNR, and then starts the real burst at the mode that SNR allows (`--first-contact b2`, the default). You do not do anything: the first message of a new partner simply takes about 0.1 s longer. If the ping gets no answer after three tries, the message fails at once with `failed`, reason 6 (unreachable) instead of sending a long burst into nothing. Other policies (`--first-contact a|b|c|d`) exist for experiments; `a` is the old behaviour (first burst as large as the limits allow).

An old estimate is checked the same way: before a long burst, if the estimate is older than the profile's validity time, the modem pings again (cost about 0.09 s).

**Station profile** (`--profile`, or `c.set(W.K_PROFILE, bytes([n]))`, 0 fixed, 1 mobile, 2 auto). It tells the modem how fast the channel changes:

* **`auto`** (default): starts like `fixed` and switches a station to the `mobile` behaviour when the SNR reports of that station vary more than a fixed station's should. Use it unless you know better.
* **`fixed`**: both stations stay put (a home station against a hill-top digipeater). Estimates are trusted for 300 s, so there is almost never a ping: best goodput on a stable link.
* **`mobile`**: a moving station or a fading path. Estimates are trusted for 30 s and a burst longer than 0.3 s on the air gets a ping first when the estimate is older (for `fixed`: 300 s and 1 s): fewer lost long bursts, a little less goodput (about 0.09 s per ping).
* `legacy` (flag only): the behaviour before the study, no first-contact policy; for comparisons.

**Receive filter** (`--rx-filter on|off`, key 8 `RX_FILTER`). **Off is the default: the modem monitors**, and every decoded burst reaches you, including messages for other stations. Those carry `m.foreign == True`. Your program must ignore them unless you want to display them (a monitor, a map). With the filter on, only bursts for a local call, an alias or broadcast arrive. Switch it on if your program should never see other traffic.

## 9. Settings

All settings are changed with `c.set_*` and return `True` if the modem accepted them (`False`: bad arguments, nothing changed). They are the same as the KISS SETHARDWARE settings, and the last writer wins.

| setting | client call | server flag | range / default |
|---|---|---|---|
| mode and rate | `c.set_mode(mode, rate)`; `(None, None)` = automatic | none | mode 0 (QPSK 1/2) ... 10 (64-QAM 5/6); rate 0/1/2 = 28.3/14.15/7.08 ksym/s; default automatic |
| transmit power | `c.set_power(dbm)`; `None` = default | none | default chosen by the modem; at the antenna port |
| burst bytes | `c.set_burst_bytes(n)` | `--max-burst-bytes N` | 16 ... 7936, default 7936 |
| burst air time | `c.set_burst_airtime(s)` | `--max-burst-airtime S` | 0.2 ... 10 s, default 3.0 |
| min ACK delay | `c.set_min_ack_delay(s)` | `--min-ack-delay-ms MS` | 0 ... 0.5 s, default 0; set 59.5 ms (`tnc.limits.HACKRF_MIN_ACK_DELAY_S`, the `hackrf` hardware profile; wire unit 1 ms, so 60) on both ends for a half-duplex HackRF partner |
| local calls | `c.set_local_calls([...])` | none | 1 ... 11 calls |
| profile | `c.set(W.K_PROFILE, bytes([n]))` | `--profile` | fixed / mobile / **auto** |
| receive filter | `c.set(W.K_RX_FILTER, bytes([n]))` | `--rx-filter` | **off** / on |
| hardware profile | `c.set_hw_profile(name)` / `c.get_hw_profile()` | `--hw-profile NAME or FILE` | **protocol** / sdr-dev / hackrf / sdr-dev-stamped / sdr-dev-burststart / sdr-dev-stream / h3_batch_neon / h3_batch_scalar / h3_streaming / h3_unknown_peer / pi4_batch_neon / pi4_batch_scalar / pi4_unknown_peer / pi4_hat150 (the h3_* and pi4_* presets: decode model of the peer, version 2; **`pi4_hat150` is the product profile and the image default** since 2026-12-16, what each preset is: `docs/hardware/hw-profiles.md`); normally the station operator's choice, not the application's |
| decode model of the peer (ACK as soon as ready) | `c.set_decode_model(c0, c1, (c2_0, c2_1, c2_2), k, m)` / `c.get_decode_model()` | none (use `--hw-profile h3_...`) | c0 0 ... 50 ms, c1 0 ... 10 us per bit, c2 0 ... 100 us per symbol x 3 symbol rates, k 0 ... 4, m 0 ... 50 ms (28 bytes since task 0072); protocol version 2 (against a version-1 server `set_decode_model` returns False and `get_decode_model` None) |

**Decode model and the ACK (task 0071).** The modem acknowledges a burst as soon as its decoder is done and the sender waits `TA + ACK + m + max(0, f x (1 + k) - TA/2)` for the ACK, f being the decode time of the PEER (c0 + c1 x information bits + c2 x symbols). Until the peer's type is announced over the air (a later frame version), the station operator sets it once for all peers: `--hw-profile h3_batch_neon` (peer = our NEON board, 90.4 kbit/s at 64-QAM 5/6 with 7936 B bursts -> about 85.3 with the TX build model of task 0075: start delay `prep_s` 0.010 + 31.5 ms build -> **about 64.9 with the decode model fitted to the board, task 0076: c0 17.77 ms, c1 0.244 us, c2 21.07 / 24.05 / 29.37 us; the real C++ decoder takes 0.60-0.78 of the burst air time at 28.3 ksym/s**), `h3_batch_scalar` (a peer with a scalar build: 82.4 -> about 78.2 -> about 60.6 kbit/s there). All four h3 presets (`h3_batch_neon`, `h3_batch_scalar`, `h3_streaming`, `h3_unknown_peer`) carry a TX build model (`build_t0_s`, `build_t1_s_per_bit`, `build_t2_s_per_symbol`: the batch build of our own TX burst, 9 ms at 64-QAM 5/6 2048 B up to 129 ms at QPSK 1/2 7936 B; start delay = `prep_s` + build time, task 0075; the first-block start is a later task); `prep_s` is 0.010 in every preset; `protocol`, `sdr-dev` and `hackrf` have no build term. **A peer of unknown type is assumed `h3_unknown_peer`** (owner 2026-11-17, task 0073: the `h3_batch_neon` coefficients with `k` 1.5; the NEON decoder is the board default and a scalar build behind it loses nothing: 82.4 kbit/s as matched, a NEON peer 0 kbit/s); `h3_batch_neon` (k 1.0) is the matched preset of a known NEON peer and the product default of the image. Telling the modem the real type is still best: `h3_batch_scalar` (the cost of the wrong assumption is in `analysis/results/ack_mismatch_0072/report.md`, task 0072 item 1c), `h3_streaming` (a streaming decoder: 103.3 -> about 96.8 with the build model). The old fixed delay (`min_ack_delay_s` 90 ms) gives 85.1 and fails at every 7936 B burst below 64-QAM 3/4; `min_ack_delay_s` stays valid as the one floor for the sender's radio turn-around (HackRF partner 59.5 ms; default 0) and every client keeps using it. An application normally does nothing: `c.get_decode_model()` shows what is active, `c.set_decode_model(...)` replaces the numbers (for example with c0 / c1 / c2 measured on the peer; ranges above). If the peer is slower than the model the ACK arrives after the sender's time-out: the burst is repeated, your message is still delivered once, only the goodput drops (a model that is too small by a factor 4 costs 6.7 kbit/s at 64-QAM 5/6, a model too large costs about 0.2). Wire format: `docs/native-protocol.md` section 2a.

The hardware profile (the timing of the radio chain: ACK slot, ACK time-out, minimum ACK delay, latencies; docs/tnc-design.md section 17) is the station's business: the application does not see or need it, except that `c.query_limits().hw_profile` reports the active preset name and `min_ack_delay_ms` follows it.

Every limit that is smaller than the default lowers goodput; the burst cap hurts most (the table in section 5). Set the mode only for tests: automatic mode follows the channel, and a fixed 64-QAM mode on a poor channel loses every burst. `c.query_rx()` (the last received burst: SNR, mode, rate) and `c.query_peer("OE3XYZ")` (mode and rate the next burst to that station would use, SNR estimate and its age) show what the modem knows. Optional events: `c.subscribe(mask)` then read `c.events` (TX start/end, setting changed).

## 10. Errors and reconnecting

* `NativeClient.connect` raises `NativeError` if the server refuses (wrong token, busy, version) or does not answer, and `OSError` if nobody listens.
* `ConnectionError` is raised by blocked calls when the connection is lost. `TimeoutError` comes from `wait_result(timeout=...)` and from queries. After a `TimeoutError` of `wait_result` the message may still be sent; the result can arrive later (`c.results()` collects them).
* **After a reconnect, messages that were queued in the modem are cancelled** (a client that disconnects has its queue dropped). Results you never received are lost: your program must know which messages it has not seen `delivered` and send them again. This is why a sequence number in your own header (receiver drops duplicates) is the right design.
* A token is needed only if the server is not bound to 127.0.0.1 (`--native-host` with `--native-token`); the token travels in clear.
* `c.errors` lists `ERROR` frames from the server.

```python
import os
import time
from tnc.native_client import NativeClient, NativeError

PORT = int(os.environ.get("MODEM_PORT", 8002))


def connect(tries=5):
    for attempt in range(tries):
        try:
            return NativeClient.connect("127.0.0.1", PORT, "robust", timeout=5)
        except (OSError, NativeError) as e:                       # nobody listening yet, or busy
            print("connect failed:", e)
            time.sleep(min(2 ** attempt, 10) * 0.1)               # back off (shortened for the demo)
    raise SystemExit("modem not reachable")


def send_all(messages):
    """Send everything; after a lost connection reconnect and send what was not delivered."""
    pending = list(messages)
    while pending:
        c = connect()
        try:
            ids = {c.send_nowait("OE3BBB", m): m for m in pending}
            for mid, m in ids.items():
                if c.wait_result(mid, timeout=60).name == "delivered":
                    pending.remove(m)
            c.close()
        except (ConnectionError, TimeoutError) as e:
            print("lost the modem:", e)
    return pending


assert send_all([b"one", b"two", b"three"]) == []
```

## 11. Testing without a radio

* **Emulator on the command line:** `python3 -m tnc.server --backend radio --native-port 8002` (one station and a simulated partner `OE3BBB`; channel fixed at 22 dB SNR, 5 Hz fading). Add `--profile fixed|mobile|auto`, `--first-contact b2`, `--max-burst-bytes N`, `--max-burst-airtime S`, `--min-ack-delay-ms MS`, `--rx-filter on`. **There are no loss, SNR or fading flags on the command line.**
* **Two stations, your own channel:** the `emulator` script in section 2: `MODEM_SNR=14 MODEM_FADING_HZ=5 python3 emulator.py` (save it from section 2 as `emulator.py`). It uses the same emulated channel as all our simulations: the codeword error rate comes from measured curves, with Rayleigh fading when `MODEM_FADING_HZ` is above 0. Lower the SNR until the first `failed` results appear to test your retry logic: at 64-QAM, 22 dB with 5 Hz fading is the STRESS scenario of ADR 0005.
* The emulator runs on the wall clock. Results carry link-clock times (`TxResult.t`, `RxMessage.t`) and `air_s`, the air time the message rode in; use those, not `time.time()`, when you judge goodput. Emulated air times are the real ones (a 7936 byte burst at 64-QAM 5/6 is 0.52 s), so a 1 MB transfer takes about 80 s in the emulator, as it would on the air.
* The tests of this repository (`tests/test_tnc_native*.py`, `tests/test_filexfer_native.py`) show how to run two servers in-process with a virtual clock.

## 12. Other languages: the wire protocol

TCP. Every frame is `type` (1 byte) + `length` (3 bytes, big endian, payload only) + payload. Integers are big endian; a string is one length byte + the bytes. The first frame must be `HELLO` (10 s limit); the modem answers `HELLO_REPLY`. **Unknown frame types are ignored by both sides**, so you can skip what you do not know. The full tables and the hex examples are in `docs/native-protocol.md` section 6; these are the ones you need first:

```
HELLO "demo", no token          01 000007 | 01 | 04 64656d6f | 00
SEND id 1, reliable, to OE3XYZ, "hi", max_retries 3, no deadline
                                02 00000e | 00000001 | 01 | 06 4f453358595a | 6869
                                (flags: bit 0 reliable, bit 3 urgent, bit 4 max_retries u8 follows, bit 5 deadline_ms u32 follows: defaults are not sent)
CANCEL id 1                     03 000004 | 00000001
TX_RESULT id 1 delivered, 0 retries, SNR 20.5 dB, mode 10 rate 0, air 100 ms, t = 1.0 s
                                83 000017 | 00000001 | 00 | 00 | 00 | 00cd | 0a | 00 | 00000064 | 00000000000f4240
```

Fifteen lines of Python that do the same without the client library:

```python
import os
import socket
import struct

PORT = int(os.environ.get("MODEM_PORT", 8002))


def frame(kind, payload):
    return bytes([kind]) + len(payload).to_bytes(3, "big") + payload


def read_frame(sock):
    head = b""
    while len(head) < 4:
        head += sock.recv(4 - len(head))
    body = b""
    while len(body) < int.from_bytes(head[1:], "big"):
        body += sock.recv(int.from_bytes(head[1:], "big") - len(body))
    return head[0], body


s = socket.create_connection(("127.0.0.1", PORT), timeout=60)
hello = bytes([1]) + bytes([4]) + b"demo" + bytes([0])                      # version 1, name "demo", empty token
assert frame(0x01, hello).hex() == "01000007" + "01" + "04" + "64656d6f" + "00"       # the hex line above
s.sendall(frame(0x01, hello))
kind, body = read_frame(s)
assert kind == 0x81 and body[0] == 1                                         # HELLO_REPLY: version 1, then the local callsigns (str8 each, primary first)
print("callsign", body[2:2 + body[1]].decode())
kind, body = read_frame(s)
assert kind == 0x87                                                          # LIMITS follows at once
print("max_frame", int.from_bytes(body[:2], "big"))

# SEND: msg_id 1, flags 1 (reliable; no max_retries / deadline field: the defaults 3 and 0 are not sent), dest "OE3BBB", payload "hi"
send = struct.pack(">IB", 1, 1) + bytes([6]) + b"OE3BBB" + b"hi"
s.sendall(frame(0x02, send))
while True:
    kind, body = read_frame(s)
    if kind == 0x83:                                                         # TX_RESULT; BUFFER (0x85) and others come in between
        msg_id, result = struct.unpack(">IB", body[:5])
        print("message", msg_id, "result", ("delivered", "sent", "failed", "expired", "cancelled", "refused")[result])
        break
s.close()
```

## 13. What not to do

* **Do not wait for each result before sending the next message.** Every message then rides in a burst of its own: 256-byte messages give 14.4 kbit/s instead of 104 (the first row of the table).
* Do not send messages of 100-500 bytes one at a time when you have more data: queue them together, or build bigger messages.
* Do not use a message size that is "round" (2048, 2000). Ask `fill_plan`; a wrong size leaves 8 % of every burst empty.
* Do not assume messages that fail were not sent: a lost ACK means the receiver may have it. Handle duplicates (sequence numbers).
* Do not ignore `m.foreign`. With the default receive filter off, your program sees every station's messages.
* Do not read `max_frame` once at start and keep it: it follows the mode and the burst limits.
* Do not set a fixed high mode "to be fast". Automatic mode is within 0.5 kbit/s of the best fixed mode on a clean channel and keeps working when the channel gets worse.
* Do not use `no_aggregate` or `priority=1` for bulk data; they exist for the few messages that must not wait.
* Do not put secrets in messages. Amateur radio rules: nothing is encrypted, and the callsign is in every frame.
* Do not run two native programs on one modem: the second is refused. One program, one connection; several streams in that program share the queue.
* Do not expect a radio yet. This interface runs on the emulator only; transmission needs a radio backend and the owner's explicit go-ahead, and every frame on the air carries the station's callsign.

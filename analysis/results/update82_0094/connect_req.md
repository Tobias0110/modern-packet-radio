# Task 0094 D: CONNECT_REQ without `src_ssid` / `dst_ssid`

**Size (stated first):** 3 code files (`tnc/session_wire.py`, `tnc/session.py`, `sim/session_vectors.py`), 1 vector file regenerated
(`sim/vectors/session/vectors.json`, 12 cases, old 4-byte form now in `rejected_by_parse`), 4 test files touched
(`test_session_0049.py`, `test_session_vectors_0049.py`, `test_rx_filter_0052.py`, `test_protocol_inventory.py`), 6 documents, `docs/protocol-inventory.json`.
No C++ code reads the session items (`git grep` over `cpp/`: none), nothing to change there. About an hour of work.

**Change.** `connect_req(sid)` = 2 bytes (`type`, `sid`). The called local call is the one whose full-call hash is the burst's destination (unchanged since
task 0093); the agreement check of the two SSID bytes (and its `bad_items` / `CANCELPENDING` path) is gone because there is nothing to compare. ARQCALL path:
the target's full call, SSID included, goes into the destination hash only (`Session` already sent through `radiolink` with the full call; no change needed).

**Redundancy check:** -2 bytes per connect request (one per session; 4 -> 2 bytes), 0 kbit/s on every data row, no new field, no reserved field.

**Connect time (virtual clock, 1 ms steps, lossless fixed 64-QAM, `tests/test_session_0049.py` `Pair`):** called side CONNECTED 101 ms before and after,
caller side 202 ms before and after (the 2 bytes do not change the codeword count: an item of 2 or 4 bytes plus the 2-byte pack header fits one codeword
at 1 ms resolution of the emulation).

**ARDOP host-visible behaviour: unchanged.**
- Targeted tests passed after the change: `test_session_0049`, `test_session_vectors_0049`, `test_protocol_inventory`, `test_ardop_0049`,
  `test_ardop_host_0049`, `test_ardop_pat_replay_0052` (the Pat replay), `test_rx_filter_0052`, `test_session_ping_fallback_0052`, `test_address_0093`.
- `analysis/pat_0053_connect.py --waits 1.5 --runs 1` (Pat v1.0.1, ARQCALL TEST9 10, `unshare -rn`), HEAD worktree (before) against the changed tree (after):
  ARQCALL to DISCONNECTED 0.9 s in both, Pat's last line identical ("Unable to establish connection to remote: Connect timeout"). The command-port
  text streams are identical (`ARQCALL TEST9 10`, `NEWSTATE ISS`, `STATUS CONNECT TO TEST9 FAILED!`, `NEWSTATE DISC`, `DISCONNECTED`); the raw traces differ only in how
  TCP chunked the replies (one segment vs two), not in content. PENDING / CANCELPENDING rules are untouched (tests above).

## F.1 / F.2 (same agent)
- F.1: `analysis/rx_v1.ack_refusal` / `ack_for_burst` return None and count in `rx_v1.ACK_REFUSED` for `no_header`, `ssid_invalid`, `source_not_ascii`,
  `payload_over_capacity` (the C++ `decide_ack` rule-2 causes, same order); test `tests/test_ssid_0051.py::test_ack_for_burst_refuses_air_data_...`.
  Not taken over: C++ `NO_PAYLOAD_INVALID` (mode 11-14 or length <= 4): Python still answers such a burst as header-only (a behaviour change, left for the owner).
- F.2: `tnc/native_wire.MAX_LOCAL_CALLS` is the one definition; `tnc/radiolink.py` imports it; `tools/gen_cpp_constants.py --check` passes.

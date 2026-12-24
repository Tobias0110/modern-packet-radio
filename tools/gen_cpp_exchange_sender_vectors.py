# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0097 D.1: test vectors for the C++ `ExchangeSender` (cpp/src/exchange/exchange_sender.h), generated from the Python reference (porting guide 3)
into cpp/tests/vectors/exchange_sender.json (kind "exchange_sender").

    python3 tools/gen_cpp_exchange_sender_vectors.py            # writes exchange_sender.json
    python3 tools/gen_cpp_exchange_sender_vectors.py --check    # exit 1 when the committed file differs from the generator output

The reference is `tnc.radio_ack.run_exchange` (TxExchange inside it) run against a scripted environment (losses of header, codewords and ACK per
transmission, as `tools/gen_cpp_exchange_vectors.py` does for the receiver) with the profile's `ack_timeout_for`. Per scenario the file records the job,
and per transmission what the sender asks for (the codewords, the user bytes, the header length), what happens next (an ACK with its bitmap and its end,
a late ACK, none), and the time of the next step relative to the end of the burst, exact in samples as run_exchange computes it. The C++ replays the
events and must give the same action sequence: codeword masks, user bytes, header lengths and the outcome exactly, times within `tolerance_samples`
(the bound is rounded once to a device sample, the half turn-around up; both are rounded again where the ACK end is given as an integer).
Noise ACKs (another sequence number, source, destination, a data header, a wrong CRC) are put in front of the real event: the sender must ignore them
(interleaved sources). Times are device samples at DEVICE_RATE (192 kS/s).
Python facts the C++ reproduces (checked here, not copied): (1) the time-out and the ACK-path times of run_exchange (burst end + ack_timeout_for with the
n_user of THAT transmission; ACK end + TA/2 after an ACK; probe_slack_s on both paths of a probe); (2) a probe is its own exchange (own run_exchange call,
`tries` transmissions); (3) a late ACK (TA/2 + extra + ACK after the time-out) takes the time-out path and counts as late.
"""
import argparse
import dataclasses
import json
import sys
import types
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

import gen_cpp_exchange_vectors as G  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402
from tnc import callsign as cs, hwprofile  # noqa: E402
from tnc.radio_ack import run_exchange  # noqa: E402

OUT = REPO / "cpp" / "tests" / "vectors" / "exchange_sender.json"
SEED = 97041
RATE = G.DEVICE_RATE
TOLERANCE = 2.0
SETTINGS = []


def sidx(st):
    if st not in SETTINGS:
        SETTINGS.append(st)
    return SETTINGS.index(st)


class LogEnv(G.Scripted):
    """Scripted losses; records whether the ACK came through (after the answer decision) per transmission."""

    def ack_ok(self, t, answers):
        ok = super().ack_ok(t, answers)
        self.tx[-1]["ack_final"] = bool(ok)
        return ok


def ack_header_hex(peer_call, sender_call, seq, bitmap, sinr_code, type_=F.TYPE_ACK):
    base, code = cs.split(peer_call)
    h = F.Header(type=type_, source=base, dest=F.address_hash(sender_call), seq=seq, ack=bitmap, sinr=sinr_code, src_ssid=code)
    return h.pack().hex()


def noise_headers(rng, peer, sender, seq):
    """ACK-like headers that are not for this exchange; each must be ignored."""
    out = []
    kinds = list(rng.permutation(["seq", "source", "dest", "data", "crc"]))[: int(rng.integers(0, 4))]
    for k in kinds:
        if k == "seq":
            out.append((ack_header_hex(peer, sender, (seq + 1) & 0xFFFF, 0xFFFF, 100), True))
        elif k == "source":
            other = "OE3ZZZ" if peer != "OE3ZZZ" else "OE3YYY"
            out.append((ack_header_hex(other, sender, seq, 0xFFFF, 100), True))
        elif k == "dest":
            out.append((ack_header_hex(peer, "OE9NNN", seq, 0xFFFF, 100), True))
        elif k == "data":
            out.append((ack_header_hex(peer, sender, seq, 0xFFFF, 100, F.TYPE_DATA), True))
        else:
            raw = bytearray(bytes.fromhex(ack_header_hex(peer, sender, seq, 0xFFFF, 100)))
            raw[-1] ^= 0x5A
            out.append((bytes(raw).hex(), False))
    return out


def scenario(name, burst, source, hw, rng, hdr=(), cw=(), ack=(), ready=(), min_delay_s=0.0, probe_slack_s=0.0, noise=True, p=None, t0=1.0):
    """One exchange of run_exchange on a scripted environment, recorded as a scenario (see the module docstring)."""
    hw = dataclasses.replace(hw, probe_slack_s=probe_slack_s) if probe_slack_s else hw
    env = LogEnv(rng=rng if p is not None else None, hdr=hdr, cw=cw, ack=ack, **({"p": p} if p is not None else {}))
    ready = list(ready)
    rs = []

    def ready_fn(r_model, mode, rate, n_user):
        r = ready.pop(0) if ready else None
        r = r_model if r is None else r
        rs.append(r)
        return r

    probe = bool(getattr(burst, "probe", False))
    out = run_exchange(burst, t0, env, hw=hw, min_ack_delay_s=min_delay_s, ready_fn=ready_fn)
    ta, ack_s = hw.ta_s, hw.ack_s
    slack = probe_slack_s if probe else 0.0
    sender_call, peer_call = source, burst.key
    base, _ = cs.split(sender_call)
    n_cw = len(burst.codewords)
    if not probe:
        assert burst.n_user == sum(burst.sizes), "the job's user bytes are the sum of its codeword sizes"
    steps = []
    ri = 0
    ack_requested = bool(burst.ack_requested or probe)
    for k, tx in enumerate(env.tx):
        cws = tx["cws"]
        t_end = tx["t"] + tx["d"]
        t_next = env.tx[k + 1]["t"] if k + 1 < len(env.tx) else out.t_end
        n_send = 0 if probe else (burst.n_user if len(cws) == n_cw else max(1, sum(burst.sizes[c] for c in cws)))
        step = {"codeword_mask": sum(1 << c for c in cws), "n_user": n_send, "header_length": 0 if probe else F.payload_length(n_send),
                "burst_end_s": t_end, "next_offset": (t_next - t_end) * RATE}
        if not ack_requested:
            step["event"] = "none"
            assert abs(t_next - t_end - ta / 2) < 1e-9
        else:
            mode = F.NO_PAYLOAD if probe else burst.opt.mode
            bound = G.late_bound_s(hw, mode, burst.opt.rate, n_send, min_delay_s)
            step["bound"] = bound * RATE
            got = bool(tx.get("ack_final"))
            if probe:
                a_end = ta / 2 + hw.probe_ack_extra_s(min_delay_s) + ack_s
            else:
                r = rs[ri]
                ri += 1
                a_end = ta / 2 + hw.ack_delay_extra_s(min_delay_s, r + hw.tx_output_latency_s) + ack_s
            late = got and a_end > bound + 1e-12 and not probe
            if got and not late:
                bm = sum(1 << j for j, ok in enumerate(tx.get("cw_ok", [])) if ok)
                step.update(event="ack", bitmap=bm, sinr_code=int(100 + k), ack_end_offset=int(round(a_end * RATE)),
                            ack_hex=ack_header_hex(peer_call, sender_call, burst.seq, bm, 100 + k))
                assert abs((t_next - t_end) - (a_end + ta / 2 + slack)) < 1e-9, (name, k)
            elif late:
                step.update(event="late_ack", bitmap=0xFFFF, sinr_code=int(100 + k), ack_end_offset=int(round(a_end * RATE)),
                            ack_hex=ack_header_hex(peer_call, sender_call, burst.seq, 0xFFFF, 100 + k))
                assert abs((t_next - t_end) - (bound + slack)) < 1e-9, (name, k)
            else:
                step["event"] = "timeout"
                assert abs((t_next - t_end) - (bound + slack)) < 1e-9, (name, k)
            if noise:
                step["noise"] = [{"header_hex": h, "crc_ok": c} for h, c in noise_headers(rng, peer_call, sender_call, burst.seq)]
        steps.append(step)
    # reference rounding: the integer end of each burst is the rounded exact one (the C++ is told these integers)
    for s in steps:
        s["burst_end"] = int(round(s.pop("burst_end_s") * RATE))
    last = steps[-1]
    st = out.result.status
    if st == "gave_up":
        cause = {"ack": "GAVE_UP_MISSING", "late_ack": "GAVE_UP_ACK_LATE", "timeout": "GAVE_UP_NO_ACK"}[last["event"]]
    elif st == "unreachable":
        cause = {"late_ack": "UNREACHABLE_ACK_LATE", "timeout": "UNREACHABLE_NO_ACK"}[last["event"]]
    else:
        cause = {"acked": "ACKED", "sent": "SENT"}[st]
    job = {"seq": burst.seq, "sender": F.address_hash(sender_call), "peer": F.address_hash(peer_call), "mode": 0 if probe else burst.opt.mode,
           "rate": burst.opt.rate, "probe": probe, "ack_requested": bool(burst.ack_requested), "codeword_bytes": list(burst.sizes),
           "retry_max": 3, "probe_slack": int(round(slack * RATE))}
    return {"name": name, "settings": sidx(G.settings([sender_call], min_delay_s=min_delay_s, hw=hw)), "job": job, "start": int(round(t0 * RATE)),
            "steps": steps, "final": {"python_status": st, "status": cause, "transmissions": out.result.transmissions,
                                       "confirmed_mask": sum(1 << c for c in out.result.acked_cw), "late_acks": out.late_acks,
                                       "sinr_last_ack": next((s["sinr_code"] for s in reversed(steps) if s["event"] == "ack"), 255)}}


def build():
    SETTINGS.clear()
    rng = np.random.default_rng(SEED)
    hw = hwprofile.PRESETS[G.PRODUCT_PROFILE]
    proto = hwprofile.PRESETS["protocol"]
    neon = hwprofile.PRESETS["pi4_batch_neon"]
    out = []
    # (name, burst, kwargs, profile); retry_max of the job = what run_exchange used (3, a probe 2 or `tries` - 1)
    b4 = lambda seq, d="OE3BBB-1": G.data_burst(d, 7, 241, "aggregated", seq)  # noqa: E731   4 codewords, flag set
    b1 = lambda seq, d="OE3BBB": G.data_burst(d, 1, 241, "all", seq)  # noqa: E731           1 codeword, flag set
    bn = lambda seq, d="OE3BBB": G.data_burst(d, 7, 241, "none", seq)  # noqa: E731          4 codewords, no flag
    cases = [
        ("first transmission answered", b4(300), dict(), hw),
        ("one codeword lost: the repeat of a subset, then done", b4(301), dict(cw=[[True, False, True, False], [True, True]]), hw),
        ("codeword 0 lost, the repeat of codeword 0 only", b4(302), dict(cw=[[False, True, True, True], [True]]), hw),
        ("ACK lost twice: the same set again after the time-out", b4(303), dict(cw=[[True, False, False, True]] * 3 + [[True, True]], ack=[False, False]), hw),
        ("header lost: the whole burst again", b4(304), dict(hdr=[False, True]), hw),
        ("retries to the limit, every ACK lost", b4(305), dict(cw=[[True, False, True, True]] * 4, ack=[False] * 4), hw),
        ("retries to the limit, the codewords keep failing", b4(306), dict(cw=[[False] * 4] * 4), hw),
        ("subsets shrink: 4, then 2, then 1 codeword", b4(307), dict(cw=[[True, False, True, False], [False, True], [True]]), hw),
        ("single codeword, ACK lost once", b1(308, "OE3CCC"), dict(ack=[False]), hw),
        ("single codeword lost then decoded", b1(309, "OE3CCC"), dict(cw=[[False], [True]]), hw),
        ("burst without an ACK request: sent", bn(310, "OE3CCC"), dict(), hw),
        ("probe answered", G.probe_burst("OE3BBB-1", 311), dict(), hw),
        ("probe, header lost twice, answered on the third try", G.probe_burst("OE3BBB", 312), dict(hdr=[False, False, True]), hw),
        ("probe unanswered: three tries, unreachable", G.probe_burst("OE3BBB", 313), dict(hdr=[False] * 3), hw),
        ("probe with an explicit try count of 5 (ping)", types.SimpleNamespace(**dict(vars(G.probe_burst("OE3BBB", 314)), tries=5)), dict(hdr=[False] * 5), hw),
        ("late ACK once (the receiver decodes slowly), then in time", b4(315), dict(ready=[0.4, None]), hw),
        ("late ACK every time: retry limit, late", b4(316), dict(ready=[0.4] * 4), hw),
        ("late ACK then a lost ACK then success", b4(317), dict(ready=[0.4, None, None], ack=[True, False, True]), hw),
        ("zero decode model (protocol profile), ACK lost once", b4(318), dict(ack=[False]), proto),
        ("batch-neon profile, repeat of a subset", b4(319), dict(cw=[[True, False, True, True], [True]]), neon),
        ("minimum ACK delay 0.5 s, subset repeat", b4(320), dict(cw=[[True, False, True, True], [True]], min_delay_s=0.5), hw),
        ("minimum ACK delay 0.5 s, ACK lost", b4(321), dict(ack=[False], min_delay_s=0.5), hw),
        ("minimum ACK delay 0.5 s, probe", G.probe_burst("OE3BBB", 322), dict(min_delay_s=0.5), hw),
        ("probe slack 10 ms: answered on the second try", G.probe_burst("OE3BBB", 323), dict(hdr=[False, True], probe_slack_s=0.010), hw),
        ("probe slack 10 ms: unreachable", G.probe_burst("OE3BBB", 324), dict(hdr=[False] * 3, probe_slack_s=0.010), hw),
    ]
    for name, burst, kw, prof in cases:
        sc = scenario(name, burst, "OE3AAA-1", prof, rng, **kw)
        out.append(sc)
    # the ACK-lost cases need the job's retry limit: run_exchange used retry_max 3 for data, 2 for a probe (4 for tries=5)
    for sc in out:
        rm = 2 if sc["job"]["probe"] else 3
        if sc["name"].startswith("probe with an explicit"):
            rm = 4
        sc["job"]["retry_max"] = rm
    # random scenarios: random bursts, modes, rates, losses
    for k in range(60):
        src = str(rng.choice(["OE3AAA-1", "OE3AAA", "OE3CCC", "OE3DDD-Z"]))
        dest = str(rng.choice(["OE3BBB", "OE3BBB-1", "OE3EEE"]))
        seq = int(rng.integers(0, 65536))
        kind = rng.random()
        if kind < 0.15:
            b = G.probe_burst(dest, seq)
            if rng.random() < 0.3:
                b.tries = int(rng.integers(1, 6))
        else:
            if kind < 0.4:
                b = G.data_burst(dest, 1, int(rng.integers(20, 480)), "all" if rng.random() < 0.8 else "none", seq)
            else:
                b = G.data_burst(dest, int(rng.integers(2, 12)), int(rng.integers(100, 250)), "aggregated", seq)
            b.opt = types.SimpleNamespace(mode=int(rng.integers(0, 11)), rate=int(rng.integers(0, 3)))
        prof = [hw, hw, hw, neon, proto][int(rng.integers(0, 5))]
        md = float(rng.choice([0.0, 0.0, 0.0, 0.1, 0.5]))
        ready = [None if rng.random() < 0.85 else float(rng.uniform(0.2, 0.6)) for _ in range(4)]
        sc = scenario(f"random {k}", b, src, prof, rng, p=(0.8, 0.7, 0.8), ready=ready, min_delay_s=md,
                      probe_slack_s=0.01 if rng.random() < 0.1 else 0.0)
        if sc["job"]["probe"]:
            sc["job"]["retry_max"] = (b.tries - 1) if b.tries else 2
        else:
            sc["job"]["retry_max"] = 3
        out.append(sc)
    n_tx = sum(len(s["steps"]) for s in out)
    events = {}
    for s in out:
        for st in s["steps"]:
            events[st["event"]] = events.get(st["event"], 0) + 1
    statuses = {}
    for s in out:
        statuses[s["final"]["status"]] = statuses.get(s["final"]["status"], 0) + 1
    return {"kind": "exchange_sender", "generator": "tools/gen_cpp_exchange_sender_vectors.py", "seed": SEED, "device_rate": RATE,
            "tolerance_samples": TOLERANCE, "constants": {"MAX_CODEWORDS": F.MAX_CODEWORDS, "BROADCAST": F.BROADCAST},
            "scenarios": out, "transmissions": n_tx, "events": events, "statuses": statuses, "settings": list(SETTINGS)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    doc = build()
    data = json.dumps(doc, separators=(",", ":")).encode() + b"\n"
    if a.check:
        if not OUT.exists() or OUT.read_bytes() != data:
            print(f"{OUT}: differs from the generator output (run tools/gen_cpp_exchange_sender_vectors.py)", file=sys.stderr)
            return 1
        return 0
    OUT.write_bytes(data)
    print(f"wrote {OUT} ({len(data) / 1024:.1f} kB): {len(doc['scenarios'])} scenarios, {doc['transmissions']} transmissions, events {doc['events']}, statuses {doc['statuses']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

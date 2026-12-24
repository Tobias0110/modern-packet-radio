# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Time budget of one IQ-loop transfer (task 0088 B.2): where the measured transfer time goes, from the loop's per-attempt log (sim/iqloop
medium.IqEnv.flush records) and the one exchange definition (tnc.airtime / tnc.hwprofile: exact burst + TA + ACK).

Every attempt (a data burst, a retry, a header-only probe) spans from its start on the link clock to the start of the next attempt (the last one
to the end of the transfer). Its span is split into:
  preamble, header (with pilots), training, payload (with pilots), tails     the parts of the exact data burst (`airtime`), first transmissions
  retry_burst                                                                 the whole burst of a repeated transmission (same direction and seq)
  probe                                                                       a header-only probe and its wait (burst, TA, ACK, time-out alike)
  ta, ack                                                                     TA (all turn-arounds) and the ACK burst of an answered attempt
  scan_wait, decode_wait, ack_other                                           the ACK slot beyond TA/2 (`r_used - TA/2`, what run_exchange waited
                                                                              for the receiver), attributed first to the receiver's scan wait (burst
                                                                              end in its stream -> chain result), then to the decode time, the rest
                                                                              (chip filter delay, I2S period, ACK build, less the TA/2 inside `ta`)
                                                                              to ack_other (may be negative when the floor TA/2 covers the waits)
  ack_detect                                                                  the sender's own detection of the ACK beyond the slot (`post`)
  timeout                                                                     an unanswered data attempt: the span after its burst (the time-out
                                                                              wait); counted with `timeouts`
  idle                                                                        the rest of the span: the start delay of the next exchange (prep / build),
                                                                              the file engine's own pauses, the other direction's turn
The parts add up to the transfer time exactly (the time before the first attempt is `idle` too); the residual against `seconds` is reported.
"""
from sounder import frame_v1 as F
from tnc import airtime

PARTS = ("preamble", "header", "training", "payload", "tails", "retry_burst", "probe", "ta", "ack", "scan_wait", "decode_wait", "ack_other",
         "ack_detect", "timeout", "idle")


def burst_parts(n_user, mode, rate):
    """Exact burst of n_user user bytes split into its parts (s); their sum is airtime.burst_s."""
    md = F.fec.mode(mode)
    n_pay = len(F.pilot_mask(F.payload_layout(F.payload_length(n_user), md)["n_data"]))
    pr = F.PAYLOAD_RATES[rate]
    return dict(preamble=F.PREAMBLE_LEN / F.BASE_RATE, header=airtime.HDR_SYMS / F.BASE_RATE, training=F.TRAIN_LEN / pr, payload=n_pay / pr,
                tails=airtime.tail_s(rate))


def decompose(log, hw, t_start, t_end):
    """Parts (s) of the transfer from t_start to t_end; plus counts. `log`: the IqEnv records in order (both directions)."""
    out = {k: 0.0 for k in PARTS}
    n = dict(attempts=0, data=0, retries=0, probes=0, timeouts=0, acked=0)
    seen = set()
    recs = sorted((r for r in log if r.get("t") is not None), key=lambda r: r["t"])        # the log is in flush order (per direction)
    if recs:
        out["idle"] += max(0.0, recs[0]["t"] - t_start)
    for i, r in enumerate(recs):
        t_next = recs[i + 1]["t"] if i + 1 < len(recs) else t_end
        span = t_next - r["t"]
        used = 0.0
        n["attempts"] += 1
        if r["probe"]:
            n["probes"] += 1
            out["probe"] += span
            continue
        n["data"] += 1
        key = (r.get("dir"), r.get("seq"))
        d = r["d"]
        if key in seen:
            n["retries"] += 1
            out["retry_burst"] += d
        else:
            seen.add(key)
            for k, v in burst_parts(max(1, r["n_send"]), r["mode"], r["rate"]).items():
                out[k] += v
        used += d
        if r["ack"]:
            n["acked"] += 1
            out["ta"] += hw.ta_s
            out["ack"] += hw.ack_s
            used += hw.ta_s + hw.ack_s
            ru = r.get("r_used")
            extra = max(0.0, ru - hw.ta_s / 2) if ru is not None else 0.0
            wait = (r["t_done"] - r["t_end_rx"]) if r.get("t_done") is not None and r.get("t_end_rx") is not None else 0.0
            dec = (r["t_decoded"] - r["t_done"]) if r.get("t_decoded") is not None and r.get("t_done") is not None else 0.0
            s = min(extra, max(0.0, wait))
            dd = min(extra - s, max(0.0, dec))
            out["scan_wait"] += s
            out["decode_wait"] += dd
            out["ack_other"] += extra - s - dd
            post = r.get("post") or 0.0
            out["ack_detect"] += post
            used += extra + post
        else:
            n["timeouts"] += 1
            out["timeout"] += span - d
            used = span
        out["idle"] += span - used
    total = sum(out.values())
    return dict(parts={k: round(v, 6) for k, v in out.items()}, counts=n, total_s=round(total, 6), residual_s=round((t_end - t_start) - total, 9))


def shares(parts):
    """Each part as a share of the total (0..1)."""
    tot = sum(parts.values())
    return {k: (v / tot if tot > 0 else 0.0) for k, v in parts.items()}

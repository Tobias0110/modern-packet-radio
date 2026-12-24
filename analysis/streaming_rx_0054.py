# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0054 item 4: Python streaming receiver model (input of the C++ port; the shipped batch receiver analysis/rx_v1*.py is not changed).

    from analysis import streaming_rx_0054 as ST
    rx = ST.StreamingReceiver(ST.StreamConfig())
    for block in blocks: rx.push(block); events = rx.pull()
    rx.flush(); events += rx.pull()

The receiver of docs/cpp-port/module-interface.md from the baseband stream at 226.4 kS/s on (S3 to S8; the front end S0-S2 is the host's job,
decision sheet Q2) as stage objects with explicit state and the block API push(samples) / pull() -> events:

  Ring            retained sample buffer with absolute indices (history, look-ahead, trimmed from the front)
  SearchStage     rx_v1_search.detect on [frontier - hist, end]; a candidate is final when `lookahead` (8192) samples after its edge have arrived
  header stage    rx_v1_sync.refine + rx_v1.header_stage + Viterbi, once the window (start + about 9000 samples) is in; the batch's ambiguity-cell rounds
  PayloadTracker  one per burst with a payload: causal estimates from checkpoints (see below), local-regression gain tracker with a look-ahead of
                  `half` pilots (exact batch fit), codeword-by-codeword Viterbi and CRC-32, one CODEWORD event per codeword
  burst book      busy rule (no burst starts inside a burst), burst table, events

Events (dicts, key "kind"): burst_found, header, codeword, burst_end, status. Fields "ready_at" (absolute sample index at which the event could
first be released = the last sample it depends on) and "emit_at" (ring end when the model produced it); "latency_samples" = ready_at minus the
sample of the last symbol of the codeword (codeword events) or the end of the burst (burst_end).

Payload stage: the three whole-burst estimates of the batch (module-interface.md section 2.4 a-c) made causal with checkpoints. Checkpoint k
runs the batch functions on the training and the first M_k pilots only: sample clock (rx_v1.sample_clock with the current rx_v1.SFO_GRID; n_sym
of the whole burst, so the "rec" rule sees the true length), equalizer (training, then training + pilots), tracker half window (leave-one-out),
residual carrier ramp, noise variance. Its parameters apply to the symbols after pilot M_(k-1) (checkpoint 0 also to the symbols before it). Measured (task 0054 item 4): the sample-clock estimate needs a long prefix, 32 to 128 pilots cost 0.6 dB and more at 64-QAM.
`ckpts` = the M_k (default 256 pilots = 4096 symbols; the last one is final: later symbols keep its parameters). A burst with no more pilots than the
first entry has one checkpoint over the whole burst (no streaming: all codewords come after the end); ckpts=None = one checkpoint over the whole burst = exactly the batch estimates (reference
mode, bit-identical to rx_v1.receive). The gain of a data symbol is the batch local regression (+-half pilots) evaluated when the pilots up to
`half` after the next pilot are in: with the same z it is the batch gain (limited look-ahead of at most 12 pilots = 192 symbols).
Not modelled: erase masks / in-channel detector (off in the batch default), the SINR fields of burst_end.
"""
import zlib
from dataclasses import dataclass

import numpy as np

from modem import fec
from modem import precision as PR
from sounder import frame_v1 as F
from sounder.coding import bits_to_bytes

from . import rx_v1
from . import rx_v1_eq as EQ
from . import rx_v1_search as SE
from . import rx_v1_sync as S

D = SE.D
HDR_WINDOW = S.HEADER_TOTAL * F.BASE_SPS + rx_v1.PAD + 3 * F.BASE_SPS + 64   # samples after n0 that refine + header stage need (with slack)


@dataclass
class StreamConfig:
    lookahead: int = 8192            # search look-ahead after an edge (block independence study: 8192 reproduces the batch)
    hist: int = 16384                # search history kept before the frontier
    stride: int = 4096               # the search runs when this many new samples are in (cost control only; the result does not depend on it)
    ckpts: tuple = (256,)            # pilots at the checkpoints of the causal payload estimates; None = whole burst (batch reference)
    margin: int = 0                  # samples beyond a symbol for matched filter + equalizer reach; 0 = 10 samples per symbol + 8
    carry: dict = None               # opt-in (task 0056 item 4): shared dict {"eps": ppm, "n": count} of the sample-clock offset carried from earlier bursts of
                                     # the same link; None (default) = estimate from the prefix as before (bit-exact).
                                     # Optional keys (task 0057): "frozen" = never updated (first burst of a link: equals grow), "drift" = ppm the clock moves per burst spacing


class Ring:
    """Sample buffer with absolute indices: stream sample `i0` is buf[0]; `lo` is the logical start (what the stages still need)."""

    def __init__(self):
        self._a = np.zeros(1 << 16, complex)
        self.n = 0
        self.i0 = 0
        self.lo = 0
        self.peak = 0

    @property
    def end(self):
        return self.i0 + self.n

    @property
    def buf(self):
        return self._a[:self.n]

    def append(self, x):
        x = np.asarray(x, complex).ravel()
        if self.n + len(x) > len(self._a):
            b = np.zeros(max(2 * len(self._a), 2 * (self.n + len(x))), complex)
            b[:self.n] = self._a[:self.n]
            self._a = b
        self._a[self.n:self.n + len(x)] = x
        self.n += len(x)

    def get(self, a, b):
        if a < self.i0 or b > self.end:
            raise LookupError(f"samples {a}..{b} not in the ring {self.i0}..{self.end}")
        return self._a[a - self.i0:b - self.i0]

    def trim(self, lo):
        """Logical start `lo` (on the 4-sample decimation grid); the physical compaction happens when half of the buffer is dead."""
        lo = max(self.i0, min(lo, self.end))
        lo -= lo % D
        self.lo = max(self.lo, lo)
        if self.lo - self.i0 > max(1 << 16, self.n // 2):
            k = self.lo - self.i0
            self._a[:self.n - k] = self._a[k:self.n].copy()
            self.n -= k
            self.i0 = self.lo


class SearchStage:
    """S4: coarse + fine search on a retained window. State: frontier (first edge not yet final), end of the last run."""

    def __init__(self, cfg):
        self.cfg, self.frontier, self.last_end, self.runs = cfg, 0, 0, 0

    def run(self, ring, final):
        end = ring.end
        limit = end + 1 if final else end - self.cfg.lookahead
        if limit <= self.frontier or (not final and end - self.last_end < self.cfg.stride):
            return []
        lo = max(ring.i0, self.frontier - self.cfg.hist)
        lo = max(lo - lo % D, ring.i0)
        self.runs += 1
        out = []
        for c in SE.detect(ring.get(lo, end)):
            e = lo + c["edge"]
            if self.frontier <= e < limit:
                out.append({"edge": e, "cells": [{"n0": lo + m["n0"], "cfo_hz": m["cfo_hz"], "rho": m["rho"]} for m in c["cells"]]})
        self.frontier = max(self.frontier, limit)
        self.last_end = end
        return out


def decode_header(ring, cand):
    """Header stage of one candidate (the batch rounds over the ambiguity cells): (rec, header stage dict, bits, Header) or None."""
    y, i0 = ring.buf, ring.i0
    final = None
    for cell in cand["cells"][:S.AMBIGUITY_CELLS]:
        r = S.refine(y, cell["n0"] - i0, cell["cfo_hz"])
        hs = None if r is None else rx_v1.header_stage(y, r[1], r[2])
        if hs is None:
            continue
        rec = {"start": r[0] + i0, "start_f": r[1] + i0, "cfo_hz": r[2], "rho": cell["rho"], "metric": cand["edge"]}
        bits = fec.decode_blocks(hs["z"][~rx_v1._HDR_MASK][None], hs["nv"][~rx_v1._HDR_MASK][None], 8 * F.HEADER_BYTES, F.HEADER_MODE)[0]
        h = F.Header.unpack(bits_to_bytes(bits))
        if final is None or (h.crc_ok and not final[3].crc_ok):
            final = (rec, hs, bits, h)
        if final[3].crc_ok and final[3].version == F.VERSION:
            break
    return final


class PayloadTracker:
    """S7 for one burst: causal estimates at checkpoints, local-regression gain with `half` pilots look-ahead, Viterbi per codeword."""

    def __init__(self, rec, h, cfg):
        self.rec, self.h, self.cfg = rec, h, cfg
        md = self.md = fec.mode(h.mode)
        self.sp = F.PAYLOAD_SPS[h.rate]
        self.lay = F.payload_layout(h.length, md)
        self.mask = F.pilot_mask(self.lay["n_data"])
        self.n = F.TRAIN_LEN + len(self.mask)
        self.pil = np.flatnonzero(self.mask)
        self.ref = F.pilot_values(len(self.pil), md["bits_per_symbol"])
        self.data_idx = np.flatnonzero(~self.mask)
        self.p0 = rec["start_f"] + S.HEADER_TOTAL * F.BASE_SPS
        self.half = rx_v1.half_window(self.sp)
        self.reach = cfg.margin or 10 * self.sp + 8
        mt = len(self.pil)
        ks = sorted({int(k) for k in (cfg.ckpts or ()) if 0 < k < mt})
        self.ckpts = ks if ks else [mt]                  # pilots per checkpoint; [mt] = whole burst (reference mode and short bursts)
        self.bounds = np.array([int(self.pil[m - 1]) for m in self.ckpts])   # payload index of the last pilot of each checkpoint
        self.params = [None] * len(self.ckpts)
        self.z = np.zeros(len(self.mask), complex)       # equalizer output by payload index (model storage; the live window is reported)
        self.z_done = 0
        self.cw_sym = np.cumsum([0] + list(self.lay["symbols"]))
        self.cw_bits = np.cumsum([0] + [8 * b for b in self.lay["bytes"]])
        self.scr = F.scrambler_bits(h.seq, int(self.cw_bits[-1]))
        self.next_cw = 0
        c = cfg.carry
        if c is not None and c.get("drift") and c.get("n", 0) > 0:   # opt-in drift model (task 0057): the clock moved by `drift` ppm since the previous burst, so the stored history lags
            c["eps"] -= float(c["drift"])
        self.cw_ok, self.user = [], []
        self.peak_live = 0
        self.done = False

    # --- positions and sample needs ---------------------------------------------------------------------------------------------
    def _param_index(self, i):
        """Checkpoint whose parameters apply to payload symbol i."""
        return max(0, int(np.sum(self.bounds < i)) - 1)

    def pos(self, i):
        k = self._param_index(i)
        eps = self.params[k]["eps"] if self.params[k] else 0.0
        return self.p0 + self.sp * (1 + eps * 1e-6) * (F.TRAIN_LEN + i)

    def need(self, i):
        """End (exclusive) of the samples needed to equalise payload symbol i."""
        return int(np.ceil(self.p0 + self.sp * (1 + 1e-4) * (F.TRAIN_LEN + i))) + self.reach + 1

    def ckpt_need(self, k):
        return int(self.p0 + (F.TRAIN_LEN + int(self.bounds[k]) + 1) * self.sp * (1 + 1e-4)) + self.reach + 1

    def need_lo(self):
        """First sample index this tracker still needs (None when done)."""
        if self.done:
            return None
        if any(p is None for p in self.params):
            return int(self.p0) - self.reach
        return int(self.pos(self.z_done)) - self.reach - 4

    # --- checkpoint: the batch estimates on a prefix ----------------------------------------------------------------------------------
    def _checkpoint(self, ring, k):
        m = self.ckpts[k]
        pil, ref = self.pil[:m], self.ref[:m]
        sp, half, n0 = self.sp, self.half, F.TRAIN_LEN
        n_pre = n0 + int(pil[-1]) + 1
        lo, hi = int(self.p0) - self.reach, int(self.p0 + n_pre * sp * (1 + 1e-4)) + self.reach
        mf = S.matched_filter(S.derotate(ring.get(lo, hi), self.rec["cfo_hz"], lo), sp)
        search = rx_v1.SFO_TRACK and not (rx_v1.SFO_GRID == "proposal" and self.n < rx_v1.SFO_PROP_SKIP)
        carry = self.cfg.carry
        last = k == len(self.ckpts) - 1
        if carry is not None and carry.get("n", 0) > 0 and not last:
            eps = carry["eps"]                      # early checkpoints: the offset carried from earlier bursts (no prefix estimate)
        else:
            eps = rx_v1.sample_clock(mf, self.p0 - lo, sp, pil, ref, rx_v1.SFO_HALF or half, n_sym=self.n) if search else 0.0
            if carry is not None and last and not carry.get("frozen"):          # the checkpoint over the longest prefix updates the carried value (running mean of up to 8 bursts)
                n = min(carry.get("n", 0), 7)
                carry["eps"] = (carry.get("eps", 0.0) * n + float(eps)) / (n + 1)
                carry["n"] = n + 1
        R = EQ.regressors(mf, PR.positions(self.p0 - lo, sp * (1 + eps * 1e-6), np.arange(n_pre)), sp // 2, rx_v1.NT_PAY)
        w, nv_train, taps = EQ.train_select(R[:n0], F.TRAINING, (1, 3))
        z, d = EQ.apply(R, w)
        z = z[n0:]
        track = lambda zz: rx_v1.pay_track3(zz, pil, ref, half, nv_train)   # noqa: E731
        d, (g, nv, hw) = rx_v1.tracked_offset(z, d, pil, ref, half, track)
        if rx_v1.PILOT_PASS:
            w, _, taps = EQ.train_select(np.r_[R[:n0], R[n0 + pil] / g[pil, None]], np.r_[F.TRAINING, ref])
            z, d = EQ.apply(R, w)
            z = z[n0:]
            g, nv, hw = track(z)
        d, (g, nv, hw) = rx_v1.tracked_offset(z, d, pil, ref, half, track)
        _, rho = EQ._ramp_and_q(z + d * g, pil, ref)
        self.params[k] = {"eps": float(eps), "w": w, "hw": int(hw), "rho": rho, "nv": float(nv), "pilots": int(m), "taps": taps}

    def _z_segment(self, ring, k, i_lo, i_hi):
        P = self.params[k]
        sp_eff = self.sp * (1 + P["eps"] * 1e-6)
        t = F.TRAIN_LEN + np.arange(i_lo, i_hi)
        lo, hi = int(np.floor(self.p0 + sp_eff * t[0])) - self.reach, int(np.ceil(self.p0 + sp_eff * t[-1])) + self.reach + 1
        mf = S.matched_filter(S.derotate(ring.get(lo, hi), self.rec["cfo_hz"], lo), self.sp)
        R = EQ.regressors(mf, PR.positions(self.p0 - lo, sp_eff, t), self.sp // 2, rx_v1.NT_PAY)
        self.z[i_lo:i_hi] = EQ.apply(R, P["w"])[0]

    def _need_ckpts(self, ring, k):
        """Run the checkpoints 0..k that have not run yet; False if their samples are not in."""
        for j in range(k + 1):
            if self.params[j] is None:
                if ring.end < self.ckpt_need(j):
                    return False
                self._checkpoint(ring, j)
        return True

    def _ensure_z(self, ring, upto):
        """Equalizer output of payload symbols [0, upto) computed, checkpoints run as they are reached; False if samples are missing."""
        while self.z_done < upto:
            k = self._param_index(self.z_done)
            if not self._need_ckpts(ring, k):
                return False
            hi = upto if k + 1 >= len(self.bounds) else min(upto, int(self.bounds[k + 1]) + 1)
            if ring.end < self.need(hi - 1):
                return False
            self._z_segment(ring, k, self.z_done, hi)
            self.z_done = hi
        return True

    # --- delivery ----------------------------------------------------------------------------------------------------------------------
    def advance(self, ring):
        ev = []
        mt = len(self.pil)
        while self.next_cw < len(self.lay["bytes"]):
            c = self.next_cw
            idx = self.data_idx[int(self.cw_sym[c]):int(self.cw_sym[c + 1])]
            i0, i1 = int(idx[0]), int(idx[-1])
            k = self._param_index(i1)
            if not self._need_ckpts(ring, k):
                return ev
            hw = self.params[k]["hw"]
            ja = int(np.searchsorted(self.pil, i0, "right")) - 1
            jb = int(np.searchsorted(self.pil, i1, "right"))        # first pilot after the codeword (the closing pilot exists)
            jneed = min(max(jb + hw, 2 * hw), mt - 1)                # pilots needed by the local fits at ja .. jb
            if not self._ensure_z(ring, int(self.pil[jneed]) + 1):
                return ev
            P = self.params[k]
            A, B = max(0, ja - hw), min(mt, max(jb + hw + 1, 2 * hw + 1))
            pil = self.pil[:B]
            q = self.z[pil] / self.ref[:B] * np.exp(-1j * P["rho"] * pil)
            a, _ = EQ._local_fit(q[A:B], pil[A:B], hw)
            sel = slice(ja - A, jb - A + 1)
            amp = np.maximum(np.interp(idx, pil[ja:jb + 1], np.abs(a[sel])), 1e-3)
            ph = np.interp(idx, pil[ja:jb + 1], np.unwrap(np.angle(a[sel])))
            g = amp * np.exp(1j * (P["rho"] * idx + ph))
            nb = self.lay["bytes"][c]
            bits = fec.decode_blocks((self.z[idx] / g)[None], (P["nv"] / np.abs(g) ** 2)[None], 8 * nb, self.md["id"])[0]
            raw = bits_to_bytes(np.asarray(bits, np.uint8) ^ self.scr[self.cw_bits[c]:self.cw_bits[c + 1]])
            ok = zlib.crc32(raw[:-F.CRC_BYTES]).to_bytes(4, "big") == raw[-F.CRC_BYTES:]
            self.cw_ok.append(bool(ok))
            self.user.append(bytes(raw[:-F.CRC_BYTES]))
            self.peak_live = max(self.peak_live, self.z_done - i0 + 2 * hw + 2)
            last = self.pos(i1)
            ready = max(self.need(int(self.pil[jneed])), self.ckpt_need(k))
            ev.append({"kind": "codeword", "k": c, "count": len(self.lay["bytes"]), "crc_ok": bool(ok), "user": self.user[-1], "bytes": nb,
                       "last_symbol_at": float(last), "ready_at": int(ready), "latency_samples": float(ready - last), "emit_at": ring.end,
                       "params_ckpt": k, "eps_ppm": P["eps"], "half": hw})
            self.next_cw += 1
        self.done = True
        return ev


class StreamingReceiver:
    """The receiver: push(samples), pull() -> events, flush() at the end of the stream. All indices absolute (first pushed sample = 0)."""

    def __init__(self, cfg=None):
        self.cfg = cfg or StreamConfig()
        self.ring, self.search = Ring(), SearchStage(self.cfg)
        self.pending, self.active, self.busy, self.next_id = [], [], -1, 0
        self._events, self.bursts = [], []
        self.peak_ring = 0
        self.peak_live = 0

    def push(self, x):
        self.ring.append(x)
        self._step(False)

    def flush(self):
        self._step(True)

    def pull(self):
        ev, self._events = self._events, []
        return ev

    # ---------------------------------------------------------------------------------------------------------------------
    def _emit(self, ev):
        ev.setdefault("emit_at", self.ring.end)
        self._events.append(ev)

    def _step(self, final):
        while True:
            c = self.search.run(self.ring, final)
            self.pending += c
            progress = bool(c) | self._headers(final)
            for entry in list(self.active):
                progress |= self._advance(entry, final)
            if not progress:
                break
        lows = [t.need_lo() for _, t in self.active if t.need_lo() is not None]
        lo = min([self.search.frontier - self.cfg.hist] + lows + [min(m["n0"] for m in p["cells"]) - 1500 for p in self.pending])
        self.ring.trim(lo)
        self.peak_ring = max(self.peak_ring, self.ring.end - self.ring.lo)

    def _headers(self, final):
        progress = False
        while self.pending:
            cand = self.pending[0]
            if not final and self.ring.end < max(m["n0"] for m in cand["cells"]) + HDR_WINDOW:
                break
            self.pending.pop(0)
            progress = True
            if cand["cells"][0]["n0"] < self.busy:
                continue
            fin = decode_header(self.ring, cand)
            if fin is None:
                continue
            rec, hs, bits, h = fin
            if rec["start"] < self.busy:
                continue
            ok = h.crc_ok and h.version == F.VERSION
            bid, self.next_id = self.next_id, self.next_id + 1
            rec |= {"id": bid, "hdr_ok": ok, "header": h if ok else None, "status": "ok" if ok else "header", "pay_ok": None}
            ready = int(rec["start_f"]) + HDR_WINDOW
            self._emit({"kind": "burst_found", "id": bid, "start": rec["start"], "start_f": rec["start_f"], "cfo_hz": rec["cfo_hz"], "rho": rec["rho"],
                        "edge": cand["edge"], "ready_at": ready})
            self._emit({"kind": "header", "id": bid, "ok": ok, "start": rec["start"], "ready_at": ready, "seq": h.seq if ok else None,
                        "mode": h.mode if ok and h.has_payload else None, "rate": h.rate if ok else None, "length": h.length if ok else None,
                        "type": h.type if ok else None})
            self.bursts.append(rec)
            if not ok:
                self._emit({"kind": "status", "id": bid, "status": "header", "ready_at": ready})
                continue
            self.busy = rec["start"] + rx_v1.burst_samples(h)
            self.search.frontier = max(self.search.frontier, self.busy)
            self.pending = [p for p in self.pending if p["cells"][0]["n0"] >= self.busy]
            if h.has_payload:
                self.active.append((bid, PayloadTracker(rec, h, self.cfg)))
            else:
                self._end(rec, [], b"", ready)
        return progress

    def _advance(self, entry, final):
        bid, tr = entry
        evs = tr.advance(self.ring)
        for e in evs:
            e["id"] = bid
            self._emit(e)
        self.peak_live = max(self.peak_live, tr.peak_live)
        if tr.done:
            self.active.remove(entry)
            self._end(tr.rec, tr.cw_ok, b"".join(tr.user), max(e["ready_at"] for e in evs) if evs else self.ring.end, tr)
            return True
        if final:
            self.active.remove(entry)
            tr.rec["status"] = "truncated"
            self._emit({"kind": "status", "id": bid, "status": "truncated", "ready_at": self.ring.end})
            return True
        return bool(evs)

    def _end(self, rec, cw_ok, payload, ready, tr=None):
        h = rec["header"]
        rec["cw_ok"], rec["payload"] = list(cw_ok), payload
        rec["pay_ok"] = all(cw_ok) if h.has_payload else None
        end = rec["start"] + rx_v1.burst_samples(h)
        rec["end_index"] = end
        self._emit({"kind": "burst_end", "id": rec["id"], "hdr_ok": True, "pay_ok": rec["pay_ok"], "cw_ok": list(cw_ok), "payload": payload,
                    "seq": h.seq, "start": rec["start"], "end_index": end, "ready_at": int(ready), "latency_samples": float(ready - end),
                    "sfo_ppm": tr.params[-1]["eps"] if tr is not None and tr.params[-1] else None})


# ---------------------------------------------------------------------------------------------------------------------
def run(y, cfg=None, block=65536):
    """Push y in blocks of `block` samples, flush; returns (events, receiver)."""
    rx = StreamingReceiver(cfg)
    ev = []
    for a in range(0, len(y), block):
        rx.push(y[a:a + block])
        ev += rx.pull()
    rx.flush()
    return ev + rx.pull(), rx


KINDS = ("burst_found", "header", "codeword", "burst_end", "status")


def canonical(events):
    """Block-size independent content of an event list: sorted by (burst start, kind, k), without the emit times."""
    keep = ("kind", "k", "count", "crc_ok", "user", "ready_at", "latency_samples", "ok", "seq", "mode", "rate", "length", "start", "hdr_ok", "pay_ok",
            "cw_ok", "payload", "end_index", "status", "eps_ppm", "half", "params_ckpt")
    start = {e["id"]: e["start"] for e in events if e["kind"] == "burst_found"}
    rows = [(start.get(e["id"], -1), KINDS.index(e["kind"]), e.get("k", -1), tuple((k, e[k]) for k in keep if k in e)) for e in events]
    return [r[3] for r in sorted(rows, key=lambda r: r[:3])]


def bursts_of(events):
    """Burst summaries from an event list (start, hdr_ok, seq, pay_ok, cw_ok, payload) in time order."""
    hd = {e["id"]: e for e in events if e["kind"] == "header"}
    end = {e["id"]: e for e in events if e["kind"] == "burst_end"}
    out = []
    for i, h in sorted(hd.items(), key=lambda kv: kv[1]["start"]):
        e = end.get(i)
        out.append({"start": h["start"], "hdr_ok": h["ok"], "seq": h["seq"], "pay_ok": e["pay_ok"] if e else None, "cw_ok": e["cw_ok"] if e else None,
                    "payload": e["payload"] if e else None})
    return out
